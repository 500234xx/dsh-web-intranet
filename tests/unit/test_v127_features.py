"""v1.2.7 核心增强特性回归单测：
1. 平台托管知识库多令牌服务端加密落库（token_cipher）、all/assigned 权限隔离与数字员工上架审批自动托管零配置共享；
2. 技能 ZIP 包 Windows GB18030 中文文件名自动解码与预损坏 U+FFFD 乱码名 Fail-Loud 拦截；
3. PTC 语法与大载荷护栏、主动图示化、单行折叠思考抬头、错误条防溢出与 HTML 安全沙箱预览静态契约校验。
"""

from __future__ import annotations

import importlib
import io
import json
from pathlib import Path
import subprocess
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]


class _MockMultiTokenKb:
    """按 Bearer Token 隔离返回不同知识空间的离线模拟 sgcc-bdc v1.7.3 服务端。"""

    def __init__(self) -> None:
        self.token_spaces = {
            "pub-all-tok": [
                {"ID": "sp_pub_01", "NAME": "公司制度公共库", "DOC_NUM": "40", "ONLINE_STATUS": 1},
            ],
            "ops-assigned-tok": [
                {"ID": "sp_ops_dept", "NAME": "运检部定向专库", "DOC_NUM": "22", "ONLINE_STATUS": 1},
            ],
            "alice-personal-tok": [
                {"ID": "sp_alice_grid", "NAME": "电网规划个人专库", "DOC_NUM": "15", "ONLINE_STATUS": 1},
                {"ID": "sp_alice_private", "NAME": "个人草稿未共享库", "DOC_NUM": "5", "ONLINE_STATUS": 1},
            ],
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization") or ""
        tok = auth.removeprefix("Bearer ").strip()
        if request.url.path.endswith("/doHttpService") and request.url.params.get("interface_name") == "spacePage":
            return httpx.Response(200, json={"code": 200, "data": self.token_spaces.get(tok, [])})
        if request.url.path.endswith("/service"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("interface_name") == "chunksQuery":
                sids = body.get("knowledge_space_id_list") or []
                chunks = [
                    {
                        "ID": f"c_{sid}",
                        "document_id": f"doc_{sid}",
                        "knowledge_space_id": sid,
                        "NAME": f"{sid}_规范.pdf",
                        "page_num": [3],
                        "score": 0.91,
                        "text": f"[{tok}] 空间 {sid} 的核心制度条文内容。",
                    }
                    for sid in sids
                ]
                return httpx.Response(200, json={"code": 200, "data": {"chunks": chunks}})
            if body.get("interface_name") == "getRagList":
                return httpx.Response(200, json={"code": 200, "data": []})
        return httpx.Response(404, json={"code": 404, "msg": "not found"})


def _make_gbk_zip(entry_name_cn: str) -> bytes:
    """构造真实无 UTF-8 标志位（flag_bits & 0x800 == 0）、文件名按 GB18030 字节写入的 Windows 风格技能 ZIP。"""
    raw_gbk = f"demo-skill/references/{entry_name_cn}.md".encode("gb18030")

    class _GbkZipInfo(zipfile.ZipInfo):
        def _encodeFilenameFlags(self):
            return raw_gbk, self.flag_bits & ~0x800

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("demo-skill/SKILL.md", "---\nname: demo-skill\ndescription: test\n---\n# Demo\n")
        zi = _GbkZipInfo("demo-skill/references/placeholder.md")
        zi.flag_bits &= ~0x800
        zf.writestr(zi, "# 中文参考正文\n".encode("utf-8"))
    return buf.getvalue()


def _make_corrupted_fffd_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bad-skill/SKILL.md", "---\nname: bad-skill\ndescription: test\n---\n# Bad\n")
        zi = zipfile.ZipInfo("bad-skill/references/01-\ufffd\ufffd\ufffd.md")
        zi.flag_bits |= 0x800
        zf.writestr(zi, "# 内容正常但文件名损坏\n".encode("utf-8"))
    return buf.getvalue()


def test_skill_zip_gb18030_decoding_and_fffd_fail_loud():
    from app.catalog import parse_uploaded_skill_archive

    gbk_bytes = _make_gbk_zip("运维规范手册")
    md, files = parse_uploaded_skill_archive(gbk_bytes, "demo-skill.zip")
    assert "# Demo" in md
    assert [f["path"] for f in files] == ["references/运维规范手册.md"]

    bad_bytes = _make_corrupted_fffd_zip()
    with pytest.raises(ValueError, match="U\\+FFFD"):
        parse_uploaded_skill_archive(bad_bytes, "bad-skill.zip")


def test_hosted_kb_token_encryption_assigned_acl_and_preset_zero_config_promotion(tmp_path, monkeypatch):
    db_file = tmp_path / "v127_kb.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("DSH_DEFAULT_ACCESS_MODE", "all")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "http://127.0.0.1:9100")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:18081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.test.local")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "platform-master-tok-v127")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "v127-kb-secret-key-32-bytes!!!!!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-test")

    import app.main as mod

    importlib.reload(mod)
    with mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
                " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
                " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
                " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
                " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
                " PRIMARY KEY (user_id, bizorg_id))"
            )
        )

    from app.foundation import IscSyncStore, RoleStore

    IscSyncStore(mod.engine).apply(
        "syncUser",
        [
            {"USER_ID": "u_adm", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1", "BIZORG_ID": ""},
            {"USER_ID": "u_a", "LOGIN_NAME": "alice", "REAL_NAME": "张爱丽", "USER_STATUS": "1", "BIZORG_ID": ""},
            {"USER_ID": "u_b", "LOGIN_NAME": "bob", "REAL_NAME": "李伯文", "USER_STATUS": "1", "BIZORG_ID": ""},
            {"USER_ID": "u_c", "LOGIN_NAME": "carol", "REAL_NAME": "王卡罗", "USER_STATUS": "1", "BIZORG_ID": ""},
        ],
    )
    mod.audit_store.ensure()
    mod.catalog_store.ensure()
    mod.library_store.ensure()
    mod._seed_internal_roles()
    RoleStore(mod.engine).grant("admin", "platform-admin")

    mock_kb = _MockMultiTokenKb()
    orig_client = httpx.Client

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(mock_kb.handler)
        kwargs.pop("trust_env", None)
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    tc = TestClient(mod.app)

    def hdr(u: str) -> dict[str, str]:
        return {
            "Cookie": f"{mod.SESSION_COOKIE}={mod.signer.dumps({'u': u})}",
            "Origin": "https://dsh.test.local",
        }

    # 1. 管理员配置 1 个全员公共 Token + 1 个定向授权 Token（仅授权 bob）
    r_put = tc.put(
        "/services/platform/api/admin/collab-kb/settings",
        headers=hdr("admin"),
        json={
            "kb_enabled": True,
            "kb_mock_enabled": False,
            "kb_base_url": "http://kb.intranet.local:8099",
            "kb_public_tokens": [
                {"id": "pub-1", "name": "公司制度库", "token": "pub-all-tok", "enabled": True, "access_mode": "all"},
                {
                    "id": "ops-1",
                    "name": "运检定向库",
                    "token": "ops-assigned-tok",
                    "enabled": True,
                    "access_mode": "assigned",
                    "allowed_users": ["bob"],
                },
            ],
        },
    )
    assert r_put.status_code == 200, r_put.text

    # 校验 platform_config 落库 JSON 绝不含明文 Token，全部经 token_cipher 加密
    with mod.engine.connect() as conn:
        raw_cfg = conn.execute(
            text("SELECT value FROM platform_config WHERE key = 'collab_kb_settings'")
        ).scalar()
    assert raw_cfg and "pub-all-tok" not in raw_cfg and "ops-assigned-tok" not in raw_cfg
    parsed_raw = json.loads(raw_cfg)
    assert all(str(t.get("token_cipher") or "").startswith("v1$") for t in parsed_raw["kb_public_tokens"])

    # bob 零配置可见公司公共库 + 运检定向库（source=assigned），carol 仅见公共库
    bob_sps = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("bob")).json()["spaces"]
    carol_sps = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("carol")).json()["spaces"]
    assert {s["space_id"] for s in bob_sps} == {"sp_pub_01", "sp_ops_dept"}
    assert next(s for s in bob_sps if s["space_id"] == "sp_ops_dept")["source"] == "assigned"
    assert {s["space_id"] for s in carol_sps} == {"sp_pub_01"}

    # 2. alice 绑定个人专属 Token，并在个人工坊创建绑定 sp_alice_grid（不绑 sp_alice_private）的数字员工提交上架
    r_utok = tc.post(
        "/services/platform/api/library/kb/tokens",
        headers=hdr("alice"),
        json={"name": "电网规划专库", "token": "alice-personal-tok", "enabled": True},
    )
    assert r_utok.status_code == 200, r_utok.text
    alice_tok_id = r_utok.json()["token"]["id"]

    r_preset = tc.post(
        "/services/platform/api/workshop/presets",
        headers=hdr("alice"),
        json={
            "title": "电网规划专员",
            "description": "负责电网规划制度问答",
            "systemPrompt": "优先检索电网规划专库作答。",
            "kb_space_ids": ["sp_alice_grid"],
            "kb_token_ids": [alice_tok_id],
        },
    )
    assert r_preset.status_code == 200, r_preset.text
    ws_item_id = r_preset.json()["item"]["id"]

    r_pub = tc.post(
        "/services/platform/api/workshop/publish-requests",
        headers=hdr("alice"),
        json={"workshop_item_id": ws_item_id, "target_scope": "assigned", "note": "申请定向共享"},
    )
    assert r_pub.status_code == 200, r_pub.text
    req_id = r_pub.json()["request"]["id"]

    # 3. 管理员审批上架并定向授权给 carol（不给 bob）：
    #    平台自动加密托管 alice 的令牌且最小权限限定仅暴露 bound_space_ids=['sp_alice_grid']！
    r_app = tc.post(
        f"/services/platform/api/admin/publish-requests/{req_id}/approve",
        headers=hdr("admin"),
        json={"visibility_mode": "assigned", "usernames": ["carol"]},
    )
    assert r_app.status_code == 200, r_app.text
    app_data = r_app.json()
    assert len(app_data["promoted_kb_tokens"]) == 1
    assert app_data["promoted_kb_tokens"][0]["bound_space_ids"] == ["sp_alice_grid"]
    assert "alice-personal-tok" not in json.dumps(app_data, ensure_ascii=False)
    preset_catalog_id = app_data["catalog_item"]["item"]

    # carol 无需配置任何个人 Token，即可看到并检索 sp_alice_grid，且绝看不到未绑定的 sp_alice_private！
    carol_sps_after = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("carol")).json()["spaces"]
    assert {s["space_id"] for s in carol_sps_after} == {"sp_pub_01", "sp_alice_grid"}
    assert next(s for s in carol_sps_after if s["space_id"] == "sp_alice_grid")["source"] == "assigned"

    r_carol_search = tc.post(
        "/services/platform/api/library/kb/search",
        headers=hdr("carol"),
        json={"query": "电网规划", "space_ids": ["sp_alice_grid"]},
    )
    assert r_carol_search.status_code == 200
    hits = r_carol_search.json()["hits"]
    assert len(hits) == 1 and "场景共享知识库" in hits[0]["citation"] and hits[0]["scope"] == "assigned"

    # bob 未获该数字员工授权 -> 不可见 sp_alice_grid
    bob_sps_after = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("bob")).json()["spaces"]
    assert "sp_alice_grid" not in {s["space_id"] for s in bob_sps_after}

    # 4. 管理员后续将 bob 加入该数字员工授权（via set_user_grants），托管令牌 ACL 自动双向同步！
    mod.catalog_store.set_user_grants("admin", "bob", [preset_catalog_id], mode="add")
    bob_sps_synced = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("bob")).json()["spaces"]
    assert "sp_alice_grid" in {s["space_id"] for s in bob_sps_synced}

    # 5. 直接调用 CatalogStore.update_acl（如 foundation_http 路径）也必须自动同步托管令牌 ACL，绝无旁路
    mod.catalog_store.update_acl(preset_catalog_id, actor="admin", visibility_mode="assigned", usernames=["carol"])
    bob_sps_revoked = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("bob")).json()["spaces"]
    assert "sp_alice_grid" not in {s["space_id"] for s in bob_sps_revoked}

    # 6. 删除该数字员工时同步清理其上架托管令牌，防止残留越权
    mod.catalog_store.remove_item(preset_catalog_id)
    carol_sps_removed = tc.get("/services/platform/api/library/kb/spaces", headers=hdr("carol")).json()["spaces"]
    assert "sp_alice_grid" not in {s["space_id"] for s in carol_sps_removed}

    # 7. 最小权限护栏：未绑定任何明确空间时绝不允许托管通配个人令牌；仅存在 assigned 令牌时 kb_bearer_token 不得泄漏定向令牌
    from app.kb_bridge import load_collab_kb_settings, promote_user_kb_tokens_for_preset, save_collab_kb_settings

    # 模拟探测不到任何空间（无 base_url 且无 kb_space_ids）
    save_collab_kb_settings(
        mod.engine,
        {
            "kb_base_url": "",
            "kb_public_tokens": [
                {
                    "id": "only-assigned",
                    "name": "仅定向专库",
                    "token": "ops-assigned-tok",
                    "enabled": True,
                    "access_mode": "assigned",
                    "allowed_users": ["bob"],
                }
            ],
        },
        actor="admin",
    )
    cfg_only_assigned = load_collab_kb_settings(mod.engine, mask_secret=False)
    assert cfg_only_assigned["kb_bearer_token"] == ""
    no_wildcard = promote_user_kb_tokens_for_preset(
        mod.engine,
        owner_username="alice",
        kb_space_ids=[],
        explicit_token_ids=[alice_tok_id],
        preset_item="preset-empty-bound",
        preset_title="空空间测试",
        visibility_mode="assigned",
        allowed_users=["carol"],
    )
    assert no_wildcard == []


def test_ptc_guard_and_workbench_v127_static_contracts():
    # 1. Node 实测 ptc-syntax-guard.mjs 全部新增自愈提示规则
    js_probe = """
import assert from 'node:assert/strict';
import {
  PTC_PROMPT_SYNTAX_DISCIPLINE,
  enrichPtcSyntaxErrorMessage,
} from './deploy/instance/ptc-syntax-guard.mjs';

assert.ok(PTC_PROMPT_SYNTAX_DISCIPLINE.includes('await tools.read({ file_path:'));
assert.ok(PTC_PROMPT_SYNTAX_DISCIPLINE.includes('6KB'));

const e1 = enrichPtcSyntaxErrorMessage("Tool 'skill' cannot be invoked: only 'run_code' is callable directly in PTC mode");
assert.ok(e1.includes('[语法修正提示]') && e1.includes('await tools.'));

const e2 = enrichPtcSyntaxErrorMessage('MALFORMED_RESPONSE: Unterminated string in JSON at position 18757');
assert.ok(e2.includes('[语法修正提示]') && e2.includes('6KB'));
console.log('PTC_GUARD_OK');
"""
    res = subprocess.run(
        ["node", "--input-type=module", "-e", js_probe],
        cwd=str(REPO_ROOT),
        check=True,
        capture_output=True,
        text=True,
    )
    assert "PTC_GUARD_OK" in res.stdout

    # 2. 校验 DocumentSurface 单行状态栏 embedded=1 与 .html 安全沙箱预览
    doc_jsx = (REPO_ROOT / "deploy/instance/ui-kit/src/document.jsx").read_text(encoding="utf-8")
    assert "embedded=1" in doc_jsx
    assert 'sandbox="allow-scripts"' in doc_jsx
    assert 'referrerPolicy="no-referrer"' in doc_jsx
    assert "网页预览" in doc_jsx and "查看源码" in doc_jsx

    # 3. 校验单行折叠思考抬头与报错溢出防遮挡
    css_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js").read_text(encoding="utf-8")
    assert "data-dsh-think-has-summary" in css_js
    assert "enhanceThinkingHeaders" in css_js
    assert "_turnErrorMessage" in css_js and "max-height: 120px" in css_js

    # 4. 校验主动图示化引导已写入 presets.mjs 与 start.sh
    presets_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").read_text(encoding="utf-8")
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text(encoding="utf-8")
    assert "主动图示化呈现纪律" in presets_js and "dsh-genui" in presets_js and "mermaid" in presets_js
    assert "主动图示化呈现" in start_sh and "dsh-genui" in start_sh
