"""身份适配层：平台侧所有「问 IdP」的入口都从这里过。

换账号系统时只改这一个文件。对外接口：

- ``rule_groups()``：IdP 里的预装规则分组名（Casdoor 特产语法，
  已随 Casdoor 退役——现在恒返回空，预装全走平台库表）
- ``mirror_audit(actor, action, target, detail)``：把一条平台审计
  镜像到 IdP 的记录页；当前实现恒返回 False
- ``console_url()``：账号/权限管理界面地址（给用户点的）
- ``records_url()``：审计记录页地址
- ``logout_url(redirect)``：IdP 侧登出地址，没有则返回 None
- ``provider_name()``：IdP 显示名，给运维门户标出来

当前实现：ISC_SSO（DSH_IDP=isc）或无外部 IdP（本地账号）。
"""

import os
import urllib.parse


def _idp() -> str:
    return os.environ.get("DSH_IDP", "").strip().lower()


def provider_name() -> str:
    """当前 IdP 的显示名，给运维门户标出来。"""
    return {"isc": "ISC 统一权限"}.get(_idp(), "本地账号")


def console_url() -> str:
    """账号、组织、权限的管理界面。"""
    if _idp() == "isc":
        return os.environ.get("DSH_ISC_ADMIN_URL", "")
    return ""


def records_url() -> str:
    """审计在 IdP 侧的完整记录页。ISC 统一审计由平台侧留存，无应用入口。"""
    if _idp() == "isc":
        return os.environ.get("DSH_ISC_RECORDS_URL", "")
    return ""


def logout_url(redirect: str = "") -> str | None:
    """IdP 侧登出地址。None 表示登出只清本地会话；
    ISC_SSO 有 isc_sso/logout 可用。"""
    if _idp() == "isc":
        base = os.environ.get("DSH_ISC_BASE", "").rstrip("/")
        if not base:
            return None
        url = base + "/isc_sso/logout"
        if redirect:
            url += "?redirect_uri=" + urllib.parse.quote(redirect, safe="")
        return url
    return None


def rule_groups() -> list:
    """IdP 里的规则分组。Casdoor 组名语法已退役，恒为空——
    预装规则全走平台库表。"""
    return []


def mirror_audit(actor: str, action: str, target: str, detail) -> bool:
    """审计镜像到 IdP 记录页。当前无 IdP 侧记录页，恒不镜像，
    不挡主流程。"""
    return False
