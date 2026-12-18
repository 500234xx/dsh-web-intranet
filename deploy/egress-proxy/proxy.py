"""平台受控双模出站代理网关（egress-proxy:3128）：
1. 承接实例容器受控 Chromium（--proxy-server）与容器 HTTP(S)_PROXY 出站流量；
2. 每 2 秒向 platform 拉取最新联网访问策略（mode='open' 默认放行模式 | mode='whitelist' 严格白名单模式），
   后台切换模式或增删域名 0 秒实时生效，无需重启任何用户实例容器；
3. 双模式均强制阻断云主机元数据（169.254.0.0/16）、回环地址，以及未显式放行的内网 IP / 带点域名（防 SSRF）。默认放行模式下，无点号的编排服务名仍允许访问其内网地址；
4. 支持根域自动继承子域（登记 baidu.com 自动放行 baidu.com 与 *.baidu.com）及活跃浏览窗口内常见静态资源域名放行。
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import time
import urllib.parse
import urllib.request

LISTEN_HOST = os.environ.get("PROXY_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("PROXY_PORT", "3128"))
PLATFORM_URL = os.environ.get("DSH_PLATFORM_URL", "http://platform:8000").rstrip("/")
PLATFORM_TOKEN = os.environ.get("DSH_PLATFORM_API_TOKEN", "")
DEFAULT_MODE = os.environ.get("DSH_DEFAULT_EGRESS_MODE", "open").strip().lower() or "open"

STATIC_ASSET_SUFFIXES = (
    "bdstatic.com",
    "bdimg.com",
    "bcebos.com",
    "baidustatic.com",
    "alicdn.com",
    "gtimg.com",
    "byteimg.com",
    "pstatp.com",
)
DEFAULT_BLOCKED_EGRESS_HOSTS = ("api.weixin.qq.com",)

# 无条件硬阻断清单（先于 open 模式与规则匹配生效，杜绝经 egress-proxy 反打核心控制面或 Worker Docker Daemon :32376 RCE）
FORBIDDEN_INTERNAL_SERVICES = frozenset({
    "hub",
    "platform",
    "platform-db",
    "litellm-db",
    "model-gateway",
    "pypi",
    "verdaccio",
    "egress-proxy",
    "doc-service",
    "mock-isc",
})
FORBIDDEN_CONTROL_PORTS = frozenset({
    2375,
    2376,
    32376,
    2049,
    5432,
    8081,
    8091,
    4000,
    3128,
})
FORBIDDEN_CONTROL_PORT_RANGE = (32101, 32499)
_CLUSTER_DENY_ENV_KEYS = (
    "DSH_EGRESS_DENY_HOSTS",
    "DSH_DOCKER_HOSTS",
    "DSH_DOCKER_HOST",
    "DSH_DOC_SERVICE_URLS",
    "DSH_INSTANCE_HUB_API_URL",
    "DSH_INSTANCE_PLATFORM_URL",
    "DSH_INSTANCE_EGRESS_PROXY_URL",
    "DSH_INSTANCE_PYPI_URL",
    "DSH_INSTANCE_NPM_REGISTRY",
)
_cluster_deny_cache: tuple[tuple[str, ...], set[str], list] | None = None


def _extract_deny_entry(raw_item: str, deny_hosts: set[str], deny_nets: list) -> None:
    item = (raw_item or "").strip()
    if not item:
        return
    if "/" in item and "://" not in item:
        try:
            deny_nets.append(ipaddress.ip_network(item, strict=False))
            return
        except ValueError:
            pass
    host_cand = item
    if "://" in item:
        try:
            parsed = urllib.parse.urlparse(item)
            host_cand = parsed.hostname or ""
        except Exception:
            host_cand = ""
    else:
        host_cand = host_cand.split("/", 1)[0].strip()
        if host_cand.startswith("[") and "]" in host_cand:
            host_cand = host_cand[1 : host_cand.index("]")]
        elif host_cand.count(":") == 1:
            host_cand = host_cand.rsplit(":", 1)[0]
    norm = host_cand.strip().lower().strip("[]")
    if not norm:
        return
    try:
        ip_obj = ipaddress.ip_address(norm)
        deny_hosts.add(str(ip_obj))
    except ValueError:
        deny_hosts.add(norm)


def _get_cluster_deny_targets() -> tuple[set[str], list]:
    global _cluster_deny_cache
    sig = tuple((os.environ.get(k) or "").strip() for k in _CLUSTER_DENY_ENV_KEYS)
    if _cluster_deny_cache is not None and _cluster_deny_cache[0] == sig:
        return _cluster_deny_cache[1], _cluster_deny_cache[2]
    deny_hosts: set[str] = set()
    deny_nets: list = []
    for raw_val in sig:
        if not raw_val:
            continue
        for chunk in raw_val.split(","):
            _extract_deny_entry(chunk, deny_hosts, deny_nets)
    _cluster_deny_cache = (sig, deny_hosts, deny_nets)
    return deny_hosts, deny_nets


def _is_denied_cluster_target(host_or_ip: str, deny_hosts: set[str], deny_nets: list) -> bool:
    norm = (host_or_ip or "").strip().lower().strip("[]")
    if not norm:
        return False
    if norm in deny_hosts:
        return True
    try:
        ip_obj = ipaddress.ip_address(norm)
    except ValueError:
        return False
    if str(ip_obj) in deny_hosts:
        return True
    for net in deny_nets:
        try:
            if ip_obj in net:
                return True
        except TypeError:
            continue
    return False


def _is_forbidden_control_port(port: int) -> bool:
    p = int(port)
    return p in FORBIDDEN_CONTROL_PORTS or (
        FORBIDDEN_CONTROL_PORT_RANGE[0] <= p <= FORBIDDEN_CONTROL_PORT_RANGE[1]
    )

_policy_cache = {
    "fetched_at": 0.0,
    "mode": DEFAULT_MODE,
    "rules": [],
    "public_hosts": set(),
    "last_allow_hit_at": 0.0,
}
_peer_actor_cache: dict[str, tuple[float, str]] = {}
_recent_blocked_dedup: dict[tuple[str, str], float] = {}


def _resolve_peer_actor_sync(peer_ip: str) -> str:
    if not peer_ip:
        return "egress-proxy"
    now = time.monotonic()
    cached = _peer_actor_cache.get(peer_ip)
    if cached and now - cached[0] < 30.0:
        return cached[1]
    actor = "egress-proxy"
    try:
        cname, _, _ = socket.gethostbyaddr(peer_ip)
        short = cname.split(".", 1)[0].strip()
        if short.startswith("dsh-web-") and not short.endswith("-1"):
            actor = short.removeprefix("dsh-web-") or "egress-proxy"
        elif short:
            actor = short
    except Exception:
        pass
    _peer_actor_cache[peer_ip] = (now, actor)
    return actor


def _post_blocked_audit_sync(peer_ip: str, target_dest: str, method: str, reason: str) -> None:
    if not PLATFORM_URL or not PLATFORM_TOKEN:
        return
    actor = _resolve_peer_actor_sync(peer_ip)
    now = time.monotonic()
    dedup_key = (actor, target_dest.lower())
    if now - _recent_blocked_dedup.get(dedup_key, 0.0) < 3.0:
        return
    _recent_blocked_dedup[dedup_key] = now
    if len(_recent_blocked_dedup) > 500:
        cutoff = now - 30.0
        for k in [k for k, ts in _recent_blocked_dedup.items() if ts < cutoff]:
            _recent_blocked_dedup.pop(k, None)
    payload = json.dumps(
        {
            "action": "egress_blocked",
            "actor": actor,
            "target": target_dest[:400],
            "is_error": True,
            "detail": {
                "method": method,
                "mode": _policy_cache["mode"],
                "reason": str(reason or "")[:300],
                "client_ip": peer_ip,
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{PLATFORM_URL}/api/audit",
        data=payload,
        headers={
            "Authorization": f"token {PLATFORM_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass


async def _report_blocked_async(writer: asyncio.StreamWriter, target_dest: str, method: str, reason: str) -> None:
    peer = writer.get_extra_info("peername")
    peer_ip = str(peer[0]) if isinstance(peer, (tuple, list)) and peer else ""
    try:
        await asyncio.to_thread(_post_blocked_audit_sync, peer_ip, target_dest, method, reason)
    except Exception:
        pass


def _init_public_hosts() -> set[tuple[str, int]]:
    endpoints: set[tuple[str, int]] = set()
    for env_key in ("DSH_PUBLIC_ORIGIN", "DSH_ISC_PUBLIC_BASE", "DSH_ISC_BASE"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            try:
                parsed = urllib.parse.urlparse(val)
                if parsed.hostname and parsed.scheme in ("http", "https"):
                    p = parsed.port or (443 if parsed.scheme == "https" else 80)
                    endpoints.add((parsed.hostname.lower().strip("[]"), int(p)))
            except Exception:
                pass
    return endpoints


_policy_cache["public_hosts"] = _init_public_hosts()


def _refresh_policy_sync() -> None:
    if not PLATFORM_URL or not PLATFORM_TOKEN:
        return
    req = urllib.request.Request(
        f"{PLATFORM_URL}/api/internal/egress-policy",
        headers={"Authorization": f"token {PLATFORM_TOKEN}"},
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    mode = str(data.get("mode") or DEFAULT_MODE).strip().lower()
    if mode not in ("open", "whitelist"):
        mode = DEFAULT_MODE
    _policy_cache["mode"] = mode
    _policy_cache["rules"] = data.get("rules") or []
    _policy_cache["fetched_at"] = time.monotonic()


async def get_policy() -> tuple[str, list[dict]]:
    now = time.monotonic()
    if now - _policy_cache["fetched_at"] > 2.0:
        try:
            await asyncio.to_thread(_refresh_policy_sync)
        except Exception:
            _policy_cache["fetched_at"] = now
    return _policy_cache["mode"], _policy_cache["rules"]


def _domain_matches(host: str, pattern: str) -> bool:
    h = host.lower().strip(".")
    p = pattern.lower().strip()
    if p.startswith("*."):
        root = p[2:].strip(".")
        return bool(root) and (h == root or h.endswith("." + root))
    p = p.strip(".")
    return bool(p) and (h == p or h.endswith("." + p))


def _rule_matches(host: str, port: int, resolved_ips: list[str], rule: dict) -> bool:
    if not rule.get("enabled", True):
        return False
    r_port = rule.get("port")
    if r_port is not None and int(r_port) != int(port):
        return False
    r_host = str(rule.get("host") or "").strip().lower()
    if not r_host:
        return False
    if "/" in r_host:
        try:
            net = ipaddress.ip_network(r_host, strict=False)
        except ValueError:
            return False
        for ip_s in resolved_ips:
            try:
                if ipaddress.ip_address(ip_s) in net:
                    return True
            except ValueError:
                continue
        return False
    try:
        r_ip = ipaddress.ip_address(r_host)
        return any(ip_s == str(r_ip) for ip_s in resolved_ips) or host == str(r_ip)
    except ValueError:
        return _domain_matches(host, r_host)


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


def _is_forbidden_ip(ip_str: str) -> tuple[bool, bool]:
    """返回 (always_forbidden, is_private_internal)。"""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True, False
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return True, False
    if ip.is_private:
        return False, True
    return False, False


async def check_destination(host: str, port: int) -> tuple[bool, str, list[str]]:
    host = (host or "").strip().lower().strip("[]")
    if not host or port <= 0 or port > 65535:
        return False, "无效的目标主机或端口", []

    # 0. 无条件安全硬阻断（先于 open 模式与任何放行规则执行，彻底阻断内网集群 SSRF / Docker RCE）
    if host in FORBIDDEN_INTERNAL_SERVICES:
        return False, f"安全策略禁止经出站代理访问平台核心内部服务 ({host}:{port})", []
    if _is_forbidden_control_port(port):
        return False, f"安全策略禁止经出站代理访问集群控制面或受保护端口 ({host}:{port})", []
    deny_hosts, deny_nets = _get_cluster_deny_targets()
    if _is_denied_cluster_target(host, deny_hosts, deny_nets):
        return False, f"安全策略禁止经出站代理访问集群节点地址 ({host}:{port})", []

    mode, rules = await get_policy()

    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
        ips = []
        for info in infos:
            addr = info[4][0]
            if addr not in ips:
                ips.append(addr)
    except Exception as exc:
        return False, f"DNS 解析失败 ({host}): {exc}", []

    if not ips:
        return False, f"无法解析目标地址: {host}", []

    # 1. 永远阻断回环、云元数据地址（如 169.254.169.254）及解析到集群节点 IP/CIDR 的域名
    has_private = False
    for ip_s in ips:
        always_bad, is_priv = _is_forbidden_ip(ip_s)
        if always_bad:
            return False, f"安全策略阻断本地回环或云元数据地址 ({host})", []
        if _is_denied_cluster_target(ip_s, deny_hosts, deny_nets):
            return False, f"安全策略禁止经出站代理访问集群节点地址 ({host} -> {ip_s}:{port})", []
        if is_priv:
            has_private = True

    allow_rules = [r for r in rules if str(r.get("rule_type") or "allow") != "deny"]
    deny_rules = [r for r in rules if str(r.get("rule_type") or "allow") == "deny"]

    # 2. 黑名单优先拦截
    for r in deny_rules:
        if _rule_matches(host, port, ips, r):
            return False, f"目标地址 {host}:{port} 命中平台禁止访问黑名单 ({r.get('target')})", []

    explicitly_allowed = any(_rule_matches(host, port, ips, r) for r in allow_rules)
    if (host, int(port)) in _policy_cache["public_hosts"]:
        explicitly_allowed = True

    # 3. 私有网段默认须显式放行，防止用 IP 探测内部容器。
    #    默认放行模式下，无点号的服务名（如编排里的 supervision、audit）视为平台内部服务，不要求逐条加白。
    if has_private and not explicitly_allowed:
        if mode == "open" and _is_single_label_service(host):
            _policy_cache["last_allow_hit_at"] = time.monotonic()
            return True, "open_mode_internal_service", ips
        return (
            False,
            f"内网地址 {host}:{port} 未在「联网访问控制」白名单中显式授权",
            [],
        )

    if not explicitly_allowed and any(_domain_matches(host, bh) for bh in DEFAULT_BLOCKED_EGRESS_HOSTS):
        return (
            False,
            f"目标地址 {host}:{port} 命中平台默认禁止外发名单，如需开通请由管理员显式添加允许规则",
            [],
        )

    if mode == "open":
        _policy_cache["last_allow_hit_at"] = time.monotonic()
        return True, "open_mode", ips

    # 4. 严格白名单模式
    if explicitly_allowed:
        _policy_cache["last_allow_hit_at"] = time.monotonic()
        return True, "whitelist_match", ips

    if (
        time.monotonic() - _policy_cache["last_allow_hit_at"] <= 120.0
        and port in (80, 443)
        and any(_domain_matches(host, sfx) for sfx in STATIC_ASSET_SUFFIXES)
    ):
        return True, "static_cdn_companion", ips

    return (
        False,
        f"当前处于「严格白名单模式」，目标 {host}:{port} 未在白名单登记（可在管理后台切换为默认放行或添加该域名）",
        [],
    )


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


def _write_http_error(writer: asyncio.StreamWriter, status: int, title: str, msg: str) -> None:
    body = json.dumps({"ok": False, "error": msg}, ensure_ascii=False).encode("utf-8")
    extra_hdr = "X-DSH-Egress-Blocked: 1\r\n" if status == 403 else ""
    hdr = (
        f"HTTP/1.1 {status} {title}\r\n"
        "Content-Type: application/json; charset=utf-8\r\n"
        f"{extra_hdr}"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("utf-8")
    writer.write(hdr + body)


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        line_bytes = await asyncio.wait_for(reader.readline(), timeout=15.0)
        if not line_bytes:
            writer.close()
            return
        req_line = line_bytes.decode("latin-1", errors="replace").strip()
        parts = req_line.split(" ")
        if len(parts) < 2:
            writer.close()
            return
        method, target = parts[0].upper(), parts[1]
        version = parts[2] if len(parts) > 2 else "HTTP/1.1"

        headers: list[bytes] = []
        host_hdr = ""
        while True:
            hline = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if hline in (b"\r\n", b"\n", b""):
                break
            if hline.lower().startswith(b"host:"):
                host_hdr = hline.decode("latin-1").split(":", 1)[1].strip()
            if not hline.lower().startswith(b"proxy-"):
                headers.append(hline)

        # 健康检查直通
        if method == "GET" and target == "/healthz":
            mode, rules = await get_policy()
            body = json.dumps({"ok": True, "mode": mode, "rules": len(rules)}).encode("utf-8")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + body
            )
            await writer.drain()
            writer.close()
            return

        if method == "CONNECT":
            if ":" in target:
                h, p_str = target.rsplit(":", 1)
                port = int(p_str)
            else:
                h, port = target, 443
            allowed, reason, ips = await check_destination(h, port)
            if not allowed:
                asyncio.create_task(_report_blocked_async(writer, f"{h}:{port}", method, reason))
                _write_http_error(writer, 403, "Forbidden", reason)
                await writer.drain()
                writer.close()
                return
            try:
                up_reader, up_writer = await asyncio.wait_for(
                    asyncio.open_connection(ips[0], port), timeout=12.0
                )
            except Exception as exc:
                _write_http_error(writer, 502, "Bad Gateway", f"连接目标失败 ({h}:{port}): {exc}")
                await writer.drain()
                writer.close()
                return
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
            return

        # 普通 HTTP 代理请求
        parsed = urllib.parse.urlsplit(target)
        if parsed.scheme and parsed.hostname:
            h = parsed.hostname
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            rel_path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        else:
            if ":" in host_hdr:
                h, p_s = host_hdr.rsplit(":", 1)
                port = int(p_s)
            else:
                h, port = host_hdr, 80
            rel_path = target

        allowed, reason, ips = await check_destination(h, port)
        if not allowed:
            asyncio.create_task(_report_blocked_async(writer, f"{h}:{port}", method, reason))
            _write_http_error(writer, 403, "Forbidden", reason)
            await writer.drain()
            writer.close()
            return

        up_reader, up_writer = await asyncio.wait_for(
            asyncio.open_connection(ips[0], port), timeout=12.0
        )
        up_writer.write(f"{method} {rel_path} {version}\r\n".encode("latin-1"))
        for hdr_line in headers:
            up_writer.write(hdr_line)
        up_writer.write(b"\r\n")
        await up_writer.drain()
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
    except Exception:
        try:
            writer.close()
        except Exception:
            pass


async def main() -> None:
    server = await asyncio.start_server(handle_client, LISTEN_HOST, LISTEN_PORT)
    print(f"[egress-proxy] listening on {LISTEN_HOST}:{LISTEN_PORT} (default_mode={DEFAULT_MODE})")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
