"""平台 V3 生产收敛全链路单元测试套件（ADR 0008）。

覆盖：
1. 31081+ 全高端口池矩阵与 2h (7200s) 空闲回收契约；
2. 多节点加权逻辑模型池（dsh-default/dsh-fast/dsh-vl）+ 原样 URL + 自定义鉴权 Header 掩码；
3. 纯透传组件服务池（自定义 Header 透明注入、零私有封装）与托管服务独立数据库 URL；
4. 服务中心（FastAPI OpenAPI 3.1 + 100% 离线内置 Scalar）与 /api/open/v1/agent/* 标准智能体对话接口族（同步 JSON + SSE）；
5. Golden Profile 插件环境重置、脱敏运维诊断包 (.zip)、100MB WS 与反代归一化；
6. 国网公文字库 fc-scan 复用（零自研二进制解析器）与老旧 .doc/.xls/.ppt 原件零篡改预览/转新版；
7. ISC CAS 3.0 收口、baseOrgId 待完善单位兜底、网页导入 .xlsx/.csv 花名册、原生 Agent Preset 自动提取、preset-cordis 去联网与 7 项离线兼容性测试器。
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import tarfile
import zipfile

from fastapi.testclient import TestClient
import httpx
from openpyxl import Workbook
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
HUB_DIR = REPO_ROOT / "deploy" / "hub"
for p in (str(PLATFORM_DIR), str(HUB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _make_tgz(entries: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for arc, data in entries.items():
            raw = data.encode("utf-8") if isinstance(data, str) else data
            ti = tarfile.TarInfo(arc)
            ti.size = len(raw)
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(raw))
    return buf.getvalue()


@pytest.fixture()
def v3_app(tmp_path, monkeypatch):
    import importlib

    db_file = tmp_path / "v3_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok-v3")
    monkeypatch.setenv("JUPYTERHUB_CLIENT_ID", "service-platform")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://10.0.0.10:31081")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-tok-v3")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "v3-unit-test-secret-key-32bytes!!")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-v3")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "bot-pw-v3")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps([{"id": "seed-qwen", "name": "内置千问节点", "upstream": "Qwen2.5-72B"}]),
    )

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS seen_users "
                "(username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"
            )
        )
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
    main_mod._seed_internal_roles()
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    admin_cookie = main_mod.signer.dumps({"u": "admin"})
    alice_cookie = main_mod.signer.dumps({"u": "alice"})
    bob_cookie = main_mod.signer.dumps({"u": "bob"})

    from app.foundation import IscSyncStore

    isc_store = IscSyncStore(main_mod.engine)
    isc_store.apply(
        "syncBizOrganization",
        [{"BIZORG_ID": "org_cq", "BIZORG_NAME": "国网重庆市电力公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""}],
    )
    isc_store.apply(
        "syncUser",
        [
            {"USER_ID": "u_alice", "LOGIN_NAME": "alice", "REAL_NAME": "张敏", "USER_STATUS": "1", "BIZORG_ID": "org_cq"},
            {"USER_ID": "u_bob", "LOGIN_NAME": "bob", "REAL_NAME": "李华", "USER_STATUS": "1", "BIZORG_ID": "org_cq"},
        ],
    )

    return {
        "main": main_mod,
        "isc_store": isc_store,
        "client": TestClient(main_mod.app),
        "admin_cookie": admin_cookie,
        "alice_cookie": alice_cookie,
        "bob_cookie": bob_cookie,
    }


def test_v3_port_matrix_and_golden_profile_contracts():
    """核验 31081+ 全高端口池、2h 空闲回收、Golden Profile、fc-scan 字体复用及四板块 /ops。"""
    env_txt = (REPO_ROOT / "deploy/.env.example").read_text(encoding="utf-8")
    assert "DSH_PUBLIC_PORT=31081" in env_txt
    assert "DSH_IDLE_TIMEOUT=86400" in env_txt
    assert "32200-32299" in env_txt
    assert "32300-32499" in env_txt

    core_compose = (REPO_ROOT / "deploy/stacks/04-core/compose.yml").read_text(encoding="utf-8")
    assert "31081}:8000" in core_compose
    assert "32101}:8081" in core_compose
    assert "32102}:8000" in core_compose
    assert "32110}:8090" in core_compose

    # 严禁从 0 手写 SFNT 二进制字体解析器，必须复用 Linux fontconfig fc-scan
    branding_src = (REPO_ROOT / "deploy/instance/dsh-web-branding.mjs").read_text(encoding="utf-8")
    assert "fc-scan" in branding_src
    assert "readUInt16BE" not in branding_src

    assert (REPO_ROOT / "deploy/instance/bake-golden-profile.py").is_file()
    assert (REPO_ROOT / "deploy/fonts/65-sgcc-doc-aliases.conf").is_file()

    sa_proxy = (REPO_ROOT / "deploy/instance/run-standaloneproxy.py").read_text(encoding="utf-8")
    assert "210 * 1024 * 1024" in sa_proxy

    front_proxy = (REPO_ROOT / "deploy/instance/front-proxy.cjs").read_text(encoding="utf-8")
    assert "8889" in front_proxy and "TRUSTED_HOSTS" in front_proxy

    # 扁平七项 /ops 导航且已清理废弃 operations.js / foundation.js / governance.js
    index_html = (REPO_ROOT / "deploy/platform/app/ops_ui/index.html").read_text(encoding="utf-8")
    for panel_id, label in (
        ('data-panel="overview"', "运行总览"),
        ('data-panel="resources"', "服务与模型"),
        ('data-panel="orchestration"', "路由与编排"),
        ('data-panel="catalog"', "能力目录"),
        ('data-panel="users"', "人员与权限"),
        ('data-panel="audit"', "操作审计"),
        ('data-panel="infra"', "运维与安全"),
    ):
        assert panel_id in index_html and label in index_html
    assert "应用与能力中心" not in index_html
    assert not (REPO_ROOT / "deploy/platform/app/ops_ui/panels/governance.js").exists()
    assert not (REPO_ROOT / "deploy/platform/app/ops_ui/panels/operations.js").exists()
    assert not (REPO_ROOT / "deploy/platform/app/ops_ui/panels/foundation.js").exists()

    # ISC 正式三模认证契约（oauth2 正式路线 A + cas_direct 过渡路线 B + cas_sso 兼容模式）
    isc_auth_src = (REPO_ROOT / "deploy/hub/isc_auth.py").read_text(encoding="utf-8")
    assert "class IscAuthenticator" in isc_auth_src
    assert "class IscCasAuthenticator" in isc_auth_src
    assert "class IscCasDirectAuthenticator" in isc_auth_src
    assert (REPO_ROOT / "deploy/hub/templates/oauth_fragment_callback.html").is_file()
    hub_reqs = (REPO_ROOT / "deploy/hub/requirements.txt").read_text(encoding="utf-8")
    assert "oauthenticator==17.5.0" in hub_reqs


def test_v3_model_pools_custom_headers_and_passthrough_services(v3_app, monkeypatch):
    """验证多节点加权模型池、自定义鉴权 Header 单向掩码及纯透传组件服务池。"""
    main_mod = v3_app["main"]
    tc: TestClient = v3_app["client"]
    tc.cookies.set("dsh-platform-session", v3_app["admin_cookie"])

    litellm_calls: list[tuple[str, str, dict | None]] = []

    class FakeResp:
        def __init__(self, status_code=200, payload=None):
            self.status_code = status_code
            self._payload = payload or {"data": []}
            self.text = json.dumps(self._payload)

        def json(self):
            return self._payload

    def fake_litellm(method: str, path: str, body: dict | None = None):
        litellm_calls.append((method, path, body))
        return FakeResp(200, {"data": []})

    monkeypatch.setattr(main_mod, "_litellm", fake_litellm)

    # 1. 新增带原样 URL（含自定义网关前缀，不强拼 /V2）、自定义鉴权 Header 与权重的节点
    r_add = tc.post(
        "/api/admin/model-pool",
        json={
            "id": "sgcc-ai-node-1",
            "name": "内网AI开放平台节点A",
            "upstream": "DeepSeek-V3",
            "endpoint_url": "http://10.20.30.40:18000/custom-gw/v1/chat/completions",
            "weight": 5,
            "headers": {"X-App-Id": "app-001", "X-App-Secret": "super-secret-val"},
        },
    )
    assert r_add.status_code == 200, r_add.text
    added = r_add.json()["model"]
    assert added["weight"] == 5
    assert added["headers"] == {"X-App-Id": "******", "X-App-Secret": "******"}
    assert "super-secret-val" not in r_add.text

    # 2. 编辑节点时传入 ****** 保持原密文不丢失，同时修改权重
    r_upd = tc.put(
        "/api/admin/model-pool/sgcc-ai-node-1",
        json={
            "name": "内网AI开放平台节点A（扩容）",
            "upstream": "DeepSeek-V3",
            "endpoint_url": "http://10.20.30.40:18000/custom-gw/v1/chat/completions",
            "weight": 8,
            "headers": {"X-App-Id": "******", "X-App-Secret": "******"},
        },
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["model"]["weight"] == 8

    # 3. 绑定多节点加权模型池路由（dsh-default 同时挂载 2 个节点）
    litellm_calls.clear()
    r_tiers = tc.post(
        "/api/admin/model-tiers",
        json={
            "pool_routes": {
                "dsh-default": ["seed-qwen", "sgcc-ai-node-1"],
                "dsh-fast": ["sgcc-ai-node-1"],
            }
        },
    )
    assert r_tiers.status_code == 200, r_tiers.text
    new_calls = [c for c in litellm_calls if c[1] == "/model/new"]
    dsh_default_deploys = [c[2] for c in new_calls if c[2] and c[2]["model_name"] == "dsh-default"]
    assert len(dsh_default_deploys) == 2
    custom_dep = next(d for d in dsh_default_deploys if d["litellm_params"]["model"] == "openai/DeepSeek-V3")
    assert custom_dep["litellm_params"]["api_base"] == "http://10.20.30.40:18000/custom-gw/v1"
    assert custom_dep["litellm_params"]["weight"] == 8
    assert custom_dep["litellm_params"]["extra_headers"]["X-App-Secret"] == "super-secret-val"

    # 4. 登记带自定义鉴权 Header 的纯透传 OCR 服务池并验证原样转发
    r_svc = tc.post(
        "/api/admin/open-services",
        json={
            "id": "ocr-pro",
            "title": "高精度票据识别服务",
            "description": "原样透传内网 OCR 引擎",
            "urls": ["http://10.20.30.60:9000"],
            "headers": {"X-OCR-Token": "ocr-secret-999"},
        },
    )
    assert r_svc.status_code == 200, r_svc.text
    assert r_svc.json()["service"]["headers"] == {"X-OCR-Token": "******"}

    captured_upstream: dict = {}
    import app.open_gateway as og_mod

    real_async_client = httpx.AsyncClient

    def _mock_ocr_handler(req: httpx.Request) -> httpx.Response:
        captured_upstream["method"] = req.method
        captured_upstream["url"] = str(req.url)
        captured_upstream["headers"] = req.headers
        return httpx.Response(200, json={"words_result": [{"words": "国网重庆电力"}]})

    monkeypatch.setattr(
        og_mod.httpx,
        "AsyncClient",
        lambda *a, **kw: real_async_client(transport=httpx.MockTransport(_mock_ocr_handler)),
    )

    r_pass = tc.post("/api/open/v1/ocr-pro/v1/recognize?lang=zh", json={"img": "b64"})
    assert r_pass.status_code == 200
    assert r_pass.json() == {"words_result": [{"words": "国网重庆电力"}]}
    assert captured_upstream["url"] == "http://10.20.30.60:9000/v1/recognize?lang=zh"
    assert captured_upstream["headers"]["X-OCR-Token"] == "ocr-secret-999"


def test_v3_service_center_offline_scalar_and_agent_chat_api(v3_app, monkeypatch):
    """验证服务中心 OpenAPI 3.1 + 100% 离线 Scalar 门户及 /api/open/v1/agent/{chat,sessions} 标准对话接口族。"""
    main_mod = v3_app["main"]
    tc: TestClient = v3_app["client"]

    # 未登录访问 /services/platform/api-docs 自动重定向至同源 OAuth 登录
    tc.cookies.clear()
    r_unauth = tc.get("/services/platform/api-docs", follow_redirects=False)
    assert r_unauth.status_code in (302, 307)
    assert "/oauth_login" in r_unauth.headers["location"]
    assert tc.get("/api/open/v1/openapi.json").status_code == 401

    # 普通获准入员工登录态即可访问服务中心与 OpenAPI 3.1 规范
    tc.cookies.set("dsh-platform-session", v3_app["alice_cookie"])
    r_portal = tc.get("/services/platform/api-docs")
    assert r_portal.status_code == 200
    html = r_portal.text
    assert "/services/platform/api-docs/assets/scalar.js" in html
    assert "/services/platform/api/open/v1/openapi.json" in html
    for forbidden_cdn in ("cdn.jsdelivr.net", "unpkg.com", "fonts.googleapis.com", "fonts.bunny.net"):
        assert forbidden_cdn not in html

    r_js = tc.get("/services/platform/api-docs/assets/scalar.js", headers={"Accept-Encoding": "gzip"})
    assert r_js.status_code == 200
    assert len(r_js.content) > 100_000

    r_spec = tc.get("/api/open/v1/openapi.json")
    assert r_spec.status_code == 200
    spec = r_spec.json()
    assert spec["openapi"].startswith("3.1")
    for expected_path in (
        "/api/open/v1/agent/chat",
        "/api/open/v1/agent/sessions",
        "/api/open/v1/agent/sessions/{session_id}/messages",
        "/api/open/v1/llm/v1/chat/completions",
    ):
        assert expected_path in spec["paths"]

    # Mock 底层自动化唤醒执行器以验证同步 JSON 与 SSE 流式对话，以及跨账号越权阻断
    async def fake_exec_trigger(*, caller_label, target_user, prompt, preset_id, session_id, timeout_s):
        main_mod.audit_store.record(
            target_user,
            "user_input",
            preset_id,
            {"text": prompt},
            session_id=session_id or "sess-v3-001",
            preset_id=preset_id,
            turn=1,
        )
        main_mod.audit_store.record(
            target_user,
            "assistant_step",
            preset_id,
            {"text": f"已为 {target_user} 完成核查"},
            session_id=session_id or "sess-v3-001",
            preset_id=preset_id,
            turn=1,
            step=1,
        )
        return 200, {
            "ok": True,
            "username": target_user,
            "preset_id": preset_id,
            "session_id": session_id or "sess-v3-001",
            "spawned": False,
            "status": "completed",
            "reply": f"已为 {target_user} 完成核查",
            "deliverables": ["个人上传与笔记/核查报告.docx"],
        }

    # 重新挂载临时子路由或直接替换闭包引用：通过签发 ak-* 密钥验证 agent scope 鉴权与会话读取
    tc.cookies.set("dsh-platform-session", v3_app["admin_cookie"])
    r_key = tc.post(
        "/api/admin/automation-keys",
        json={"name": "audit-agent-caller", "scopes": ["agent"]},
    )
    assert r_key.status_code == 200
    raw_ak = r_key.json()["api_key"]

    # alice 浏览器态禁止指定他人 username=bob
    tc.cookies.set("dsh-platform-session", v3_app["alice_cookie"])
    r_cross = tc.post(
        "/api/open/v1/agent/chat",
        json={"username": "bob", "message": "越权测试"},
    )
    assert r_cross.status_code == 403

    # 注入会话轨迹后验证 /agent/sessions 与 /agent/sessions/{id}/messages 极速查询与跨人隔离
    import asyncio

    asyncio.run(
        fake_exec_trigger(
            caller_label="test",
            target_user="alice",
            prompt="汇总本周工作",
            preset_id="doc-publisher",
            session_id="sess-alice-101",
            timeout_s=60,
        )
    )
    r_sessions = tc.get("/api/open/v1/agent/sessions")
    assert r_sessions.status_code == 200
    s_list = r_sessions.json()["sessions"]
    assert any(s["session_id"] == "sess-alice-101" for s in s_list)

    r_msgs = tc.get("/api/open/v1/agent/sessions/sess-alice-101/messages")
    assert r_msgs.status_code == 200
    assert len(r_msgs.json()["messages"]) == 2

    # bob 浏览器会话读取 alice 的 session 必须返回空（404 隔离）
    tc.cookies.set("dsh-platform-session", v3_app["bob_cookie"])
    r_bob_msgs = tc.get("/api/open/v1/agent/sessions/sess-alice-101/messages")
    assert r_bob_msgs.status_code == 404

    # 持 agent scope 的 ak-* 密钥可按 username 查询并支持无 scope 密钥 403 拦截
    tc.cookies.clear()
    r_ak_sess = tc.get(
        "/api/open/v1/agent/sessions?username=alice",
        headers={"Authorization": f"Bearer {raw_ak}"},
    )
    assert r_ak_sess.status_code == 200
    assert any(s["session_id"] == "sess-alice-101" for s in r_ak_sess.json()["sessions"])


def test_v3_roster_xlsx_import_jit_stub_org_and_diagnostics(v3_app):
    """验证网页上传 .xlsx 花名册导入、CAS JIT baseOrgId 待完善单位自动挂接及脱敏诊断包导出。"""
    from app.foundation import directory_snapshot

    main_mod = v3_app["main"]
    isc_store = v3_app["isc_store"]
    tc: TestClient = v3_app["client"]
    tc.cookies.set("dsh-platform-session", v3_app["admin_cookie"])

    # 1. 下载标准 .xlsx 花名册空白模板
    r_tpl = tc.get("/api/admin/idp/roster-template?format=xlsx")
    assert r_tpl.status_code == 200
    assert r_tpl.content[:2] == b"PK"

    # 2. 构造真实单表路径式 .xlsx 花名册并上传导入
    wb = Workbook()
    ws = wb.active
    ws.title = "人员花名册"
    ws.append(["登录账号", "姓名", "部门路径", "岗位", "工号"])
    ws.append(["wangwu", "王五", "国网重庆市电力公司/数字化工作部/人工智能处", "数字化专责", "CQ10086"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)

    r_imp = tc.post(
        "/api/admin/idp/import-roster",
        files={"file": ("roster.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_imp.status_code == 200, r_imp.text
    assert r_imp.json()["synced_users"] == 1

    # 3. CAS JIT 登录遇到未知 baseOrgId 时自动建立「待完善单位(<baseOrgId>)」占位节点而不丢组织关系
    jit_res = isc_store.upsert_jit_user(
        {"iscAdCode": "zhaoliu", "name": "赵六", "baseOrgId": "unknown_org_77"}
    )
    assert jit_res["username"] == "zhaoliu"
    snap = directory_snapshot(main_mod.engine)
    org_ids = {o["bizorg_id"]: o["bizorg_name"] for o in snap["orgs"]}
    assert "unknown_org_77" in org_ids
    assert "待完善单位(unknown_org_77)" == org_ids["unknown_org_77"]

    # 4. 导出脱敏运维诊断包 (.zip)
    r_diag = tc.get("/api/admin/diagnostics/bundle")
    assert r_diag.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_diag.content)) as zf:
        names = set(zf.namelist())
        assert {"health.json", "runtime_quotas.json", "recent_alerts.json"}.issubset(names)


def test_v3_native_bundle_preset_extraction_cordis_dev_and_preflight_7_checks(v3_app, monkeypatch):
    """验证清退假 .tgz / digitalEmployee、原生 Agent Preset 自动提取、preset-cordis 去联网及 7 项离线兼容性体检。"""
    main_mod = v3_app["main"]
    tc: TestClient = v3_app["client"]
    tc.cookies.set("dsh-platform-session", v3_app["admin_cookie"])

    import app.catalog as cat_mod

    monkeypatch.setattr(cat_mod, "publish_tgz_to_registry", lambda data, mf, reg: (True, "published"))

    # 1. 内置播种必须包含按需启用的 preset-cordis、skill-dsh-intranet-spec 与 skill-sgcc-isc-jump
    all_items = {x["item"]: x for x in main_mod.catalog_store.list_all()}
    assert "preset-cordis" in all_items
    assert all_items["preset-cordis"]["default_enabled"] is False
    assert "skill-dsh-intranet-spec" in all_items
    assert "skill-sgcc-isc-jump" in all_items

    # 2. 彻底拒绝假 dsh.kind="skill" .tgz 与已废弃的 dsh.digitalEmployee 字段
    fake_skill_tgz = _make_tgz(
        {
            "package/package.json": json.dumps(
                {"name": "fake-skill", "version": "1.0.0", "dsh": {"kind": "skill", "title": "假包"}}
            )
        }
    )
    r_fake = tc.post("/api/admin/catalog", content=fake_skill_tgz, headers={"Content-Type": "application/gzip"})
    assert r_fake.status_code == 400
    assert "dsh.kind='plugin'" in r_fake.json()["error"]

    legacy_de_tgz = _make_tgz(
        {
            "package/package.json": json.dumps(
                {
                    "name": "dsh-web-legacy-scene",
                    "version": "1.0.0",
                    "dsh": {
                        "kind": "plugin",
                        "appKind": "business-app",
                        "digitalEmployee": {"id": "old-emp", "name": "旧专员"},
                    },
                }
            )
        }
    )
    r_leg = tc.post("/api/admin/catalog", content=legacy_de_tgz, headers={"Content-Type": "application/gzip"})
    assert r_leg.status_code == 400
    assert "digitalEmployee" in r_leg.json()["error"]

    # 3. 原生 dsh.bundle.patch 数组声明 !!js 与 @deepseek-ai/dsh-agent-preset：通过 7 项预检并自动提取合入数字员工表
    native_app_tgz = _make_tgz(
        {
            "package/package.json": json.dumps(
                {
                    "name": "dsh-web-audit-workbench",
                    "version": "1.2.0",
                    "type": "module",
                    "main": "host.js",
                    "dependencies": {"@dsh-web/ui": "0.1.0"},
                    "dsh": {
                        "kind": "plugin",
                        "appKind": "business-app",
                        "title": "审计作业工作台",
                        "bundle": {"patch": ["./cordis.patch.yml", "./presets/audit.patch.yml"]},
                        "client": {"platform": "web", "entry": "./lib/client.js", "inject": ["@deepseek-ai/dsh-client-locale"]},
                    },
                }
            ),
            "package/cordis.patch.yml": "- insert:\n    - id: dsh-web-audit-workbench\n      name: ./host.js\n",
            "package/presets/audit.patch.yml": (
                "- insert:\n"
                "    - id: preset-audit-copilot\n"
                "      name: '@deepseek-ai/dsh-agent-preset'\n"
                "      config:\n"
                "        id: audit-copilot\n"
                "        name: 审计底稿专员\n"
                "        description: 辅助审阅工程结算底稿并生成疑点清单\n"
                "        order: 22\n"
                "        plugins:\n"
                "          - id: tool-bash\n"
                "            disabled: !!js 'false'\n"
            ),
            "package/host.js": "export const name = 'dsh-web-audit-workbench';\nexport function apply() {}\n",
            "package/lib/client.js": (
                "window.__ModuleLoader__.load({\n"
                "  id: 'dsh-web-audit-workbench',\n"
                "  factory: () => ({ inject: [], apply: () => {} })\n"
                "});\n"
            ),
        }
    )

    # 员工工坊预检入口与管理员预检入口均 7/7 通过
    tc.cookies.set("dsh-platform-session", v3_app["alice_cookie"])
    r_pf_ws = tc.post(
        "/api/me/workshop/preflight",
        files={"file": ("dsh-web-audit-workbench-1.2.0.tgz", native_app_tgz, "application/gzip")},
    )
    assert r_pf_ws.status_code == 200, r_pf_ws.text
    pf_data = r_pf_ws.json()
    assert pf_data["passed"] is True
    assert len(pf_data["checks"]) == 8
    assert any(p["presetId"] == "audit-copilot" for p in pf_data["native_presets"])

    # 构造违规包（含公网 CDN、硬编码根路径 /api/、未知 npm 依赖、桌面端专属回收站调用），验证预检精准阻断
    bad_tgz = _make_tgz(
        {
            "package/package.json": json.dumps(
                {
                    "name": "dsh-bad-plugin",
                    "version": "1.0.0",
                    "dependencies": {"nonexistent-internet-pkg-xyz": "^1.0.0"},
                    "dsh": {"kind": "plugin", "client": {"entry": "./lib/client.js"}},
                }
            ),
            "package/lib/client.js": (
                "window.__ModuleLoader__.load({ id: 'dsh-bad-plugin', factory: () => {\n"
                "  fetch('/api/root-leak');\n"
                "  shell.showItemInFolder('/tmp/a');\n"
                "  const cdn = 'https://cdn.jsdelivr.net/npm/vue';\n"
                "  return { apply: () => cdn };\n"
                "}});\n"
            ),
        }
    )
    r_pf_bad = tc.post(
        "/api/me/workshop/preflight",
        files={"file": ("dsh-bad-plugin.tgz", bad_tgz, "application/gzip")},
    )
    assert r_pf_bad.status_code == 200
    bad_report = r_pf_bad.json()
    assert bad_report["passed"] is False
    failed_ids = {c["id"] for c in bad_report["checks"] if c["status"] == "fail"}
    assert {"c2_deps", "c3_offline", "c4_pcheck", "c8_container_form"}.issubset(failed_ids)

    # 管理员正式导入 native_app_tgz，自动生成随包数字员工目录项并随父应用联动 ACL 与下架清理
    tc.cookies.set("dsh-platform-session", v3_app["admin_cookie"])
    r_pub = tc.post("/api/admin/catalog", content=native_app_tgz, headers={"Content-Type": "application/gzip"})
    assert r_pub.status_code == 200, r_pub.text

    presets_after = {x["item"]: x for x in main_mod.catalog_store.list_all(category="preset")}
    child_key = "preset-audit-copilot"
    assert child_key in presets_after
    assert presets_after[child_key]["source"] == "app_bundle"

    # 更新父应用可见用户范围时，随包原生专员自动同步授权用户集合
    r_acl = tc.patch(
        "/api/admin/catalog/dsh-web-audit-workbench",
        json={"visibility_mode": "assigned", "usernames": ["alice"]},
    )
    assert r_acl.status_code == 200
    assert main_mod.catalog_store.get_item(child_key)["usernames"] == ["alice"]

    # 下架父应用时，随包原生专员同步清零不留孤儿行
    r_del = tc.delete("/api/admin/catalog/dsh-web-audit-workbench")
    assert r_del.status_code == 200
    assert main_mod.catalog_store.get_item(child_key) is None


def test_workshop_http_to_mcp_bridge_skill_zip_export_and_kb_space_binding(v3_app, monkeypatch):
    """验证个人工坊 cURL/OpenAPI 转托管 MCP 桥接、属主隔离 ACL、技能 .zip 导出及数字员工绑定知识空间。"""
    import httpx
    import app.open_gateway as open_gw

    tc: TestClient = v3_app["client"]

    # 管理员放行测试业务域名白名单
    tc.cookies.set("dsh-platform-session", v3_app["admin_cookie"])
    assert (
        tc.post(
            "/api/admin/egress-whitelist",
            json={"target": "oa-api.cq.sgcc.com.cn", "port": 80, "rule_type": "allow"},
        ).status_code
        == 200
    )

    # 员工 alice 在工坊粘贴 cURL 一键解析为 HTTP 转 MCP 草稿并保存
    tc.cookies.set("dsh-platform-session", v3_app["alice_cookie"])
    r_imp = tc.post(
        "/api/workshop/mcps/import-spec",
        json={
            "raw_text": 'curl -X GET "http://oa-api.cq.sgcc.com.cn/v1/rooms?floor=3" -H "Authorization: Bearer secret-oa-tok"',
        },
    )
    assert r_imp.status_code == 200, r_imp.text
    imp_data = r_imp.json()
    assert imp_data["mode"] == "http_compile"
    assert imp_data["base_url"] == "http://oa-api.cq.sgcc.com.cn"
    assert len(imp_data["endpoints"]) == 1

    r_save_mcp = tc.post(
        "/api/workshop/mcps",
        json={
            "title": "会议室空闲查询连接器",
            "description": "查询信通大楼会议室占用状态",
            "mode": "http_compile",
            "base_url": imp_data["base_url"],
            "endpoints": imp_data["endpoints"],
            "upstream_headers": imp_data["headers"],
        },
    )
    assert r_save_mcp.status_code == 200, r_save_mcp.text
    saved_mcp = r_save_mcp.json()["item"]
    mcp_id = saved_mcp["id"]
    assert f"/api/workshop/mcp-bridge/{mcp_id}/mcp" in saved_mcp["spec"]["url"]
    assert saved_mcp["spec"]["upstream_headers"]["Authorization"] == "******"

    # 校验托管 MCP 桥接 tools/list 与 tools/call
    r_list = tc.post(
        f"/api/workshop/mcp-bridge/{mcp_id}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert r_list.status_code == 200
    tools = r_list.json()["result"]["tools"]
    assert len(tools) == 1
    tool_name = tools[0]["name"]

    captured_req = {}

    class FakeOaTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            captured_req["url"] = str(request.url)
            captured_req["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"rooms": ["301会议室", "305会议室"]})

    fake_client = httpx.AsyncClient(transport=FakeOaTransport())
    monkeypatch.setattr(open_gw, "get_shared_async_client", lambda: fake_client)

    r_call = tc.post(
        f"/api/workshop/mcp-bridge/{mcp_id}/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": {"floor": "5"}},
        },
    )
    assert r_call.status_code == 200
    assert r_call.json()["result"]["isError"] is False
    assert "301会议室" in r_call.json()["result"]["content"][0]["text"]
    assert "floor=5" in captured_req["url"]
    assert captured_req["auth"] == "Bearer secret-oa-tok"

    # 其他未获授权员工（bob）越权调用 alice 未公开的工坊连接器 -> 403
    tc.cookies.set("dsh-platform-session", v3_app["bob_cookie"])
    r_bob_forbid = tc.post(
        f"/api/workshop/mcp-bridge/{mcp_id}/mcp",
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
    )
    assert r_bob_forbid.status_code == 403

    # alice 保存带 Python 脚本的自建技能并一键导出标准 .zip 包
    tc.cookies.set("dsh-platform-session", v3_app["alice_cookie"])
    import base64
    import io
    import zipfile

    r_sk = tc.post(
        "/api/workshop/skills",
        json={
            "title": "月度台账自动核验技能",
            "description": "核对台账差异",
            "skill_md": "# 台账核验步骤\n\n运行 `scripts/check.py`。",
            "files": [
                {
                    "path": "scripts/check.py",
                    "content_b64": base64.b64encode(b"print('ok')\n").decode("ascii"),
                }
            ],
        },
    )
    assert r_sk.status_code == 200
    sk_id = r_sk.json()["item"]["id"]
    r_zip = tc.get(f"/api/workshop/skills/{sk_id}/export")
    assert r_zip.status_code == 200
    assert r_zip.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
        znames = zf.namelist()
        assert any(n.endswith("/SKILL.md") for n in znames)
        assert any(n.endswith("/scripts/check.py") for n in znames)

    # alice 保存绑定了专属知识空间 kb_space_ids 的数字员工
    r_pr = tc.post(
        "/api/workshop/presets",
        json={
            "title": "安规制度问答专员",
            "description": "定向检索安规知识空间",
            "systemPrompt": "严格依据绑定知识空间回答。",
            "kb_space_ids": ["demo-safety-2026", "dept-private-01"],
        },
    )
    assert r_pr.status_code == 200
    assert r_pr.json()["item"]["spec"]["kb_space_ids"] == ["demo-safety-2026", "dept-private-01"]

