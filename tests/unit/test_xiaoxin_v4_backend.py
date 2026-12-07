"""「渝电小信」v4 后端、开放网关、OFD 文档引擎、用户极简授权、统计工单与内网 TLS 单元测试。"""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types
import zipfile

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
import httpx
import openpyxl
from PIL import Image
from pypdf import PdfReader
import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, text

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _set_main_env(monkeypatch, db_url: str) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "v4-svc-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "v4-session-secret-key-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "v4-hub-api-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")


@pytest.fixture()
def v4_platform(monkeypatch, tmp_path):
    db_file = tmp_path / "v4_platform.db"
    media_dir = tmp_path / "catalog-media"
    tls_dir = tmp_path / "tls" / "certs"
    media_dir.mkdir(parents=True, exist_ok=True)
    tls_dir.mkdir(parents=True, exist_ok=True)
    ca_file = tls_dir / "yudian-xiaoxin-root-ca.crt"
    ca_file.write_text(
        "-----BEGIN CERTIFICATE-----\nFAKECA\n-----END CERTIFICATE-----\n",
        encoding="utf-8",
    )

    _set_main_env(monkeypatch, f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_CATALOG_MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("DSH_TLS_CA_FILE", str(ca_file))
    monkeypatch.setenv("DSH_DOC_SERVICE_URLS", "http://doc-service:8090")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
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
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY,"
                " source TEXT, last_seen TEXT)"
            )
        )

    from app.foundation import IscSyncStore, RoleStore

    IscSyncStore(main_mod.engine).apply(
        "syncUser",
        [
            {
                "USER_ID": "u_admin",
                "LOGIN_NAME": "admin",
                "REAL_NAME": "系统管理员",
                "USER_STATUS": "1",
                "EMPLOY_NO": "A001",
                "RAW_COMPANY": "国网重庆信通公司",
            },
            {
                "USER_ID": "u_zs",
                "LOGIN_NAME": "zhangsan",
                "REAL_NAME": "张三",
                "USER_STATUS": "1",
                "EMPLOY_NO": "E101",
            },
            {
                "USER_ID": "u_ls",
                "LOGIN_NAME": "lisi",
                "REAL_NAME": "李四",
                "USER_STATUS": "1",
                "EMPLOY_NO": "E102",
            },
        ],
    )
    main_mod._seed_internal_roles()
    RoleStore(main_mod.engine).grant("admin", "platform-admin")

    hub_deleted: list[str] = []
    monkeypatch.setattr(
        main_mod,
        "_hub_get",
        lambda path: types.SimpleNamespace(
            status_code=200,
            json=lambda: [{"name": "zhangsan", "servers": {"": {"ready": True}}}] if path == "/users" else [],
        ),
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_delete",
        lambda path: (hub_deleted.append(path), types.SimpleNamespace(status_code=204, text=""))[1],
    )
    real_httpx_get = httpx.get

    def _fake_httpx_get(url, *args, **kwargs):
        if str(url).endswith("/hub/api/user"):
            auth_h = (kwargs.get("headers") or {}).get("Authorization", "")
            tok = auth_h.split(" ", 1)[1] if " " in auth_h else ""
            uname = {"tok-zhangsan": "zhangsan", "tok-lisi": "lisi", "tok-admin": "admin"}.get(tok)
            if uname:
                return httpx.Response(200, json={"name": uname})
            return httpx.Response(401, json={"error": "invalid"})
        return real_httpx_get(url, *args, **kwargs)

    monkeypatch.setattr(httpx, "get", _fake_httpx_get)

    try:
        with TestClient(main_mod.app, raise_server_exceptions=True) as tc:
            yield {
                "main": main_mod,
                "client": tc,
                "hub_deleted": hub_deleted,
                "media_dir": media_dir,
                "tls_dir": tls_dir,
                "cookies": {
                    "admin": main_mod.signer.dumps({"u": "admin"}),
                    "zhangsan": main_mod.signer.dumps({"u": "zhangsan"}),
                    "lisi": main_mod.signer.dumps({"u": "lisi"}),
                },
            }
    finally:
        main_mod.engine.dispose()


def _ck(val: str) -> dict[str, str]:
    return {"Cookie": f"dsh-platform-session={val}"}


@pytest.mark.unit
def test_alembic_0033_roundtrip_gaussdb_engine_and_exclude_media(monkeypatch, tmp_path):
    """验证 0033 迁移 upgrade -> downgrade(0032) -> upgrade(head) 闭环、GaussDB 连接池兼容与 --exclude-media。"""
    db_url = f"sqlite:///{(tmp_path / 'mig0033.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(PLATFORM_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(PLATFORM_DIR / "alembic"))

    command.upgrade(cfg, "head")
    eng = create_engine(db_url)
    try:
        with eng.connect() as conn:
            assert MigrationContext.configure(conn).get_current_revision() == "0033"
        insp = sa.inspect(eng)
        new_tables = {
            "user_capability_grants",
            "platform_user_access",
            "open_service_categories",
            "usage_daily",
            "feedback_tickets",
            "agent_async_jobs",
        }
        assert new_tables.issubset(set(insp.get_table_names()))
        cat_cols = {c["name"] for c in insp.get_columns("catalog_items")}
        assert {
            "demo_video_url",
            "manual_url",
            "screenshots_json",
            "owner_dept",
            "owner_contact",
            "featured",
            "ptc_enabled",
        }.issubset(cat_cols)
        ak_cols = {c["name"] for c in insp.get_columns("automation_keys")}
        assert "subjects_json" in ak_cols
        al_indexes = {ix["name"] for ix in insp.get_indexes("action_log")}
        assert {"ix_action_log_action_at", "ix_action_log_actor_at"}.issubset(al_indexes)
    finally:
        eng.dispose()

    # 回退至 0032 后再重升至 head(0033)
    command.downgrade(cfg, "0032")
    eng2 = create_engine(db_url)
    try:
        with eng2.connect() as conn:
            assert MigrationContext.configure(conn).get_current_revision() == "0032"
        insp2 = sa.inspect(eng2)
        assert new_tables.isdisjoint(set(insp2.get_table_names()))
    finally:
        eng2.dispose()

    command.upgrade(cfg, "head")
    eng3 = create_engine(db_url)
    try:
        with eng3.connect() as conn:
            assert MigrationContext.configure(conn).get_current_revision() == "0033"
    finally:
        eng3.dispose()

    # 验证 GaussDB 方言兼容参数（省略不支持的 idle_in_transaction_session_timeout）
    _set_main_env(monkeypatch, db_url)
    import app.main as main_mod

    captured_ce: dict = {}
    monkeypatch.setenv("DSH_DB_DIALECT_COMPAT", "gaussdb")
    monkeypatch.setenv("DSH_DB_POOL_SIZE", "24")
    monkeypatch.setenv("DSH_DB_MAX_OVERFLOW", "36")
    monkeypatch.setattr(
        main_mod,
        "create_engine",
        lambda url, **kw: (captured_ce.update({"url": url, "kw": kw}), "fake-eng")[1],
    )
    res_eng = main_mod._build_db_engine("postgresql+psycopg://u:p@gaussdb:8000/dsh")
    assert res_eng == "fake-eng"
    assert captured_ce["kw"]["pool_size"] == 24
    assert captured_ce["kw"]["max_overflow"] == 36
    assert captured_ce["kw"]["pool_recycle"] == 1800
    assert "options" not in captured_ce["kw"].get("connect_args", {})

    # 验证 migration-tool.py 纳管 dsh-catalog-media 与 --exclude-media 参数
    mig = _load_mod("mig_v4_test", REPO_ROOT / "deploy" / "migration-tool.py")
    assert "dsh-catalog-media" in mig.INFRA_LOGICAL_VOLUMES
    parser = mig.build_parser()
    parsed = parser.parse_args(["export", "--output", "out.tar.gz", "--exclude-media"])
    assert parsed.exclude_media is True


@pytest.mark.unit
def test_user_centric_acl_excel_import_and_0ms_cache_eviction(v4_platform):
    """验证以用户为中心极简授权（零假 orgs 派生）、双 Sheet Excel 模板与批量导入、0ms 令牌/档案缓存驱逐。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])
    zs_tok_h = {"Authorization": "token tok-zhangsan"}

    # 上架一个 assigned 专属业务应用
    main_mod.catalog_store.upsert_item(
        "admin",
        item="dsh-web-supervision",
        category="app",
        kind="plugin",
        title="智能督办",
        version="1.0.0",
        visibility_mode="assigned",
        usernames=[],
        default_enabled=True,
        spec={"version": "1.0.0", "appKind": "business-app"},
    )

    # 预热 zhangsan 的 token 缓存与 brief 缓存
    assert tc.get("/services/platform/api/whoami", headers=zs_tok_h).status_code == 200
    assert len(main_mod._TOKEN_USER_CACHE) >= 1
    assert "zhangsan" in main_mod._USER_BRIEF_CACHE

    # 1. 下载 Excel 赋权模板：验证双 Sheet 结构与实时能力字典
    r_tpl = tc.get("/services/platform/api/admin/users/import-template.xlsx", headers=adm_h)
    assert r_tpl.status_code == 200
    wb_tpl = openpyxl.load_workbook(io.BytesIO(r_tpl.content))
    assert len(wb_tpl.sheetnames) == 2
    ws1 = wb_tpl[wb_tpl.sheetnames[0]]
    headers_row = [ws1.cell(1, c).value for c in range(1, 8)]
    assert "登录账号" in str(headers_row[0])
    assert "允许登录平台" in str(headers_row[5])
    assert "授权能力ID清单" in str(headers_row[6])
    ws2 = wb_tpl[wb_tpl.sheetnames[1]]
    dict_ids = {ws2.cell(r, 1).value for r in range(2, ws2.max_row + 1)}
    assert "dsh-web-supervision" in dict_ids

    # 2. 上传填写后的 Excel（含合法新老员工 + 1 行未知能力 ID 校验明细，且绝不自动派生假 isc_bizorgs！）
    wb_in = openpyxl.Workbook()
    ws_in = wb_in.active
    ws_in.title = "用户与权限导入"
    ws_in.append(["登录账号", "姓名", "所属单位", "所属部门", "岗位", "允许登录平台(是/否)", "授权能力ID清单"])
    ws_in.append(["zhangsan", "张三", "国网重庆信通公司", "数字化部", "专责", "否", ""])
    ws_in.append(["wangwu", "王五", "市区供电公司", "运检部", "班长", "是", "dsh-web-supervision, skill-platform-help"])
    ws_in.append(["bad user!", "非法号", "", "", "", "是", ""])
    xbuf = io.BytesIO()
    wb_in.save(xbuf)

    r_imp = tc.post(
        "/services/platform/api/admin/users/import-excel",
        headers=adm_h,
        files={"file": ("perm.xlsx", xbuf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_imp.status_code == 200, r_imp.text
    imp_data = r_imp.json()
    assert imp_data["imported_count"] == 2
    assert len(imp_data["errors"]) == 1
    assert imp_data["errors"][0]["row"] == 4

    # 核验绝未向 isc_bizorgs 自动派生任何虚构组织行
    with main_mod.engine.connect() as conn:
        org_cnt = conn.execute(text("SELECT COUNT(*) FROM isc_bizorgs")).scalar_one()
    assert org_cnt == 0

    # 切换到 deny_until_granted 模式：zhangsan 在 Excel 中被设为「否」，且缓存已 0ms 驱逐，立即返回 403！
    tc.put(
        "/services/platform/api/admin/access-policy",
        headers=adm_h,
        json={"mode": "scoped", "default_new_user_policy": "deny_until_granted", "usernames": ["wangwu"]},
    )
    assert tc.get("/services/platform/api/whoami", headers=zs_tok_h).status_code == 403

    # wangwu 已获登录准入与 dsh-web-supervision 能力授权
    perms = {
        u["username"]: u
        for u in tc.get("/services/platform/api/admin/users/permissions", headers=adm_h).json()["users"]
    }
    assert perms["wangwu"]["company_name"] == "市区供电公司"
    assert "运检部" in perms["wangwu"]["dept"]
    assert perms["wangwu"]["allowed"] is True
    assert "dsh-web-supervision" in perms["wangwu"]["granted_items"]

    # 3. 批量接口 POST /api/admin/users/permissions/batch 一键恢复 zhangsan 登录准入并赋权
    r_batch = tc.post(
        "/services/platform/api/admin/users/permissions/batch",
        headers=adm_h,
        json={
            "usernames": ["zhangsan"],
            "allowed": True,
            "grant_mode": "add",
            "granted_items": ["dsh-web-supervision"],
        },
    )
    assert r_batch.status_code == 200
    assert tc.get("/services/platform/api/whoami", headers=zs_tok_h).status_code == 200
    assert "dsh-web-supervision" in {
        x["item"] for x in main_mod.catalog_store.list_authorized_for_user("zhangsan", include_apps=True)
    }


@pytest.mark.unit
def test_open_gateway_categories_streaming_decision_diarize_subjects_and_async_agent(v4_platform, monkeypatch):
    """验证有序服务分类、草稿拨测、空池 503、Range 流式转发、decision 快速决策、两档模型自动升档、diarize、subjects 与异步 agent/chat。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])
    zs_tok_h = {"Authorization": "token tok-zhangsan"}

    # 1. 有序服务分类 CRUD 与非空禁删（409）
    r_cats = tc.get("/services/platform/api/admin/open-categories", headers=adm_h)
    assert r_cats.status_code == 200
    cat_ids = [c["category_id"] for c in r_cats.json()["categories"]]
    assert "llm" in cat_ids and "multimodal" in cat_ids

    assert (
        tc.post(
            "/services/platform/api/admin/open-categories",
            headers=adm_h,
            json={"category_id": "power-grid", "title": "电网专业算力", "sort_order": 45},
        ).status_code
        == 200
    )
    # llm 分类下有服务，禁删返回 409
    assert tc.delete("/services/platform/api/admin/open-categories/llm", headers=adm_h).status_code == 409
    # 空分类 power-grid 允许删除
    assert tc.delete("/services/platform/api/admin/open-categories/power-grid", headers=adm_h).status_code == 200

    # OpenAPI 动态 Tags 与 Chrome 88 Scalar 离线文档页
    oa = tc.get("/services/platform/api/open/v1/openapi.json", headers=adm_h).json()
    assert any("决策" in t["name"] for t in oa.get("tags", []))
    docs_html = tc.get("/services/platform/api-docs", headers=adm_h).text
    assert "Object.hasOwn" in docs_html

    # 2. urls=[] 空池严格返回 503 service_unconfigured（绝不静默回退环境变量）
    monkeypatch.setenv("DSH_VISION_SERVICE_URLS", "http://10.88.9.9:8001")
    assert (
        tc.post(
            "/services/platform/api/admin/open-services",
            headers=adm_h,
            json={"id": "vision", "urls": []},
        ).status_code
        == 200
    )
    r_unconf = tc.post(
        "/services/platform/api/open/v1/vision/ocr",
        headers=zs_tok_h,
        json={"image_base64": "AA=="},
    )
    assert r_unconf.status_code == 503
    assert r_unconf.json()["code"] == "service_unconfigured"

    # 3. 保存前草稿 URL 拨测 POST /api/admin/open-services/probe（拦截环回 SSRF + 正常探测）
    r_ssrf = tc.post(
        "/services/platform/api/admin/open-services/probe",
        headers=adm_h,
        json={"url": "http://127.0.0.1:8081/hub/api"},
    )
    assert r_ssrf.status_code == 400 or r_ssrf.json().get("ok") is False

    # 4. decision/evaluate（system_one 原生转发 + openai_structured JSON Schema 自动适配）
    llm_bodies: list[dict] = []
    diarize_headers: list[dict[str, str]] = []
    real_async_client = httpx.AsyncClient

    def _mock_gateway_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        raw_content = req.content or b""
        if raw_content:
            try:
                llm_bodies.append(json.loads(raw_content.decode("utf-8")))
            except Exception:
                pass
        if "/instances/run-task" in url:
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "status": "completed",
                    "exit_code": 0,
                    "session_id": "sess-async-88",
                    "reply": "已完成周报汇总并生成正式表格",
                    "output": "已完成周报汇总并生成正式表格",
                    "deliverables": ["表格对账与数据专员/周报汇总.xlsx"],
                },
            )
        if "10.88.1.11" in url:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": '{"need_thinking": 0.94, "route": "thinking"}'
                            }
                        }
                    ]
                },
            )
        if "diarize" in url or "transcriptions" in url:
            diarize_headers.append({k.lower(): v for k, v in req.headers.items()})
            return httpx.Response(
                200,
                json={"ok": True, "segments": [{"speaker": "SPEAKER_00", "start": 0.0, "end": 2.4, "text": "开始汇报"}]},
            )
        if "10.88.1.10" in url:
            return httpx.Response(200, json={"need_thinking": 0.96, "route": "thinking"})
        return httpx.Response(
            200,
            json={"id": "chatcmpl-1", "choices": [{"index": 0, "message": {"role": "assistant", "content": "已完成分析"}}]},
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real_async_client(transport=httpx.MockTransport(_mock_gateway_handler)),
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_user",
        lambda u: {"name": u, "servers": {"": {"ready": True, "pending": ""}}},
    )

    assert (
        tc.post(
            "/services/platform/api/admin/open-services",
            headers=adm_h,
            json={"id": "decision", "urls": ["http://10.88.1.10:8005"], "adapter": "system_one"},
        ).status_code
        == 200
    )
    r_dec_s1 = tc.post(
        "/services/platform/api/open/v1/decision/evaluate",
        headers=zs_tok_h,
        json={
            "state": "请对比三套配网重构方案的N-1安全裕度与全生命周期投资回收期",
            "questions": {
                "need_thinking": {"type": "noul", "instructions": "是否需要开启深度思考？"},
                "route": {"type": "choice", "choices": ["fast", "thinking"]},
            },
        },
    )
    assert r_dec_s1.status_code == 200, r_dec_s1.text
    assert r_dec_s1.json()["adapter"] == "system_one"
    assert r_dec_s1.json()["answers"]["route"] == "thinking"

    assert (
        tc.post(
            "/services/platform/api/admin/open-services",
            headers=adm_h,
            json={"id": "decision", "urls": ["http://10.88.1.11:8000/v1"], "adapter": "openai_structured"},
        ).status_code
        == 200
    )
    r_dec_oai = tc.post(
        "/services/platform/api/open/v1/decision/evaluate",
        headers=zs_tok_h,
        json={
            "state": "复杂电网拓扑优化",
            "questions": {
                "need_thinking": {"type": "noul"},
                "route": {"type": "choice", "choices": ["fast", "thinking"]},
            },
        },
    )
    assert r_dec_oai.status_code == 200, r_dec_oai.text
    assert r_dec_oai.json()["adapter"] == "openai_structured"
    assert r_dec_oai.json()["answers"]["need_thinking"] == pytest.approx(0.94)

    # 5. 两档模型路由：thinking_dialect 注入 + auto_thinking_upgrade 将复杂 dsh-fast 自动升档为 dsh-default
    from app.foundation import ConfigStore

    ConfigStore(main_mod.engine).set("admin", "auto_thinking_upgrade", "1")
    tc.post(
        "/services/platform/api/admin/model-pool",
        headers=adm_h,
        json={
            "id": "r1-node",
            "name": "DeepSeek-R1 内网节点",
            "upstream": "openai/deepseek-r1",
            "api_base": "http://llm-think:8000/v1",
            "thinking_dialect": "deepseek_glm",
        },
    )
    tc.post(
        "/services/platform/api/admin/model-tiers",
        headers=adm_h,
        json={"tier_id": "dsh-default", "pool_id": "r1-node"},
    )
    r_chat = tc.post(
        "/services/platform/api/open/v1/llm/v1/chat/completions",
        headers=zs_tok_h,
        json={
            "model": "dsh-fast",
            "messages": [
                {
                    "role": "user",
                    "content": "请全面推导并对比三座220kV变电站主变经济运行曲线、谐波治理架构设计、全生命周期成本测算及多阶段风险应急预案。",
                }
            ],
        },
    )
    assert r_chat.status_code == 200
    assert r_chat.headers.get("x-dsh-upgraded-model") == "dsh-default"
    assert llm_bodies[-1]["model"] == "dsh-default"
    assert llm_bodies[-1].get("thinking") == {"type": "enabled"}

    # 6. speech/diarize 与 directory/presets + directory/skills + library/* 防隐藏路径越界
    assert (
        tc.post(
            "/services/platform/api/admin/open-services",
            headers=adm_h,
            json={"id": "speech", "urls": ["http://10.88.1.12:8002"]},
        ).status_code
        == 200
    )
    r_diar = tc.post(
        "/services/platform/api/open/v1/speech/diarize",
        headers=zs_tok_h,
        files={"file": ("meet.wav", b"RIFF0000WAVE", "audio/wav")},
    )
    assert r_diar.status_code == 200, r_diar.text
    assert r_diar.json()["segments"][0]["speaker"] == "SPEAKER_00"
    assert diarize_headers and diarize_headers[-1].get("x-dsh-caller") == "zhangsan"
    assert diarize_headers[-1].get("x-dsh-source") == "instance"

    assert len(tc.get("/services/platform/api/open/v1/directory/presets", headers=zs_tok_h).json()["items"]) == 2
    assert len(tc.get("/services/platform/api/open/v1/directory/skills", headers=zs_tok_h).json()["items"]) == 12
    assert (
        tc.post(
            "/services/platform/api/open/v1/library/upload?path=.trash/secret.txt",
            headers=zs_tok_h,
            files={"file": ("secret.txt", b"no", "text/plain")},
        ).status_code
        == 403
    )

    # 7. ak-* subjects 限定可代理账号列表 + agent/chat async=True 异步任务轮询
    r_ak = tc.post(
        "/services/platform/api/admin/automation-keys",
        headers=adm_h,
        json={"name": "张三专属外部工作台", "scopes": ["automation", "idp", "directory"], "subjects": ["zhangsan"]},
    )
    assert r_ak.status_code == 200
    ak_token = r_ak.json()["api_key"]
    assert r_ak.json()["item"]["subjects"] == ["zhangsan"]

    # 代理 zhangsan 放行，尝试越权代理 lisi 严格 403
    assert (
        tc.get(
            "/services/platform/api/open/v1/directory/presets?username=zhangsan",
            headers={"Authorization": f"Bearer {ak_token}"},
        ).status_code
        == 200
    )
    assert (
        tc.get(
            "/services/platform/api/open/v1/directory/presets?username=lisi",
            headers={"Authorization": f"Bearer {ak_token}"},
        ).status_code
        == 403
    )

    # 通过直接验证异步作业接口：提交 async=true 立即拿 202 + job_id，随后轮询 completed（无损返回 reply + deliverables）
    r_async = tc.post(
        "/services/platform/api/open/v1/agent/chat",
        headers={"Authorization": f"Bearer {ak_token}"},
        json={"username": "zhangsan", "prompt": "生成周报汇总", "async": True},
    )
    assert r_async.status_code == 202, r_async.text
    job_id = r_async.json()["job_id"]
    for _ in range(30):
        r_job = tc.get(
            f"/services/platform/api/open/v1/agent/jobs/{job_id}",
            headers={"Authorization": f"Bearer {ak_token}"},
        )
        assert r_job.status_code == 200
        if r_job.json()["status"] in ("completed", "failed"):
            break
        time.sleep(0.03)
    job_body = r_job.json()
    assert job_body["status"] == "completed", job_body
    assert job_body["reply"] == "已完成周报汇总并生成正式表格"
    assert "表格对账与数据专员/周报汇总.xlsx" in job_body["deliverables"]
    lisi_denied = tc.get(
        f"/services/platform/api/open/v1/agent/jobs/{job_id}",
        headers=_ck(v4_platform["cookies"]["lisi"]),
    )
    assert lisi_denied.status_code == 403

    # 验证 guardian.parse_headless_json_stream 无损提取助手最终回复与产物路径
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: None))
    g_mod = _load_mod("guardian_stream_v4", REPO_ROOT / "deploy/hub/guardian.py")
    ndjson_sample = "\n".join(
        [
            json.dumps({"type": "session", "sessionId": "sess-ndjson-01"}),
            json.dumps({"type": "tool_call", "tool_name": "present", "arguments": {"path": "/home/dsh/工作空间/公文与汇报成稿专员/通报定稿.docx"}}),
            json.dumps({"role": "assistant", "content": "已按国网公文版式生成《通报定稿.docx》。"}),
        ]
    )
    parsed_nd = g_mod.parse_headless_json_stream(ndjson_sample)
    assert parsed_nd["session_id"] == "sess-ndjson-01"
    assert "通报定稿.docx" in parsed_nd["reply"]
    assert "公文与汇报成稿专员/通报定稿.docx" in parsed_nd["deliverables"]


def _make_minimal_ofd_bytes(text_str: str = "国网重庆电力智能巡检通报") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "OFD.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016"><ofd:DocBody>'
            "<ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>"
            "</ofd:DocBody></ofd:OFD>",
        )
        zf.writestr(
            "Doc_0/Document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ofd:Document xmlns:ofd="http://www.ofdspec.org/2016">'
            "<ofd:CommonData><ofd:PageArea><ofd:PhysicalBox>0 0 210 297</ofd:PhysicalBox></ofd:PageArea></ofd:CommonData>"
            '<ofd:Pages><ofd:Page ID="1" BaseLoc="Pages/Page_0/Content.xml"/></ofd:Pages>'
            "</ofd:Document>",
        )
        zf.writestr(
            "Doc_0/Pages/Page_0/Content.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<ofd:Page xmlns:ofd="http://www.ofdspec.org/2016">'
            "<ofd:Content><ofd:Layer ID=\"2\">"
            f'<ofd:TextObject ID="3" Boundary="25 35 160 12" Size="5.0">'
            f"<ofd:TextCode X=\"0\" Y=\"8\">{text_str}</ofd:TextCode>"
            "</ofd:TextObject>"
            "</ofd:Layer></ofd:Content></ofd:Page>",
        )
    return buf.getvalue()


@pytest.mark.unit
def test_doc_service_native_ofd_searchable_pdf_and_4_builtin_skills(monkeypatch, tmp_path):
    """验证 doc-service 原生 .ofd 坐标解析、双层可检索 PDF（毫米尺寸 + 透明中文文本层）与 4 项新内置技能真实执行。"""
    docsvc = _load_mod("docsvc_ofd_v4", REPO_ROOT / "deploy/doc-service/app.py")
    monkeypatch.setenv("DSH_DOC_API_TOKEN", "ofd-tok")

    def _fake_ofdrw_invoke(ofd_in: Path, out_dir: Path, max_pages: int = 200) -> None:
        (out_dir / "images").mkdir(parents=True, exist_ok=True)
        im = Image.new("RGB", (1240, 1754), color=(255, 255, 255))
        png_buf = io.BytesIO()
        im.save(png_buf, format="PNG")
        (out_dir / "images" / "0.png").write_bytes(png_buf.getvalue())
        (out_dir / "page-0.txt").write_text("国网重庆电力智能巡检通报\n签发日期：2026年12月", encoding="utf-8")
        (out_dir / "pages.tsv").write_text(
            "0\t210.0\t297.0\t0.png\tpage-0.txt\t1\n",
            encoding="utf-8",
        )

    monkeypatch.setattr(docsvc, "_invoke_ofdrw_renderer", _fake_ofdrw_invoke)
    ofd_bytes = _make_minimal_ofd_bytes("国网重庆电力智能巡检通报")
    cli = TestClient(docsvc.app)
    hdrs = {"Authorization": "Bearer ofd-tok"}

    # 1) /v1/extract 原生提取 .ofd
    r_ext = cli.post("/v1/extract", headers=hdrs, files={"file": ("dispatch.ofd", ofd_bytes, "application/ofd")})
    assert r_ext.status_code == 200, r_ext.text
    assert "国网重庆电力智能巡检通报" in r_ext.json()["markdown"]
    assert r_ext.json()["page_count"] == 1

    # 2) /v1/convert (.ofd -> png_pages)
    r_png = cli.post(
        "/v1/convert",
        headers=hdrs,
        data={"target_format": "png_pages", "response_mode": "json"},
        files={"file": ("dispatch.ofd", ofd_bytes, "application/ofd")},
    )
    assert r_png.status_code == 200
    assert r_png.json()["page_count"] == 1
    assert r_png.json()["pages"][0]["mime"] == "image/png"

    # 3) /v1/convert (.ofd -> 双层可检索 PDF：验证 A4 毫米转 pt 尺寸与透明中文文本层可提取)
    r_pdf = cli.post(
        "/v1/convert",
        headers=hdrs,
        data={"target_format": "pdf", "response_mode": "binary"},
        files={"file": ("dispatch.ofd", ofd_bytes, "application/ofd")},
    )
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")
    reader = PdfReader(io.BytesIO(r_pdf.content))
    assert len(reader.pages) == 1
    mb = reader.pages[0].mediabox
    assert abs(float(mb.width) - 595.28) < 2.0
    assert abs(float(mb.height) - 841.89) < 2.0
    extracted_pdf_txt = reader.pages[0].extract_text() or ""
    assert "国网重庆电力" in extracted_pdf_txt

    # 4) 真实调用新增内置技能 Python 脚本产出 .pptx / .docx / .png
    scripts_root = PLATFORM_DIR / "app" / "builtin_scripts"
    pptx_spec = tmp_path / "slides.json"
    pptx_out = tmp_path / "report.pptx"
    pptx_spec.write_text(
        json.dumps(
            {
                "title": "迎峰度冬保供专题汇报",
                "subtitle": "数字化工作部 · 2026年12月",
                "slides": [
                    {"layout": "kpi", "title": "核心运行指标", "metrics": [{"label": "主变负载率", "value": "68.4%", "note": "平稳"}]},
                    {"layout": "table", "title": "重点线路台账", "headers": ["线路", "状态"], "rows": [["220kV巴南线", "正常"]]},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    subprocess.run(
        [
            sys.executable,
            str(scripts_root / "sgcc_pptx/scripts/build_pptx.py"),
            "--input",
            str(pptx_spec),
            "--output",
            str(pptx_out),
            "--overwrite",
        ],
        check=True,
    )
    assert pptx_out.is_file() and pptx_out.stat().st_size > 5000

    min_spec = tmp_path / "minutes.json"
    min_docx = tmp_path / "minutes.docx"
    min_md = tmp_path / "minutes.md"
    min_spec.write_text(
        json.dumps(
            {
                "segments": [{"speaker": "SPEAKER_00", "start": 0.0, "end": 5.2, "text": "本周完成全部巡检消缺。"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    subprocess.run(
        [
            sys.executable,
            str(scripts_root / "audio_minutes/scripts/format_minutes.py"),
            "--input",
            str(min_spec),
            "--title",
            "周例会录音纪要",
            "--host",
            "王主任",
            "--speaker-map",
            '{"SPEAKER_00": "王主任"}',
            "--decisions",
            "提交消缺闭环表;复核重点变电站红外测温记录",
            "--out-docx",
            str(min_docx),
            "--out-transcript",
            str(min_md),
        ],
        check=True,
    )
    assert min_docx.is_file() and min_md.is_file()
    assert "完成全部巡检消缺" in min_md.read_text(encoding="utf-8")

    chart_spec = tmp_path / "chart.json"
    chart_png = tmp_path / "chart.png"
    chart_spec.write_text(
        json.dumps(
            {
                "type": "bar",
                "title": "各单位缺陷闭环率",
                "categories": ["市区", "市北", "巴南"],
                "series": [{"name": "闭环率(%)", "values": [99.2, 98.5, 97.8]}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    subprocess.run(
        [
            sys.executable,
            str(scripts_root / "chart_report/scripts/build_chart.py"),
            "--input",
            str(chart_spec),
            "--output",
            str(chart_png),
        ],
        check=True,
    )
    assert chart_png.is_file() and chart_png.read_bytes().startswith(b"\x89PNG")


@pytest.mark.unit
def test_catalog_media_range206_stats_xlsx_feedback_inspector_and_tls(v4_platform, tmp_path):
    """验证能力展陈媒体 HTTP 206 Range 流式读取、全局去重统计双表与 Excel 导出、工单闭环、只读巡检鉴权及自签证书脚本。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])
    zs_h = _ck(v4_platform["cookies"]["zhangsan"])
    svc_h = {"Authorization": "token v4-svc-master-token"}

    # 1. 公共配置与自签根证书下载
    pub_cfg = tc.get("/services/platform/api/public-config").json()
    assert pub_cfg["product_name"] == "渝电小信"
    assert pub_cfg["tls_ca_available"] is True
    r_ca = tc.get("/services/platform/api/public/root-ca.crt")
    assert r_ca.status_code == 200 and "BEGIN CERTIFICATE" in r_ca.text

    # 2. 上传展陈视频并验证 HTTP 206 Partial Content
    fake_mp4 = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    r_up_vid = tc.post(
        "/services/platform/api/admin/catalog/skill-platform-help/media",
        headers=adm_h,
        data={"kind": "video"},
        files={"file": ("demo.mp4", fake_mp4, "video/mp4")},
    )
    assert r_up_vid.status_code == 200, r_up_vid.text
    vid_url = r_up_vid.json()["url"]
    r_range = tc.get(vid_url, headers={**zs_h, "Range": "bytes=4-13"})
    assert r_range.status_code == 206
    assert r_range.headers["content-range"] == f"bytes 4-13/{len(fake_mp4)}"
    assert r_range.content == b"456789ABCD"

    # 3. 使用统计全局活跃人数 DISTINCT 去重与 3-Sheet .xlsx 导出
    from datetime import datetime, timezone

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with main_mod.engine.begin() as conn:
        conn.execute(text("DELETE FROM seen_users"))
        conn.execute(text("DELETE FROM action_log"))
        conn.execute(
            text(
                "INSERT INTO usage_daily (day, item_kind, item_id, username, unit_name, dept_name, call_count)"
                " VALUES (:d, 'preset', 'preset-table-reconciler', 'zhangsan', '信通公司', '数字化部', 2),"
                "        (:d, 'skill', 'skill-excel-reconcile', 'zhangsan', '信通公司', '数字化部', 1),"
                "        (:d, 'preset', 'preset-table-reconciler', 'lisi', '市区供电', '运检部', 1)"
            ),
            {"d": today_str},
        )

    r_stats = tc.get("/services/platform/api/admin/stats/usage?days=30", headers=adm_h)
    assert r_stats.status_code == 200
    st_body = r_stats.json()
    # zhangsan 跨 2 项能力调用，全局去重活跃人数应严格等于 2（zhangsan + lisi），绝非 3！
    assert st_body["overview"]["active_users"] == 2
    assert st_body["overview"]["total_calls"] == 4

    r_xlsx = tc.get("/services/platform/api/admin/stats/export.xlsx?days=30", headers=adm_h)
    assert r_xlsx.status_code == 200
    wb_st = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
    assert len(wb_st.sheetnames) == 3

    # 4. 问题反馈工单提交、个人查看与管理员回复闭环
    r_fb = tc.post(
        "/services/platform/api/feedback",
        headers=zs_h,
        json={
            "category": "model_quality",
            "session_id": "sess-fb-01",
            "preset_id": "preset-doc-publisher",
            "content": "表格跨页续表表头希望自动加粗",
        },
    )
    assert r_fb.status_code == 200
    tid = r_fb.json()["ticket"]["ticket_id"]
    assert any(t["ticket_id"] == tid for t in tc.get("/services/platform/api/feedback/mine", headers=zs_h).json()["tickets"])

    r_fb_adm = tc.patch(
        f"/services/platform/api/admin/feedback/{tid}",
        headers=adm_h,
        json={"status": "resolved", "admin_reply": "已在 skill-sgcc-word 模板中开启跨页重复标题行加粗。"},
    )
    assert r_fb_adm.status_code == 200
    assert r_fb_adm.json()["ticket"]["status"] == "resolved"

    # 5. 管理员跨实例原生轨迹只读巡检内部核验（验签 session_cookie：普通用户 403，管理员 200 + 记 admin_inspect_instance 审计）
    assert (
        tc.get(
            "/services/platform/api/internal/verify-inspector",
            params={"session_cookie": v4_platform["cookies"]["zhangsan"], "target_user": "lisi"},
            headers=svc_h,
        ).status_code
        == 403
    )
    r_insp = tc.get(
        "/services/platform/api/internal/verify-inspector",
        params={"session_cookie": v4_platform["cookies"]["admin"], "target_user": "zhangsan", "inspect_session": "sess-99"},
        headers=svc_h,
    )
    assert r_insp.status_code == 200 and r_insp.json()["allowed"] is True
    # 模拟实例 front-proxy.cjs 持属主 HUB_TOKEN + Hub OAuth 探针解析出的 inspector 核验
    r_insp_inst = tc.get(
        "/services/platform/api/internal/verify-inspector",
        params={"owner": "zhangsan", "inspector": "admin"},
        headers={"Authorization": "token tok-zhangsan"},
    )
    assert r_insp_inst.status_code == 200 and r_insp_inst.json()["inspect_mode"] is True
    assert (
        tc.get(
            "/services/platform/api/internal/verify-inspector",
            params={"owner": "lisi", "inspector": "admin"},
            headers={"Authorization": "token tok-zhangsan"},
        ).status_code
        == 403
    )
    insp_events = tc.get("/services/platform/api/admin/audit?action=admin_inspect_instance&limit=5", headers=adm_h).json()["events"]
    assert any(e["actor"] == "admin" and e["target"] == "zhangsan" for e in insp_events)

    # 6. 验证 gen-intranet-cert.sh 生成 20 年根证书与 SAN 服务端证书，且 Hub 严禁占用 31082 跳转端口
    cert_out = tmp_path / "gen-tls"
    env_file = tmp_path / ".env.tls"
    env_file.write_text(
        "DSH_PUBLIC_ORIGIN=https://xiaoxin.cq.sgcc.com.cn:31081\n"
        "DSH_TRUSTED_HOSTS=10.55.12.8,xiaoxin.cq.sgcc.com.cn\n"
        "DSH_PRODUCT_NAME=渝电小信\n",
        encoding="utf-8",
    )
    res_cert = subprocess.run(
        ["bash", str(REPO_ROOT / "deploy/tls/gen-intranet-cert.sh")],
        env={**os.environ, "DSH_TLS_OUT_DIR": str(cert_out), "DSH_ENV_FILE": str(env_file)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_cert.returncode == 0, res_cert.stderr
    assert (cert_out / "yudian-xiaoxin-root-ca.crt").is_file()
    assert (cert_out / "server.crt").is_file()
    assert (cert_out / "server.key").is_file()

    # 验证 jupyterhub_config.py 中 31082 端口保护规则源码与行为契约
    jh_txt = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    assert "redirect_port == 31082" in jh_txt
    assert "31082 灰度备口" in jh_txt

    # 验证 open_gateway.resolve_hub_proxy_base 自动区分 Hub 内部 API 口(8081/32101)与 ConfigurableHTTPProxy 路由口(8000/31081)
    from app.open_gateway import resolve_hub_proxy_base

    assert resolve_hub_proxy_base("http://hub:8081/hub/api") == "http://hub:8000"
    assert resolve_hub_proxy_base("http://127.0.0.1:54321/hub/api") == "http://127.0.0.1:54321"


@pytest.mark.unit
def test_hub_zero_confirm_trajectory_oauth_and_non_admin_denial(monkeypatch):
    """验证管理员跨实例原生轨迹巡检免英文 Authorize 确认页，且普通员工跨实例访问仍严格拦截（403 / 不自动确认）。"""
    import builtins

    class _DummyConfig(dict):
        def __getattr__(self, key):
            if key not in self:
                self[key] = _DummyConfig()
            return self[key]

        def __setattr__(self, key, val):
            self[key] = val

    class _FakeOAuthAuthorizeHandler:
        def __init__(self, settings=None, allowed_server_owners=None, allowed_services=None, db=None):
            self.settings = settings or {}
            self._allowed_owners = set(allowed_server_owners or [])
            self._allowed_services = set(allowed_services or [])
            self.db = db

        def get_scope_filter(self, scope_name):
            if scope_name == "access:servers":
                return lambda spawner, kind="server": getattr(spawner, "owner_name", "") in self._allowed_owners
            if scope_name == "access:services":
                return lambda svc, kind="service": getattr(svc, "name", "") in self._allowed_services
            return lambda *_a, **_kw: False

        def needs_oauth_confirm(self, user, oauth_client, requested_scopes):
            own_ids = {sp.oauth_client_id for sp in getattr(user, "spawners", {}).values()}
            if oauth_client.identifier in own_ids:
                return False
            if oauth_client.identifier in self.settings.get("oauth_no_confirm_list", set()):
                return False
            return True

    fake_jh = types.ModuleType("jupyterhub")
    fake_apihandlers = types.ModuleType("jupyterhub.apihandlers")
    fake_jh_auth = types.ModuleType("jupyterhub.apihandlers.auth")
    fake_jh_auth.OAuthAuthorizeHandler = _FakeOAuthAuthorizeHandler
    fake_jh_users = types.ModuleType("jupyterhub.apihandlers.users")
    fake_jh_users.UserServerAPIHandler = types.SimpleNamespace(delete=lambda *_a, **_k: None)
    fake_jh_login = types.ModuleType("jupyterhub.handlers.login")
    fake_jh_login.LogoutHandler = types.SimpleNamespace(get=lambda *_a, **_k: None)
    fake_jh_handlers = types.ModuleType("jupyterhub.handlers")
    fake_jh_roles = types.ModuleType("jupyterhub.roles")
    fake_jh_scopes = types.ModuleType("jupyterhub.scopes")
    fake_jh_roles.get_roles_for = lambda orm_u: list(getattr(orm_u, "roles", []))
    fake_jh_roles.roles_to_scopes = lambda role_objs: {s for r in role_objs for s in r.scopes}
    fake_jh_scopes.identify_scopes = lambda: {"read:users:name!user"}
    fake_jh_scopes.access_scopes = lambda client: {f"access:servers!client={client.identifier}"}
    fake_jh_scopes._resolve_requested_scopes = (
        lambda req, usr_scopes, **_kw: (req & usr_scopes, req - usr_scopes)
    )
    fake_jh.roles = fake_jh_roles
    fake_jh.scopes = fake_jh_scopes

    monkeypatch.setitem(sys.modules, "jupyterhub", fake_jh)
    monkeypatch.setitem(sys.modules, "jupyterhub.apihandlers", fake_apihandlers)
    monkeypatch.setitem(sys.modules, "jupyterhub.apihandlers.auth", fake_jh_auth)
    monkeypatch.setitem(sys.modules, "jupyterhub.apihandlers.users", fake_jh_users)
    monkeypatch.setitem(sys.modules, "jupyterhub.handlers", fake_jh_handlers)
    monkeypatch.setitem(sys.modules, "jupyterhub.handlers.login", fake_jh_login)
    monkeypatch.setitem(sys.modules, "jupyterhub.roles", fake_jh_roles)
    monkeypatch.setitem(sys.modules, "jupyterhub.scopes", fake_jh_scopes)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setitem(
        sys.modules,
        "intranet_auth",
        types.SimpleNamespace(IntranetAuthenticator=type("IntranetAuthenticator", (), {}), AUDIT_HOOK=None),
    )
    monkeypatch.setitem(
        sys.modules,
        "isc_auth",
        types.SimpleNamespace(AUDIT_HOOK=None),
    )
    monkeypatch.setitem(
        sys.modules,
        "nativeauthenticator",
        types.SimpleNamespace(__file__="/tmp/nativeauth/__init__.py"),
    )
    monkeypatch.setitem(
        sys.modules,
        "docker",
        types.SimpleNamespace(APIClient=object, errors=types.SimpleNamespace(APIError=Exception)),
    )
    monkeypatch.setitem(
        sys.modules,
        "docker.errors",
        types.SimpleNamespace(APIError=Exception),
    )
    monkeypatch.setitem(
        sys.modules,
        "dockerspawner",
        types.SimpleNamespace(DockerSpawner=type("DockerSpawner", (), {})),
    )
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("DSH_INSTANCE_IMAGE", "dsh-web-instance:local")
    monkeypatch.setenv("DSH_INTERNAL_NETWORK", "dsh-web-internal")
    monkeypatch.setenv("DSH_LLM_GATEWAY_URL", "http://model-gateway:4000/v1")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-master")
    monkeypatch.setenv("LLM_MODELS", "dsh-fast,dsh-default")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "plat-tok")
    monkeypatch.setenv("DSH_IDP", "local")
    monkeypatch.setattr(builtins, "get_config", _DummyConfig, raising=False)
    import urllib.request as _ureq

    monkeypatch.setattr(_ureq, "urlopen", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("offline")))

    jh_mod = _load_mod("jh_cfg_oauth_test", REPO_ROOT / "deploy" / "hub" / "jupyterhub_config.py")
    assert getattr(_FakeOAuthAuthorizeHandler.needs_oauth_confirm, "_dsh_auto_confirm", False) is True

    zs_spawner = types.SimpleNamespace(owner_name="zhangsan", oauth_client_id="jupyterhub-user-zhangsan")
    zs_client = types.SimpleNamespace(identifier="jupyterhub-user-zhangsan", spawner=zs_spawner, service=None)

    # 1) 平台管理员持有 access:servers 巡检 zhangsan 实例：自动跳过英文确认页（needs_oauth_confirm == False）
    adm_orm = types.SimpleNamespace(roles=[types.SimpleNamespace(scopes={"access:servers"})])
    adm_user = types.SimpleNamespace(name="admin", spawners={}, orm_user=adm_orm)
    adm_handler = _FakeOAuthAuthorizeHandler(allowed_server_owners={"admin", "zhangsan"}, db=object())
    req_scopes = {f"access:servers!client={zs_client.identifier}"}
    assert adm_handler.needs_oauth_confirm(adm_user, zs_client, req_scopes) is False

    # 2) 普通员工 lisi 访问他人实例 /user/zhangsan/：无 access:servers 权限，绝不自动放行
    lisi_orm = types.SimpleNamespace(roles=[types.SimpleNamespace(scopes={"self"})])
    lisi_user = types.SimpleNamespace(
        name="lisi",
        spawners={"": types.SimpleNamespace(owner_name="lisi", oauth_client_id="jupyterhub-user-lisi")},
        orm_user=lisi_orm,
    )
    lisi_handler = _FakeOAuthAuthorizeHandler(allowed_server_owners={"lisi"}, db=object())
    assert jh_mod.is_internal_oauth_rbac_authorized(lisi_handler, lisi_user, zs_client, req_scopes) is False
    assert lisi_handler.needs_oauth_confirm(lisi_user, zs_client, req_scopes) is True

    # 3) 非内部客户端（如第三方 client_id）或越权 scope 请求：严格拒绝免确认
    ext_client = types.SimpleNamespace(identifier="external-thirdparty-app", spawner=zs_spawner, service=None)
    assert adm_handler.needs_oauth_confirm(adm_user, ext_client, req_scopes) is True
    assert adm_handler.needs_oauth_confirm(adm_user, zs_client, {"admin:users"}) is True


@pytest.mark.unit
def test_stats_usage_7_30_90_trends_gateway_kpis_zero_caps_and_proactive_alerts(v4_platform, monkeypatch, tmp_path):
    """验证 7d/30d/90d 每日趋势、模型与工具耗时/报错率 KPI、零调用能力识别、磁盘/证书主动告警及周期 Excel 导出。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])

    now_utc = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    with main_mod.engine.begin() as conn:
        conn.execute(text("DELETE FROM seen_users"))
        conn.execute(text("DELETE FROM usage_daily"))
        conn.execute(text("DELETE FROM action_log"))

    # 写入真实网关/工具调用与 1 条管理员巡检记录（验证巡检记录绝不计入活跃趋势与执行 KPI）
    main_mod.audit_store.record(
        "zhangsan", "open_api_call", "llm", {}, at=now_utc, session_id="s-1", duration_ms=240, is_error=False
    )
    main_mod.audit_store.record(
        "lisi", "tool_call", "bash", {}, at=now_utc, session_id="s-2", duration_ms=360, is_error=True
    )
    main_mod.audit_store.record(
        "admin", "admin_inspect_instance", "zhangsan", {"read_only": True}, at=now_utc, session_id="s-1", duration_ms=50
    )

    # 模拟磁盘使用率 91.0%（danger）+ 剩余 5 天到期的自签服务端证书（danger）
    short_cert = tmp_path / "expiring-server.crt"
    short_key = tmp_path / "expiring-server.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(short_key),
            "-out",
            str(short_cert),
            "-days",
            "5",
            "-subj",
            "/CN=xiaoxin.cq.sgcc.test",
        ],
        check=True,
        capture_output=True,
    )
    monkeypatch.setenv("DSH_TLS_CERT_FILE", str(short_cert))
    disk_tuple = types.SimpleNamespace(total=100 * (1024 ** 3), used=91 * (1024 ** 3), free=9 * (1024 ** 3))
    monkeypatch.setattr(main_mod.shutil, "disk_usage", lambda _p: disk_tuple)

    for win in (7, 30, 90):
        r = tc.get(f"/services/platform/api/admin/stats/usage?days={win}", headers=adm_h)
        assert r.status_code == 200
        body = r.json()
        assert body["window_days"] == win
        assert len(body["daily_trend"]) == win
        assert sum(d["invocations"] for d in body["daily_trend"]) == 1
        assert body["daily_trend"][-1]["active_users"] == 2
        assert body["gateway_metrics"]["total_calls"] == 2
        assert body["gateway_metrics"]["error_calls"] == 1
        assert body["gateway_metrics"]["error_rate_pct"] == pytest.approx(50.0)
        assert body["gateway_metrics"]["avg_duration_ms"] == 300
        assert isinstance(body["zero_usage_capabilities"], list) and len(body["zero_usage_capabilities"]) >= 1
        assert {"id", "title", "category"}.issubset(body["zero_usage_capabilities"][0].keys())
        alert_codes = {(a["code"], a["level"]) for a in body["ops_alerts"]}
        assert ("disk_usage", "danger") in alert_codes
        assert ("tls_cert_expiry", "danger") in alert_codes

    # 验证导出 7 天报表同步携带对应周期与网关质量指标
    r_x7 = tc.get("/services/platform/api/admin/stats/export.xlsx?days=7", headers=adm_h)
    assert r_x7.status_code == 200
    wb7 = openpyxl.load_workbook(io.BytesIO(r_x7.content))
    ws_ov = wb7["总览指标"]
    kv_map = {ws_ov.cell(r, 1).value: ws_ov.cell(r, 2).value for r in range(2, ws_ov.max_row + 1)}
    assert kv_map["统计周期（天）"] == 7
    assert kv_map["平均执行响应耗时 (ms)"] == 300


@pytest.mark.unit
def test_external_scenario_logs_scalar_narrow_css_and_starter_kit_zip(v4_platform, monkeypatch, tmp_path):
    """验证外部已登记场景容器日志（放行 dsh-supervision / 阻断无关宿主机容器）、Scalar 窄屏 CSS 与脚手架包下载。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])

    # 1. 注册重点工作督办外部场景服务并验证 /api/admin/ops/log-targets 返回该目标
    main_mod.service_store.seed("supervision", "http://dsh-supervision:8000", "sup-tok-1", title="重点工作督办")
    r_tgts = tc.get("/services/platform/api/admin/ops/log-targets", headers=adm_h)
    assert r_tgts.status_code == 200
    ext_svcs = {s["name"]: s for s in r_tgts.json()["external_services"]}
    assert "supervision" in ext_svcs
    assert ext_svcs["supervision"]["title"] == "重点工作督办"
    assert ext_svcs["supervision"]["container_hint"] == "dsh-supervision"

    # 未登记的任意容器标识在平台层直接 403 拒绝
    r_unreg = tc.get(
        "/services/platform/api/admin/diagnostics/logs?scope=service&target=host-postgres",
        headers=adm_h,
    )
    assert r_unreg.status_code == 403

    # 2. 验证 guardian._external_service_logs 仅允许 dsh-* 或内部网络已登记容器，严格阻断无关宿主机容器
    class _FakeCtr:
        def __init__(self, name, networks, labels=None, log_text="supervision ready\n"):
            self.name = name
            self.labels = labels or {}
            self.attrs = {
                "State": {"Status": "running", "Running": True, "StartedAt": "2026-12-04T10:00:00Z"},
                "Config": {"Image": f"{name}:latest"},
                "NetworkSettings": {"Networks": networks},
            }
            self._log_text = log_text

        def logs(self, tail=200):
            return self._log_text.encode("utf-8")

    fake_ctrs = [
        _FakeCtr("unrelated-host-svc-1", {"bridge": {}}, log_text="SECRET HOST LOG"),
        _FakeCtr("dsh-supervision-1", {"dsh-web-internal": {"Aliases": ["dsh-supervision"]}}, log_text="supervision worker ok"),
    ]
    monkeypatch.setitem(
        sys.modules,
        "docker",
        types.SimpleNamespace(
            from_env=lambda: types.SimpleNamespace(
                containers=types.SimpleNamespace(list=lambda all=True, filters=None: fake_ctrs)
            )
        ),
    )
    g_mod = _load_mod("guardian_ext_logs_test", REPO_ROOT / "deploy" / "hub" / "guardian.py")
    handler_inst = g_mod.Handler.__new__(g_mod.Handler)
    code_ok, payload_ok = handler_inst._external_service_logs("supervision", 100, container_hint="dsh-supervision")
    assert code_ok == 200
    assert payload_ok["container"] == "dsh-supervision-1"
    assert "supervision worker ok" in payload_ok["logs"]

    code_deny, _ = handler_inst._external_service_logs("unrelated-host-svc", 100)
    assert code_deny == 404

    # 3. 验证 /api-docs Scalar 注入 <=1366px 窄屏防重叠样式
    docs_html = tc.get("/services/platform/api-docs", headers=adm_h).text
    assert "@media (max-width: 1366px)" in docs_html
    assert ".introduction-section .section-columns" in docs_html

    # 4. 验证 GET /api/public/extension-starter-kit.zip（强制内存动态生成与本地文件流式直出双路径）
    missing_zip = tmp_path / "nonexistent.zip"
    monkeypatch.setenv("DSH_STARTER_KIT_ZIP", str(missing_zip))
    # 临时遮蔽仓内 docs 下可能存在的同名归档以实测纯容器内存动态生成分支
    import app.service_center as sc_mod

    orig_is_file = Path.is_file
    monkeypatch.setattr(
        Path,
        "is_file",
        lambda self: False if self.name == "渝电小信底座扩展开发手册与脚手架包.zip" else orig_is_file(self),
    )
    r_kit = tc.get("/services/platform/api/public/extension-starter-kit.zip")
    assert r_kit.status_code == 200
    assert r_kit.headers["content-type"] == "application/zip"
    assert 'filename="dsh-extension-starter-kit.zip"' in r_kit.headers.get("content-disposition", "")
    with zipfile.ZipFile(io.BytesIO(r_kit.content), "r") as zf:
        names = set(zf.namelist())
        expected_members = {
            "README.md",
            "skill-demo/SKILL.md",
            "mcp-demo/mcp.json",
            "plugin-demo/package.json",
            "plugin-demo/cordis.patch.yml",
            "plugin-demo/host.js",
            "plugin-demo/lib/client.js",
            "7项离线兼容性自检清单.md",
        }
        assert expected_members.issubset(names)
        for mname in expected_members:
            txt = zf.read(mname).decode("utf-8")
            assert "127.0.0.1" not in txt and "localhost:" not in txt
    assert sc_mod is not None


@pytest.mark.unit
def test_migration_keep_rotation_and_dshctl_doctor_backup_auto(tmp_path):
    """验证 dshctl.sh 品牌头修正、migration-tool.py --keep N 自动清理历史归档、backup-auto 与 doctor 7 项预检。"""
    dshctl_path = REPO_ROOT / "deploy" / "dshctl.sh"
    dshctl_lines = dshctl_path.read_text(encoding="utf-8").splitlines()
    assert "渝电小信" in dshctl_lines[1]
    assert "渝电光明" not in "\n".join(dshctl_lines)

    # 1. backup-auto --help 输出 crontab 示例
    r_help = subprocess.run(
        ["bash", str(dshctl_path), "backup-auto", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_help.returncode == 0
    assert "crontab" in r_help.stdout

    # 2. 构造 3 份旧备份后执行 backup-auto --keep 2，验证仅保留最新 2 份且无关文件不受影响
    bdir = tmp_path / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    db_file = tmp_path / "auto_bak.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE platform_config (key TEXT PRIMARY KEY, value TEXT)"))
        conn.execute(text("INSERT INTO platform_config (key, value) VALUES ('product_name', '渝电小信')"))
    eng.dispose()

    old1 = bdir / "dsh-backup-20260101-020000.tar.gz"
    old2 = bdir / "dsh-auto-backup-20260102-020000.tar.gz"
    old3 = bdir / "dsh-backup-20260103-020000.tar.gz"
    unrelated = bdir / "keep-notes.txt"
    for idx, fp in enumerate((old1, old2, old3), start=1):
        fp.write_bytes(b"old-archive")
        os.utime(fp, (1700000000 + idx * 60, 1700000000 + idx * 60))
    unrelated.write_text("do not delete", encoding="utf-8")

    r_bak = subprocess.run(
        [
            "bash",
            str(dshctl_path),
            "backup-auto",
            str(bdir),
            "--keep",
            "2",
            "--db-url",
            f"sqlite:///{db_file.as_posix()}",
            "--skip-volumes",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_bak.returncode == 0, r_bak.stderr
    remaining_backups = sorted(
        p.name
        for p in bdir.iterdir()
        if p.name.startswith(("dsh-backup-", "dsh-auto-backup-")) and p.name.endswith(".tar.gz")
    )
    assert len(remaining_backups) == 2
    assert "dsh-backup-20260101-020000.tar.gz" not in remaining_backups
    assert "dsh-auto-backup-20260102-020000.tar.gz" not in remaining_backups
    assert "dsh-backup-20260103-020000.tar.gz" in remaining_backups
    assert unrelated.is_file()

    # 3. 执行 dshctl.sh doctor 验证输出全部 7 项 [PASS]/[WARN]/[FAIL] 巡检结果
    r_doc = subprocess.run(
        ["bash", str(dshctl_path), "doctor"],
        capture_output=True,
        text=True,
        check=False,
    )
    status_lines = [ln for ln in r_doc.stdout.splitlines() if ln.startswith(("[PASS]", "[WARN]", "[FAIL]"))]
    assert len(status_lines) == 7, r_doc.stdout + "\n" + r_doc.stderr


@pytest.mark.unit
def test_custom_open_service_assigned_acl_and_dsh_open_cli_v2(v4_platform, monkeypatch, capsys, tmp_path):
    """核验自定义透传服务按人授权（assigned 403/200）、服务端密钥代注入与防伪实名头，以及 dsh-open 全能力脚本客户端。"""
    tc = v4_platform["client"]
    adm_h = {**_ck(v4_platform["cookies"]["admin"]), "Origin": "https://xiaoxin.cq.sgcc.test:31081"}
    zs_tok_h = {"Authorization": "token tok-zhangsan"}
    ls_tok_h = {"Authorization": "token tok-lisi"}

    # 1. 注册按人员受限的外部业务系统服务 erp-api（仅授权 zhangsan，服务端保存单向掩码密钥 Header）
    r_up = tc.post(
        "/services/platform/api/admin/open-services",
        headers=adm_h,
        json={
            "id": "erp-api",
            "title": "财务预算外部服务",
            "category_id": "custom",
            "description": "预算查询外部系统接口",
            "visibility_mode": "assigned",
            "allowed_users": ["zhangsan"],
            "urls": ["http://10.99.8.10:8080"],
            "headers": {"X-ERP-Secret": "erp-prod-secret-999"},
        },
    )
    assert r_up.status_code == 200, r_up.text
    svc_view = r_up.json()["service"]
    assert svc_view["visibility_mode"] == "assigned"
    assert svc_view["allowed_users"] == ["zhangsan"]
    assert svc_view["headers"] == {"X-ERP-Secret": "******"}

    captured_up: list[tuple[str, str, dict[str, str]]] = []
    real_async_client = httpx.AsyncClient

    def _mock_erp_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        hdr_norm = {str(k).lower(): str(v) for k, v in req.headers.items()}
        captured_up.append((req.method, url, hdr_norm))
        if "decision" in url or "evaluate" in url:
            return httpx.Response(200, json={"ok": True, "answers": {"urgency": "危急"}})
        return httpx.Response(200, json={"ok": True, "orders": [{"id": "ORD-01"}]})

    import app.open_gateway as gw_mod

    shared_mock_cli = real_async_client(transport=httpx.MockTransport(_mock_erp_handler))
    monkeypatch.setattr(gw_mod, "get_shared_async_client", lambda: shared_mock_cli)

    # 2. 获权员工 zhangsan 调用成功，且伪造的 X-DSH-Caller 被剥离覆盖为真实 zhangsan，服务端密钥代注入生效
    r_zs = tc.post(
        "/services/platform/api/open/v1/erp-api/orders?page=1",
        headers={**zs_tok_h, "X-DSH-Caller": "spoofed-admin", "X-Trace-Id": "tr-1"},
        json={"dept": "信通"},
    )
    assert r_zs.status_code == 200, r_zs.text
    assert captured_up[-1][1].endswith("/orders?page=1")
    assert captured_up[-1][2]["x-dsh-caller"] == "zhangsan"
    assert captured_up[-1][2]["x-erp-secret"] == "erp-prod-secret-999"
    assert captured_up[-1][2]["x-trace-id"] == "tr-1"

    # 3. 未获权员工 lisi 调用严格返回 403 service_access_denied，catalog 中 authorized=False
    r_ls = tc.get("/services/platform/api/open/v1/erp-api/orders", headers=ls_tok_h)
    assert r_ls.status_code == 403
    assert r_ls.json()["code"] == "service_access_denied"

    cat_ls = tc.get("/services/platform/api/open/v1/catalog", headers=ls_tok_h).json()["services"]
    erp_entry_ls = next(s for s in cat_ls if s["id"] == "erp-api")
    assert erp_entry_ls["authorized"] is False

    # 4. 验证 dsh-open CLI 客户端：directory / decide / call 全参数与 --json 输出
    dsh_open_mod = _load_mod("dsh_open_cli_v2", REPO_ROOT / "deploy" / "instance" / "dsh-open.py")
    assert tc.post(
        "/services/platform/api/admin/open-services",
        headers=adm_h,
        json={"id": "decision", "urls": ["http://10.99.8.11:8005"], "adapter": "system_one"},
    ).status_code == 200

    class BridgeSyncClient:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url: str, params=None, headers=None):
            path = url.replace("http://127.0.0.1:18935", "/services/platform")
            r = tc.get(path, params=params, headers={**(headers or {}), **zs_tok_h})
            return httpx.Response(r.status_code, content=r.content, headers=dict(r.headers))

        def post(self, url: str, params=None, headers=None, json=None, data=None, files=None):
            path = url.replace("http://127.0.0.1:18935", "/services/platform")
            r = tc.post(path, params=params, headers={**(headers or {}), **zs_tok_h}, json=json, data=data, files=files)
            return httpx.Response(r.status_code, content=r.content, headers=dict(r.headers))

        def request(self, method: str, url: str, params=None, headers=None, json=None, data=None, files=None, content=None):
            path = url.replace("http://127.0.0.1:18935", "/services/platform")
            r = tc.request(
                method,
                path,
                params=params,
                headers={**(headers or {}), **zs_tok_h},
                json=json,
                data=data,
                files=files,
                content=content,
            )
            return httpx.Response(r.status_code, content=r.content, headers=dict(r.headers))

    monkeypatch.setattr(dsh_open_mod.httpx, "Client", BridgeSyncClient)
    capsys.readouterr()

    assert dsh_open_mod.main(["directory", "employees", "-q", "张三", "--json"]) == 0
    emp_out = json.loads(capsys.readouterr().out)
    assert emp_out["ok"] is True and emp_out["count"] == 1 and emp_out["users"][0]["username"] == "zhangsan"

    assert dsh_open_mod.main(["decide", "--state", "主变油温超限告警", "-q", "urgency=紧急度:危急,严重,一般", "--json"]) == 0
    dec_out = json.loads(capsys.readouterr().out)
    assert dec_out["ok"] is True and dec_out["answers"]["urgency"] == "危急"

    payload_file = tmp_path / "req.json"
    payload_file.write_text('{"item":"A01"}', encoding="utf-8")
    assert (
        dsh_open_mod.main(
            ["call", "erp-api/orders", "-X", "POST", "-q", "page=2", "-H", "X-Client: cli", "-d", f"@{payload_file}", "--json"]
        )
        == 0
    )
    call_out = json.loads(capsys.readouterr().out)
    assert call_out["ok"] is True and call_out["orders"][0]["id"] == "ORD-01"


@pytest.mark.unit
def test_backend_p0_hardening_timeout_cross_user_batch_and_excel_dry_run(v4_platform, monkeypatch):
    """验证 P0 四项加固：timeout_sec 全链路统一、管理员浏览器禁跨人调开放网关、批量权限全量前置校验零半提交、Excel 留空保权/清空/dry_run。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])
    zs_h = _ck(v4_platform["cookies"]["zhangsan"])

    # 准备 assigned 能力
    main_mod.catalog_store.upsert_item(
        "admin",
        item="dsh-web-supervision",
        category="app",
        kind="plugin",
        title="智能督办",
        version="1.0.0",
        visibility_mode="assigned",
        usernames=[],
        default_enabled=True,
        spec={"version": "1.0.0", "appKind": "business-app"},
    )

    # ---- P0 #1: timeout_sec 端到端统一（OpenAPI + agent/chat -> guardian + dsh-open） ----
    oa = tc.get("/services/platform/api/open/v1/openapi.json", headers=adm_h).json()
    chat_props = oa["components"]["schemas"]["AgentChatRequest"]["properties"]
    auto_props = oa["components"]["schemas"]["AutomationTriggerRequest"]["properties"]
    assert "timeout_sec" in chat_props and "timeout_seconds" not in chat_props
    assert chat_props["timeout_sec"]["default"] == 180
    assert "timeout_sec" in auto_props and "timeout_seconds" not in auto_props

    guardian_seen: list[dict] = []
    real_async_client = httpx.AsyncClient

    def _mock_guardian_handler(req: httpx.Request) -> httpx.Response:
        if "/instances/run-task" in str(req.url):
            guardian_seen.append(json.loads(req.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={"ok": True, "status": "completed", "session_id": "sess-to-1", "reply": "完成长任务", "deliverables": []},
            )
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real_async_client(transport=httpx.MockTransport(_mock_guardian_handler)),
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_user",
        lambda u: {"name": u, "servers": {"": {"ready": True, "pending": ""}}},
    )

    r_chat_to = tc.post(
        "/services/platform/api/open/v1/agent/chat",
        headers=zs_h,
        json={"message": "执行长耗时任务", "timeout_sec": 420},
    )
    assert r_chat_to.status_code == 200, r_chat_to.text
    assert guardian_seen and guardian_seen[-1]["timeout_sec"] == 420

    r_chat_bad_to = tc.post(
        "/services/platform/api/open/v1/agent/chat",
        headers=zs_h,
        json={"message": "非法超时测试", "timeout_sec": "not-an-int"},
    )
    assert r_chat_bad_to.status_code == 400

    # 验证 dsh-open CLI agent run 透传 timeout_sec（无 timeout_seconds 错配）
    dsh_open_src = (REPO_ROOT / "deploy" / "instance" / "dsh-open.py").read_text(encoding="utf-8")
    assert '"timeout_sec": int(args.timeout)' in dsh_open_src and "timeout_seconds" not in dsh_open_src

    # ---- P0 #4: 封堵管理员浏览器会话借开放网关跨人读写（automation / agent / library / sessions 全 403） ----
    assert (
        tc.post(
            "/services/platform/api/open/v1/automation/trigger",
            headers=adm_h,
            json={"username": "zhangsan", "prompt": "越权触发"},
        ).status_code
        == 403
    )
    assert (
        tc.post(
            "/services/platform/api/open/v1/agent/chat",
            headers=adm_h,
            json={"username": "zhangsan", "message": "越权对话"},
        ).status_code
        == 403
    )
    assert tc.get("/services/platform/api/open/v1/agent/sessions?username=zhangsan", headers=adm_h).status_code == 403
    assert (
        tc.get("/services/platform/api/open/v1/agent/sessions/sess-to-1/messages?username=zhangsan", headers=adm_h).status_code
        == 403
    )
    assert tc.get("/services/platform/api/open/v1/library/list?username=zhangsan", headers=adm_h).status_code == 403
    assert tc.get("/services/platform/api/open/v1/library/search?q=test&username=zhangsan", headers=adm_h).status_code == 403
    assert (
        tc.post(
            "/services/platform/api/open/v1/library/upload?username=zhangsan",
            headers=adm_h,
            files={"file": ("a.txt", b"hi", "text/plain")},
        ).status_code
        == 403
    )
    # 管理员操作本人会话仍正常放行
    assert tc.get("/services/platform/api/open/v1/agent/sessions", headers=adm_h).status_code == 200

    # ---- P0 #5: 批量权限变更全量前置校验（任何校验失败返回 400 且零落库半提交） ----
    from app.foundation import UserStatusStore

    # 1) 混入平台管理员停用：zhangsan 排在 admin 前面，必须整体 400 且 zhangsan 绝不被停用
    r_half_en = tc.post(
        "/services/platform/api/admin/users/permissions/batch",
        headers=adm_h,
        json={"usernames": ["zhangsan", "admin"], "enabled": False},
    )
    assert r_half_en.status_code == 400
    assert UserStatusStore(main_mod.engine).is_disabled("zhangsan") is False

    # 2) allowed=False 同时携带非法 grant_mode 或不存在能力 ID：allowed 绝不可先落库
    r_half_gm = tc.post(
        "/services/platform/api/admin/users/permissions/batch",
        headers=adm_h,
        json={
            "usernames": ["zhangsan"],
            "allowed": False,
            "grant_mode": "bogus_mode",
            "granted_items": ["dsh-web-supervision"],
        },
    )
    assert r_half_gm.status_code == 400
    assert main_mod.access_store.list_user_access_map().get("zhangsan") is None

    r_half_id = tc.post(
        "/services/platform/api/admin/users/permissions/batch",
        headers=adm_h,
        json={
            "usernames": ["zhangsan"],
            "allowed": False,
            "grant_mode": "replace",
            "granted_items": ["not-exists-cap"],
        },
    )
    assert r_half_id.status_code == 400
    assert main_mod.access_store.list_user_access_map().get("zhangsan") is None

    # ---- P0 #6: Excel 导入留空保权 / 显式「清空」才清除 / dry_run 零落库预检 / 模板去硬编码 ----
    main_mod.catalog_store.set_user_grants("admin", "zhangsan", ["dsh-web-supervision"], mode="replace")
    main_mod.catalog_store.set_user_grants("admin", "lisi", ["dsh-web-supervision"], mode="replace")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "用户与权限导入"
    ws.append(["登录账号", "姓名", "所属单位", "所属部门", "岗位", "允许登录平台(是/否)", "授权能力ID清单"])
    ws.append(["zhangsan", "张三", "示例单位A", "技术部", "专责", "是", ""])  # 留空 -> keep
    ws.append(["lisi", "李四", "示例单位A", "运检部", "专责", "是", "清空"])  # 清空 -> clear
    ws.append(["zhaoliu", "赵六", "示例单位B", "研发部", "工程师", "是", "dsh-web-supervision"])  # replace
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_payload = buf.getvalue()

    # dry_run=1：返回 preview 且零落库
    r_dry = tc.post(
        "/services/platform/api/admin/users/import-excel?dry_run=1",
        headers=adm_h,
        files={"file": ("perm.xlsx", xlsx_payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_dry.status_code == 200, r_dry.text
    dry_data = r_dry.json()
    assert dry_data["dry_run"] is True
    prev_by_u = {p["username"]: p for p in dry_data["preview"]}
    assert prev_by_u["zhangsan"]["grant_action"] == "keep"
    assert prev_by_u["zhangsan"]["next_grants"] == ["dsh-web-supervision"]
    assert prev_by_u["lisi"]["grant_action"] == "clear"
    assert prev_by_u["lisi"]["next_grants"] == []
    assert prev_by_u["zhaoliu"]["action"] == "create"
    # 验证零落库：lisi 仍保留授权，zhaoliu 尚未建档
    assert "dsh-web-supervision" in main_mod.catalog_store.list_user_grants("lisi")
    assert "zhaoliu" not in main_mod.catalog_store.list_all_grants_by_user()

    # 正式导入：zhangsan 留空保权，lisi 显式清空，zhaoliu 新建赋权
    r_real = tc.post(
        "/services/platform/api/admin/users/import-excel",
        headers=adm_h,
        files={"file": ("perm.xlsx", xlsx_payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_real.status_code == 200, r_real.text
    assert r_real.json()["dry_run"] is False
    assert "dsh-web-supervision" in main_mod.catalog_store.list_user_grants("zhangsan")
    assert main_mod.catalog_store.list_user_grants("lisi") == set()
    assert "dsh-web-supervision" in main_mod.catalog_store.list_user_grants("zhaoliu")

    # CLEAR / NONE（不区分大小写）也可清空授权
    wb_clear = openpyxl.Workbook()
    ws_c = wb_clear.active
    ws_c.append(["登录账号", "姓名", "允许登录平台(是/否)", "授权能力ID清单"])
    ws_c.append(["zhangsan", "张三", "是", " clear "])
    ws_c.append(["zhaoliu", "赵六", "是", "NONE"])
    buf_c = io.BytesIO()
    wb_clear.save(buf_c)
    assert (
        tc.post(
            "/services/platform/api/admin/users/import-excel",
            headers=adm_h,
            files={"file": ("clr.xlsx", buf_c.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).status_code
        == 200
    )
    assert main_mod.catalog_store.list_user_grants("zhangsan") == set()
    assert main_mod.catalog_store.list_user_grants("zhaoliu") == set()

    # 验证模板去除硬编码真实单位名、含留空/清空说明且支持品牌主色环境变量
    monkeypatch.setenv("DSH_BRAND_PRIMARY_HEX", "#114477")
    r_tpl = tc.get("/services/platform/api/admin/users/import-template.xlsx", headers=adm_h)
    assert r_tpl.status_code == 200
    wb_t = openpyxl.load_workbook(io.BytesIO(r_tpl.content))
    ws_t1 = wb_t[wb_t.sheetnames[0]]
    ws_t2 = wb_t[wb_t.sheetnames[1]]
    s1_text = "\n".join(str(c.value or "") for row in ws_t1.iter_rows() for c in row)
    s2_text = "\n".join(str(c.value or "") for row in ws_t2.iter_rows() for c in row)
    assert "留空" in s1_text and "清空" in s1_text
    assert "留空=保留原有授权不变" in s2_text
    assert "国网重庆市电力公司" not in s1_text
    assert str(ws_t1.cell(1, 1).fill.start_color.rgb or "").endswith("114477")


@pytest.mark.unit
def test_backend_p1_p2_hardening_allowed_users_warnings_counts_grants_sync_and_hygiene(v4_platform, monkeypatch):
    """验证 P1/P2 收口：allowed_users 分隔符与超限 400、Fail-Loud warnings/audit、工单 SQL 统计、授权双向零漂移、前缀边界、usage_daily 归人、mock-isc 姓名与 Scalar 侧栏 CSS。"""
    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = _ck(v4_platform["cookies"]["admin"])
    zs_h = _ck(v4_platform["cookies"]["zhangsan"])

    # ---- P1 #3: allowed_users 多分隔符切分、预授权合法账号、非法格式 400、超限不截断返回 400 ----
    r_sep = tc.post(
        "/services/platform/api/admin/open-services",
        headers=adm_h,
        json={
            "id": "ext-delim",
            "title": "外部测试服务",
            "urls": ["http://10.88.2.10:9000"],
            "visibility_mode": "assigned",
            "allowed_users": "zhangsan，lisi; future_u1；future_u2\nfuture_u3",
        },
    )
    assert r_sep.status_code == 200, r_sep.text
    assert r_sep.json()["service"]["allowed_users"] == ["zhangsan", "lisi", "future_u1", "future_u2", "future_u3"]

    r_bad_u = tc.post(
        "/services/platform/api/admin/open-services",
        headers=adm_h,
        json={
            "id": "ext-delim",
            "title": "外部测试服务",
            "urls": ["http://10.88.2.10:9000"],
            "visibility_mode": "assigned",
            "allowed_users": "zhangsan, bad user!",
        },
    )
    assert r_bad_u.status_code == 400

    monkeypatch.setenv("DSH_OPEN_SERVICE_MAX_ALLOWED_USERS", "3")
    r_over = tc.post(
        "/services/platform/api/admin/open-services",
        headers=adm_h,
        json={
            "id": "ext-delim",
            "title": "外部测试服务",
            "urls": ["http://10.88.2.10:9000"],
            "visibility_mode": "assigned",
            "allowed_users": "u1, u2, u3, u4",
        },
    )
    assert r_over.status_code == 400
    monkeypatch.delenv("DSH_OPEN_SERVICE_MAX_ALLOWED_USERS", raising=False)

    # ---- P1 #4 & P2: Hub 失败不再静默返回 ok，且 warnings 暴露给前端 ----
    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u, "servers": {"": {"ready": True}}})
    monkeypatch.setattr(
        main_mod,
        "_hub_delete",
        lambda path: (_ for _ in ()).throw(httpx.ConnectError("hub down")),
    )
    r_hub_fail = tc.post(
        "/services/platform/api/admin/users/zhangsan/status",
        headers=adm_h,
        json={"enabled": False},
    )
    assert r_hub_fail.status_code == 200
    st_body = r_hub_fail.json()
    assert st_body["ok"] is False
    assert st_body["hub_synced"] is False
    assert len(st_body["warnings"]) >= 1
    # 恢复启用（mock 成功）
    monkeypatch.setattr(
        main_mod,
        "_hub_post",
        lambda path, *a, **k: types.SimpleNamespace(status_code=201, text=""),
    )
    r_hub_ok = tc.post(
        "/services/platform/api/admin/users/zhangsan/status",
        headers=adm_h,
        json={"enabled": True},
    )
    assert r_hub_ok.status_code == 200 and r_hub_ok.json()["ok"] is True and r_hub_ok.json()["warnings"] == []

    # ---- P1 #8: 反馈工单 SQL COUNT(*) 统一统计 open + in_progress ----
    t1 = main_mod.feedback_store.create("zhangsan", content="问题1")["ticket_id"]
    t2 = main_mod.feedback_store.create("zhangsan", content="问题2")["ticket_id"]
    t3 = main_mod.feedback_store.create("zhangsan", content="问题3")["ticket_id"]
    main_mod.feedback_store.update(t2, status="in_progress")
    main_mod.feedback_store.update(t3, status="resolved")
    r_fb = tc.get("/services/platform/api/admin/feedback", headers=adm_h)
    assert r_fb.status_code == 200
    fb_j = r_fb.json()
    assert fb_j["pending_count"] == 2
    assert fb_j["open_count"] == 2
    assert t1 and fb_j["pending_count"] == main_mod.feedback_store.count_pending()

    # ---- P1 #9: 存量 catalog_items.usernames 与 user_capability_grants 双向同步（消除「已授指定能力 0」） ----
    eight_users = [f"emp{i}" for i in range(1, 9)]
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO catalog_items"
                " (item, category, kind, title, description, version, visibility_mode, org_ids, usernames, default_enabled, spec, source)"
                " VALUES ('dsh-web-legacy-app', 'app', 'plugin', '存量督办应用', '', '1.0.0', 'assigned', '[]', :unames, 1, '{}', 'admin')"
            ),
            {"unames": json.dumps(eight_users)},
        )
    r_perms = tc.get("/services/platform/api/admin/users/permissions", headers=adm_h).json()
    granted_cnt = sum(1 for u in r_perms["users"] if "dsh-web-legacy-app" in (u.get("granted_items") or []))
    assert granted_cnt == 8

    # 撤回 emp1 的授权后，user_capability_grants 与 catalog_items.usernames 同步更新为剩余 7 人
    r_rev = tc.post(
        "/services/platform/api/admin/users/permissions/batch",
        headers=adm_h,
        json={"usernames": ["emp1"], "grant_mode": "remove", "granted_items": ["dsh-web-legacy-app"]},
    )
    assert r_rev.status_code == 200
    cat_after = main_mod.catalog_store.get_item("dsh-web-legacy-app")
    assert cat_after is not None and len(cat_after["usernames"]) == 7 and "emp1" not in cat_after["usernames"]
    r_perms2 = tc.get("/services/platform/api/admin/users/permissions", headers=adm_h).json()
    assert sum(1 for u in r_perms2["users"] if "dsh-web-legacy-app" in (u.get("granted_items") or [])) == 7

    # ---- P1 #13 & P2: 环境变量控制内部平台地址、library 前缀精确边界、api_key 代理记账到 target_user ----
    monkeypatch.setenv("DSH_INSTANCE_PLATFORM_URL", "http://custom-platform:9100")
    cat_snap = tc.get("/services/platform/api/open/v1/catalog", headers=adm_h).json()["services"]
    assert any(s["internal_rest_base_url"].startswith("http://custom-platform:9100/api/open/v1/") for s in cat_snap)
    monkeypatch.delenv("DSH_INSTANCE_PLATFORM_URL", raising=False)

    # library 休眠降级前缀严格匹配目录边界（报销 != 报销汇总）
    main_mod.library_store.sync_personal_items(
        "zhangsan",
        [
            {"rel_path": "报销/单据1.md", "title": "单据1.md", "content_text": "报销明细"},
            {"rel_path": "报销汇总/总表.md", "title": "总表.md", "content_text": "报销明细"},
        ],
    )
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real_async_client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"name": "zhangsan", "servers": {}}))
        ),
    )
    r_lib_list = tc.get("/services/platform/api/open/v1/library/list?path=报销", headers=zs_h)
    assert r_lib_list.status_code == 200
    assert [it["rel_path"] for it in r_lib_list.json()["items"]] == ["报销/单据1.md"]
    r_lib_search = tc.get("/services/platform/api/open/v1/library/search?q=报销明细&path=报销", headers=zs_h)
    assert r_lib_search.status_code == 200
    assert [it["rel_path"] for it in r_lib_search.json()["items"]] == ["报销/单据1.md"]

    # api_key 代理真实员工调用开放网关时，usage_daily 记在 target_user 名下，系统 actor 仍被过滤
    r_ak = tc.post(
        "/services/platform/api/admin/automation-keys",
        headers=adm_h,
        json={"name": "测试代理密钥", "scopes": ["agent"], "subjects": ["zhangsan"]},
    )
    ak_tok = r_ak.json()["api_key"]
    with main_mod.engine.begin() as conn:
        conn.execute(text("DELETE FROM usage_daily"))
    assert (
        tc.get(
            "/services/platform/api/open/v1/agent/sessions?username=zhangsan",
            headers={"Authorization": f"Bearer {ak_tok}"},
        ).status_code
        == 200
    )
    from app.catalog import record_usage_daily

    record_usage_daily(main_mod.engine, item_kind="open_service", item_id="agent", username="key:sys")
    with main_mod.engine.connect() as conn:
        usage_rows = conn.execute(text("SELECT username, item_id, call_count FROM usage_daily")).all()
    assert [(r.username, r.item_id, r.call_count) for r in usage_rows] == [("zhangsan", "agent", 1)]

    # 开放网关审计落库失败不再静默吞异常（Fail-Loud）
    monkeypatch.setattr(
        main_mod.audit_store,
        "record",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("audit db write failed")),
    )
    with pytest.raises(RuntimeError, match="audit db write failed"):
        tc.get("/services/platform/api/open/v1/agent/sessions", headers=zs_h)

    # mock-isc yikedeng 姓名修正 + Scalar 768~999px 侧栏保持展开样式
    mock_isc_txt = (REPO_ROOT / "deploy" / "mock-isc" / "app.py").read_text(encoding="utf-8")
    assert '"REAL_NAME": "易剋燈"' in mock_isc_txt and "易剋㔁" not in mock_isc_txt
    docs_html = tc.get("/services/platform/api-docs", headers=adm_h).text
    assert "@media (min-width: 768px) and (max-width: 999px)" in docs_html
    assert ".references-layout > .t-doc__sidebar" in docs_html


@pytest.mark.unit
def test_mode_a_b_service_protection_prewarm_audit_decision_models_probe_and_ptc_jargon_cleanup(
    v4_platform, monkeypatch
):
    """验证：
    1) 外部 Mode B 服务已注册时上传全栈 .tgz 不覆盖 URL/token、不误启 dsh-app-*，强制切 Mode A 失败自动无损保留 Mode B，
       历史误写为死 dsh-app-* 时在独立容器健康下自动自愈回 Mode B，且 /apps/{svc}/api/* 永不泄漏 HTML；
    2) POST /api/admin/instances/prewarm 正式触发返回 200 并落 instance_prewarm_trigger 审计，ops_ui/core.js 含中文名；
    3) decision 在 openai_structured / /v1 上游下默认 health_path='/models'，且 /v1/health/liveliness 404 时平滑回退探测 /models；
    4) 员工端公告、登录提示语与开放能力目录自动剥离（PTC）/(PTC) 技术缩写黑话。
    """
    import tarfile

    tc: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm_h = {**_ck(v4_platform["cookies"]["admin"]), "Origin": "https://xiaoxin.cq.sgcc.test:31081"}
    zs_h = {**_ck(v4_platform["cookies"]["zhangsan"]), "Origin": "https://xiaoxin.cq.sgcc.test:31081"}

    monkeypatch.setenv("MARKET_BOT_PASSWORD", "test-bot-pw-123456")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-internal-gw-master-999")

    # ---- 1. Mode B 外部服务保护 + 全栈 .tgz 上传 + /apps/{svc}/api/* JSON 错误护栏 ----
    main_mod.service_store.seed("bizflow", "http://bizflow:8000", "dsh-svc-mode-b-keep-001", title="")

    tgz_buf = io.BytesIO()
    with tarfile.open(fileobj=tgz_buf, mode="w:gz") as tf:
        pkg_bytes = json.dumps(
            {
                "name": "dsh-web-bizflow",
                "version": "2.2.0",
                "dsh": {
                    "kind": "plugin",
                    "appKind": "business-app",
                    "title": "业务协同看板",
                    "backend": {"serviceName": "bizflow", "port": 8000, "healthz": "/healthz"},
                },
            },
            ensure_ascii=False,
        ).encode("utf-8")
        for arc_name, raw_bytes in (
            ("package/package.json", pkg_bytes),
            ("package/lib/client.js", b"window.__BizflowBundle__ = 1;\n"),
            ("package/service/app.py", b"from fastapi import FastAPI\napp = FastAPI()\n"),
        ):
            ti = tarfile.TarInfo(arc_name)
            ti.size = len(raw_bytes)
            tf.addfile(ti, io.BytesIO(raw_bytes))
    tgz_payload = tgz_buf.getvalue()

    guardian_deploy_calls: list[dict] = []
    upstream_forwarded: list[dict] = []
    real_async_client = httpx.AsyncClient

    def _mock_async_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "/apps/deploy" in url:
            guardian_deploy_calls.append(json.loads((req.content or b"{}").decode("utf-8")))
            return httpx.Response(500, json={"error": "docker build failed"})
        if "/apps/remove" in url:
            return httpx.Response(200, json={"ok": True})
        if url == "http://dsh-app-bizflow:8000/healthz":
            raise httpx.ConnectError("Name or service not known")
        if url == "http://bizflow:8000/healthz":
            return httpx.Response(200, json={"ok": True, "service": "bizflow"})
        if url.startswith("http://bizflow:8000/api/html-err"):
            return httpx.Response(
                404,
                text="<!DOCTYPE html><html lang='zh-CN'><head><title>渝电小信 · 访问提示</title></head><body>404</body></html>",
                headers={"content-type": "text/html; charset=utf-8"},
            )
        if url.startswith("http://bizflow:8000/"):
            upstream_forwarded.append(
                {
                    "url": url,
                    "method": req.method,
                    "headers": {k.lower(): v for k, v in req.headers.items()},
                }
            )
            return httpx.Response(200, json={"ok": True, "user": req.headers.get("x-dsh-user")})
        if url == "http://model-gateway:4000/v1/health/liveliness":
            return httpx.Response(404, json={"detail": "Not Found"})
        if url == "http://model-gateway:4000/v1/models":
            auth = req.headers.get("authorization") or ""
            if "sk-internal-gw-master-999" in auth or "sk-explicit-dec" in auth:
                return httpx.Response(200, json={"data": [{"id": "dsh-fast"}]})
            return httpx.Response(401, json={"error": "missing key"})
        return httpx.Response(200, json={"ok": True})

    mock_transport_cli = real_async_client(transport=httpx.MockTransport(_mock_async_handler))
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real_async_client(transport=httpx.MockTransport(_mock_async_handler)),
    )
    import app.open_gateway as gw_mod

    monkeypatch.setattr(gw_mod, "get_shared_async_client", lambda: mock_transport_cli)
    monkeypatch.setattr(httpx, "put", lambda url, **kw: httpx.Response(201, json={"ok": True, "token": "vtok"}))

    # 1a) 默认上传 .tgz：保留 Mode B http://bizflow:8000 与原 token，不调 guardian /apps/deploy
    r_pub = tc.post(
        "/services/platform/api/admin/catalog?visibility_mode=assigned&usernames=zhangsan",
        content=tgz_payload,
        headers=adm_h,
    )
    assert r_pub.status_code == 200, r_pub.text
    assert guardian_deploy_calls == []
    svc_after = main_mod.service_store.get("bizflow")
    assert svc_after is not None
    assert svc_after["url"] == "http://bizflow:8000"
    assert svc_after["token"] == "dsh-svc-mode-b-keep-001"
    assert svc_after["title"] == "业务协同看板"
    pub_spec = r_pub.json()["item"]["spec"]
    assert pub_spec.get("serviceName") == "bizflow"
    assert "managedService" not in pub_spec

    # 1b) 显式 ?force_managed=1 但 guardian 构建失败时，Mode B 服务 URL 与 token 严禁被破坏
    r_force_fail = tc.post(
        "/services/platform/api/admin/catalog?force_managed=1",
        content=tgz_payload,
        headers=adm_h,
    )
    assert r_force_fail.status_code == 502
    assert len(guardian_deploy_calls) == 1
    svc_preserved = main_mod.service_store.get("bizflow")
    assert svc_preserved is not None
    assert svc_preserved["url"] == "http://bizflow:8000"
    assert svc_preserved["token"] == "dsh-svc-mode-b-keep-001"

    # 1c) 同源网关 /services/platform/apps/bizflow/api/*：Mode B 透传验真会话 Cookie、跨源 POST 403 JSON、上游 HTML 404 转结构化 JSON
    r_app_ok = tc.get("/services/platform/apps/bizflow/api/tasks", headers=zs_h)
    assert r_app_ok.status_code == 200, r_app_ok.text
    assert r_app_ok.json()["user"] == "zhangsan"
    assert "dsh-platform-session=" in upstream_forwarded[-1]["headers"].get("cookie", "")

    r_csrf_bad = tc.post(
        "/services/platform/apps/bizflow/api/tasks",
        headers={**_ck(v4_platform["cookies"]["zhangsan"]), "Origin": "https://evil.example.com"},
        json={"title": "x"},
    )
    assert r_csrf_bad.status_code == 403
    assert r_csrf_bad.headers["content-type"].startswith("application/json")
    assert "拦截" in r_csrf_bad.json()["error"]

    r_html_sanitized = tc.get("/services/platform/apps/bizflow/api/html-err", headers=zs_h)
    assert r_html_sanitized.status_code == 404
    assert r_html_sanitized.headers["content-type"].startswith("application/json")
    assert "<!DOCTYPE" not in r_html_sanitized.text
    assert r_html_sanitized.json()["service"] == "bizflow"

    # 1d) 自愈：若历史库记录被误写为未运行的 http://dsh-app-bizflow:8000，重传 .tgz 自动自愈恢复为在线 http://bizflow:8000 且保留原 token
    main_mod.service_store.upsert("admin", "bizflow", "http://dsh-app-bizflow:8000", token="dsh-svc-mode-b-keep-001")
    guardian_deploy_calls.clear()
    r_heal = tc.post("/services/platform/api/admin/catalog", content=tgz_payload, headers=adm_h)
    assert r_heal.status_code == 200, r_heal.text
    assert guardian_deploy_calls == []
    svc_healed = main_mod.service_store.get("bizflow")
    assert svc_healed is not None
    assert svc_healed["url"] == "http://bizflow:8000"
    assert svc_healed["token"] == "dsh-svc-mode-b-keep-001"

    # 1e) 下架 Mode B 目录项绝不误删外部已登记的 platform_services['bizflow']
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(200, json={"_rev": "1-a", "versions": {"2.2.0": {}}}))
    monkeypatch.setattr(httpx, "request", lambda method, url, **kw: httpx.Response(200, json={"ok": True}))
    assert tc.delete("/services/platform/api/admin/catalog/dsh-web-bizflow", headers=adm_h).status_code == 200
    assert main_mod.service_store.get("bizflow") is not None

    # 1f) Hub 层 /services/<svc>/api/* JSON 错误识别护栏契约（非 API 页面仍走中文 HTML 模板）
    jhub_src = (REPO_ROOT / "deploy" / "hub" / "jupyterhub_config.py").read_text(encoding="utf-8")
    assert "def is_hub_service_api_request(" in jhub_src
    assert "_install_service_api_json_error_guard()" in jhub_src
    ns_hub: dict = {"_re": __import__("re")}
    m_fn_start = jhub_src.index("_HUB_SERVICE_API_PATH_RE =")
    m_fn_end = jhub_src.index("def _install_service_api_json_error_guard")
    exec(jhub_src[m_fn_start:m_fn_end], ns_hub)
    is_svc_api = ns_hub["is_hub_service_api_request"]
    assert is_svc_api("/services/bizflow/api/tasks?page=1") is True
    assert is_svc_api("/services/bizflow/healthz") is True
    assert is_svc_api("/user/zhangsan/") is False
    assert is_svc_api("/hub/login") is False

    # ---- 2. POST /api/admin/instances/prewarm 正式触发 200 + 审计动作 + 中文标签 ----
    monkeypatch.setattr(
        main_mod,
        "_dispatch_prewarm",
        lambda cands: {"ok": True, "queued": list(cands)},
    )
    r_pw = tc.post(
        "/services/platform/api/admin/instances/prewarm",
        headers=adm_h,
        json={"dry_run": False, "max_instances": 4},
    )
    assert r_pw.status_code == 200, r_pw.text
    assert r_pw.json()["ok"] is True
    recent_actions = [row["action"] for row in main_mod.audit_store.list(20)]
    assert "instance_prewarm_trigger" in recent_actions
    core_js_txt = (REPO_ROOT / "deploy" / "platform" / "app" / "ops_ui" / "core.js").read_text(encoding="utf-8")
    assert "instance_prewarm_trigger: '触发热实例池预热'" in core_js_txt

    # ---- 3. decision OpenService 默认 /models 与 /v1/health/liveliness 404 自动回退 /models ----
    r_dec_save = tc.post(
        "/services/platform/api/admin/open-services",
        headers=adm_h,
        json={
            "id": "decision",
            "urls": ["http://model-gateway:4000/v1"],
            "adapter": "openai_structured",
            "health_path": "/healthz",
        },
    )
    assert r_dec_save.status_code == 200, r_dec_save.text
    assert r_dec_save.json()["service"]["health_path"] == "/models"

    # 即使显式传 /health/liveliness 在 /v1 下返回 404，拨测与目录快照仍优雅回退探测 /v1/models 并判为 online
    r_probe = tc.post(
        "/services/platform/api/admin/open-services/probe",
        headers=adm_h,
        json={
            "id": "decision",
            "url": "http://model-gateway:4000/v1",
            "adapter": "openai_structured",
            "health_path": "/health/liveliness",
        },
    )
    assert r_probe.status_code == 200, r_probe.text
    assert r_probe.json()["ok"] is True
    assert r_probe.json()["status_code"] == 200

    main_mod.open_capability_registry._health_snapshot_ts = 0.0
    cat_services = tc.get("/services/platform/api/open/v1/catalog", headers=adm_h).json()["services"]
    dec_item = next(s for s in cat_services if s["id"] == "decision")
    assert dec_item["status"] == "online"
    assert all("PTC" not in (s.get("description") or "") for s in cat_services)

    # ---- 4. 员工端公告与公开配置自动清洗（PTC）/(PTC) 技术黑话 ----
    from app.foundation import ConfigStore

    ConfigStore(main_mod.engine).set(
        "admin",
        "announcement",
        json.dumps(
            {
                "version": "2026-12-04.1",
                "text": "渝电小信正式升级上线：默认极速（PTC）与思考双档对话已就绪。",
            },
            ensure_ascii=False,
        ),
    )
    pub_cfg = tc.get("/services/platform/api/public/config").json()
    ann_out = pub_cfg["announcement"]
    assert ann_out is not None
    assert "PTC" not in ann_out["message"] and "（PTC）" not in ann_out["message"]
    assert "默认极速与思考双档对话已就绪" in ann_out["message"]


