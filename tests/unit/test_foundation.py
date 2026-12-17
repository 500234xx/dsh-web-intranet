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
    """建一套 isc_* 落地表（sqlite 版，字段与 0028 迁移一致）。"""
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        for ddl in [
            "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY,"
            " login_name TEXT, real_name TEXT, user_status TEXT,"
            " bizorg_id TEXT, position_name TEXT,"
            " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
            " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
            " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
            " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
            " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
            " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
            " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
            " is_deleted INTEGER DEFAULT 0,"
            " update_date TEXT DEFAULT '', raw TEXT)",
            "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
            " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
            " PRIMARY KEY (user_id, bizorg_id))",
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


def test_catalog_store_business_app_auto_fulfill_and_user_enables():
    """Platform 2.0：业务应用按组织授权自动进实例履约清单，可选能力按默认启用与个人开关计算。"""
    from app.catalog import CatalogStore

    engine = _isc_engine()
    store = CatalogStore(engine)
    store.ensure()
    store.seed_builtins()

    # 上架跨仓业务应用（kind='plugin' -> category='app'，默认启用）
    store.upsert_item(
        "admin",
        item="dsh-web-supervision",
        category="app",
        kind="plugin",
        title="督办工作台",
        version="0.2.0",
        visibility_mode="public",
        default_enabled=True,
        spec={"version": "0.2.0", "appKind": "business-app"},
    )
    # 无需个人手工点安装，实例启动履约清单已自动包含该业务应用与全员默认开启的通用技能/连接器（按需扩展助手默认不装）
    fulfilled = {r["item"]: r for r in store.list_instance_fulfillment("wux")["items"]}
    assert "dsh-web-supervision" in fulfilled
    assert fulfilled["dsh-web-supervision"]["category"] == "app"
    assert "preset-cordis" not in fulfilled
    assert "skill-excel-processor" in fulfilled
    assert "skill-excel-reconcile" not in fulfilled
    assert "skill-sgcc-word" in fulfilled
    assert "skill-sgcc-writing" not in fulfilled
    assert "browser" in fulfilled
    assert "mcp-sqlite" not in fulfilled
    assert "mcp-time" not in fulfilled

    # 用户显式停用非核心默认开启能力后，永久尊重个人关闭偏好：
    # 管理员执行 update_acl / upsert_item(default_enabled=True) 或重启 seed_builtins() 均不覆盖已关闭用户，
    # 而未手工操作过的新/其他授权用户仍自动默认开启；用户本人可随时重新手动开启。
    store.set_user_enable("wux", "skill-excel-processor", False)
    after = {r["item"] for r in store.list_instance_fulfillment("wux")["items"]}
    assert "skill-excel-processor" not in after
    assert "skill-sgcc-word" in after

    store.update_acl("skill-excel-processor", default_enabled=True)
    after_acl = {r["item"] for r in store.list_instance_fulfillment("wux")["items"]}
    assert "skill-excel-processor" not in after_acl

    cur_item = store.get_item("skill-excel-processor")
    store.upsert_item(
        "admin",
        item="skill-excel-processor",
        category=cur_item["category"],
        kind=cur_item["kind"],
        title=cur_item["title"],
        description=cur_item["description"],
        version=cur_item["version"],
        visibility_mode=cur_item["visibility_mode"],
        default_enabled=True,
        spec=cur_item["spec"],
    )
    store.seed_builtins()
    after_reseed = {r["item"] for r in store.list_instance_fulfillment("wux")["items"]}
    assert "skill-excel-processor" not in after_reseed

    # 未手工关闭的其他员工（alice）自动享受 default_enabled=True
    alice_fulfilled = {r["item"] for r in store.list_instance_fulfillment("alice")["items"]}
    assert "skill-excel-processor" in alice_fulfilled

    # 员工本人重新开启后立即恢复
    store.set_user_enable("wux", "skill-excel-processor", True)
    restored = {r["item"] for r in store.list_instance_fulfillment("wux")["items"]}
    assert "skill-excel-processor" in restored

    # 管理员将按需能力（dsh-xmind-excel）切换为 default_enabled=True 时：
    # 曾显式关闭该能力的员工保持关闭，未操作过的员工自动开启
    store.set_user_enable("wux", "dsh-xmind-excel", False)
    store.update_acl("dsh-xmind-excel", default_enabled=True)
    assert "dsh-xmind-excel" not in {r["item"] for r in store.list_instance_fulfillment("wux")["items"]}
    assert "dsh-xmind-excel" in {r["item"] for r in store.list_instance_fulfillment("alice")["items"]}

    # 下架彻底清除目录与全员启用记录
    store.remove_item("dsh-web-supervision")
    assert store.get_item("dsh-web-supervision") is None


def test_isc_soap_multi_company_multi_org_and_delta_delete():
    """验证 SOAP 解析、双公司同名部门、多组织 0..n、无 LOGIN_NAME 增量删除。"""
    from app.foundation import IscSyncStore, directory_snapshot
    from app.isc_soap import build_soap_response, parse_soap_request

    soap_org = b"""<?xml version="1.0" encoding="UTF-8"?>
    <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:tns="http://www.sgcc.com/isc/service/">
      <soap:Body>
        <tns:syncBizOrganization>
          <OrgList>
            <BIZORG_ID>c1</BIZORG_ID><BIZORG_CODE>CQ01</BIZORG_CODE><BIZORG_NAME>A\xe5\x85\xac\xe5\x8f\xb8</BIZORG_NAME>
            <BIZORG_CATLOG>1</BIZORG_CATLOG><BIZORG_TYPE>\xe5\xb8\x82\xe5\x85\xac\xe5\x8f\xb8</BIZORG_TYPE>
            <PARENT_BIZORG_ID></PARENT_BIZORG_ID><SORT_NO>1</SORT_NO><UPDATE_DATE>2026-11-24 10:00:00</UPDATE_DATE><IS_DELETED>0</IS_DELETED>
          </OrgList>
          <OrgList>
            <BIZORG_ID>d1</BIZORG_ID><BIZORG_NAME>\xe5\x8a\x9e\xe5\x85\xac\xe5\xae\xa4</BIZORG_NAME>
            <BIZORG_CATLOG>2</BIZORG_CATLOG><BIZORG_TYPE>\xe8\x81\x8c\xe8\x83\xbd\xe9\x83\xa8\xe9\x97\xa8</BIZORG_TYPE>
            <PARENT_BIZORG_ID>c1</PARENT_BIZORG_ID><SORT_NO>10</SORT_NO><UPDATE_DATE>2026-11-24 10:00:00</UPDATE_DATE><IS_DELETED>0</IS_DELETED>
          </OrgList>
          <OrgList>
            <BIZORG_ID>c2</BIZORG_ID><BIZORG_CODE>CQ02</BIZORG_CODE><BIZORG_NAME>B\xe5\x85\xac\xe5\x8f\xb8</BIZORG_NAME>
            <BIZORG_CATLOG>1</BIZORG_CATLOG><BIZORG_TYPE>\xe5\xb8\x82\xe5\x85\xac\xe5\x8f\xb8</BIZORG_TYPE>
            <PARENT_BIZORG_ID></PARENT_BIZORG_ID><SORT_NO>2</SORT_NO><UPDATE_DATE>2026-11-24 10:00:00</UPDATE_DATE><IS_DELETED>0</IS_DELETED>
          </OrgList>
          <OrgList>
            <BIZORG_ID>d2</BIZORG_ID><BIZORG_NAME>\xe5\x8a\x9e\xe5\x85\xac\xe5\xae\xa4</BIZORG_NAME>
            <BIZORG_CATLOG>2</BIZORG_CATLOG><BIZORG_TYPE>\xe8\x81\x8c\xe8\x83\xbd\xe9\x83\xa8\xe9\x97\xa8</BIZORG_TYPE>
            <PARENT_BIZORG_ID>c2</PARENT_BIZORG_ID><SORT_NO>10</SORT_NO><UPDATE_DATE>2026-11-24 10:00:00</UPDATE_DATE><IS_DELETED>0</IS_DELETED>
          </OrgList>
        </tns:syncBizOrganization>
      </soap:Body>
    </soap:Envelope>"""
    op, org_recs = parse_soap_request(soap_org)
    assert op == "syncBizOrganization" and len(org_recs) == 4

    soap_user = b"""<?xml version="1.0" encoding="UTF-8"?>
    <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:tns="http://www.sgcc.com/isc/service/">
      <soap:Body>
        <tns:syncUser>
          <UserList>
            <USER_ID>u1</USER_ID><LOGIN_NAME>alice</LOGIN_NAME><REAL_NAME>\xe5\xbc\xa0\xe4\xb8\x89</REAL_NAME>
            <USER_STATUS>1</USER_STATUS>
            <BIZORG_ID>d1</BIZORG_ID><BIZORG_ID>d2</BIZORG_ID>
            <POSITION_CODE>P01</POSITION_CODE><POSITION_NAME>\xe4\xb8\xbb\xe4\xbb\xbb</POSITION_NAME>
            <DUTY>\xe5\xa4\x84\xe9\x95\xbf</DUTY><EMPLOY_NO>E001</EMPLOY_NO>
            <UPDATE_DATE>2026-11-24 10:00:00</UPDATE_DATE><IS_DELETED>0</IS_DELETED>
            <EXTENDS><KEY>BASE_ORG_ID</KEY><VALUE>d1</VALUE></EXTENDS>
          </UserList>
        </tns:syncUser>
      </soap:Body>
    </soap:Envelope>"""
    op_u, user_recs = parse_soap_request(soap_user)
    assert op_u == "syncUser"
    assert user_recs[0]["BIZORG_ID"] == ["d1", "d2"]
    assert user_recs[0]["BASE_ORG_ID"] == "d1"

    engine = _isc_engine()
    store = IscSyncStore(engine)
    store.apply(op, org_recs)
    store.apply(op_u, user_recs)

    snap = directory_snapshot(engine)
    assert len(snap["companies"]) == 2
    u = snap["users"][0]
    assert u["company_id"] == "c1"
    assert u["company_name"] == "A公司"
    assert u["bizorg_ids"] == ["d1", "d2"]
    assert u["duty"] == "处长" and u["employ_no"] == "E001"

    # 仅带 USER_ID 的增量删除仍能捕获 login_name 踢会话
    del_res = store.apply("syncUser", [
        {"USER_ID": "u1", "IS_DELETED": "1", "UPDATE_DATE": "2026-11-24 11:00:00"}
    ])
    assert del_res.get("deleted") == ["alice"]
    xml_out = build_soap_response("syncUser", True, "")
    assert "<result>0</result>" in xml_out


def test_audit_trajectory_fields_sql_pushdown_and_sessions():
    """轨迹级审计：结构化列、SQL 下推过滤（不被 LIMIT 截断）与会话聚合。"""
    engine = create_engine("sqlite://")
    log = AuditLog(engine)
    log.ensure()
    log.record(
        "zhangwg", "mcp_call", "sup-mcp/sup_tasks", {"server": "sup-mcp"},
        session_id="sess-001", turn=1, step=2, call_id="c1",
        tool_name="mcp__sup-mcp__sup_tasks", duration_ms=145, is_error=False,
    )
    log.record(
        "zhangwg", "file_write", "/home/dsh/a.txt", {"path": "/home/dsh/a.txt"},
        session_id="sess-001", turn=1, step=3, call_id="c2",
        tool_name="write", duration_ms=12, is_error=True,
    )
    for i in range(5):
        log.record("other", "command", "shell", {"command": f"echo {i}"})

    # LIMIT=2 但按 actor='zhangwg' 下推到 SQL，仍完整返回 zhangwg 的 2 条
    rows = log.list(2, actor="zhangwg")
    assert len(rows) == 2
    assert rows[0]["action"] == "file_write" and rows[0]["is_error"] is True
    assert rows[1]["action"] == "mcp_call" and rows[1]["duration_ms"] == 145

    sessions = log.list_sessions(actor="zhangwg")
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "sess-001"
    assert sessions[0]["event_count"] == 2
    assert sessions[0]["error_count"] == 1


def test_runtime_quotas_config_and_action():
    import json
    from sqlalchemy import create_engine
    from app.foundation import ACTIONS, CONFIG_KEYS, ConfigStore

    assert "runtime_quota" in ACTIONS
    assert "runtime_quotas" in CONFIG_KEYS
    eng = create_engine("sqlite:///:memory:")
    cs = ConfigStore(eng)
    cs.ensure()
    assert cs.get_all()["runtime_quotas"] == "{}"
    payload = json.dumps({"instance_cpu_limit": 1.5, "instance_mem_limit": "2.5g", "max_concurrent_instances": 12})
    cs.set("admin", "runtime_quotas", payload)
    assert json.loads(cs.get_all()["runtime_quotas"])["instance_cpu_limit"] == 1.5


def test_full_trajectory_and_audit_watch_v4_parser():
    """验证 session.v4 完整轨迹解析（用户提问、思考回复、工具入参与输出配对）及会话聚合摘要。"""
    import json
    import subprocess
    from pathlib import Path
    from sqlalchemy import create_engine
    from app.foundation import AuditLog

    watch_script = Path(__file__).resolve().parents[2] / "deploy" / "instance" / "audit-watch.mjs"
    sample_lines = [
        json.dumps({"type": "session", "version": 4, "id": "session-demo-1", "agentPreset": "standard", "createdAt": 1795519465225}),
        json.dumps({"type": "agent-preset/selected", "time": 1795519650000, "data": {"agentPreset": "doc-writer"}}),
        json.dumps({
            "type": "agent/inbox/spliced",
            "time": 1795519652944,
            "data": {
                "inserted": [{
                    "role": "user",
                    "source": {"kind": "user"},
                    "content": [{"type": "text", "text": "帮我查看工作空间目录结构"}],
                }]
            },
        }),
        json.dumps({"type": "turn/start", "time": 1795519652951, "data": {"turn": 1}}),
        json.dumps({"type": "step/start", "time": 1795519653000, "data": {"turn": 1, "step": 1}}),
        json.dumps({
            "type": "assistant/message",
            "time": 1795519654200,
            "data": {
                "turn": 1,
                "step": 1,
                "message": {
                    "role": "assistant",
                    "source": {"model": "dsh-default"},
                    "content": [
                        {"type": "reasoning", "text": "先读取工作空间下的 README.md"},
                        {"type": "text", "text": "好的，正在为你读取目录说明。"},
                    ],
                },
                "usage": {"inputTokens": 1200, "outputTokens": 80, "totalTokens": 1280},
            },
        }),
        json.dumps({
            "type": "tool/call",
            "time": 1795519654210,
            "data": {
                "turn": 1, "step": 1, "callId": "call_1", "name": "read",
                "arguments": json.dumps({"file_path": "/home/dsh/工作空间/README.md"}),
            },
        }),
        json.dumps({
            "type": "tool/result",
            "time": 1795519654260,
            "data": {
                "turn": 1, "step": 1,
                "message": {
                    "toolCallId": "call_1",
                    "isError": False,
                    "content": [{"type": "text", "text": "# 工作空间\n2026-11/示例项目"}],
                },
            },
        }),
        json.dumps({"type": "turn/end", "time": 1795519655000, "data": {"turn": 1, "reason": {"kind": "completed"}}}),
    ]
    code = (
        f"import {{ collectBatch }} from {json.dumps(watch_script.as_uri())};"
        f"const evs = collectBatch({json.dumps(sample_lines)}, '/tmp/session-demo-1/session.v4.jsonl.zstd');"
        "console.log(JSON.stringify(evs));"
    )
    proc = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True)
    evs = json.loads(proc.stdout)
    assert [e["action"] for e in evs] == ["preset_select", "user_input", "assistant_step", "file_read", "turn_end"]
    assert all(e["preset_id"] == "doc-writer" for e in evs)
    assert evs[1]["detail"]["user_text"] == "帮我查看工作空间目录结构"
    assert evs[2]["detail"]["thinking"] == "先读取工作空间下的 README.md"
    assert evs[2]["detail"]["reply"] == "好的，正在为你读取目录说明。"
    assert "README.md" in evs[3]["detail"]["args_json"]
    assert "示例项目" in evs[3]["detail"]["output_text"]
    assert evs[3]["duration_ms"] == 50

    eng = create_engine("sqlite:///:memory:")
    log = AuditLog(eng)
    log.ensure()
    for e in evs:
        log.record(
            "daic", e["action"], e["target"], e["detail"],
            at=e.get("at", ""), session_id=e["session_id"],
            preset_id=e.get("preset_id", ""),
            turn=e.get("turn"), step=e.get("step"),
            call_id=e.get("call_id", ""), tool_name=e.get("tool_name", ""),
            duration_ms=e.get("duration_ms"), is_error=bool(e.get("is_error")),
        )
    slist = log.list_sessions(actor="daic", preset_id="doc-writer", q="示例项目")
    assert len(slist) == 1
    assert slist[0]["preset_id"] == "doc-writer"
    assert slist[0]["title"] == "帮我查看工作空间目录结构"
    assert slist[0]["tool_count"] == 1
    assert slist[0]["tokens"] == 1280
    ordered = log.list(20, session_id="session-demo-1", order="asc")
    assert [x["action"] for x in ordered] == ["preset_select", "user_input", "assistant_step", "file_read", "turn_end"]
