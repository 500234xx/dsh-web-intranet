"""16 款通用与政企办公 DSH 插件离线集成、app/plugin 严格隔离与资料库 OnlyOffice 闭环单测。"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tarfile

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.catalog import (
    BUILTIN_WORKBENCH_PLUGINS,
    CatalogStore,
    register_catalog_routes,
)
from app.foundation import AuditLog, IscSyncStore, RoleStore, ServiceStore
from app.library import LibraryStore, register_library_routes
from app.security import EgressWhitelistStore

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_script_module(name: str, rel_path: str):
    full_path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, full_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_community_and_market_bundles_sanitization_and_closure(tmp_path):
    """验证 community-bundles.py 14 款种子版本、gongwen-skill 剥离 dsh.client、peerDeps 放宽、嵌套闭包打包与 market-bundles.py kind 标记。"""
    cb = _load_script_module("community_bundles", "deploy/instance/community-bundles.py")
    mb = _load_script_module("market_bundles", "deploy/instance/market-bundles.py")

    dockerfile_txt = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    assert "COPY community-bundles.py /opt/dsh-web/" in dockerfile_txt
    assert "RUN python3 /opt/dsh-web/community-bundles.py" in dockerfile_txt
    assert dockerfile_txt.index("market-bundles.py") < dockerfile_txt.index("community-bundles.py")

    verdaccio_cfg = (REPO_ROOT / "deploy/verdaccio/config.yaml").read_text("utf-8")
    assert "max_body_size: 100mb" in verdaccio_cfg

    expected_14 = [
        ("dsh-genui", "0.3.4"),
        ("dsh-message-rewind", "1.4.1"),
        ("@showin2333/dsh-plugin-share-image", "1.1.3"),
        ("dsh-office-tools", "1.0.8"),
        ("gongwen-skill", "2.17.0"),
        ("dsh-excel-chat", "0.45.0"),
        ("dsh-drawai", "0.4.10"),
        ("@tt-a1i/archify-dsh", "1.2.0"),
        ("dsh-deepread", "1.0.1"),
        ("dsh-notify-me", "1.28.5"),
        ("dsh-agent-compare", "3.4.1"),
        ("meow-memory", "0.33.4"),
        ("dsh-context", "0.88.0"),
        ("dsh-mask", "0.2.29"),
    ]
    assert cb.COMMUNITY_PLUGINS == expected_14

    # 1. 验证 market-bundles.py enrich 确保官方种子设置 dsh.kind = "plugin"
    for official_name in (
        "@deepseek-ai/dsh-experimental-session-titles-bundle",
        "@deepseek-ai/dsh-experimental-session-search",
    ):
        seed_dir = tmp_path / official_name.split("/")[-1]
        seed_dir.mkdir(parents=True)
        (seed_dir / "package.json").write_text(
            json.dumps(
                {
                    "name": official_name,
                    "version": "0.2.2-rc.2",
                    "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
                }
            ),
            encoding="utf-8",
        )
        mb.enrich(seed_dir)
        enriched = json.loads((seed_dir / "package.json").read_text("utf-8"))
        assert enriched["dsh"]["kind"] == "plugin"

    # 2. 验证 community-bundles.py 对顶层插件、scoped 包、嵌套 node_modules 与已有 manifest 的完整处理
    stage_dir = tmp_path / "community-stage"
    nm = stage_dir / "node_modules"
    out_dir = tmp_path / "market-bundles"
    out_dir.mkdir(parents=True)

    # 预置 market-bundles.py 产出的 manifest.json（验证已在 manifest 中的包不会重复覆盖）
    (out_dir / "manifest.json").write_text(
        json.dumps(
            {
                "seeds": {"@deepseek-ai/dsh-experimental-session-search": "0.2.2-rc.2"},
                "packages": {
                    "@deepseek-ai/dsh-experimental-session-search": "dsh-experimental-session-search-0.2.2-rc.2.tgz",
                    "already-in-market": "already-in-market-1.0.0.tgz",
                },
            }
        ),
        encoding="utf-8",
    )

    # gongwen-skill：带指向已停用 ui-settings-plugins 的 dsh.client 与旧版 peerDeps/compatibility
    gw_dir = nm / "gongwen-skill"
    gw_dir.mkdir(parents=True)
    (gw_dir / "cordis.patch.yml").write_text("- insert:\n  - id: gongwen\n    name: ./host.js\n", encoding="utf-8")
    (gw_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "gongwen-skill",
                "version": "2.17.0",
                "publishConfig": {"provenance": True, "registry": "https://registry.npmjs.org/"},
                "engines": {"dsh": "^0.1.5", "node": ">=18"},
                "peerDependencies": {
                    "@deepseek-ai/dsh": "^0.1.5",
                    "@deepseek-ai/dsh-client-ui-settings-plugins": "^0.1.5",
                },
                "dsh": {
                    "appKind": "business-app",
                    "compatibility": ">=0.1.0 <0.2.0",
                    "bundle": {"patch": "./cordis.patch.yml"},
                    "client": {
                        "entry": "./lib/client.js",
                        "inject": ["@deepseek-ai/dsh-client-ui-settings-plugins"],
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    # dsh-office-tools + 嵌套子依赖
    ot_dir = nm / "dsh-office-tools"
    ot_nested = ot_dir / "node_modules" / "nested-xml-helper"
    ot_nested.mkdir(parents=True)
    (ot_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-office-tools",
                "version": "1.0.8",
                "dependencies": {"nested-xml-helper": "2.1.0", "already-in-market": "1.0.0"},
                "peerDependencies": {
                    "@deepseek-ai/dsh-service-agent": "^0.1.8",
                    "react": "^18.0.0",
                },
                "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
            }
        ),
        encoding="utf-8",
    )
    (ot_nested / "package.json").write_text(
        json.dumps({"name": "nested-xml-helper", "version": "2.1.0", "main": "index.js"}),
        encoding="utf-8",
    )
    (ot_nested / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

    # 已存在于 manifest.json 的依赖（不应重复打包）
    dup_dir = nm / "already-in-market"
    dup_dir.mkdir(parents=True)
    (dup_dir / "package.json").write_text(
        json.dumps({"name": "already-in-market", "version": "1.0.0"}),
        encoding="utf-8",
    )

    # scoped 社区插件（验证 scope__pkg-ver.tgz 零冲突命名）
    for scoped_name, scoped_ver in (
        ("@showin2333/dsh-plugin-share-image", "1.1.3"),
        ("@tt-a1i/archify-dsh", "1.2.0"),
    ):
        sp_dir = nm.joinpath(*scoped_name.split("/"))
        sp_dir.mkdir(parents=True)
        (sp_dir / "package.json").write_text(
            json.dumps(
                {
                    "name": scoped_name,
                    "version": scoped_ver,
                    "peerDependencies": {"@deepseek-ai/dsh-client-ui-slots": "~0.2.0"},
                    "dsh": {"client": {"entry": "./dist/client.js"}},
                }
            ),
            encoding="utf-8",
        )

    summary = cb.pack_stage_directory(stage_dir, out_dir)
    manifest = summary["manifest"]
    pkgs = manifest["packages"]

    assert pkgs["gongwen-skill"] == "gongwen-skill-2.17.0.tgz"
    assert pkgs["dsh-office-tools"] == "dsh-office-tools-1.0.8.tgz"
    assert pkgs["nested-xml-helper"] == "nested-xml-helper-2.1.0.tgz"
    assert pkgs["@showin2333/dsh-plugin-share-image"] == "showin2333__dsh-plugin-share-image-1.1.3.tgz"
    assert pkgs["@tt-a1i/archify-dsh"] == "tt-a1i__archify-dsh-1.2.0.tgz"
    assert not (out_dir / "already-in-market-1.0.0.tgz").exists()

    # 解压核验 gongwen-skill tgz 元数据清洗结果
    with tarfile.open(out_dir / "gongwen-skill-2.17.0.tgz", "r:gz") as tf:
        gw_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert "client" not in gw_pkg["dsh"]
        assert gw_pkg["dsh"]["kind"] == "plugin"
        assert "appKind" not in gw_pkg["dsh"]
        assert "compatibility" not in gw_pkg["dsh"]
        assert gw_pkg["dsh"]["bundle"]["patch"] == "./cordis.patch.yml"
        assert gw_pkg["peerDependencies"]["@deepseek-ai/dsh"] == "*"
        assert gw_pkg["peerDependencies"]["@deepseek-ai/dsh-client-ui-settings-plugins"] == "*"
        assert gw_pkg["peerDependenciesMeta"]["@deepseek-ai/dsh"] == {"optional": True}
        assert "dsh" not in (gw_pkg.get("engines") or {})
        assert "publishConfig" not in gw_pkg

    # 解压核验 dsh-office-tools（不包含嵌套 node_modules）与普通子依赖（不污染 dsh.kind）
    with tarfile.open(out_dir / "dsh-office-tools-1.0.8.tgz", "r:gz") as tf:
        names_in_tar = tf.getnames()
        assert all("node_modules" not in n.split("/") for n in names_in_tar)
        ot_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert ot_pkg["dsh"]["kind"] == "plugin"
        assert "appKind" not in ot_pkg["dsh"]
        assert ot_pkg["peerDependencies"]["@deepseek-ai/dsh-service-agent"] == "*"
        assert ot_pkg["peerDependenciesMeta"]["@deepseek-ai/dsh-service-agent"] == {"optional": True}
        assert ot_pkg["peerDependencies"]["react"] == "^18.0.0"
        assert ot_pkg["peerDependenciesMeta"]["react"] == {"optional": True}

    with tarfile.open(out_dir / "nested-xml-helper-2.1.0.tgz", "r:gz") as tf:
        sub_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert "dsh" not in sub_pkg


@pytest.fixture()
def plugins_loop_env(monkeypatch):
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
            {"BIZORG_ID": "o1", "BIZORG_NAME": "信息通信分公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "d_xt", "BIZORG_NAME": "数字平台部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o1"},
            {"BIZORG_ID": "d_other", "BIZORG_NAME": "财务资产部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o1"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {"USER_ID": "u_adm", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1", "BIZORG_ID": "d_xt"},
            {"USER_ID": "u_alice", "LOGIN_NAME": "alice", "REAL_NAME": "张工", "USER_STATUS": "1", "BIZORG_ID": "d_xt"},
            {"USER_ID": "u_bob", "LOGIN_NAME": "bob", "REAL_NAME": "李工", "USER_STATUS": "1", "BIZORG_ID": "d_other"},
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
    library = LibraryStore(engine)
    library.ensure()
    library.seed_company_templates()

    def identify(request: Request):
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("token inst-"):
            return auth.split("inst-", 1)[1].strip(), "instance"
        u = request.headers.get("x-test-user", "")
        src = request.headers.get("x-test-source", "browser")
        return (u, src) if u else (None, None)

    def roles_of(username: str):
        return {"platform-admin"} if username == "admin" else set()

    app = FastAPI()
    register_catalog_routes(
        app,
        "",
        catalog=catalog,
        egress=egress,
        services=services,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token="svc-test-token",
    )
    register_library_routes(
        app,
        "",
        library=library,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        gateway_url_fn=lambda: "http://127.0.0.1:1",
        master_key="sk-test",
        default_model_fn=lambda: "dsh-default",
    )
    return {"client": TestClient(app), "catalog": catalog, "library": library}


def test_catalog_16_workbench_plugins_reconciliation_and_ops_governance(plugins_loop_env):
    """验证 16 款工作台插件种子（6 默认 + 10 可选）、员工端启停与实例履约对账、以及 /ops 权限治理。"""
    client: TestClient = plugins_loop_env["client"]
    catalog: CatalogStore = plugins_loop_env["catalog"]

    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"Authorization": "token inst-alice"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    assert len(BUILTIN_WORKBENCH_PLUGINS) == 16
    plugin_rows = catalog.list_all(category="plugin")
    assert len(plugin_rows) == 16

    default_on = {r["item"] for r in plugin_rows if r["default_enabled"]}
    optional_off = {r["item"] for r in plugin_rows if not r["default_enabled"]}
    assert default_on == {
        "@deepseek-ai/dsh-experimental-session-titles-bundle",
        "@deepseek-ai/dsh-experimental-session-search",
        "dsh-genui",
        "dsh-message-rewind",
        "@showin2333/dsh-plugin-share-image",
        "dsh-office-tools",
    }
    assert optional_off == {
        "gongwen-skill",
        "dsh-excel-chat",
        "dsh-drawai",
        "@tt-a1i/archify-dsh",
        "dsh-deepread",
        "dsh-notify-me",
        "dsh-agent-compare",
        "meow-memory",
        "dsh-context",
        "dsh-mask",
    }

    # 上架一个业务应用（category='app'），确认业务应用绝不混入 GET /api/catalog，而 16 款工作台插件全部在列
    catalog.upsert_item(
        "admin",
        item="dsh-web-supervision",
        category="app",
        kind="plugin",
        title="智能督办",
        version="1.0.4",
        visibility_mode="public",
        default_enabled=True,
        spec={"version": "1.0.4", "appKind": "business-app"},
    )
    user_cat = client.get("/api/catalog", headers=alice_brw).json()["items"]
    user_cat_by_item = {r["item"]: r for r in user_cat}
    assert "dsh-web-supervision" not in user_cat_by_item
    for p in BUILTIN_WORKBENCH_PLUGINS:
        assert p["item"] in user_cat_by_item
        assert user_cat_by_item[p["item"]]["category"] == "plugin"
        assert user_cat_by_item[p["item"]]["enabled"] is p["default_enabled"]

    # 实例履约接口 GET /api/instance/market：初始包含 6 个默认开启插件 + 1 个业务应用，不含 10 个按需插件
    inst_mkt_1 = {r["item"]: r for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    assert inst_mkt_1["dsh-web-supervision"]["category"] == "app"
    for item_name in default_on:
        assert item_name in inst_mkt_1
        assert inst_mkt_1[item_name]["category"] == "plugin"
        assert inst_mkt_1[item_name]["kind"] == "plugin"
        assert inst_mkt_1[item_name]["spec"]["registry"] == "http://verdaccio:4873"
        assert inst_mkt_1[item_name]["spec"]["version"]
    for item_name in optional_off:
        assert item_name not in inst_mkt_1

    # 员工在工具箱开启按需插件 gongwen-skill，关闭默认插件 dsh-message-rewind
    r_on = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "gongwen-skill", "enabled": True},
    )
    assert r_on.status_code == 200 and r_on.json()["category"] == "plugin"
    r_off = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "dsh-message-rewind", "enabled": False},
    )
    assert r_off.status_code == 200

    inst_mkt_2 = {r["item"]: r for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    assert "gongwen-skill" in inst_mkt_2
    assert inst_mkt_2["gongwen-skill"]["spec"] == {
        "version": "2.17.0",
        "registry": "http://verdaccio:4873",
    }
    assert "dsh-message-rewind" not in inst_mkt_2

    # 管理员在 /ops 按类别查询并更新带 @scope 的工作台插件组织可见范围
    adm_plugins = client.get("/api/admin/catalog?category=plugin", headers=adm_brw).json()["items"]
    assert len(adm_plugins) == 16
    r_patch = client.patch(
        "/api/admin/catalog/%40showin2333/dsh-plugin-share-image",
        headers=adm_brw,
        json={"visibility_mode": "orgs", "org_ids": ["d_xt"], "default_enabled": True},
    )
    assert r_patch.status_code == 200, r_patch.text
    # d_xt 的 alice 仍可见，d_other 的 bob 不可见；且内置插件受保护禁止 DELETE 下架
    assert "@showin2333/dsh-plugin-share-image" in {
        x["item"] for x in client.get("/api/catalog", headers=alice_brw).json()["items"]
    }
    assert "@showin2333/dsh-plugin-share-image" not in {
        x["item"] for x in client.get("/api/catalog", headers=bob_brw).json()["items"]
    }
    assert (
        client.delete("/api/admin/catalog/%40showin2333/dsh-plugin-share-image", headers=adm_brw).status_code
        == 400
    )


def test_host_app_vs_plugin_isolation_and_toolbox_ops_ui_contracts(tmp_path):
    """验证 dsh-web-market/host.js 与 hotAppsManager.jsx 严格区分 app 与 plugin，以及工具箱和 /ops 界面契约。"""
    dsh_home = tmp_path / "dsh_home"
    web_profile = dsh_home / "profiles" / "web"
    web_profile.mkdir(parents=True)
    (web_profile / "package.json").write_text(
        json.dumps(
            {
                "dependencies": {
                    "dsh-web-supervision": "1.0.4",
                    "dsh-office-tools": "1.0.8",
                    "@showin2333/dsh-plugin-share-image": "1.1.3",
                }
            }
        ),
        encoding="utf-8",
    )

    host_js = REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js"
    probe = f"""
import {{ pathToFileURL }} from 'node:url';

globalThis.fetch = async (url) => {{
  const u = String(url);
  if (u.endsWith('/api/instance/market')) {{
    return new Response(JSON.stringify({{
      items: [
        {{ item: 'dsh-web-supervision', category: 'app', kind: 'plugin', title: '智能督办', version: '1.0.4', spec: {{ version: '1.0.4', appKind: 'business-app' }} }},
        {{ item: 'dsh-office-tools', category: 'plugin', kind: 'plugin', title: 'Office 三件套原生读写引擎', version: '1.0.8', spec: {{ version: '1.0.8', registry: 'http://verdaccio:4873' }} }},
        {{ item: '@showin2333/dsh-plugin-share-image', category: 'plugin', kind: 'plugin', title: '对话勾选导出分享长图', version: '1.1.3', spec: {{ version: '1.1.3', registry: 'http://verdaccio:4873' }} }},
      ]
    }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
  }}
  if (u.endsWith('/api/workshop/items')) {{
    return new Response(JSON.stringify({{ items: [] }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
  }}
  return new Response('not found', {{ status: 404 }});
}};

const routes = new Map();
const ctx = {{
  logger: {{ warn() {{}}, info() {{}} }},
  mcpManager: {{ register: () => () => {{}} }},
  pluginManager: {{}},
  effect: (fn) => {{ fn(); }},
  connection: {{
    fetch: {{
      register: (spec) => {{ routes.set(spec.path, spec.fetch); return () => {{}}; }},
    }},
  }},
}};

const mod = await import(pathToFileURL({json.dumps(str(host_js))}).href);
await mod.apply(ctx);
await new Promise((r) => setTimeout(r, 30));

const catData = await (await routes.get('/api/dsh-web-market/catalog')(new Request('http://127.0.0.1/api/dsh-web-market/catalog'))).json();
const appsData = await (await routes.get('/api/dsh-web-market/apps')(new Request('http://127.0.0.1/api/dsh-web-market/apps'))).json();
const pluginClientAttempt = await routes.get('/api/dsh-web-market/app-client')(new Request('http://127.0.0.1/api/dsh-web-market/app-client?item=dsh-office-tools'));

console.log(JSON.stringify({{
  catApps: catData.apps.map((a) => a.item),
  catPlugins: catData.plugins,
  appsEndpointItems: appsData.apps.map((a) => a.item),
  pluginClientStatus: pluginClientAttempt.status,
}}));
"""
    env = os.environ.copy()
    env.update(
        {
            "DSH_HOME": str(dsh_home),
            "DSH_PLATFORM_URL": "http://platform-mock:8000",
            "JUPYTERHUB_API_TOKEN": "inst-alice",
        }
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["catApps"] == ["dsh-web-supervision"]
    assert out["appsEndpointItems"] == ["dsh-web-supervision"]
    assert set(out["catPlugins"]) == {"dsh-office-tools", "@showin2333/dsh-plugin-share-image"}
    # 通用插件绝不能通过业务应用热挂载客户端接口拉取
    assert out["pluginClientStatus"] == 403

    # 校验前端与 /ops 源码及编译包契约
    market_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/lib/client.js").read_text("utf-8")
    hot_apps_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/apps/hotAppsManager.jsx").read_text("utf-8")
    ops_cat_src = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/catalog.js").read_text("utf-8")

    assert "工作台插件" in market_bundle
    assert "seg-plugin" in market_bundle
    assert "立即重启工作台生效" in market_bundle
    assert "plugin-restart-notice" in market_bundle
    assert "isWorkbenchPluginId" in hot_apps_src
    assert "raw.category === 'app' || spec.appKind === 'business-app'" in hot_apps_src
    assert 'data-cat-tab="plugins"' in ops_cat_src
    assert "工作台插件" in ops_cat_src


def test_library_citation_staging_and_onlyoffice_sync_closed_loop(plugins_loop_env, tmp_path):
    """验证 @资料库 引用原件自动落盘至 资料库引用/、越权引用拒绝、提示词引导及产物扫描跳过 资料库引用/ 与同步 .drawio/.mm。"""
    client: TestClient = plugins_loop_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"Authorization": "token inst-alice"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}

    # 1. alice 在个人空间上传 .xlsx 与 .drawio，bob 在个人空间上传私有 .docx
    alice_spaces = client.get("/api/library/spaces", headers=alice_brw).json()["spaces"]
    alice_personal = next(s["id"] for s in alice_spaces if s["kind"] == "personal")
    bob_spaces = client.get("/api/library/spaces", headers=bob_brw).json()["spaces"]
    bob_personal = next(s["id"] for s in bob_spaces if s["kind"] == "personal")

    xlsx_bytes = (
        client.get("/api/instance/library/docs/doc-tpl-milestone-xlsx/raw", headers=alice_inst).content
    )
    assert xlsx_bytes[:2] == b"PK"

    drawio_bytes = (
        '<mxfile host="intranet"><diagram name="审批流">'
        '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
        '<mxCell id="2" value="跨部门工单流转节点" vertex="1" parent="1"/></root></mxGraphModel>'
        "</diagram></mxfile>"
    ).encode("utf-8")
    r_drawio = client.post(
        f"/api/library/docs?space_id={alice_personal}&title=工单审批流程图.drawio",
        headers={**alice_brw, "Content-Type": "application/octet-stream"},
        content=drawio_bytes,
    )
    assert r_drawio.status_code == 200, r_drawio.text
    drawio_doc = r_drawio.json()["doc"]
    assert drawio_doc["ext"] == ".drawio"

    # 验证 .drawio 节点文本已进入资料库检索分块，且实例只读下载接口校验 can_read 权限
    hits = client.get("/api/library/search?q=跨部门工单流转节点", headers=alice_brw).json()["hits"]
    assert any(h["doc_id"] == drawio_doc["id"] for h in hits)

    bob_secret_doc = client.post(
        "/api/library/docs",
        headers=bob_brw,
        json={"space_id": bob_personal, "title": "财务部私有预算草稿", "ext": ".docx"},
    ).json()["doc"]
    assert (
        client.get(f"/api/instance/library/docs/{bob_secret_doc['id']}/raw", headers=alice_inst).status_code
        == 403
    )
    raw_ok = client.get(f"/api/instance/library/docs/{drawio_doc['id']}/raw", headers=alice_inst)
    assert raw_ok.status_code == 200
    assert raw_ok.content == drawio_bytes

    # 2. 使用真实 Node 调用 dsh-web-market/host.js：验证引用落盘至 资料库引用/<安全文件名> 与模型上下文注入
    ws_root = tmp_path / "工作空间"
    dsh_home = tmp_path / "dsh_home"
    ws_root.mkdir(parents=True)
    dsh_home.mkdir(parents=True)

    docs_db = {
        "doc-tpl-milestone-xlsx": {
            "status": 200,
            "title": "项目进度与预算跟踪表模板.xlsx",
            "ext": ".xlsx",
            "b64": base64.b64encode(xlsx_bytes).decode("ascii"),
        },
        drawio_doc["id"]: {
            "status": 200,
            "title": "../../工单审批流程图.drawio",
            "ext": ".drawio",
            "b64": base64.b64encode(drawio_bytes).decode("ascii"),
        },
        bob_secret_doc["id"]: {
            "status": 403,
            "title": "财务部私有预算草稿.docx",
            "ext": ".docx",
            "b64": "",
        },
    }

    market_host_js = REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js"
    market_probe = f"""
import {{ pathToFileURL }} from 'node:url';

const docsDb = {json.dumps(docs_db, ensure_ascii=False)};
globalThis.fetch = async (url) => {{
  const u = String(url);
  const m = u.match(/\\/api\\/instance\\/library\\/docs\\/([^/]+)\\/raw$/);
  if (m) {{
    const docId = decodeURIComponent(m[1]);
    const hit = docsDb[docId];
    if (!hit || hit.status !== 200) {{
      return new Response(JSON.stringify({{ error: 'forbidden' }}), {{ status: hit ? hit.status : 404 }});
    }}
    return new Response(Buffer.from(hit.b64, 'base64'), {{
      status: 200,
      headers: {{
        'x-doc-title': encodeURIComponent(hit.title),
        'x-doc-ext': hit.ext,
      }},
    }});
  }}
  return new Response(JSON.stringify({{ items: [] }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
}};

const routes = new Map();
let promptProvider = null;
const ctx = {{
  logger: {{ warn() {{}}, info() {{}} }},
  mcpManager: {{ register: () => () => {{}} }},
  pluginManager: {{}},
  effect: (fn) => {{ fn(); }},
  systemPrompt: {{
    context: (spec) => {{ promptProvider = spec; return () => {{}}; }},
  }},
  connection: {{
    fetch: {{
      register: (spec) => {{ routes.set(spec.path, spec.fetch); return () => {{}}; }},
    }},
  }},
}};

const mod = await import(pathToFileURL({json.dumps(str(market_host_js))}).href);
await mod.apply(ctx);

const equipRes = await routes.get('/api/dsh-web-market/session-equip')(
  new Request('http://127.0.0.1/api/dsh-web-market/session-equip', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{
      sessionId: 'sess-office-1',
      skills: [],
      mcps: [],
      citations: [
        {{ id: 'doc-tpl-milestone-xlsx', title: '项目进度与预算跟踪表模板.xlsx', ext: '.xlsx' }},
        {{ id: {json.dumps(drawio_doc['id'])}, title: '../../工单审批流程图.drawio', ext: '.drawio' }},
        {{ id: {json.dumps(bob_secret_doc['id'])}, title: '财务部私有预算草稿.docx', ext: '.docx' }},
      ],
    }}),
  }})
);
const equipJson = await equipRes.json();
const promptText = promptProvider.text({{ sessionId: 'sess-office-1' }});
console.log(JSON.stringify({{ equipJson, promptText }}));
"""
    env = os.environ.copy()
    env.update(
        {
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_PLATFORM_URL": "http://platform-mock:8000",
            "JUPYTERHUB_API_TOKEN": "inst-alice",
        }
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", market_probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    res_market = json.loads(proc.stdout.strip().splitlines()[-1])

    # 已授权的 .xlsx 与 .drawio 自动落盘至 资料库引用/<安全文件名>，目录穿越前缀被剥离，403 未授权文档绝不落盘
    staged_xlsx = ws_root / "资料库引用" / "项目进度与预算跟踪表模板.xlsx"
    staged_drawio = ws_root / "资料库引用" / "工单审批流程图.drawio"
    assert staged_xlsx.read_bytes() == xlsx_bytes
    assert staged_drawio.read_bytes() == drawio_bytes
    assert not (ws_root / "资料库引用" / "财务部私有预算草稿.docx").exists()

    prompt_text = res_market["promptText"]
    assert "已在工作区 `资料库引用/项目进度与预算跟踪表模板.xlsx` 备好原文件副本" in prompt_text
    assert "已在工作区 `资料库引用/工单审批流程图.drawio` 备好原文件副本" in prompt_text
    assert "资料库 → 我的空间" in prompt_text
    assert "OnlyOffice" in prompt_text
    assert "请勿直接覆盖 `资料库引用/` 下的原件副本" in prompt_text
    assert "财务部私有预算草稿.docx` 备好原文件副本" not in prompt_text

    # 3. 模拟 AI 插件基于引用副本在项目目录产出新 .drawio 与 .mm 思维导图，验证 dsh-web-library/host.js
    #    严格跳过 资料库引用/ 原件副本，仅将新产物同步回流至平台「资料库 → 我的空间」！
    proj_dir = ws_root / "2026-11" / "流程优化专项"
    proj_dir.mkdir(parents=True)
    new_drawio_bytes = drawio_bytes.replace(b"intranet", b"intranet-v2")
    new_mm_bytes = '<map version="1.0.1"><node TEXT="制度精读导图"><node TEXT="职责边界"/></node></map>'.encode("utf-8")
    (proj_dir / "工单审批流程图_优化版.drawio").write_bytes(new_drawio_bytes)
    (proj_dir / "制度核心要点导图.mm").write_bytes(new_mm_bytes)

    lib_host_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    state_file = dsh_home / ".library-artifact-sync.json"
    lib_probe = f"""
import {{ createArtifactScanner }} from {json.dumps(lib_host_url)};

const syncedPayloads = [];
const scan = createArtifactScanner({{
  platformUrl: 'http://platform:8000',
  token: 'inst-alice',
  wsRoot: {json.dumps(str(ws_root))},
  userHome: {json.dumps(str(tmp_path / 'empty_home'))},
  attachmentsDir: {json.dumps(str(tmp_path / 'empty_att'))},
  stateFile: {json.dumps(str(state_file))},
  fetchImpl: async (_url, init) => {{
    syncedPayloads.push(JSON.parse(init.body));
    return new Response(JSON.stringify({{ ok: true }}), {{ status: 200 }});
  }},
}});

await scan();
console.log(JSON.stringify(syncedPayloads));
"""
    proc_lib = subprocess.run(
        ["node", "--input-type=module", "-e", lib_probe],
        capture_output=True,
        text=True,
        check=True,
    )
    synced_payloads = json.loads(proc_lib.stdout.strip().splitlines()[-1])
    synced_paths = {p["artifact_path"] for p in synced_payloads}
    assert synced_paths == {
        "2026-11/流程优化专项/工单审批流程图_优化版.drawio",
        "2026-11/流程优化专项/制度核心要点导图.mm",
    }
    assert not any("资料库引用" in p for p in synced_paths)

    # 将扫描出的新产物真实提交至平台 /api/instance/library/sync-artifact，验证 .drawio 与 .mm 均成功入库「我的空间」
    for payload in synced_payloads:
        r_sync = client.post("/api/instance/library/sync-artifact", headers=alice_inst, json=payload)
        assert r_sync.status_code == 200, r_sync.text

    personal_artifacts = client.get(
        f"/api/library/docs?view=space&space_id={alice_personal}&source_filter=artifacts",
        headers=alice_brw,
    ).json()["docs"]
    art_titles = {d["title"] for d in personal_artifacts}
    assert {"工单审批流程图_优化版.drawio", "制度核心要点导图.mm"}.issubset(art_titles)
