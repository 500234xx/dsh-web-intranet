"""审计流水与访问控制的契约。不连真实库、不连 hub。"""

import pytest
from sqlalchemy import create_engine, text

from app.foundation import (
    AuditLog,
    audit_detail,
)


def test_audit_detail_drops_secrets_and_transcripts():
    detail = audit_detail({
        "command": "echo hi",
        "password": "secret-value",
        "messages": [{"role": "user", "content": "whole chat"}],
        "form": {"field": "x"},
        "nested": {"url": "http://x"},
        "url": "http://intranet.example/a",
    })
    assert detail == {"command": "echo hi", "url": "http://intranet.example/a"}
    assert "secret-value" not in str(detail)


def test_audit_detail_truncates_long_values():
    detail = audit_detail({"command": "x" * 800})
    assert len(detail["command"]) == 500


def _isc_engine():
    """建一套 isc_* 落地表（sqlite 版，字段与 0020 迁移一致）。"""
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        for ddl in [
            "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY,"
            " login_name TEXT, real_name TEXT, user_status TEXT,"
            " bizorg_id TEXT, position_name TEXT,"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
            " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_bizroles (bizrole_id TEXT PRIMARY KEY,"
            " bizrole_name TEXT, bizrolegroup_id TEXT,"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_bizrolegroups"
            " (bizrolegroup_id TEXT PRIMARY KEY, bizrolegroup_name TEXT,"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_bizorgroles (bizorgrole_id TEXT PRIMARY KEY,"
            " bizorgrole_name TEXT, bizrole_id TEXT, bizorg_id TEXT,"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_user_bizroles (user_id TEXT, bizrole_id TEXT,"
            " update_date TEXT DEFAULT '')",
            "CREATE TABLE isc_user_bizorgroles (user_id TEXT,"
            " bizorgrole_id TEXT, bizorg_id TEXT,"
            " update_date TEXT DEFAULT '')",
        ]:
            c.execute(text(ddl))
    return engine


def test_isc_sync_apply_keeps_latest_update_date():
    """ISC 报文灌入落地表；乱序重发时旧 UPDATE_DATE 不覆盖新数据。
    台账（/api/admin/users）直读这些表，行级语义就是契约。"""
    from app.foundation import IscSyncStore

    engine = _isc_engine()
    store = IscSyncStore(engine)
    store.apply("syncBizOrganization", [
        {"BIZORG_ID": "o1", "BIZORG_NAME": "试用公司",
         "PARENT_BIZORG_ID": "", "UPDATE_DATE": "2026-01-01"},
        {"BIZORG_ID": "o2", "BIZORG_NAME": "业务一部",
         "PARENT_BIZORG_ID": "o1", "UPDATE_DATE": "2026-01-01"},
    ])
    store.apply("syncUser", [
        {"USER_ID": "u1", "LOGIN_NAME": "yewu1", "REAL_NAME": "业务员一",
         "USER_STATUS": "1", "BIZORG_ID": "o2",
         "POSITION_NAME": "业务员", "UPDATE_DATE": "2026-01-01"},
        {"USER_ID": "u2", "LOGIN_NAME": "gone", "BIZORG_ID": "o2",
         "IS_DELETED": "1", "UPDATE_DATE": "2026-01-01"},
    ])
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT real_name, bizorg_id, position_name, is_deleted"
            " FROM isc_users WHERE login_name='yewu1'")).first()
        assert row.real_name == "业务员一"
        assert row.bizorg_id == "o2"
        assert row.position_name == "业务员"
        gone = conn.execute(text(
            "SELECT is_deleted FROM isc_users WHERE login_name='gone'")).first()
        assert gone.is_deleted == 1

    # 乱序重发：旧 UPDATE_DATE 不覆盖新数据
    store.apply("syncUser", [
        {"USER_ID": "u1", "LOGIN_NAME": "yewu1", "BIZORG_ID": "o1",
         "UPDATE_DATE": "2025-01-01"},
    ])
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT bizorg_id FROM isc_users WHERE login_name='yewu1'")).first()
        assert row.bizorg_id == "o2"

    # 授权不走 ISC：内部角色是平台自己的 RoleStore
    from app.foundation import RoleStore

    roles = RoleStore(engine)
    roles.ensure()
    roles.grant("yewu1", "platform-admin")
    assert roles.roles_of("yewu1") == ["platform-admin"]


def test_audit_log_appends_and_has_no_delete():
    engine = create_engine("sqlite://")
    log = AuditLog(engine)
    log.ensure()
    log.record("admin", "command", "shell", {"command": "ls", "password": "nope"})
    log.record("admin", "fetch_url", "http://a", {"url": "http://a"})
    rows = log.list()
    assert [r["action"] for r in rows] == ["fetch_url", "command"]
    assert rows[-1]["detail"] == {"command": "ls"}
    assert not hasattr(log, "delete")
    with pytest.raises(ValueError):
        log.record("admin", "chat", "x", {})


def test_access_admin_has_all_powers_and_blocks_grant():
    from app.foundation import access

    admin = {"platform-admin"}
    assert access("read_audit", "browser", admin) is None
    assert access("read_audit", "browser", set()) == 403
    assert access("record_instance", "instance", set()) is None
    assert access("record_instance", "browser", admin) == 403
    assert access("record_service", "service", set()) is None
    assert access("record_service", "instance", admin) == 403
    assert access("grant", "browser", admin) == 403


def test_repeat_record_keeps_both():
    engine = create_engine("sqlite://")
    log = AuditLog(engine)
    log.ensure()
    log.record("a", "mcp_add", "http://mcp", {"url": "http://mcp"})
    log.record("a", "mcp_add", "http://mcp", {"url": "http://mcp"})
    assert len(log.list()) == 2
