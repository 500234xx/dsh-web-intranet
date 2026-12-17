"""脱敏部署实况快照引擎（Web `/ops` 与宿主机 `dshctl.sh snapshot` 同源复用）。

安全红线（硬门禁）：
1. 严禁输出任何明文密钥、API Token、口令或自定义鉴权请求头值（仅输出请求头名与 `[已配置]` 标记）；
2. 严禁输出普通员工花名册、姓名、邮箱、手机号、对话正文或业务表内容（仅输出组织/人员汇总计数与管理员账号列表）；
3. 支持可选 `redact_ips=True`，将非回环 IPv4 地址确定性脱敏为 `<HOST-01>` 等稳定代号。
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import os
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from app.foundation import scrub_secrets

SNAPSHOT_SCHEMA_VERSION = "1.0.0"

_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SENSITIVE_ENV_KEY_RE = re.compile(
    r"(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY|PRIVATE_KEY|CRYPT_KEY|AUTH|COOKIE|CREDENTIAL|HEADER)",
    re.IGNORECASE,
)


def _cst_now_str() -> str:
    cst = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.now(cst).strftime("%Y-%m-%d %H:%M:%S CST")


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def sanitize_url(raw_url: str) -> str:
    """移除 URL 中可能携带的 userinfo 与敏感 query 参数值，保留协议、主机、端口与路径。"""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    try:
        parts = urlsplit(s)
        netloc = parts.netloc
        if "@" in netloc:
            netloc = netloc.rsplit("@", 1)[-1]
        query = ""
        if parts.query:
            redacted_pairs: list[str] = []
            for seg in parts.query.split("&"):
                if "=" in seg:
                    k, _v = seg.split("=", 1)
                    redacted_pairs.append(f"{k}=<REDACTED>")
                elif seg:
                    redacted_pairs.append(seg)
            query = "&".join(redacted_pairs)
        return urlunsplit((parts.scheme, netloc, parts.path, query, ""))
    except Exception:
        return scrub_secrets(s)


def sanitize_env_value(key: str, value: str) -> str:
    """对 .env 键值对执行强制白名单/敏感键名脱敏。"""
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
    return scrub_secrets(v)


def redact_ips_in_data(data: Any) -> Any:
    """确定性将所有非回环 IPv4 替换为 `<HOST-01>`、`<HOST-02>` 等稳定代号。"""
    mapping: dict[str, str] = {}

    def _replace_ip(match: re.Match[str]) -> str:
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

    def _walk(obj: Any) -> Any:
        if isinstance(obj, str):
            return _IPV4_RE.sub(_replace_ip, obj)
        if isinstance(obj, list):
            return [_walk(x) for x in obj]
        if isinstance(obj, dict):
            return {str(k): _walk(v) for k, v in obj.items()}
        return obj

    return _walk(data)


def _format_binding_target(binding: dict[str, Any]) -> str:
    ttype = str(binding.get("target_type") or "service").strip().lower()
    if ttype == "model_node":
        node_id = str(binding.get("model_node_id") or "").strip()
        return f"模型池节点: {node_id}" if node_id else "未绑定"
    if ttype == "model_tier":
        tier_id = str(binding.get("model_tier") or "").strip()
        return f"逻辑模型档位: {tier_id}" if tier_id else "未绑定"
    svc_id = str(binding.get("service_id") or "").strip()
    path = str(binding.get("path") or "").strip()
    if not svc_id:
        return "未绑定"
    return f"HTTP 服务: {svc_id}" + (f" ({path})" if path else "")


def build_runtime_snapshot(
    *,
    platform_version: str,
    product_name: str,
    public_origin: str,
    health_snap: dict[str, Any] | None = None,
    runtime_quotas: dict[str, Any] | None = None,
    directory_snap: dict[str, Any] | None = None,
    disabled_usernames: set[str] | None = None,
    admin_usernames: list[str] | None = None,
    access_policy: dict[str, Any] | None = None,
    egress_mode: str = "",
    egress_whitelist_count: int = 0,
    model_pool: dict[str, dict[str, Any]] | None = None,
    tier_defs: list[dict[str, Any]] | None = None,
    tier_routes: dict[str, list[str]] | None = None,
    system_one_cfg: dict[str, Any] | None = None,
    open_services: list[dict[str, Any]] | None = None,
    capability_bindings: list[dict[str, Any]] | None = None,
    catalog_items: list[dict[str, Any]] | None = None,
    managed_app_configs: dict[str, dict[str, Any]] | None = None,
    guardian_stats_payload: dict[str, Any] | None = None,
    recent_alerts: list[dict[str, Any]] | None = None,
    include_alerts: bool = True,
    redact_ips: bool = False,
) -> dict[str, Any]:
    """聚合平台运行态实况为严格脱敏的结构化字典。"""
    dir_obj = directory_snap if isinstance(directory_snap, dict) else {}
    orgs_list = dir_obj.get("orgs") if isinstance(dir_obj.get("orgs"), list) else []
    users_list = dir_obj.get("users") if isinstance(dir_obj.get("users"), list) else []
    disabled_set = set(disabled_usernames or set())
    admins_sorted = sorted({str(u).strip() for u in (admin_usernames or []) if str(u or "").strip()})

    # 1. 模型池（严禁输出 api_key / headers 值，仅输出 header 名与脱敏状态）
    pool_rows: list[dict[str, Any]] = []
    for mid, raw in sorted((model_pool or {}).items()):
        if not isinstance(raw, dict):
            continue
        eps_raw = raw.get("endpoints") if isinstance(raw.get("endpoints"), list) else []
        urls: list[str] = []
        for ep in eps_raw:
            if isinstance(ep, dict) and str(ep.get("url") or "").strip():
                urls.append(sanitize_url(str(ep["url"])))
            elif isinstance(ep, str) and ep.strip():
                urls.append(sanitize_url(ep))
        if not urls:
            for k in ("endpoint_url", "base_url", "api_base"):
                if str(raw.get(k) or "").strip():
                    urls.append(sanitize_url(str(raw[k])))
                    break
        hdrs = raw.get("headers") if isinstance(raw.get("headers"), dict) else {}
        qparams = raw.get("query_params") if isinstance(raw.get("query_params"), dict) else {}
        has_secret = bool(
            raw.get("api_key")
            or raw.get("api_key_enc")
            or any(str(v or "").strip() for v in hdrs.values())
            or any(str(v or "").strip() for v in qparams.values())
        )
        pool_rows.append(
            {
                "id": str(raw.get("id") or mid),
                "name": str(raw.get("name") or mid),
                "upstream": str(raw.get("upstream") or ""),
                "protocol": str(raw.get("protocol") or "openai"),
                "auth_mode": str(raw.get("auth_mode") or "bearer"),
                "header_names": sorted(str(k) for k in hdrs.keys() if str(k).strip()),
                "endpoint_urls": urls,
                "weight": int(raw.get("weight") or 1),
                "has_secret": has_secret,
            }
        )

    # 2. 逻辑档位与前置路由
    troutes = tier_routes if isinstance(tier_routes, dict) else {}
    tier_rows: list[dict[str, Any]] = []
    for td in (tier_defs or []):
        if not isinstance(td, dict):
            continue
        tid = str(td.get("id") or "").strip()
        if not tid:
            continue
        tier_rows.append(
            {
                "id": tid,
                "name": str(td.get("name") or tid),
                "pool_ids": [str(x) for x in (troutes.get(tid) or []) if str(x).strip()],
                "reasoning_effort": str(td.get("reasoning_effort") or ""),
                "fallback_tier": str(td.get("fallbackTier") or td.get("fallback_tier") or ""),
                "ptc_enabled": bool(td.get("ptc_enabled", False)),
                "visible_in_chat": bool(td.get("visible_in_chat", True)),
            }
        )

    s1_raw = system_one_cfg if isinstance(system_one_cfg, dict) else {}
    system_one_summary = {
        "enabled": bool(s1_raw.get("enabled")),
        "router_model": str(s1_raw.get("model") or s1_raw.get("router_model") or ""),
        "target_tier": str(s1_raw.get("upgrade_tier") or s1_raw.get("target_tier") or ""),
    }

    # 3. HTTP 组件服务池（仅脱敏保留 URL 与头名）
    http_rows: list[dict[str, Any]] = []
    for svc in (open_services or []):
        if not isinstance(svc, dict):
            continue
        if str(svc.get("mode") or "") != "upstream_pool":
            continue
        svc_urls = [sanitize_url(str(u)) for u in (svc.get("urls") or []) if str(u or "").strip()]
        hdrs = svc.get("headers") if isinstance(svc.get("headers"), dict) else {}
        auth_cfg = svc.get("auth") if isinstance(svc.get("auth"), dict) else {}
        http_rows.append(
            {
                "id": str(svc.get("id") or ""),
                "title": str(svc.get("title") or svc.get("id") or ""),
                "urls": svc_urls,
                "health_path": str(svc.get("health_path") or "/healthz"),
                "auth_mode": str(svc.get("auth_mode") or auth_cfg.get("mode") or "none"),
                "header_names": sorted(str(k) for k in hdrs.keys() if str(k).strip()),
                "has_secret": bool(svc.get("has_secret") or svc.get("api_key") or auth_cfg.get("has_secret")),
                "online": svc.get("online"),
                "latency_ms": svc.get("latency_ms"),
            }
        )

    # 4. 工作台 9 项原子能力映射
    binding_rows: list[dict[str, Any]] = []
    for b in (capability_bindings or []):
        if not isinstance(b, dict):
            continue
        binding_rows.append(
            {
                "slot_id": str(b.get("slot_id") or ""),
                "title": str(b.get("title") or b.get("slot_id") or ""),
                "target_type": str(b.get("target_type") or ""),
                "service_id": str(b.get("service_id") or ""),
                "model_tier": str(b.get("model_tier") or ""),
                "model_node_id": str(b.get("model_node_id") or ""),
                "path": str(b.get("path") or ""),
                "summary": _format_binding_target(b),
            }
        )

    # 5. 已上架业务应用与能力目录统计
    cat_counts: dict[str, int] = {}
    app_rows: list[dict[str, Any]] = []
    app_cfg_map = managed_app_configs if isinstance(managed_app_configs, dict) else {}
    for item in (catalog_items or []):
        if not isinstance(item, dict):
            continue
        cat = str(item.get("category") or "other")
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
        spec = item.get("spec") if isinstance(item.get("spec"), dict) else {}
        managed_svc = str(spec.get("managedService") or "").strip()
        if cat == "app" or managed_svc:
            rcfg = app_cfg_map.get(managed_svc) if managed_svc else {}
            rcfg = rcfg if isinstance(rcfg, dict) else {}
            app_rows.append(
                {
                    "item": str(item.get("item") or ""),
                    "title": str(item.get("title") or item.get("item") or ""),
                    "version": str(item.get("version") or spec.get("version") or ""),
                    "status": str(item.get("status") or ""),
                    "access_mode": str(item.get("access_mode") or "public"),
                    "managed_service": managed_svc,
                    "mem_limit": str(rcfg.get("mem_limit") or ""),
                    "cpu_limit": str(rcfg.get("cpu_limit") or ""),
                }
            )

    # 6. Worker 节点实时分布与内存水位（来自 guardian /stats）
    g_stats = guardian_stats_payload if isinstance(guardian_stats_payload, dict) else {}
    inst_map = g_stats.get("stats") if isinstance(g_stats.get("stats"), dict) else {}
    host_mem = g_stats.get("host_memory") if isinstance(g_stats.get("host_memory"), dict) else {}
    worker_counts: dict[str, int] = {}
    for _uname, meta in inst_map.items():
        if not isinstance(meta, dict):
            continue
        wk = str(meta.get("worker") or meta.get("docker_host") or "local").strip() or "local"
        worker_counts[wk] = worker_counts.get(wk, 0) + 1

    workers_mem_rows: list[dict[str, Any]] = []
    raw_workers = host_mem.get("workers") if isinstance(host_mem.get("workers"), list) else []
    for w in raw_workers:
        if not isinstance(w, dict):
            continue
        w_key = str(w.get("host") or w.get("worker") or "local").strip()
        workers_mem_rows.append(
            {
                "worker": sanitize_url(w_key) if "://" in w_key else w_key,
                "instances": int(w.get("running_instances", worker_counts.get(w_key, 0)) or 0),
                "total_mb": w.get("total_mb"),
                "available_mb": w.get("available_mb"),
                "available_pct": w.get("available_pct"),
                "ok": bool(w.get("ok", True)),
            }
        )
    if not workers_mem_rows and worker_counts:
        for wk, cnt in sorted(worker_counts.items()):
            workers_mem_rows.append({"worker": sanitize_url(wk) if "://" in wk else wk, "instances": cnt})

    # 7. 健康探针与最近告警统计
    health_services_raw = (health_snap or {}).get("services") if isinstance(health_snap, dict) else []
    health_rows = [
        {
            "name": str(h.get("name") or ""),
            "ok": bool(h.get("ok")),
            "ms": h.get("ms"),
            "optional": bool(h.get("optional")),
            "detail": scrub_secrets(str(h.get("detail") or ""))[:160],
        }
        for h in (health_services_raw or [])
        if isinstance(h, dict)
    ]

    alerts_block: dict[str, Any] = {"included": bool(include_alerts), "count": 0, "by_action": {}, "recent": []}
    if include_alerts and recent_alerts:
        by_act: dict[str, int] = {}
        trimmed: list[dict[str, Any]] = []
        for row in recent_alerts[:100]:
            if not isinstance(row, dict):
                continue
            act = str(row.get("action") or "unknown")
            by_act[act] = by_act.get(act, 0) + 1
            if len(trimmed) < 15:
                trimmed.append(
                    {
                        "at": str(row.get("created_at") or row.get("at") or ""),
                        "action": act,
                        "target": scrub_secrets(str(row.get("target") or ""))[:80],
                        "is_error": bool(row.get("is_error")),
                    }
                )
        alerts_block = {
            "included": True,
            "count": sum(by_act.values()),
            "by_action": dict(sorted(by_act.items(), key=lambda kv: (-kv[1], kv[0]))),
            "recent": trimmed,
        }

    ap = access_policy if isinstance(access_policy, dict) else {}
    snap: dict[str, Any] = {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "generated_at_utc": _utc_now_iso(),
        "generated_at_cst": _cst_now_str(),
        "redacted_ips": bool(redact_ips),
        "platform": {
            "version": str(platform_version or ""),
            "product_name": str(product_name or "渝电小信"),
            "public_origin": sanitize_url(public_origin),
            "tls_enabled": str(os.environ.get("DSH_TLS_ENABLE") or "0").strip().lower() in ("1", "true", "yes", "on"),
            "idp": (os.environ.get("DSH_IDP") or "local").strip().lower() or "local",
            "isc_mode": (os.environ.get("DSH_ISC_MODE") or "").strip().lower(),
            "isc_base": sanitize_url(os.environ.get("DSH_ISC_BASE") or ""),
            "access_mode": str(ap.get("access_mode") or os.environ.get("DSH_DEFAULT_ACCESS_MODE") or ""),
            "new_user_policy": str(ap.get("new_user_policy") or os.environ.get("DSH_DEFAULT_NEW_USER_POLICY") or ""),
            "admins": admins_sorted,
            "egress_mode": str(egress_mode or os.environ.get("DSH_DEFAULT_EGRESS_MODE") or ""),
            "egress_whitelist_count": int(egress_whitelist_count or 0),
        },
        "directory_summary": {
            "org_count": len(orgs_list),
            "user_count": len(users_list),
            "disabled_count": len(disabled_set),
            "admin_count": len(admins_sorted),
        },
        "quotas_and_prewarm": {
            "runtime_quotas": dict(runtime_quotas or {}),
            "pause_pool": {
                "enabled": bool(
                    (runtime_quotas or {})["pause_enabled"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("pause_enabled") is not None
                    else str(os.environ.get("DSH_PAUSE_ENABLED") or "1").strip().lower() not in ("0", "false", "no", "off")
                ),
                "idle_minutes": int(
                    (runtime_quotas or {})["pause_idle_minutes"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("pause_idle_minutes") is not None
                    else (int(os.environ.get("DSH_PAUSE_IDLE_SECONDS") or 1800) // 60)
                ),
                "hard_stop_minutes": int(
                    (runtime_quotas or {})["pause_hard_stop_minutes"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("pause_hard_stop_minutes") is not None
                    else (int(os.environ.get("DSH_PAUSE_HARD_STOP_SECONDS") or 14400) // 60)
                ),
                "min_free_mem_pct": float(
                    (runtime_quotas or {})["pause_min_free_mem_pct"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("pause_min_free_mem_pct") is not None
                    else (os.environ.get("DSH_PAUSE_MIN_FREE_MEM_PCT") or 20)
                ),
                "max_paused": int(
                    (runtime_quotas or {})["pause_max_paused"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("pause_max_paused") is not None
                    else (os.environ.get("DSH_PAUSE_MAX_PAUSED") or 0)
                ),
            },
            "prewarm": {
                "enabled": bool(
                    (runtime_quotas or {})["prewarm_enabled"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("prewarm_enabled") is not None
                    else str(os.environ.get("DSH_PREWARM_ENABLED") or "1").strip().lower() not in ("0", "false", "no", "off")
                ),
                "max_instances": int(
                    (runtime_quotas or {})["prewarm_max_instances"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("prewarm_max_instances") is not None
                    else (os.environ.get("DSH_PREWARM_MAX_INSTANCES") or 12)
                ),
                "max_per_worker": str(
                    (runtime_quotas or {})["prewarm_max_per_worker"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("prewarm_max_per_worker") is not None
                    else (os.environ.get("DSH_PREWARM_MAX_PER_WORKER") or "")
                ),
                "min_free_mem_pct": float(
                    (runtime_quotas or {})["pause_min_free_mem_pct"]
                    if isinstance(runtime_quotas, dict) and runtime_quotas.get("pause_min_free_mem_pct") is not None
                    else (os.environ.get("DSH_PREWARM_MIN_FREE_MEM_PCT") or 20)
                ),
            },
            "app_limits": {
                "cpu": str(os.environ.get("DSH_APP_CPU_LIMIT") or "2"),
                "mem": str(os.environ.get("DSH_APP_MEM_LIMIT") or "1536m"),
            },
        },
        "workers_and_instances": {
            "active_instances": len(inst_map),
            "workers": workers_mem_rows,
            "aggregate_memory": {
                "scope": host_mem.get("scope"),
                "total_mb": host_mem.get("total_mb"),
                "available_mb": host_mem.get("available_mb"),
                "available_pct": host_mem.get("available_pct"),
            },
        },
        "models": {
            "pool": pool_rows,
            "tiers": tier_rows,
            "system_one_router": system_one_summary,
        },
        "http_services": http_rows,
        "capability_bindings": binding_rows,
        "installed_extensions": {
            "counts_by_category": dict(sorted(cat_counts.items())),
            "apps": app_rows,
        },
        "health_summary": health_rows,
        "recent_alerts": alerts_block,
        "data_persistence_checklist": {
            "platform_db_tables": 26,
            "managed_app_volumes_pattern": "dsh-app-data-*",
            "infra_volumes": ["pypi-data", "verdaccio-data", "hub-data", "dsh-catalog-media"],
            "env_secrets_must_preserve": [
                "DSH_PLATFORM_DB_PASSWORD",
                "DSH_PLATFORM_SECRET",
                "DSH_PLATFORM_API_TOKEN",
                "JUPYTERHUB_CRYPT_KEY",
                "LITELLM_MASTER_KEY",
            ],
        },
    }

    if redact_ips:
        snap = redact_ips_in_data(snap)
        snap["redacted_ips"] = True
    return snap


def render_snapshot_markdown(
    snapshot: dict[str, Any],
    *,
    host_info: dict[str, Any] | None = None,
) -> str:
    """将结构化部署快照渲染为可直接归档进 `.local/deployments/` 的脱敏 Markdown 档案。"""
    snap = snapshot if isinstance(snapshot, dict) else {}
    pf = snap.get("platform") or {}
    ds = snap.get("directory_summary") or {}
    qp = snap.get("quotas_and_prewarm") or {}
    rq = qp.get("runtime_quotas") or {}
    pp = qp.get("pause_pool") or {}
    pw = qp.get("prewarm") or {}
    al = qp.get("app_limits") or {}
    wi = snap.get("workers_and_instances") or {}
    models = snap.get("models") or {}
    http_svcs = snap.get("http_services") or []
    bindings = snap.get("capability_bindings") or []
    ext = snap.get("installed_extensions") or {}
    health = snap.get("health_summary") or []
    alerts = snap.get("recent_alerts") or {}

    lines: list[str] = [
        f"# {pf.get('product_name') or '渝电小信'} · 脱敏部署实况快照",
        "",
        f"- **导出时间**：`{snap.get('generated_at_cst') or ''}`（UTC `{snap.get('generated_at_utc') or ''}`）",
        f"- **底座版本**：`v{pf.get('version') or 'unknown'}`（快照 Schema `{snap.get('schema_version') or SNAPSHOT_SCHEMA_VERSION}`）",
        f"- **对外入口**：`{pf.get('public_origin') or '-'}`（TLS：`{'开启' if pf.get('tls_enabled') else '关闭 (HTTP)'}`）",
        f"- **IP 脱敏模式**：`{'已代号化' if snap.get('redacted_ips') else '保留内网 IP（零明文密钥与员工隐私）'}`",
        "",
        "> 本文件由平台脱敏快照引擎自动生成：**零明文密钥/口令、零员工花名册与业务内容**，可直接同步至本机 `.local/deployments/` 归档。",
        "",
        "---",
        "",
        "## 1. 认证、人员规模与并发护栏",
        "",
        f"- **认证模式**：`{pf.get('idp') or 'local'}` / `isc_mode={pf.get('isc_mode') or '-'}` / `isc_base={pf.get('isc_base') or '-'}`",
        f"- **准入策略**：`access_mode={pf.get('access_mode') or '-'}` / `new_user_policy={pf.get('new_user_policy') or '-'}`",
        f"- **人员统计**：`{ds.get('org_count', 0)}` 个组织 · `{ds.get('user_count', 0)}` 名员工 · `{ds.get('disabled_count', 0)}` 停用 · 管理员 `{', '.join(pf.get('admins') or []) or '-'}`",
        f"- **并发与配额**：并发上限 `{rq.get('max_concurrent_instances', '-')}` · 空闲回收 `{rq.get('idle_timeout_minutes', '-')} 分钟` · 单实例 `{rq.get('instance_cpu_limit', '-')}C / {rq.get('instance_mem_limit', '-')} / {rq.get('instance_pids_limit', '-')} pids` · 托管应用 `{al.get('cpu', '-')}C / {al.get('mem', '-')}`",
        f"- **弹性冻结池**：状态 `{'开' if pp.get('enabled', True) else '关'}`（闲置冻结 `{pp.get('idle_minutes', 30)} 分钟` / 超时硬回收 `{pp.get('hard_stop_minutes', 240)} 分钟` / 保留内存 `{pp.get('min_free_mem_pct', 20)}%` / 最大冻结 `{pp.get('max_paused', 0) or '按水位自动'}`）",
        f"- **预热与出站**：预热 `{'开' if pw.get('enabled') else '关'}`（上限 `{pw.get('max_instances', '-')}` / 单机 `{pw.get('max_per_worker') if str(pw.get('max_per_worker') or '').strip() not in ('', '0') else '自动'}` / 保留内存 `{pw.get('min_free_mem_pct', '-')}%`）· 出站围栏 `{pf.get('egress_mode') or '-'}`（白名单 `{pf.get('egress_whitelist_count', 0)}` 条）",
        "",
        "## 2. Worker 节点池与实时实例分布",
        "",
        f"- **当前活跃员工实例总数**：`{wi.get('active_instances', 0)}`",
    ]
    workers = wi.get("workers") or []
    if workers:
        lines.extend(["", "| Worker 节点 | 活跃实例数 | 总内存 (MB) | 可用内存 (MB) | 可用占比 | 状态 |", "| --- | --- | --- | --- | --- | --- |"])
        for w in workers:
            lines.append(
                f"| `{w.get('worker')}` | `{w.get('instances', 0)}` | `{w.get('total_mb', '-')}` | `{w.get('available_mb', '-')}` | `{w.get('available_pct', '-')}%` | `{'在线' if w.get('ok', True) else '异常'}` |"
            )

    lines.extend(["", "## 3. 大模型池与逻辑档位编排（零明文密钥）", ""])
    pool_rows = models.get("pool") or []
    if pool_rows:
        lines.extend(["| 节点 ID | 展示名 | 上游模型 (`upstream`) | 协议 / 鉴权 | 完整地址 | 密钥 |", "| --- | --- | --- | --- | --- | --- |"])
        for m in pool_rows:
            hdr_hint = f" ({', '.join(m.get('header_names') or [])})" if m.get("header_names") else ""
            urls_txt = "<br>".join(f"`{u}`" for u in (m.get("endpoint_urls") or [])) or "-"
            lines.append(
                f"| `{m.get('id')}` | {m.get('name')} | `{m.get('upstream')}` | `{m.get('protocol')}` / `{m.get('auth_mode')}`{hdr_hint} | {urls_txt} | `{'已配置' if m.get('has_secret') else '无'}` |"
            )
    else:
        lines.append("- （模型池当前为空）")

    tier_rows = models.get("tiers") or []
    if tier_rows:
        lines.extend(["", "| 逻辑档位 | 名称 | 绑定模型节点 | 思考强度 | 回退档位 | 对话可见 |", "| --- | --- | --- | --- | --- | --- |"])
        for t in tier_rows:
            pids = ", ".join(f"`{x}`" for x in (t.get("pool_ids") or [])) or "未绑定"
            lines.append(
                f"| `{t.get('id')}` | {t.get('name')} | {pids} | `{t.get('reasoning_effort') or '默认'}` | `{t.get('fallback_tier') or '-'}` | `{'是' if t.get('visible_in_chat') else '否'}` |"
            )

    lines.extend(["", "## 4. HTTP 组件服务池与工作台 9 项原子能力映射", ""])
    if http_svcs:
        lines.extend(["| 服务 ID | 名称 | 实例地址 | 鉴权 | 健康探针 | 状态 |", "| --- | --- | --- | --- | --- | --- |"])
        for s in http_svcs:
            u_txt = "<br>".join(f"`{u}`" for u in (s.get("urls") or [])) or "未配置"
            st = "在线" if s.get("online") is True else ("离线/异常" if s.get("online") is False else "待探测")
            lat = f" ({s.get('latency_ms')}ms)" if s.get("latency_ms") is not None else ""
            lines.append(
                f"| `{s.get('id')}` | {s.get('title')} | {u_txt} | `{s.get('auth_mode')}` | `{s.get('health_path')}` | `{st}{lat}` |"
            )
    else:
        lines.append("- （当前无已配置的外部 HTTP 服务）")

    if bindings:
        lines.extend(["", "| 原子能力槽 | 能力名称 | 当前绑定目标 |", "| --- | --- | --- |"])
        for b in bindings:
            lines.append(f"| `{b.get('slot_id')}` | {b.get('title')} | {b.get('summary') or '未绑定'} |")

    lines.extend(["", "## 5. 已上架业务应用与能力目录统计", ""])
    counts = ext.get("counts_by_category") or {}
    if counts:
        lines.append("- **目录分类计数**：" + " · ".join(f"`{k}={v}`" for k, v in counts.items()))
    apps = ext.get("apps") or []
    if apps:
        lines.extend(["", "| 应用标识 | 名称 | 版本 | 状态 | 授权模式 | 托管容器 (`dsh-app-*`) | 配额 |", "| --- | --- | --- | --- | --- | --- | --- |"])
        for a in apps:
            ms = f"`dsh-app-{a['managed_service']}`" if a.get("managed_service") else "-"
            ql = f"`{a.get('cpu_limit') or '-'}C / {a.get('mem_limit') or '-'}`" if a.get("managed_service") else "-"
            lines.append(
                f"| `{a.get('item')}` | {a.get('title')} | `{a.get('version') or '-'}` | `{a.get('status') or '-'}` | `{a.get('access_mode') or '-'}` | {ms} | {ql} |"
            )
    else:
        lines.append("- （当前未上架业务场景应用）")

    lines.extend(["", "## 6. 核心链路健康状态", ""])
    if health:
        lines.extend(["| 服务 | 状态 | 耗时 | 说明 |", "| --- | --- | --- | --- |"])
        for h in health:
            st = "正常" if h.get("ok") else ("按需可选" if h.get("optional") else "异常")
            lines.append(f"| `{h.get('name')}` | `{st}` | `{h.get('ms', '-')} ms` | {h.get('detail') or '-'} |")

    if alerts.get("included"):
        lines.extend(["", "## 7. 最近异常与拦截摘要", ""])
        if alerts.get("count", 0) == 0:
            lines.append("- 近 200 条审计记录中无异常/拦截告警。")
        else:
            lines.append(f"- **异常/拦截合计**：`{alerts.get('count', 0)}` 条")
            by_act = alerts.get("by_action") or {}
            if by_act:
                lines.append("- **按动作分布**：" + " · ".join(f"`{k}: {v}`" for k, v in by_act.items()))

    if isinstance(host_info, dict) and host_info:
        lines.extend(["", "---", "", "## 8. 宿主机基础设施、脱敏 `.env`、持久化卷与 K8s 冲突巡检", ""])
        meta = host_info.get("host") or {}
        lines.append(
            f"- **主控主机**：`{meta.get('hostname') or '-'}` · 内核 `{meta.get('kernel') or '-'}` · Landlock `{meta.get('landlock') or '-'}` · Swap `{meta.get('swap') or '-'}` · 公文字体 `{meta.get('font_count', '-')} 款`"
        )
        disks = host_info.get("disks") or []
        if disks:
            lines.extend(["", "| 挂载点/目录 | 总量 | 已用 | 可用 | 使用率 |", "| --- | --- | --- | --- | --- |"])
            for d in disks:
                lines.append(
                    f"| `{d.get('path')}` | `{d.get('total')}` | `{d.get('used')}` | `{d.get('free')}` | `{d.get('pct')}` |"
                )
        ctrs = host_info.get("containers") or []
        if ctrs:
            lines.extend(["", "### 8.1 主控容器与镜像版本", "", "| 容器名 | 镜像 | 状态 | 重启次数 | 端口映射 |", "| --- | --- | --- | --- | --- |"])
            for c in ctrs:
                lines.append(
                    f"| `{c.get('name')}` | `{c.get('image')}` | `{c.get('status')}` | `{c.get('restarts', 0)}` | `{c.get('ports') or '-'}` |"
                )
        vols = host_info.get("persistence") or []
        if vols:
            lines.extend(["", "### 8.2 升级必保数据资产清单（平台数据 + 业务应用卷 + 用户目录）", "", "| 类别 | 资产路径 / 卷名 | 状态与规模 |", "| --- | --- | --- |"])
            for v in vols:
                lines.append(f"| `{v.get('kind')}` | `{v.get('target')}` | {v.get('detail')} |")
        k8s_ports = host_info.get("k8s_nodeports") or []
        k8s_conflicts = host_info.get("k8s_conflicts") or []
        lines.extend(["", "### 8.3 共享 CCE / K8s NodePort 冲突扫描", ""])
        lines.append(f"- **检测到的 K8s NodePort 数量**：`{len(k8s_ports)}`（样本：`{', '.join(str(p) for p in k8s_ports[:30]) or '无'}`）")
        lines.append(f"- **与本平台端口冲突**：`{', '.join(str(p) for p in k8s_conflicts) if k8s_conflicts else '无冲突 (CLEAN)'}`")
        env_map = host_info.get("sanitized_env") or {}
        if env_map:
            lines.extend(["", "### 8.4 主控 `deploy/.env` 脱敏快照（密钥已掩码）", "", "```ini"])
            for k in sorted(env_map.keys()):
                lines.append(f"{k}={env_map[k]}")
            lines.append("```")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 升级零数据破坏铁律核对项",
            "",
            "1. **严禁覆盖或重建 `deploy/.env` 随机密钥**（`DSH_PLATFORM_DB_PASSWORD`、`DSH_PLATFORM_SECRET`、`DSH_PLATFORM_API_TOKEN`、`JUPYTERHUB_CRYPT_KEY`、`LITELLM_MASTER_KEY`）；跨目录升级请传 `UPGRADE_FROM=/opt/dsh-web`。",
            "2. **升级前自动留底逻辑备份**：`./dshctl.sh export` 已完整覆盖 **26 张平台核心表 + 托管业务场景卷 (`dsh-app-data-*`) + 基础设施卷**。",
            "3. **宿主机数据盘永不清理**：保留 `DSH_PG_DATA_DIR`（`/data/pgdata`）、`DSH_USER_DATA_ROOT`（`/data/users`）、`DSH_EXTRA_FONTS_DIR`（`/data/fonts`）与 `COMPOSE_PROFILES`。",
            "",
        ]
    )
    return "\n".join(lines)
