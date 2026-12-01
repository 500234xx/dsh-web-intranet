"""底座高价值契约测试：插件清单同步、五子栈与运维脚本契约、对外场景接口契约。"""

from __future__ import annotations

import io
import json
import re
import tarfile
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.catalog import (
    BUILTIN_WORKBENCH_PLUGINS,
    RETIRED_BUILTIN_IDS,
    CatalogStore,
    extract_tgz_manifest,
    register_catalog_routes,
)
from app.foundation import AuditLog, IscSyncStore, RoleStore, ServiceStore
from app.foundation_http import register_foundation
from app.security import EgressWhitelistStore

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
PLATFORM_DIR = DEPLOY_DIR / "platform"


def _pack_tgz(manifest: dict, extra: list[tuple[str, bytes]] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        raw_m = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        ti = tarfile.TarInfo("package/package.json")
        ti.size = len(raw_m)
        tf.addfile(ti, io.BytesIO(raw_m))
        for arcname, content in extra or []:
            ei = tarfile.TarInfo(arcname)
            ei.size = len(content)
            tf.addfile(ei, io.BytesIO(content))
    return buf.getvalue()


def test_plugins_manifest_catalog_and_tarballs_contract():
    """契约 1：plugins-manifest.json、catalog.py 种子、customization.md 账本与本地 .tgz 制品强一致。"""
    manifest = json.loads((DEPLOY_DIR / "plugins-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] and manifest["dsh_version"]
    plugins = manifest["plugins"]
    assert isinstance(plugins, list) and len(plugins) == 10

    seen_ids: set[str] = set()
    default_on: list[str] = []
    default_off: list[str] = []
    for entry in plugins:
        for field in ("id", "npm_name", "version", "source", "title", "description"):
            assert isinstance(entry.get(field), str) and entry[field].strip(), f"缺失字段 {field}: {entry}"
        assert entry["source"] in {"official", "community"}
        assert isinstance(entry.get("default_enabled"), bool)
        assert entry["id"] not in seen_ids, f"重复插件 ID: {entry['id']}"
        seen_ids.add(entry["id"])
        (default_on if entry["default_enabled"] else default_off).append(entry["id"])

        local_tgz = entry.get("local_tarball")
        if local_tgz:
            tgz_path = DEPLOY_DIR / "instance" / local_tgz
            assert tgz_path.is_file() and tgz_path.stat().st_size > 0, f"缺少本地插件包: {tgz_path}"
            with tarfile.open(tgz_path, "r:gz") as tf:
                pkg_fp = tf.extractfile("package/package.json")
                assert pkg_fp is not None
                pkg_meta = json.loads(pkg_fp.read().decode("utf-8"))
            assert pkg_meta["name"] == entry["npm_name"]
            assert pkg_meta["version"] == entry["version"]

    assert len(default_on) == 8 and len(default_off) == 2
    assert len(BUILTIN_WORKBENCH_PLUGINS) == len(plugins)
    catalog_by_id = {p["item"]: p for p in BUILTIN_WORKBENCH_PLUGINS}
    for entry in plugins:
        row = catalog_by_id[entry["id"]]
        assert (row["npm_name"], row["version"], row["default_enabled"]) == (
            entry["npm_name"],
            entry["version"],
            entry["default_enabled"],
        )

    active_names = seen_ids | {p["npm_name"] for p in plugins}
    assert active_names.isdisjoint(RETIRED_BUILTIN_IDS), f"现役插件与退役清单重叠: {active_names & RETIRED_BUILTIN_IDS}"
    assert RETIRED_BUILTIN_IDS == set(manifest["retired_builtin_ids"])

    customization_md = (REPO_ROOT / "docs" / "agents" / "customization.md").read_text(encoding="utf-8")
    for plugin_id in seen_ids:
        assert plugin_id in customization_md, f"customization.md 未登记插件: {plugin_id}"


def test_five_stack_dshctl_and_env_example_contract():
    """契约 2：dshctl.sh 与五子栈 1:1 对齐，.env.example 覆盖全部必填 Compose 变量且零退役变量残留。"""
    expected_map = {
        "data": "01-data",
        "mirrors": "02-mirrors",
        "llm": "03-llm-gateway",
        "core": "04-core",
        "worker": "05-worker",
    }
    stack_dirs = sorted(p.name for p in (DEPLOY_DIR / "stacks").iterdir() if p.is_dir())
    assert stack_dirs == sorted(expected_map.values())
    for stack_dir in stack_dirs:
        assert (DEPLOY_DIR / "stacks" / stack_dir / "compose.yml").is_file()

    dshctl_src = (DEPLOY_DIR / "dshctl.sh").read_text(encoding="utf-8")
    order_match = re.search(r"ORDERED_STACKS=\(([^)]+)\)", dshctl_src)
    assert order_match is not None
    ordered_targets = re.findall(r'"([a-z]+)"', order_match.group(1))
    assert set(ordered_targets) == set(expected_map.keys())
    assert ordered_targets[0] == "data" and ordered_targets[-1] == "core"

    case_pairs = dict(
        re.findall(r'(\w+)\)\s+printf\s+\'%s\\n\'\s+"\$\{DEPLOY_DIR\}/stacks/([^/]+)/compose\.yml"', dshctl_src)
    )
    assert case_pairs == expected_map

    env_text = (DEPLOY_DIR / ".env.example").read_text(encoding="utf-8")
    active_env_vars = set(re.findall(r"(?m)^([A-Z][A-Z0-9_]+)=", env_text))
    declared_env_vars = set(re.findall(r"(?m)^(?:#\s*)?([A-Z][A-Z0-9_]+)=", env_text))

    required_compose_vars: set[str] = set()
    for stack_dir in stack_dirs:
        compose_text = (DEPLOY_DIR / "stacks" / stack_dir / "compose.yml").read_text(encoding="utf-8")
        assert "ONLYOFFICE_" not in compose_text and "DSH_VAULT_" not in compose_text
        for match in re.finditer(r"\$\{([A-Z][A-Z0-9_]+)([^}]*)\}", compose_text):
            if not match.group(2).startswith((":-", "-")):
                required_compose_vars.add(match.group(1))

    assert required_compose_vars <= active_env_vars, f".env.example 缺少必填变量: {required_compose_vars - active_env_vars}"
    for key_var in (
        "DSH_PUBLIC_PORT",
        "DSH_IDLE_TIMEOUT",
        "DSH_PLUGINS",
        "DSH_LLM_GATEWAY_URL",
        "MARKET_BOT_PASSWORD",
        "DSH_DOCKER_HOST",
        "DSH_DB_URL",
        "DSH_VERDACCIO_URL",
        "DSH_PYPI_INTERNAL_URL",
    ):
        assert key_var in declared_env_vars, f".env.example 缺少关键运维变量: {key_var}"
    assert "ONLYOFFICE_" not in env_text and "DSH_VAULT_" not in env_text


def test_downstream_scenario_idp_directory_and_tgz_app_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """契约 3：下游业务场景消费的 /api/idp/directory 鉴权与名录结构，以及 .tgz 业务应用分类契约。"""
    db_url = f"sqlite:///{(tmp_path / 'contracts.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "contract-bot-secret")

    alembic_cfg = Config(str(PLATFORM_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(PLATFORM_DIR / "alembic"))
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        IscSyncStore(engine).apply(
            "syncBizOrganization",
            [
                {"BIZORG_ID": "o0", "BIZORG_NAME": "省电力有限公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
                {"BIZORG_ID": "o1", "BIZORG_NAME": "信息通信分公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": "o0"},
                {"BIZORG_ID": "o4", "BIZORG_NAME": "安全监察部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o1"},
            ],
        )
        IscSyncStore(engine).apply(
            "syncUser",
            [
                {
                    "USER_ID": "u1",
                    "LOGIN_NAME": "wangrui",
                    "REAL_NAME": "王睿",
                    "USER_STATUS": "1",
                    "BIZORG_ID": "o4",
                    "POSITION_NAME": "安全专责",
                    "EMPLOY_NO": "CQ10002",
                    "MOBILE": "13800138002",
                    "EMAIL": "wr@intranet.local",
                },
                {"USER_ID": "u2", "LOGIN_NAME": "disabled_u", "REAL_NAME": "停用测试员", "USER_STATUS": "0", "BIZORG_ID": "o4"},
            ],
        )

        audit, roles, services, egress, catalog = (
            AuditLog(engine),
            RoleStore(engine),
            ServiceStore(engine),
            EgressWhitelistStore(engine),
            CatalogStore(engine),
        )
        roles.grant("admin", "platform-admin")
        services.seed("supervision", "http://supervision:8000", "svc-supervision-tok", title="智能督办")
        catalog.seed_builtins()

        def identify(request: Request):
            u = request.headers.get("x-test-user", "")
            return (u, request.headers.get("x-test-source", "browser")) if u else (None, None)

        app = FastAPI()
        register_foundation(app, "", engine, identify, roles.roles_of, "svc-platform-tok")
        register_catalog_routes(
            app, "", catalog=catalog, egress=egress, services=services, audit=audit,
            identify=identify, roles_of=roles.roles_of, service_token="svc-platform-tok",
        )
        client = TestClient(app)

        # 1) /api/idp/directory 鉴权、名录字段与普通员工 PII 脱敏契约
        assert client.get("/api/idp/directory").status_code == 401
        assert client.get("/api/idp/directory", headers={"Authorization": "token bad-tok"}).status_code == 401

        r_svc = client.get("/api/idp/directory", headers={"Authorization": "token svc-supervision-tok"})
        assert r_svc.status_code == 200
        body = r_svc.json()
        assert {"companies", "orgs", "users"} <= set(body.keys())
        org_by_id = {o["bizorg_id"]: o for o in body["orgs"]}
        assert {"bizorg_id", "bizorg_name", "parent_bizorg_id", "bizorg_catlog", "company_id", "company_name", "path"} <= set(
            org_by_id["o4"].keys()
        )
        assert org_by_id["o4"]["company_id"] == "o1"
        assert org_by_id["o4"]["path"] == "省电力有限公司/信息通信分公司/安全监察部"

        user_by_name = {u["username"]: u for u in body["users"]}
        wr = user_by_name["wangrui"]
        required_user_fields = {
            "user_id", "username", "real_name", "enabled", "bizorg_id", "bizorg_ids",
            "company_id", "company_name", "dept_path", "dept_paths", "position_name",
            "employ_no", "mobile", "email",
        }
        assert required_user_fields <= set(wr.keys())
        assert wr["enabled"] is True and wr["employ_no"] == "CQ10002" and wr["company_id"] == "o1"
        assert user_by_name["disabled_u"]["enabled"] is False

        r_emp = client.get("/api/idp/directory", headers={"x-test-user": "wangrui", "x-test-source": "browser"})
        assert r_emp.status_code == 200
        wr_emp = next(u for u in r_emp.json()["users"] if u["username"] == "wangrui")
        assert "mobile" not in wr_emp and "email" not in wr_emp and "employ_no" not in wr_emp

        # 2) .tgz 业务应用与工作台插件自动分类契约（含路径穿越拦截）
        monkeypatch.setattr(
            httpx, "put",
            lambda *a, **k: type("R", (), {"status_code": 201, "json": lambda self: {"token": "t", "ok": True}, "text": "{}"})(),
        )
        monkeypatch.setattr(httpx, "get", lambda *a, **k: type("R", (), {"status_code": 404, "json": lambda self: {}})())
        adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

        r_app = client.post(
            "/api/admin/catalog",
            headers=adm_h,
            content=_pack_tgz(
                {"name": "dsh-web-supervision", "version": "1.2.0", "dsh": {"kind": "plugin", "appKind": "business-app", "title": "智能督办"}}
            ),
        )
        assert r_app.status_code == 200 and r_app.json()["category"] == "app"
        stored_app = catalog.get_item("dsh-web-supervision")
        assert stored_app is not None and stored_app["visibility_mode"] == "orgs" and stored_app["org_ids"] == []
        assert "dsh-web-supervision" not in {
            x["item"] for x in client.get("/api/catalog", headers={"x-test-user": "wangrui"}).json()["items"]
        }

        r_plug = client.post(
            "/api/admin/catalog",
            headers=adm_h,
            content=_pack_tgz({"name": "intranet-chart-helper", "version": "0.1.0", "dsh": {"kind": "plugin", "title": "内网图表助手"}}),
        )
        assert r_plug.status_code == 200 and r_plug.json()["category"] == "plugin"

        bad_tgz = _pack_tgz({"name": "evil-pkg", "version": "1.0.0"}, extra=[("package/../../escape.js", b"alert(1)\n")])
        with pytest.raises(ValueError, match="越界"):
            extract_tgz_manifest(bad_tgz)
        assert client.post("/api/admin/catalog", headers=adm_h, content=bad_tgz).status_code == 400
    finally:
        engine.dispose()
