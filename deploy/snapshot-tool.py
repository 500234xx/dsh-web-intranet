#!/usr/bin/env python3
"""渝电小信（dsh-web-intranet）宿主机与跨节点脱敏部署实况快照工具。

用法：
  python3 deploy/snapshot-tool.py
  python3 deploy/snapshot-tool.py --output ./backups/snapshot.md
  python3 deploy/snapshot-tool.py --format json --redact-ips --output -
  ./dshctl.sh snapshot [--output FILE] [--format md|json] [--redact-ips] [--no-alerts]

特点：
- 纯 Python 3 标准库零外部依赖，可直接拷贝至任意已部署的节点 1 宿主机立即执行；
- 强制脱敏：零明文密钥/Token/口令、零员工花名册与业务内容；
- 同源合并：优先拉取平台 `/api/internal/deployment-snapshot` 运行态快照（兼容旧版 `v1.1.x` 自动回退只读摘要），
  并与宿主机内核/磁盘/容器重启数/持久化数据盘（含 `dsh-app-data-*` 与 NFS `/data/users`）、
  节点 2 文档引擎池、节点 3~5 Worker 分布及共享 CCE/K8s `KUBE-NODEPORTS` 撞口扫描合并输出。
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

SNAPSHOT_TOOL_VERSION = "1.0.0"

_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SENSITIVE_ENV_KEY_RE = re.compile(
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|PRIVATE_KEY|CRYPT_KEY|AUTH|COOKIE|CREDENTIAL|HEADER)",
    re.IGNORECASE,
)
_INLINE_SECRET_RE = re.compile(
    r"(?i)(Bearer\s+|token\s+|TSAK-Authorization:\s*|sk-dsh-|dsh-pf-|dsh-sec-|dsh-db-|litellm-db-|mkt-bot-)([A-Za-z0-9._\-+/=]{6,})"
)


def scrub_text(text: str) -> str:
    return _INLINE_SECRET_RE.sub(r"\1<REDACTED>", str(text or ""))


def sanitize_url(raw_url: str) -> str:
    s = str(raw_url or "").strip()
    if not s:
        return ""
    try:
        parts = urllib.parse.urlsplit(s)
        netloc = parts.netloc
        if "@" in netloc:
            netloc = netloc.rsplit("@", 1)[-1]
        query = ""
        if parts.query:
            pairs: list[str] = []
            for seg in parts.query.split("&"):
                if "=" in seg:
                    k, _v = seg.split("=", 1)
                    pairs.append(f"{k}=<REDACTED>")
                elif seg:
                    pairs.append(seg)
            query = "&".join(pairs)
        return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, query, ""))
    except Exception:
        return scrub_text(s)


def sanitize_env_value(key: str, value: str) -> str:
    k = str(key or "").strip()
    v = str(value or "").strip()
    if not v:
        return ""
    if _SENSITIVE_ENV_KEY_RE.search(k):
        return f"[已配置 len={len(v)}]"
    if "://" in v:
        if "," in v:
            return ",".join(sanitize_url(x) for x in v.split(",") if x.strip())
        return sanitize_url(v)
    return scrub_text(v)


def redact_ips(obj: Any) -> Any:
    mapping: dict[str, str] = {}

    def _sub(match: re.Match[str]) -> str:
        ip_txt = match.group(0)
        try:
            addr = ipaddress.IPv4Address(ip_txt)
        except ValueError:
            return ip_txt
        if addr.is_loopback or ip_txt == "0.0.0.0":
            return ip_txt
        if ip_txt not in mapping:
            mapping[ip_txt] = f"<HOST-{len(mapping) + 1:02d}>"
        return mapping[ip_txt]

    def _walk(val: Any) -> Any:
        if isinstance(val, str):
            return _IPV4_RE.sub(_sub, val)
        if isinstance(val, list):
            return [_walk(x) for x in val]
        if isinstance(val, dict):
            return {str(k): _walk(v) for k, v in val.items()}
        return val

    return _walk(obj)


def parse_env_file(env_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not env_path.is_file():
        return out
    for raw_ln in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        key = k.strip()
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            out[key] = val
    return out


def _run_cmd(cmd: list[str], timeout: float = 6.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except Exception as exc:
        return 127, "", str(exc)


def _detect_landlock() -> str:
    if sys.platform != "linux":
        return f"non-linux ({sys.platform})"
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        # x86_64 landlock_create_ruleset = 444, LANDLOCK_CREATE_RULESET_VERSION = 1
        abi = libc.syscall(444, None, 0, 1)
        if abi > 0:
            return f"ABI v{abi}"
        err = ctypes.get_errno()
        return f"不可用 (errno={err})"
    except Exception:
        return "未知"


def _detect_swap() -> str:
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return "-"
    try:
        for ln in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("SwapTotal:"):
                kb = int(ln.split()[1])
                if kb == 0:
                    return "0 (0-Swap)"
                return f"{round(kb / 1024 / 1024, 1)} GiB"
    except Exception:
        pass
    return "-"


def _fmt_gib(num_bytes: int) -> str:
    return f"{num_bytes / (1024 ** 3):.1f} GiB"


def _dir_size_summary(path: Path) -> str:
    if not path.exists():
        return "不存在"
    rc, out, _ = _run_cmd(["du", "-sh", str(path)], timeout=8.0)
    if rc == 0 and out.strip():
        return out.strip().split()[0]
    return "存在"


def parse_k8s_nodeports(iptables_dump: str) -> list[int]:
    ports: set[int] = set()
    for ln in (iptables_dump or "").splitlines():
        if "KUBE-NODEPORTS" not in ln:
            continue
        for m in re.finditer(r"--dport\s+(\d+)", ln):
            p = int(m.group(1))
            if 1 <= p <= 65535:
                ports.add(p)
    return sorted(ports)


def collect_configured_ports(env_map: dict[str, str]) -> set[int]:
    """提取 .env 中当前平台配置的全部宿主机端口与端口区间。"""
    ports: set[int] = set()
    single_keys = (
        ("DSH_PUBLIC_PORT", "31081"),
        ("DSH_HUB_API_PORT", "32101"),
        ("DSH_PLATFORM_PORT", "32102"),
        ("DSH_EGRESS_PORT", "32103"),
        ("DSH_LLM_GATEWAY_PORT", "32104"),
        ("DSH_PYPI_PORT", "32105"),
        ("DSH_PYPI_ADMIN_PORT", "32106"),
        ("DSH_VERDACCIO_PORT", "32107"),
        ("DSH_DB_HOST_PORT", "32108"),
        ("DSH_MOCK_ISC_PORT", "32109"),
    )
    for k, default_v in single_keys:
        raw = str(env_map.get(k) or default_v).strip()
        if raw.isdigit():
            ports.add(int(raw))

    for url_key in ("DSH_DOC_SERVICE_URLS", "DSH_DOCKER_HOSTS", "DSH_DOCKER_HOST"):
        for item in str(env_map.get(url_key) or "").split(","):
            s = item.strip()
            if not s:
                continue
            parsed = urllib.parse.urlparse(s if "://" in s else f"tcp://{s}")
            if parsed.port:
                ports.add(int(parsed.port))

    for rng_key, default_r in (
        ("DSH_APP_PORT_RANGE", "32200-32299"),
        ("DSH_WORKER_PORT_RANGE", "32300-32499"),
    ):
        raw = str(env_map.get(rng_key) or default_r).strip()
        m = re.match(r"^(\d+)-(\d+)$", raw)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if 1 <= lo <= hi <= 65535 and (hi - lo) <= 2000:
                ports.update(range(lo, hi + 1))
    return ports


def _scan_k8s_nodeports(env_map: dict[str, str]) -> tuple[list[int], list[int]]:
    dump = ""
    for bin_name in ("iptables-legacy", "iptables"):
        rc, out, _ = _run_cmd([bin_name, "-t", "nat", "-S"], timeout=5.0)
        if rc == 0 and out:
            dump = out
            break
    nodeports = parse_k8s_nodeports(dump)
    cfg_ports = collect_configured_ports(env_map)
    conflicts = sorted(p for p in nodeports if p in cfg_ports)
    return nodeports, conflicts


def _collect_host_info(deploy_dir: Path, env_map: dict[str, str]) -> dict[str, Any]:
    project_name = env_map.get("DSH_COMPOSE_PROJECT") or "dsh-web"
    fonts_dir = Path(env_map.get("DSH_EXTRA_FONTS_DIR") or str(deploy_dir / "fonts"))
    font_cnt = 0
    if fonts_dir.is_dir():
        for ext in ("*.ttf", "*.otf", "*.ttc", "*.TTF", "*.OTF", "*.TTC"):
            font_cnt += sum(1 for _ in fonts_dir.rglob(ext))

    # Docker root
    rc_dr, out_dr, _ = _run_cmd(["docker", "info", "--format", "{{.DockerRootDir}}"], timeout=5.0)
    docker_root = out_dr.strip() if rc_dr == 0 and out_dr.strip() else ""

    # Disks
    seen_devs: set[int] = set()
    disks: list[dict[str, str]] = []
    cand_paths = [("/", Path("/")), (str(deploy_dir), deploy_dir)]
    for extra_p in (Path("/data"), Path(docker_root) if docker_root else None):
        if extra_p and extra_p.exists():
            cand_paths.append((str(extra_p), extra_p))
    for label, p in cand_paths:
        try:
            st = os.stat(p)
            if st.st_dev in seen_devs and label != docker_root:
                continue
            seen_devs.add(st.st_dev)
            du = shutil.disk_usage(p)
            pct = f"{(du.used / du.total) * 100:.1f}%" if du.total > 0 else "-"
            disks.append(
                {
                    "path": label,
                    "total": _fmt_gib(du.total),
                    "used": _fmt_gib(du.used),
                    "free": _fmt_gib(du.free),
                    "pct": pct,
                }
            )
        except OSError:
            continue

    # Local containers + restart counts
    containers: list[dict[str, Any]] = []
    rc_ps, out_ps, _ = _run_cmd(
        ["docker", "ps", "-a", "--filter", "name=^dsh-", "--format", "{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}"],
        timeout=6.0,
    )
    if rc_ps == 0:
        for ln in out_ps.splitlines():
            parts = ln.split("\t")
            if len(parts) < 3:
                continue
            cname, cimg, cstat = parts[0].strip(), parts[1].strip(), parts[2].strip()
            cports = parts[3].strip() if len(parts) > 3 else ""
            rc_r, out_r, _ = _run_cmd(["docker", "inspect", "-f", "{{.RestartCount}}", cname], timeout=3.0)
            restarts = int(out_r.strip()) if rc_r == 0 and out_r.strip().isdigit() else 0
            containers.append(
                {
                    "name": cname,
                    "image": cimg,
                    "status": cstat,
                    "restarts": restarts,
                    "ports": cports,
                }
            )

    # Persistence assets
    persistence: list[dict[str, str]] = []
    pg_dir = Path(env_map.get("DSH_PG_DATA_DIR") or "")
    if str(pg_dir):
        has_pg = (pg_dir / "PG_VERSION").is_file()
        pg_ver = (pg_dir / "PG_VERSION").read_text(encoding="utf-8", errors="replace").strip() if has_pg else "未初始化"
        persistence.append(
            {
                "kind": "平台主库数据盘",
                "target": str(pg_dir),
                "detail": f"PG {pg_ver} · 占用 {_dir_size_summary(pg_dir)}" if has_pg else "目录存在/未检测到 PG_VERSION",
            }
        )
    user_root = Path(env_map.get("DSH_USER_DATA_ROOT") or "")
    if str(user_root):
        if user_root.is_dir():
            ucnt = sum(1 for item in user_root.iterdir() if item.is_dir() and not item.name.startswith("."))
            persistence.append(
                {
                    "kind": "员工漫游空间 (NFS)",
                    "target": str(user_root),
                    "detail": f"{ucnt} 个用户目录 · 占用 {_dir_size_summary(user_root)}",
                }
            )
        else:
            persistence.append({"kind": "员工漫游空间 (NFS)", "target": str(user_root), "detail": "目录未挂载或不存在"})

    rc_v, out_v, _ = _run_cmd(["docker", "volume", "ls", "--format", "{{.Name}}"], timeout=5.0)
    if rc_v == 0:
        for vname in sorted(x.strip() for x in out_v.splitlines() if x.strip()):
            if vname.startswith("dsh-app-data-"):
                persistence.append({"kind": "托管业务应用数据卷", "target": vname, "detail": "已纳入 dshctl export 自动备份"})
            elif vname in (
                f"{project_name}_hub-data",
                f"{project_name}_dsh-catalog-media",
                f"{project_name}_pypi-data",
                f"{project_name}_verdaccio-data",
                f"{project_name}_litellm-db-data",
            ):
                persistence.append({"kind": "平台基础卷", "target": vname, "detail": "就绪"})

    # Remote doc-service nodes probe
    doc_nodes: list[dict[str, Any]] = []
    for raw_u in str(env_map.get("DSH_DOC_SERVICE_URLS") or "").split(","):
        u = raw_u.strip().rstrip("/")
        if not u:
            continue
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(f"{u}/healthz", timeout=3.0) as resp:
                ms = int((time.monotonic() - t0) * 1000)
                body = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
                doc_nodes.append(
                    {
                        "url": sanitize_url(u),
                        "ok": bool(body.get("ok", resp.status == 200)),
                        "ms": ms,
                        "max_concurrency": body.get("max_concurrency"),
                        "runtimes": body.get("runtimes"),
                    }
                )
        except Exception as exc:
            doc_nodes.append({"url": sanitize_url(u), "ok": False, "detail": scrub_text(str(exc))[:100]})

    # Remote worker nodes probe
    worker_nodes: list[dict[str, Any]] = []
    raw_hosts = [x.strip() for x in str(env_map.get("DSH_DOCKER_HOSTS") or "").split(",") if x.strip()]
    if not raw_hosts and str(env_map.get("DSH_DOCKER_HOST") or "").strip():
        raw_hosts = [str(env_map["DSH_DOCKER_HOST"]).strip()]
    for wh in raw_hosts:
        rc_wi, out_wi, err_wi = _run_cmd(
            ["docker", "-H", wh, "info", "--format", "{{.DockerRootDir}}\t{{.MemTotal}}"],
            timeout=5.0,
        )
        rc_wp, out_wp, _ = _run_cmd(
            ["docker", "-H", wh, "ps", "--filter", "name=^dsh-web-", "--format", "{{.Names}}"],
            timeout=5.0,
        )
        inst_cnt = len([x for x in out_wp.splitlines() if x.strip()]) if rc_wp == 0 else None
        if rc_wi == 0:
            p_wi = out_wi.strip().split("\t")
            droot = p_wi[0] if p_wi else "-"
            mem_gb = round(int(p_wi[1]) / (1024 ** 3), 1) if len(p_wi) > 1 and p_wi[1].isdigit() else None
            worker_nodes.append(
                {
                    "host": sanitize_url(wh),
                    "ok": True,
                    "docker_root": droot,
                    "mem_gib": mem_gb,
                    "running_instances": inst_cnt,
                }
            )
        else:
            worker_nodes.append(
                {
                    "host": sanitize_url(wh),
                    "ok": False,
                    "detail": scrub_text(err_wi.strip())[:100],
                }
            )

    k8s_ports, k8s_conflicts = _scan_k8s_nodeports(env_map)
    sanitized_env = {k: sanitize_env_value(k, v) for k, v in env_map.items()}

    return {
        "host": {
            "hostname": platform.node(),
            "kernel": platform.release(),
            "arch": platform.machine(),
            "landlock": _detect_landlock(),
            "swap": _detect_swap(),
            "docker_root": docker_root or "-",
            "font_count": font_cnt,
        },
        "disks": disks,
        "containers": containers,
        "persistence": persistence,
        "doc_nodes": doc_nodes,
        "worker_nodes": worker_nodes,
        "k8s_nodeports": k8s_ports,
        "k8s_conflicts": k8s_conflicts,
        "sanitized_env": sanitized_env,
    }


def _fetch_platform_snapshot(
    env_map: dict[str, str],
    *,
    include_alerts: bool,
    redact_ips_flag: bool,
) -> dict[str, Any]:
    pf_bind = (env_map.get("DSH_PLATFORM_BIND") or "127.0.0.1").strip()
    pf_host = "127.0.0.1" if pf_bind in ("", "0.0.0.0", "::") else pf_bind
    pf_port = (env_map.get("DSH_PLATFORM_PORT") or env_map.get("DSH_PLATFORM_HOST_PORT") or "32102").strip()
    tok = (env_map.get("DSH_PLATFORM_API_TOKEN") or "").strip()
    base = f"http://{pf_host}:{pf_port}"

    if tok:
        qs = urllib.parse.urlencode(
            {
                "include_alerts": "1" if include_alerts else "0",
                "redact_ips": "1" if redact_ips_flag else "0",
            }
        )
        req = urllib.request.Request(
            f"{base}/api/internal/deployment-snapshot?{qs}",
            headers={"Authorization": f"token {tok}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=12.0) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data, dict):
                        return data
        except Exception:
            pass

    # 兼容当前已运行的 v1.1.1 平台容器（无 /api/internal/deployment-snapshot 时的只读回退）
    fallback: dict[str, Any] = {
        "schema_version": "1.0.0-host-fallback",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "generated_at_cst": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S CST"),
        "redacted_ips": bool(redact_ips_flag),
        "platform": {
            "version": "unknown",
            "product_name": env_map.get("DSH_PRODUCT_NAME") or "渝电小信",
            "public_origin": sanitize_url(env_map.get("DSH_PUBLIC_ORIGIN") or ""),
            "tls_enabled": str(env_map.get("DSH_TLS_ENABLE") or "0").strip().lower() in ("1", "true", "yes", "on"),
            "idp": (env_map.get("DSH_IDP") or "local").strip().lower() or "local",
            "isc_mode": (env_map.get("DSH_ISC_MODE") or "").strip().lower(),
            "isc_base": sanitize_url(env_map.get("DSH_ISC_BASE") or ""),
            "access_mode": (env_map.get("DSH_DEFAULT_ACCESS_MODE") or "").strip(),
            "admins": [x.strip() for x in (env_map.get("DSH_PLATFORM_ADMINS") or "").split(",") if x.strip()],
        },
        "directory_summary": {"org_count": 0, "user_count": 0, "disabled_count": 0, "admin_count": 0},
        "models": {"pool": [], "tiers": []},
        "http_services": [],
        "capability_bindings": [],
        "installed_extensions": {"counts_by_category": {}, "apps": []},
        "health_summary": [],
        "recent_alerts": {"included": False, "count": 0},
    }
    if tok:
        try:
            req_d = urllib.request.Request(
                f"{base}/api/idp/directory",
                headers={"Authorization": f"token {tok}"},
            )
            with urllib.request.urlopen(req_d, timeout=8.0) as resp:
                d_obj = json.loads(resp.read().decode("utf-8"))
                fallback["directory_summary"] = {
                    "org_count": len(d_obj.get("orgs") or []),
                    "user_count": len(d_obj.get("users") or []),
                    "disabled_count": sum(1 for u in (d_obj.get("users") or []) if u.get("disabled")),
                    "admin_count": len(fallback["platform"]["admins"]),
                }
        except Exception:
            pass

    # 只读方式从运行中 platform 容器补齐版本、模型池、档位、服务与上架应用（强脱敏）
    project_name = env_map.get("DSH_COMPOSE_PROJECT") or "dsh-web"
    pf_ctr = f"{project_name}-platform-1"
    probe_py = (
        "import json,os\n"
        "from app import main as m\n"
        "from app.foundation import get_platform_version, RoleStore\n"
        "from app.open_api_bridge import CapabilityBindingStore\n"
        "pool=[]\n"
        "for mid,raw in sorted((m._pool() or {}).items()):\n"
        "  if not isinstance(raw,dict): continue\n"
        "  hdrs=raw.get('headers') if isinstance(raw.get('headers'),dict) else {}\n"
        "  eps=[e.get('url') for e in (raw.get('endpoints') or []) if isinstance(e,dict) and e.get('url')]\n"
        "  if not eps and raw.get('endpoint_url'): eps=[raw.get('endpoint_url')]\n"
        "  pool.append({'id':mid,'name':raw.get('name',mid),'upstream':raw.get('upstream',''),'protocol':raw.get('protocol','openai'),'auth_mode':raw.get('auth_mode','bearer'),'header_names':sorted(hdrs.keys()),'endpoint_urls':eps,'has_secret':bool(raw.get('api_key') or raw.get('api_key_enc') or hdrs)})\n"
        "troutes=m._tier_routes()\n"
        "tiers=[{'id':t.get('id',''),'name':t.get('name',''),'pool_ids':troutes.get(t.get('id',''),[]),'reasoning_effort':t.get('reasoning_effort',''),'fallback_tier':t.get('fallbackTier',''),'visible_in_chat':bool(t.get('visible_in_chat',True))} for t in (m._tier_defs() or [])]\n"
        "svcs=[{'id':s.get('id',''),'title':s.get('title',''),'urls':s.get('urls') or [],'health_path':s.get('health_path','/healthz'),'auth_mode':s.get('auth_mode','none'),'online':s.get('online')} for s in (m.open_capability_registry.list_definitions() or []) if s.get('mode')=='upstream_pool']\n"
        "binds=CapabilityBindingStore(m.engine).list_bindings()\n"
        "apps=[{'item':c.get('item',''),'title':c.get('title',''),'version':c.get('version',''),'status':c.get('status',''),'access_mode':c.get('access_mode',''),'managed_service':((c.get('spec') or {}).get('managedService') or '')} for c in m.catalog_store.list_all() if c.get('category')=='app' or ((c.get('spec') or {}).get('managedService'))]\n"
        "admins=sorted({r.get('username','') for r in RoleStore(m.engine).list() if r.get('role')=='platform-admin' and r.get('username')})\n"
        "print(json.dumps({'version':get_platform_version(),'admins':admins,'pool':pool,'tiers':tiers,'svcs':svcs,'binds':binds,'apps':apps,'quotas':m._runtime_quotas()},ensure_ascii=False))\n"
    )
    rc_e, out_e, _ = _run_cmd(["docker", "exec", pf_ctr, "python3", "-c", probe_py], timeout=12.0)
    if rc_e == 0 and out_e.strip():
        try:
            extra = json.loads(out_e.strip().splitlines()[-1])
            fallback["platform"]["version"] = extra.get("version") or fallback["platform"]["version"]
            if extra.get("admins"):
                fallback["platform"]["admins"] = extra["admins"]
            fallback["models"] = {"pool": extra.get("pool") or [], "tiers": extra.get("tiers") or []}
            fallback["http_services"] = extra.get("svcs") or []
            fallback["capability_bindings"] = extra.get("binds") or []
            fallback["installed_extensions"]["apps"] = extra.get("apps") or []
            fallback["quotas_and_prewarm"] = {"runtime_quotas": extra.get("quotas") or {}}
        except Exception:
            pass
    return fallback


def render_combined_markdown(runtime_snap: dict[str, Any], host_info: dict[str, Any]) -> str:
    """渲染合并后的全栈脱敏 Markdown 快照（优先复用平台同源渲染器，零外依赖降级独立渲染）。"""
    # 若仓库内同源模块可见则直接复用，保证与 /ops 输出格式 100% 一致
    plat_root = Path(__file__).resolve().parent / "platform"
    if (plat_root / "app" / "deployment_snapshot.py").is_file():
        sys.path.insert(0, str(plat_root))
        try:
            from app.deployment_snapshot import render_snapshot_markdown  # type: ignore

            return render_snapshot_markdown(runtime_snap, host_info=host_info)
        except Exception:
            pass

    pf = runtime_snap.get("platform") or {}
    ds = runtime_snap.get("directory_summary") or {}
    rq = (runtime_snap.get("quotas_and_prewarm") or {}).get("runtime_quotas") or {}
    models = runtime_snap.get("models") or {}
    meta = host_info.get("host") or {}
    lines = [
        f"# {pf.get('product_name') or '渝电小信'} · 全栈脱敏部署实况快照",
        "",
        f"- **导出时间**：`{runtime_snap.get('generated_at_cst') or ''}`",
        f"- **底座版本**：`v{pf.get('version') or 'unknown'}`",
        f"- **对外入口**：`{pf.get('public_origin') or '-'}`（TLS：`{'开启' if pf.get('tls_enabled') else '关闭'}`）",
        f"- **认证与人数**：`{pf.get('idp')}` / `{pf.get('isc_mode') or '-'}` · `{ds.get('org_count', 0)}` 组织 / `{ds.get('user_count', 0)}` 人 · 管理员 `{', '.join(pf.get('admins') or []) or '-'}`",
        f"- **并发与配额**：并发上限 `{rq.get('max_concurrent_instances', '-')}` · 空闲回收 `{rq.get('idle_timeout_minutes', '-')} 分钟` · 单实例 `{rq.get('instance_cpu_limit', '-')}C / {rq.get('instance_mem_limit', '-')}`",
        "",
        "## 1. 主控宿主机与节点池状态",
        "",
        f"- **主控主机**：`{meta.get('hostname') or '-'}` · 内核 `{meta.get('kernel') or '-'}` · Landlock `{meta.get('landlock') or '-'}` · Swap `{meta.get('swap') or '-'}` · Docker `{meta.get('docker_root') or '-'}` · 字体 `{meta.get('font_count', 0)} 款`",
        "",
    ]
    if host_info.get("disks"):
        lines.extend(["| 路径 | 总量 | 已用 | 可用 | 使用率 |", "| --- | --- | --- | --- | --- |"])
        for d in host_info["disks"]:
            lines.append(f"| `{d['path']}` | `{d['total']}` | `{d['used']}` | `{d['free']}` | `{d['pct']}` |")
        lines.append("")
    if host_info.get("doc_nodes"):
        lines.extend(["### 文档引擎池 (CCE02)", "", "| 节点 | 状态 | 耗时 | 并发 |", "| --- | --- | --- | --- |"])
        for dn in host_info["doc_nodes"]:
            lines.append(
                f"| `{dn['url']}` | `{'在线' if dn.get('ok') else '异常'}` | `{dn.get('ms', '-')} ms` | `{dn.get('max_concurrency', '-')}` |"
            )
        lines.append("")
    if host_info.get("worker_nodes"):
        lines.extend(["### Worker 计算节点池 (CCE03~05)", "", "| Worker 端点 | 状态 | DockerRoot | 内存 | 运行实例数 |", "| --- | --- | --- | --- | --- |"])
        for wn in host_info["worker_nodes"]:
            lines.append(
                f"| `{wn['host']}` | `{'在线' if wn.get('ok') else '异常'}` | `{wn.get('docker_root', '-')}` | `{wn.get('mem_gib', '-')} GiB` | `{wn.get('running_instances', '-')}` |"
            )
        lines.append("")
    if host_info.get("containers"):
        lines.extend(["### 主控容器与重启次数", "", "| 容器 | 镜像 | 状态 | 重启次数 |", "| --- | --- | --- | --- |"])
        for c in host_info["containers"]:
            lines.append(f"| `{c['name']}` | `{c['image']}` | `{c['status']}` | `{c['restarts']}` |")
        lines.append("")
    if host_info.get("persistence"):
        lines.extend(["## 2. 升级必保数据资产清单", "", "| 类别 | 路径 / 卷名 | 详情 |", "| --- | --- | --- |"])
        for v in host_info["persistence"]:
            lines.append(f"| `{v['kind']}` | `{v['target']}` | {v['detail']} |")
        lines.append("")

    k8s_ports = host_info.get("k8s_nodeports") or []
    k8s_conf = host_info.get("k8s_conflicts") or []
    lines.extend(
        [
            "## 3. CCE / K8s NodePort 冲突扫描",
            "",
            f"- **已占用 K8s NodePort ({len(k8s_ports)})**：`{', '.join(str(p) for p in k8s_ports[:30]) or '无'}`",
            f"- **与本平台配置冲突**：`{', '.join(str(p) for p in k8s_conf) if k8s_conf else '无冲突 (CLEAN)'}`",
            "",
            "## 4. 模型池、HTTP 服务与已上架业务应用",
            "",
        ]
    )
    for m in (models.get("pool") or []):
        lines.append(
            f"- **模型 `{m.get('id')}`**：upstream=`{m.get('upstream')}` · `{m.get('protocol')}/{m.get('auth_mode')}` · URL=`{', '.join(m.get('endpoint_urls') or [])}` · 密钥=`{'已配置' if m.get('has_secret') else '无'}`"
        )
    for t in (models.get("tiers") or []):
        lines.append(f"- **档位 `{t.get('id')}` ({t.get('name')})**：绑定 `{', '.join(t.get('pool_ids') or []) or '未绑定'}`")
    for s in (runtime_snap.get("http_services") or []):
        lines.append(f"- **HTTP 服务 `{s.get('id')}`**：URL=`{', '.join(s.get('urls') or []) or '未配置'}`")
    for a in ((runtime_snap.get("installed_extensions") or {}).get("apps") or []):
        lines.append(
            f"- **业务应用 `{a.get('item')}` ({a.get('title')})**：`v{a.get('version') or '-'}` · 状态=`{a.get('status')}` · 托管=`{a.get('managed_service') or '-'}`"
        )

    env_map = host_info.get("sanitized_env") or {}
    if env_map:
        lines.extend(["", "## 5. 主控 `deploy/.env` 脱敏快照（密钥已掩码）", "", "```ini"])
        for k in sorted(env_map.keys()):
            lines.append(f"{k}={env_map[k]}")
        lines.append("```")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出渝电小信脱敏部署实况快照（零明文密钥、零员工隐私）")
    parser.add_argument("--env-file", default="", help="指定 deploy/.env 路径（默认自动定位同目录 .env）")
    parser.add_argument("--output", "-o", default="", help="输出路径（'-' 输出至标准输出；留空默认输出至 ./backups/deployment-snapshot-<ts>.<ext>）")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="输出格式：md（默认）或 json")
    parser.add_argument("--redact-ips", action="store_true", help="将非回环内网 IP 确定性替换为 <HOST-01> 代号")
    parser.add_argument("--no-alerts", action="store_true", help="不包含最近异常告警摘要")
    args = parser.parse_args(argv)

    script_dir = Path(__file__).resolve().parent
    env_path = Path(args.env_file) if args.env_file else (script_dir / ".env")
    if not env_path.is_file() and (script_dir / "deploy" / ".env").is_file():
        env_path = script_dir / "deploy" / ".env"
    deploy_dir = env_path.parent if env_path.is_file() else script_dir

    env_map = parse_env_file(env_path)
    host_info = _collect_host_info(deploy_dir, env_map)
    runtime_snap = _fetch_platform_snapshot(
        env_map,
        include_alerts=not args.no_alerts,
        redact_ips_flag=args.redact_ips,
    )

    if args.redact_ips:
        host_info = redact_ips(host_info)
        runtime_snap = redact_ips(runtime_snap)
        runtime_snap["redacted_ips"] = True

    if args.format == "json":
        content = json.dumps({"runtime": runtime_snap, "host": host_info}, ensure_ascii=False, indent=2) + "\n"
        ext = "json"
    else:
        content = render_combined_markdown(runtime_snap, host_info)
        ext = "md"

    if args.output == "-":
        sys.stdout.write(content)
        return 0

    if args.output:
        out_path = Path(args.output)
    else:
        ts = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d-%H%M%S")
        out_path = deploy_dir / "backups" / f"deployment-snapshot-{ts}.{ext}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    print(f"[snapshot] 脱敏部署实况快照已导出: {out_path} ({len(content.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
