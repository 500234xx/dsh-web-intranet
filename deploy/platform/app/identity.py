"""身份适配层：平台侧所有「问 IdP」的入口都从这里过。

换账号系统时只改这一个文件。对外接口：

- ``mirror_audit(actor, action, target, detail)``：把一条平台审计
  镜像到 IdP 的记录页；当前实现恒返回 False
- ``provider_name()``：IdP 显示名，给运维门户标出来

当前实现：ISC_SSO（DSH_IDP=isc）或无外部 IdP（本地账号）。
"""

import os


def _idp() -> str:
    return os.environ.get("DSH_IDP", "").strip().lower()


def provider_name() -> str:
    """当前 IdP 的显示名，给运维门户标出来。"""
    return {"isc": "ISC 统一权限"}.get(_idp(), "本地账号")


def mirror_audit(actor: str, action: str, target: str, detail) -> bool:
    """审计镜像到 IdP 记录页。当前无 IdP 侧记录页，恒不镜像，
    不挡主流程。"""
    return False
