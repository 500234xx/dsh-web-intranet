"""预装匹配和审计流水的契约。不连真实库、不连 hub。"""

import pytest
from sqlalchemy import create_engine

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


def test_idp_sync_groups_feed_the_preset_contract():
    from app.foundation import IdpSyncStore, preset_matches

    engine = create_engine("sqlite://")
    store = IdpSyncStore(engine)
    store.ensure()
    store.replace_all(
        orgs=[
            {"id": "root", "name": "试用公司", "parent_id": ""},
            {"id": "d1", "name": "业务一部", "parent_id": "root",
             "nature": "员工"},
        ],
        users=[
            {"username": "yewu1", "display": "业务员一", "org_id": "d1"},
            {"username": "gone", "org_id": "d1", "enabled": False},
        ],
        user_plugins=[{"username": "yewu1", "plugin": "dsh-web-sample"}],
        user_roles=[{"username": "yewu1", "role": "auditor"}],
    )
    groups = store.groups_of("yewu1")
    assert "company|试用公司" in groups
    assert "dept|试用公司|业务一部" in groups
    assert "level|员工" in groups
    assert "plugin|dsh-web-sample" in groups
    assert "role|auditor" in groups
    assert store.groups_of("gone") == []

    # 组名流回 profile_from_groups / preset_matches 契约不变
    profile = profile_from_groups("yewu1", groups)
    assert profile["company"] == "试用公司"
    assert profile["dept_path"] == "试用公司/业务一部"
    assert profile["level"] == "员工"
    assert preset_matches(profile, {
        "plugin": "pkg", "dept_path": "试用公司/业务一部"})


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
