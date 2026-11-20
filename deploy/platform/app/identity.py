"""身份适配层：平台侧所有「问 IdP」的入口都从这里过。

平台代码不直接碰 Casdoor。换账号系统时只改这一个文件：
分组→预装规则、审计→记录页、控制台地址，都是 IdP 的实现细节。

对外接口四个函数：

- ``rule_groups()``：IdP 里的预装规则分组名列表（plugin|、rule| 语法
  是平台自己的约定，分组存在 IdP 那边）
- ``mirror_audit(actor, action, target, detail)``：把一条平台审计
  镜像到 IdP 的记录页，不可达时不挡主流程
- ``console_url()``：账号/权限管理界面地址（给用户点的）
- ``records_url()``：审计记录页地址
- ``logout_url(redirect)``：IdP 侧登出地址，没有则返回 None

当前实现：Casdoor。换 ISC_SSO 时实现换成 profile 接口 +
组织同步接口，对外契约不变；rule_groups 是 Casdoor 特产，
ISC 版可返回空（预装走平台库表）。
"""

import json
import os
import time
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

from app.foundation import audit_detail

_ORIGIN = ""
_USER = ""
_PASSWORD = ""
_PUBLIC_ORIGIN = ""


def _env():
    global _ORIGIN, _USER, _PASSWORD, _PUBLIC_ORIGIN
    if not _ORIGIN:
        _ORIGIN = os.environ.get(
            "DSH_CASDOOR_INTERNAL_ORIGIN", "http://casdoor:8000"
        ).rstrip("/")
        _USER = os.environ.get("DSH_CASDOOR_ADMIN_USER", "")
        _PASSWORD = os.environ.get("DSH_CASDOOR_ADMIN_PASSWORD", "")
        _PUBLIC_ORIGIN = os.environ.get(
            "DSH_CASDOOR_PUBLIC_ORIGIN", "http://127.0.0.1:8001"
        ).rstrip("/")
    return _ORIGIN, _USER, _PASSWORD, _PUBLIC_ORIGIN


def provider_name() -> str:
    """当前 IdP 的显示名，给运维门户标出来。"""
    return "ISC 统一权限" if _idp() == "isc" else "Casdoor"


def _idp() -> str:
    return os.environ.get("DSH_IDP", "casdoor").strip().lower() or "casdoor"


def console_url() -> str:
    """账号、组织、权限的管理界面。"""
    if _idp() == "isc":
        return os.environ.get("DSH_ISC_ADMIN_URL", "")
    return _env()[3]


def records_url() -> str:
    """审计在 IdP 侧的完整记录页。ISC 统一审计由平台侧留存，无应用入口。"""
    if _idp() == "isc":
        return os.environ.get("DSH_ISC_RECORDS_URL", "")
    return _env()[3] + "/records"


def logout_url(redirect: str = "") -> str | None:
    """IdP 侧登出地址。Casdoor 没有公开的统一登出端点，返回 None
    表示登出只清本地会话；ISC_SSO 有 isc_sso/logout 可用。"""
    if _idp() == "isc":
        base = os.environ.get("DSH_ISC_BASE", "").rstrip("/")
        if not base:
            return None
        url = base + "/isc_sso/logout"
        if redirect:
            url += "?redirect_uri=" + urllib.parse.quote(redirect, safe="")
        return url
    return None


def _session(origin: str, username: str, password: str):
    body = json.dumps({
        "application": "app-built-in",
        "organization": "built-in",
        "username": username,
        "password": password,
        "type": "login",
        "signinMethod": "Password",
    }).encode()
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.open(
        urllib.request.Request(
            origin + "/api/login",
            data=body,
            headers={"Content-Type": "application/json"},
        ),
        timeout=8,
    ).read()
    return opener


_group_cache = {"at": 0.0, "names": []}


def rule_groups(ttl: float = 30) -> list:
    """IdP 里的全部规则分组名。IdP 不可达时返回空，预装退化为只看库表。

    rule| 组名语法是 Casdoor 特产；ISC 模式直接返回空，
    预装规则全走平台库表 + 同步落地表（plugin| 用户组）。"""
    if _idp() == "isc":
        return []
    origin, user, password, _ = _env()
    now = time.monotonic()
    if _group_cache["names"] and now - _group_cache["at"] < ttl:
        return list(_group_cache["names"])
    if not user or not password:
        return []
    try:
        opener = _session(origin, user, password)
        payload = json.loads(
            opener.open(
                urllib.request.Request(
                    origin + "/api/get-groups?owner=dsh&p=1&pageSize=200"
                ),
                timeout=8,
            ).read()
        )
    except Exception:
        return []
    names = [
        g.get("name")
        for g in (payload.get("data") or [])
        if isinstance(g, dict) and g.get("name")
    ]
    _group_cache["at"] = now
    _group_cache["names"] = names
    return list(names)


_record_seq = [0]


def audit_record(actor: str, action: str, target: str, detail, name: str) -> dict:
    """一条平台审计变成 IdP 记录页能显示的字段。密码和原文不进去。"""
    return {
        "owner": "built-in",
        "name": name,
        "organization": "dsh",
        "user": str(actor).strip()[:200],
        "method": "POST",
        "requestUri": f"/audit/{str(target or '').strip()}"[:1000],
        "action": action,
        "object": json.dumps(
            audit_detail(detail or {}), ensure_ascii=False
        )[:500],
        "isTriggered": False,
    }


def mirror_audit(actor: str, action: str, target: str, detail) -> bool:
    """审计在 IdP 记录页也可见。不可达返回 False，不挡主流程。

    ISC 模式返回 False：ISC 有统一认证审计但不接应用操作流水。"""
    if _idp() == "isc":
        return False
    origin, user, password, _ = _env()
    if not user or not password:
        return False
    _record_seq[0] += 1
    record = audit_record(
        actor, action, target, detail, f"dsh-audit-{_record_seq[0]}"
    )
    try:
        opener = _session(origin, user, password)
        payload = json.loads(
            opener.open(
                urllib.request.Request(
                    origin + "/api/add-record",
                    data=json.dumps(record).encode(),
                    headers={"Content-Type": "application/json"},
                ),
                timeout=8,
            ).read()
        )
        return payload.get("status") == "ok"
    except Exception:
        return False
