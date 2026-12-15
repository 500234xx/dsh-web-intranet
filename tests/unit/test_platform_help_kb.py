"""内置技能 `skill-platform-help`（「平台使用帮助」）、同源静态配图路由与快速上手速查手册单元测试。"""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
import sys

from docx import Document
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from app.catalog import (  # noqa: E402
    BUILTIN_DIGITAL_EMPLOYEES,
    BUILTIN_GENERAL_MCPS,
    BUILTIN_GENERAL_SKILLS,
    CatalogStore,
    register_catalog_routes,
)
from app.foundation import AuditLog, IscSyncStore, RoleStore, ServiceStore  # noqa: E402
from app.help_kb import (  # noqa: E402
    HELP_ASSETS_DIR,
    HELP_IMAGE_SPECS,
    HELP_SKILL_ID,
    build_platform_help_skill_md,
    build_platform_quickstart_docx,
    build_platform_quickstart_markdown,
    register_help_routes,
)
from app.security import EgressWhitelistStore  # noqa: E402

FORBIDDEN_TERMS = (
    "督办",
    "dsh-supervision",
    "OnlyOffice",
    "onlyoffice",
    "凭据保险箱",
    "自动登录凭据",
    "团队知识库",
    "模板中心",
    "知识与模板治理",
    "跟随系统",
    "Cqep.1234",
    "waibuce",
    "/home/dsh",
    "System Prompt",
    "无头浏览器",
)


@pytest.fixture()
def help_env(monkeypatch):
    monkeypatch.setenv("DSH_IDP", "isc")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as c:
        c.execute(
            text(
                "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
                " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
                " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
                " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
                " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
                " PRIMARY KEY (user_id, bizorg_id))"
            )
        )

    isc = IscSyncStore(engine)
    isc.apply(
        "syncBizOrganization",
        [
            {"BIZORG_ID": "c_hq", "BIZORG_CODE": "HQ01", "BIZORG_NAME": "集团总部", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "d_it", "BIZORG_NAME": "数字平台中心", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c_hq"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {"USER_ID": "u_admin", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1", "BIZORG_ID": "d_it"},
            {"USER_ID": "u_alice", "LOGIN_NAME": "alice", "REAL_NAME": "张敏", "USER_STATUS": "1", "BIZORG_ID": "d_it"},
        ],
    )
    audit = AuditLog(engine)
    audit.ensure()
    RoleStore(engine).ensure()
    services = ServiceStore(engine)
    services.ensure()
    egress = EgressWhitelistStore(engine)
    egress.ensure()

    catalog = CatalogStore(engine)
    catalog.ensure()
    catalog.seed_builtins()

    def identify(request: Request):
        u = request.headers.get("x-test-user", "")
        src = request.headers.get("x-test-source", "browser")
        return (u, src) if u else (None, None)

    def roles_of(username: str):
        return {"platform-admin"} if username == "admin" else set()

    app = FastAPI()
    for pfx in ("", "/services/platform"):
        register_help_routes(app, pfx)
        register_catalog_routes(
            app,
            pfx,
            catalog=catalog,
            egress=egress,
            services=services,
            audit=audit,
            identify=identify,
            roles_of=roles_of,
            service_token="svc-test",
        )
    return {
        "engine": engine,
        "client": TestClient(app),
        "catalog": catalog,
    }


def test_skill_platform_help_seeded_default_enabled_and_guide_preset_retired(help_env):
    """验证内置技能 skill-platform-help 全员默认开启下发，且旧 preset-platform-guide 与重复提示词技能已退役。"""
    client: TestClient = help_env["client"]
    catalog: CatalogStore = help_env["catalog"]

    assert len(BUILTIN_DIGITAL_EMPLOYEES) == 2
    assert sum(1 for e in BUILTIN_DIGITAL_EMPLOYEES if e.get("default_enabled", True)) == 1
    assert {e["item"] for e in BUILTIN_DIGITAL_EMPLOYEES} == {
        "preset-standard",
        "preset-cordis",
    }
    std_emp = next(e for e in BUILTIN_DIGITAL_EMPLOYEES if e["item"] == "preset-standard")
    for req_sk in (
        HELP_SKILL_ID,
        "skill-multimodal-studio",
        "skill-sgcc-writing",
        "skill-sgcc-word",
        "skill-excel-reconcile",
        "skill-pdf-toolkit",
        "skill-chart-report",
    ):
        assert req_sk in std_emp["spec"]["skills"]
    for req_mcp in ("platform", "mcp-pdf", "mcp-sqlite", "mcp-fetch", "mcp-time"):
        assert req_mcp in std_emp["spec"]["mcps"]
    assert [m["item"] for m in BUILTIN_GENERAL_MCPS] == ["mcp-pdf", "mcp-sqlite", "mcp-fetch", "mcp-time"]
    assert [s["item"] for s in BUILTIN_GENERAL_SKILLS] == [
        HELP_SKILL_ID,
        "skill-excel-reconcile",
        "skill-pdf-toolkit",
        "sgcc-intranet-mail",
        "skill-sgcc-writing",
        "skill-sgcc-word",
        "skill-chart-report",
        "skill-multimodal-studio",
        "skill-dsh-intranet-spec",
    ]

    all_rows = {r["item"]: r for r in catalog.list_all()}
    assert "preset-platform-guide" not in all_rows
    assert "preset-doc-publisher" not in all_rows
    assert "skill-docx-audit" not in all_rows
    assert HELP_SKILL_ID in all_rows
    help_row = all_rows[HELP_SKILL_ID]
    assert help_row["title"] == "平台使用帮助"
    assert help_row["category"] == "skill"
    assert help_row["kind"] == "skill"
    assert help_row["visibility_mode"] == "public"
    assert help_row["default_enabled"] is True
    skill_md = help_row["spec"]["skill_md"]
    assert skill_md.startswith("---\nname: skill-platform-help\n")
    assert "/services/platform/api/help/assets/" in skill_md

    # 员工浏览器侧 /api/catalog 与实例履约侧 /api/instance/market 均默认开启包含 skill-platform-help
    cat_resp = client.get(
        "/services/platform/api/catalog",
        headers={"x-test-user": "alice", "x-test-source": "browser"},
    )
    assert cat_resp.status_code == 200
    cat_map = {x["item"]: x for x in cat_resp.json()["items"]}
    assert cat_map[HELP_SKILL_ID]["enabled"] is True

    mkt_resp = client.get(
        "/services/platform/api/instance/market",
        headers={"x-test-user": "alice", "x-test-source": "instance"},
    )
    assert mkt_resp.status_code == 200
    mkt_map = {x["item"]: x for x in mkt_resp.json()["items"]}
    assert HELP_SKILL_ID in mkt_map
    assert "![图 1" in mkt_map[HELP_SKILL_ID]["spec"]["skill_md"] or "/services/platform/api/help/assets/" in mkt_map[HELP_SKILL_ID]["spec"]["skill_md"]


def test_help_static_assets_route_serves_png_and_blocks_path_traversal(help_env, tmp_path, monkeypatch):
    """验证 GET /api/help/assets/{filename} 正常返回 PNG 且严格拦截路径穿越、非 PNG 扩展名与符号链接。"""
    client: TestClient = help_env["client"]
    skill_md = build_platform_help_skill_md()

    embedded_urls = re.findall(r"!\[[^\]]+\]\((/services/platform/api/help/assets/([a-zA-Z0-9._-]+\.png))\)", skill_md)
    assert len(embedded_urls) >= len(HELP_IMAGE_SPECS)

    for full_url, fname in embedded_urls:
        for url in (full_url, f"/api/help/assets/{fname}"):
            r = client.get(url)
            assert r.status_code == 200, f"failed serving {url}"
            assert r.headers["content-type"].startswith("image/png")
            assert r.headers.get("x-content-type-options") == "nosniff"
            assert r.content.startswith(b"\x89PNG\r\n\x1a\n")

    # 不存在的合法文件名返回 404
    assert client.get("/services/platform/api/help/assets/nonexistent_99.png").status_code == 404

    # 编码路径穿越、子目录路径与非法后缀在路由处理器内一律返回 400 拒绝
    for malicious_400 in (
        "..%2fmain.py",
        "%2e%2e%2f%2e%2e%2fetc%2fpasswd.png",
        "subdir/01_home_hero_and_nav.png",
        "01_home_hero_and_nav.svg",
        "01_home_hero_and_nav.png.txt",
        "..png",
    ):
        r_bad = client.get(f"/services/platform/api/help/assets/{malicious_400}")
        assert r_bad.status_code == 400, f"expected 400 for {malicious_400}, got {r_bad.status_code}"

    # 客户端归一化后的上级路径亦严禁穿透（400 或未命中路由 404）
    for normalized_escape in ("../main.py", "../../etc/passwd.png"):
        r_esc = client.get(f"/services/platform/api/help/assets/{normalized_escape}")
        assert r_esc.status_code in (400, 404)

    # 验证符号链接逃逸拦截
    fake_assets = tmp_path / "help_assets"
    fake_assets.mkdir()
    secret_target = tmp_path / "outside.png"
    secret_target.write_bytes(b"\x89PNG\r\n\x1a\nsecret")
    (fake_assets / "symlink_escape.png").symlink_to(secret_target)
    import app.help_kb as help_kb_mod

    monkeypatch.setattr(help_kb_mod, "HELP_ASSETS_DIR", fake_assets)
    r_sym = client.get("/services/platform/api/help/assets/symlink_escape.png")
    assert r_sym.status_code == 400
    monkeypatch.setattr(help_kb_mod, "HELP_ASSETS_DIR", HELP_ASSETS_DIR)


def test_converged_help_corpus_and_quickstart_docx_zero_scene_or_legacy_pollution():
    """验证 SKILL.md 与《DSH平台快速上手与常见问答》单一事实源覆盖最新收敛形态且零业务场景/旧架构词条污染。"""
    skill_md = build_platform_help_skill_md()
    qs_md = build_platform_quickstart_markdown(image_mode="docs_rel")
    qs_docx_bytes = build_platform_quickstart_docx()

    parsed_docx = Document(io.BytesIO(qs_docx_bytes))
    assert len(parsed_docx.tables) == 3
    assert len(parsed_docx.inline_shapes) >= 7

    docx_texts: list[str] = [p.text for p in parsed_docx.paragraphs]
    for tbl in parsed_docx.tables:
        for row in tbl.rows:
            for cell in row.cells:
                docx_texts.append(cell.text)

    for required_kw in (
        "全量个人资料库",
        "dsh-univer-office",
        "dsh-md-plus",
        "对话可视化卡片",
        "我已登录，继续任务",
        "个人上传与笔记",
        "待整理",
        "浅色",
        "深色",
        "常驻保活",
    ):
        assert required_kw in skill_md, f"missing '{required_kw}' in skill_md"
        assert required_kw in qs_md, f"missing '{required_kw}' in quickstart markdown"
    for retired_kw in (
        "dsh-office-kit",
        "MarkPilot",
        "dsh-deepread",
        "即看即改",
        "15 款工作台插件",
        "17 款纯离线",
        "17 款工作台插件",
        "dsh-prompt-bar",
        "提问目录条",
    ):
        assert retired_kw not in skill_md, f"retired term '{retired_kw}' leaked into skill_md"
        assert retired_kw not in qs_md, f"retired term '{retired_kw}' leaked into quickstart markdown"

    combined = "\n".join(
        [
            skill_md,
            qs_md,
            "\n".join(docx_texts),
            json.dumps(BUILTIN_DIGITAL_EMPLOYEES, ensure_ascii=False),
        ]
    )
    for forbidden in FORBIDDEN_TERMS:
        assert forbidden not in combined, f"forbidden/retired term '{forbidden}' leaked into help or builtin corpus"
