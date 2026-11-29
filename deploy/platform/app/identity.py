"""身份适配层：平台侧查询当前 IdP 显示名称的唯一入口。

换账号系统时只改这一个文件。对外接口：

- ``provider_name()``：IdP 显示名，供运营管理台展示

当前实现：ISC_SSO（DSH_IDP=isc）或无外部 IdP（本地账号）。
"""

import os


def _idp() -> str:
    return os.environ.get("DSH_IDP", "").strip().lower()


def provider_name() -> str:
    """当前 IdP 的显示名，供运营管理台展示。"""
    return {"isc": "ISC 统一权限"}.get(_idp(), "本地账号")
