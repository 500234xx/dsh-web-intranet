"""预装匹配和审计流水的契约。不连真实库、不连 hub。"""

import pytest
from sqlalchemy import create_engine, text

from app.foundation import (
    AuditLog,
    PresetStore,
    audit_detail,
    plugins_for,
    preset_matches,
    profile_from_groups,
    usernames_from_import,
)


def test_empty_rule_matches_nobody():
    profile = {"username": "a", "company": "试用公司", "dept_path": "综合部", "level": "员工"}
    assert preset_matches(profile, {"plugin": "pkg"}) is False


def test_dept_path_matches_itself_and_children_only():
    rule = {"plugin": "pkg", "dept_path": "试用公司/综合部"}
    assert preset_matches(
        {"username": "a", "dept_path": "试用公司/综合部"}, rule
    )
    assert preset_matches(
        {"username": "a", "dept_path": "试用公司/综合部/文书"}, rule
    )
    assert not preset_matches(
        {"username": "a", "dept_path": "试用公司/业务一部"}, rule
    )
    assert not preset_matches(
        {"username": "a", "dept_path": "试用公司/综合"}, rule
    )


def test_criteria_are_anded():
    rule = {
        "plugin": "pkg",
        "company": "试用公司",
        "level": "处长",
        "usernames": ["a", "b"],
    }
    ok = {"username": "a", "company": "试用公司", "level": "处长", "dept_path": ""}
    assert preset_matches(ok, rule)
    assert not preset_matches({**ok, "level": "员工"}, rule)
    assert not preset_matches({**ok, "username": "c"}, rule)
    assert not preset_matches({**ok, "company": "另一家"}, rule)


def test_plugins_for_dedupes_and_skips_blank_plugin():
    profile = {"username": "a", "company": "试用公司", "dept_path": "", "level": ""}
    got = plugins_for(profile, [
        {"plugin": "one", "company": "试用公司"},
        {"plugin": "one", "usernames": ["a"]},
        {"plugin": "  ", "usernames": ["a"]},
        {"plugin": "two", "company": "另一家"},
    ])
    assert got == ["one"]


def test_profile_from_groups_strips_org_prefix():
    profile = profile_from_groups("a", [
        "built-in/company:试用公司",
        "built-in/dept:试用公司/综合部",
        "built-in/level:员工",
        "built-in/platform-admin",
    ])
    assert profile == {
        "username": "a",
        "company": "试用公司",
        "dept_path": "试用公司/综合部",
        "level": "员工",
    }


def test_profile_keeps_dept_path_stored_by_hub():
    profile = profile_from_groups("admin", [
        "company:试用公司",
        "dept:试用公司/综合部",
        "level:员工",
        "platform-admin",
    ])
    assert profile["dept_path"] == "试用公司/综合部"
    assert profile["company"] == "试用公司"


def test_profile_accepts_casdoor_pipe_names():
    profile = profile_from_groups("zonghe", [
        "built-in/company|试用公司",
        "built-in/dept|试用公司|综合部",
        "built-in/level|员工",
    ])
    assert profile["company"] == "试用公司"
    assert profile["dept_path"] == "试用公司/综合部"
    assert profile["level"] == "员工"


def test_idp_groups_assign_plugins_without_a_custom_page():
    from app.foundation import plugins_from_groups

    profile = {
        "username": "yewu1",
        "company": "试用公司",
        "dept_path": "试用公司/业务一部",
        "level": "员工",
    }
    got = plugins_from_groups(
        profile,
        user_groups=["dsh/plugin|dsh-web-sample", "dsh/dept|试用公司|业务一部"],
        rule_groups=[
            "dsh/rule|dsh-web-supervision|dept|试用公司|业务一部",
            "dsh/rule|other|dept|试用公司|综合部",
            "dsh/rule|by-level|level|员工",
            "dsh/rule|named|user|zonghe",
        ],
    )
    assert got == ["dsh-web-sample", "dsh-web-supervision", "by-level"]


def test_import_drops_blanks_and_duplicates():
    assert usernames_from_import(" a,a \n\nb, a ") == ["a", "b"]


def test_import_empty_is_rejected():
    with pytest.raises(ValueError):
        usernames_from_import(" , \n ")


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


def test_idp_audit_record_keeps_the_action_and_drops_secrets():
    from app import identity

    record = identity.audit_record(
        "admin",
        "command",
        "shell",
        {"command": "echo ok", "password": "nope"},
        name="audit-command-1",
    )
    assert record["owner"] == "built-in"
    assert record["organization"] == "dsh"
    assert record["user"] == "admin"
    assert record["action"] == "command"
    assert record["requestUri"] == "/audit/shell"
    assert record["name"] == "audit-command-1"
    assert "echo ok" in record["object"]
    assert "nope" not in record["object"]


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


def test_isc_sync_groups_feed_the_preset_contract():
    """ISC 报文原样灌入 → 组名契约 → profile/预装匹配不变。"""
    from sqlalchemy import text as _t  # noqa: F401  # noqa
    from app.foundation import IscSyncStore, preset_matches

    store = IscSyncStore(_isc_engine())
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
    store.apply("syncBizRole", [
        {"BIZROLE_ID": "r1", "BIZROLE_NAME": "平台管理员",
         "UPDATE_DATE": "2026-01-01"},
    ])
    store.apply("syncBizRoleOfUser", [
        {"USER_ID": "u1", "BIZROLE_ID": "r1",
         "UPDATE_DATE": "2026-01-01"},
    ])

    role_map = {"平台管理员": "platform-admin"}
    groups = store.groups_of("yewu1", role_map)
    assert "company|试用公司" in groups
    assert "dept|试用公司|业务一部" in groups
    assert "level|业务员" in groups
    assert "platform-admin" in groups
    assert store.groups_of("gone", role_map) == []

    # 组名流回 profile_from_groups / preset_matches 契约不变
    profile = profile_from_groups("yewu1", groups)
    assert profile["company"] == "试用公司"
    assert profile["dept_path"] == "试用公司/业务一部"
    assert preset_matches(profile, {
        "plugin": "pkg", "dept_path": "试用公司/业务一部"})

    # 乱序重发：旧 UPDATE_DATE 不覆盖新数据
    store.apply("syncUser", [
        {"USER_ID": "u1", "LOGIN_NAME": "yewu1", "BIZORG_ID": "o1",
         "UPDATE_DATE": "2025-01-01"},
    ])
    assert "dept|试用公司|业务一部" in store.groups_of("yewu1", role_map)

    # 按用户全量：bizrole 重推只有删后剩下的
    store.apply("syncBizRoleOfUser", [
        {"USER_ID": "u1", "BIZROLE_ID": "r2",
         "UPDATE_DATE": "2026-02-01"},
    ])
    assert "platform-admin" not in store.groups_of("yewu1", role_map)


def test_audit_log_appends_and_has_no_delete():
    engine = create_engine("sqlite://")
    log = AuditLog(engine)
    log.ensure()
    log.record("admin", "command", "shell", {"command": "ls", "password": "nope"})
    log.record("admin", "fetch_url", "http://a", {"url": "http://a"})
    rows = log.list()
    assert [r["action"] for r in rows] == ["command", "fetch_url"]
    assert rows[0]["detail"] == {"command": "ls"}
    assert not hasattr(log, "delete")
    with pytest.raises(ValueError):
        log.record("admin", "chat", "x", {})


def test_access_splits_admin_powers_and_blocks_grant():
    from app.foundation import access

    admin = {"intranet-admin"}
    presets = {"preset-admin"}
    audit = {"audit-reader"}
    assert access("write_preset", "browser", admin) is None
    assert access("read_audit", "browser", admin) is None
    assert access("write_preset", "browser", presets) is None
    assert access("read_audit", "browser", presets) == 403
    assert access("read_audit", "browser", audit) is None
    assert access("write_preset", "browser", audit) == 403
    assert access("write_preset", "instance", admin) == 403
    assert access("record_instance", "instance", set()) is None
    assert access("record_instance", "browser", admin) == 403
    assert access("record_service", "service", set()) is None
    assert access("record_service", "instance", admin) == 403
    assert access("grant", "browser", admin) == 403


def test_preset_store_rejects_empty_rule_and_audit_survives_removal():
    engine = create_engine("sqlite://")
    store = PresetStore(engine)
    store.ensure()
    with pytest.raises(ValueError):
        store.add("admin", "pkg")
    row = store.add("admin", "pkg", dept_path="试用公司/综合部", usernames=[" a ", "a", ""])
    assert row["usernames"] == ["a"]
    assert store.plugins_for_profile(
        {"username": "a", "company": "", "dept_path": "试用公司/综合部/文书", "level": ""}
    ) == ["pkg"]
    assert store.remove(row["id"]) is True
    log = AuditLog(engine)
    log.ensure()
    log.record("admin", "preset_remove", str(row["id"]), {})
    assert log.list()[0]["action"] == "preset_remove"


def test_repeat_record_keeps_both():
    engine = create_engine("sqlite://")
    log = AuditLog(engine)
    log.ensure()
    log.record("a", "mcp_add", "http://mcp", {"url": "http://mcp"})
    log.record("a", "mcp_add", "http://mcp", {"url": "http://mcp"})
    assert len(log.list()) == 2
