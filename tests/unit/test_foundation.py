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


def test_access_service_token_channels_only():
    """浏览器侧不走 access（platform-admin 直判），只剩服务令牌通道。"""
    from app.foundation import access

    assert access("record_instance", "instance", set()) is None
    assert access("record_instance", "browser", {"platform-admin"}) == 403
    assert access("record_service", "service", set()) is None
    assert access("record_service", "instance", {"platform-admin"}) == 403
    assert access("anything-else", "browser", {"platform-admin"}) == 403


def test_service_seed_title_roundtrip():
    """场景服务自报中文 title（ADR 0002）：seed/list/get 带得走、缺省为空。"""
    from app.foundation import ServiceStore

    engine = create_engine("sqlite://")
    store = ServiceStore(engine)
    store.ensure()
    store.seed("supervision", "http://supervision:8000", "t0", title="督办")
    store.seed("plain", "http://plain:8000", "t1")  # 不带 title 的种子照常
    rows = {r["name"]: r for r in store.list()}
    assert rows["supervision"]["title"] == "督办"
    assert rows["plain"]["title"] == ""
    assert store.get("supervision")["title"] == "督办"


def test_repeat_record_keeps_both():
    engine = create_engine("sqlite://")
    log = AuditLog(engine)
    log.ensure()
    log.record("a", "mcp_add", "http://mcp", {"url": "http://mcp"})
    log.record("a", "mcp_add", "http://mcp", {"url": "http://mcp"})
    assert len(log.list()) == 2


def test_isc_user_status_disabled_triggers_kick():
    """ISC 推来 USER_STATUS=0（停用）且 IS_DELETED=0 时，同样进入踢下线名单。"""
    from app.foundation import IscSyncStore

    engine = _isc_engine()
    store = IscSyncStore(engine)
    res = store.apply("syncUser", [
        {"USER_ID": "u-stop", "LOGIN_NAME": "stopped_user",
         "REAL_NAME": "停用员工", "USER_STATUS": "0",
         "UPDATE_DATE": "2026-11-23"},
    ])
    assert "stopped_user" in res.get("deleted", [])
    assert "stopped_user" not in res.get("ensured", [])


def test_market_install_catalog_and_user_declaration():
    """ADR 0001：上架只写目录行（*），安装写个人声明行，下架清目录+全员声明。"""
    from app.foundation import MarketInstallStore

    engine = create_engine("sqlite://")
    store = MarketInstallStore(engine)
    store.ensure()
    store.publish("admin", "plugin", "dsh-web-supervision", {"version": "0.1.3"})
    assert [r["item"] for r in store.list_catalog()] == ["dsh-web-supervision"]
    assert store.list_for("wux") == []

    store.declare("wux", "plugin", "dsh-web-supervision", {"version": "0.1.3"})
    assert store.declared_by("wux") == {"dsh-web-supervision"}
    assert store.declared_by("zhout") == set()

    store.unpublish("plugin", "dsh-web-supervision")
    assert store.list_catalog() == []
    assert store.declared_by("wux") == set()
