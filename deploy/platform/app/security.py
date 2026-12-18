"""平台 2.0 纵深安全、出站白名单与受控浏览器逐帧留痕。"""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import re
import secrets
import urllib.parse

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app.foundation import now_iso

_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,250}[a-z0-9])?$", re.IGNORECASE)
DEFAULT_BLOCKED_EGRESS_HOSTS = ("api.weixin.qq.com",)
DEFAULT_INTRANET_EGRESS_ALLOW_RULES: tuple[tuple[str, str], ...] = (
    ("cas.cq.sgcc.com.cn", "国网重庆 ISC 统一身份认证中心"),
    ("portalnew.cq.sgcc.com.cn", "国网重庆统一内网门户与 mailSso 跳转"),
    ("mailgw.sgcc.com.cn", "国网内网邮箱网关（亿邮 Webmail API）"),
)


def _is_single_label_service(host: str) -> bool:
    """编排内部服务名：不含点、不是 IP。带点的域名和裸 IP 仍走白名单。"""
    name = (host or "").strip().lower().strip("[]")
    if not name or "." in name or "/" in name or ":" in name:
        return False
    try:
        ipaddress.ip_address(name)
        return False
    except ValueError:
        return bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?", name))


def verify_same_origin_write(request: Request, public_origin: str = "") -> str | None:
    """校验浏览器 Cookie 鉴权写请求的同源性（拦截跨站与同父域兄弟子域 CSRF）。

    - 若存在 Sec-Fetch-Site 且不属于 ('same-origin', 'none')，立即拒绝（含 same-site 兄弟子域）；
    - 若存在 Origin 头，必须精确匹配允许源（拒绝 null 及异源）；
    - 若无 Origin 但存在 Referer 头，其 scheme://netloc 必须精确匹配允许源；
    - 若三者均未携带（如同机非浏览器测试客户端），放行交由后续会话校验。
    """
    sec_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_site and sec_site not in ("same-origin", "none"):
        return "跨源写请求已被安全策略拦截"

    origin_hdr = (request.headers.get("origin") or "").strip()
    referer_hdr = (request.headers.get("referer") or "").strip()
    if not origin_hdr and not referer_hdr:
        return None

    allowed: set[str] = set()
    cfg_orig = (public_origin or os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().rstrip("/").lower()
    if cfg_orig:
        allowed.add(cfg_orig)
    req_proto = (
        request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    ).split(",")[0].strip().lower()
    req_host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
        or ""
    ).split(",")[0].strip().lower()
    if req_host:
        allowed.add(f"{req_proto}://{req_host}")

    if origin_hdr:
        if origin_hdr.lower() == "null" or origin_hdr.rstrip("/").lower() not in allowed:
            return "跨源写请求已被安全策略拦截"
        return None

    parsed_ref = urllib.parse.urlsplit(referer_hdr)
    ref_origin = (
        f"{parsed_ref.scheme.lower()}://{parsed_ref.netloc.lower()}"
        if parsed_ref.scheme and parsed_ref.netloc
        else ""
    )
    if not ref_origin or ref_origin not in allowed:
        return "跨源写请求已被安全策略拦截"
    return None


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

    def seed_defaults(self) -> None:
        """幂等预设确定的内网核心放行规则（若管理员后续修改或停用已有目标，重启绝不覆盖）。"""
        now = now_iso()
        with self.engine.begin() as conn:
            for raw_target, desc in DEFAULT_INTRANET_EGRESS_ALLOW_RULES:
                norm, _, parsed_port = parse_egress_target(raw_target, None)
                conn.execute(
                    text(
                        "INSERT INTO egress_whitelist"
                        " (target, port, protocol, rule_type, description, enabled, created_by, created_at)"
                        " VALUES (:t, :p, 'tcp', 'allow', :desc, 1, 'system', :at)"
                        " ON CONFLICT (target) DO NOTHING"
                    ),
                    {"t": norm, "p": parsed_port, "desc": desc, "at": now},
                )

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
        now = now_iso()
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
        now = now_iso()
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
        host = parsed.hostname.strip().lower().rstrip(".")
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            return False, "目标地址端口号无效"

        if not host or host == "localhost" or host.endswith(".localhost"):
            return False, f"安全策略禁止访问本地回环地址 {host or parsed.hostname}"

        core = {"platform", "hub", "verdaccio", "pypi", "model-gateway"}
        if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
            core.add("mock-isc")
        if extra_allowed_hosts:
            core.update(h.strip().lower().rstrip(".") for h in extra_allowed_hosts if h)
        if host in core:
            return True, "core"

        try:
            host_ip = ipaddress.ip_address(host)
            if isinstance(host_ip, ipaddress.IPv6Address) and host_ip.ipv4_mapped is not None:
                host_ip = host_ip.ipv4_mapped
        except ValueError:
            host_ip = None

        if host_ip is not None and (
            host_ip.is_loopback or host_ip.is_link_local or host_ip.is_multicast or host_ip.is_unspecified
        ):
            return False, f"安全策略禁止访问本地回环、未指定或元数据地址 {host}"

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
            if self.get_mode() == "open" and _is_single_label_service(host):
                return True, "open_mode_internal_service"
            return False, f"内网私有地址 {host}:{port} 须在「管理后台 → 联网访问控制」显式添加允许规则后方可接入"

        if any(_domain_match_with_subdomains(host, bh) for bh in DEFAULT_BLOCKED_EGRESS_HOSTS):
            return False, f"目标地址 {host}:{port} 命中平台默认禁止外发地址，如需开通请由管理员显式添加允许规则"

        if self.get_mode() == "open":
            return True, "open_mode"

        return (
            False,
            f"目标地址 {host}:{port} 未在平台「允许访问白名单」中登记，请联系管理员在管理后台添加域名（或切换为默认放行模式）",
        )


class BrowserFrameStore:
    """受控浏览器每步高亮关键帧截图归档与回放。"""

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
        now = created_at or now_iso()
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
        explicit_scheme = "://" in test_url
        explicit_port: int | None = None
        if not explicit_scheme:
            # 裸域名/IP:端口未带协议时：显式非 443 端口（如 :80 / :8080 / :3000）优先 http://，其余先试 https:// 失败自动回退 http://
            probe_parsed = urllib.parse.urlparse("http://" + test_url)
            try:
                explicit_port = probe_parsed.port
            except ValueError:
                return _err(400, "目标地址端口号无效")
            if explicit_port is not None and explicit_port != 443:
                test_url = "http://" + test_url
            else:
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
        probed_url = test_url
        scheme_fallback = False
        try:
            async with _httpx.AsyncClient(proxy=proxy_url, verify=False, timeout=6.0, follow_redirects=True) as cli:
                try:
                    resp = await cli.get(probed_url)
                except Exception as first_exc:
                    is_timeout = isinstance(first_exc, (_httpx.ConnectTimeout, _httpx.ReadTimeout, _httpx.TimeoutException))
                    is_proxy_err = isinstance(first_exc, _httpx.ProxyError)
                    if (
                        not explicit_scheme
                        and explicit_port != 443
                        and probed_url.startswith("https://")
                        and not is_timeout
                        and not is_proxy_err
                    ):
                        http_url = "http://" + probed_url[len("https://"):]
                        http_allowed, http_detail = egress.is_url_allowed(http_url)
                        if http_allowed:
                            resp = await cli.get(http_url)
                            probed_url = http_url
                            detail = http_detail
                            scheme_fallback = True
                        else:
                            raise
                    else:
                        raise
            ms = int((_time.monotonic() - t0) * 1000)
            if str(resp.headers.get("x-dsh-egress-blocked") or "").strip() == "1":
                proxy_reason = ""
                try:
                    p_body = resp.json()
                    if isinstance(p_body, dict):
                        proxy_reason = str(p_body.get("error") or "").strip()
                except Exception:
                    pass
                return {
                    "ok": True,
                    "allowed": False,
                    "reachable": False,
                    "mode": mode,
                    "matched": detail,
                    "probed_url": probed_url,
                    "status_code": resp.status_code,
                    "ms": ms,
                    "reason": proxy_reason or "已被出口代理拦截（HTTP 403）",
                }
            return {
                "ok": True,
                "allowed": True,
                "reachable": True,
                "mode": mode,
                "matched": detail,
                "probed_url": probed_url,
                "scheme_fallback": scheme_fallback,
                "status_code": resp.status_code,
                "ms": ms,
            }
        except Exception as exc:
            ms = int((_time.monotonic() - t0) * 1000)
            if isinstance(exc, _httpx.ProxyError) and "403" in str(exc):
                return {
                    "ok": True,
                    "allowed": False,
                    "reachable": False,
                    "mode": mode,
                    "matched": detail,
                    "probed_url": probed_url,
                    "ms": ms,
                    "reason": f"出口代理拒绝转发（HTTP 403）：{exc}",
                }
            if isinstance(exc, (_httpx.ConnectTimeout, _httpx.ReadTimeout, _httpx.TimeoutException)):
                err_detail = f"{type(exc).__name__}（连接超时，多为宿主机安全组或内网防火墙未放通平台出口节点至目标端口）"
            else:
                err_detail = f"{type(exc).__name__}: {exc}" if str(exc).strip() else type(exc).__name__
            return {
                "ok": True,
                "allowed": True,
                "reachable": False,
                "mode": mode,
                "matched": detail,
                "probed_url": probed_url,
                "ms": ms,
                "reason": f"策略已放行，但网络探测异常：{err_detail}",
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

    app.add_api_route(prefix + "/api/audit/browser-frame", post_browser_frame, methods=["POST"])
    app.add_api_route(prefix + "/api/me/browser-frames", get_my_browser_frames, methods=["GET"])
    app.add_api_route(prefix + "/api/me/browser-frames/{frame_id}.png", get_my_browser_frame_png, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/frames", admin_list_frames, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/sessions/{session_id}/frames", admin_session_frames, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/frames/{frame_id}.png", admin_get_frame_png, methods=["GET"])
