"""ADR 0006 单一清单 15 款工作台插件（8 默认 + 7 按需）、元数据净化、退役清理、app/plugin 隔离与个人资料库引用闭环单测。"""

from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
import openpyxl
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.catalog import (
    BUILTIN_DIGITAL_EMPLOYEES,
    BUILTIN_GENERAL_MCPS,
    BUILTIN_GENERAL_SKILLS,
    BUILTIN_WORKBENCH_PLUGINS,
    RETIRED_BUILTIN_IDS,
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


def _make_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "里程碑预算"
    ws.append(["阶段", "负责人", "预算万元"])
    ws.append(["二期验收", "张工", 180])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_community_and_market_bundles_sanitization_and_closure(tmp_path):
    """验证 plugins-manifest.json 驱动 2 款官方种子 + 13 款社区插件、sanitize_package_meta 剥离 ui-plugin-manager/engines/drop_client/drop_dependencies 及闭包打包。"""
    cb = _load_script_module("community_bundles", "deploy/instance/community-bundles.py")
    mb = _load_script_module("market_bundles", "deploy/instance/market-bundles.py")

    dockerfile_txt = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    assert "COPY community-bundles.py /opt/dsh-web/" in dockerfile_txt
    assert "RUN python3 /opt/dsh-web/community-bundles.py" in dockerfile_txt
    assert dockerfile_txt.index("market-bundles.py") < dockerfile_txt.index("community-bundles.py")

    verdaccio_cfg = (REPO_ROOT / "deploy/verdaccio/config.yaml").read_text("utf-8")
    assert "max_body_size: 100mb" in verdaccio_cfg

    # 1. 官方种子严格收敛为 2 款，剔除 7 款僵尸实验包
    assert mb.SEEDS == [
        "dsh-experimental-session-titles-bundle",
        "dsh-experimental-session-search",
    ]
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
        assert enriched["dsh"]["market"]["title"]

    # 2. 社区插件严格对齐 plugins-manifest.json 的 13 款版本
    expected_13_community = [
        ("dsh-univer-office", "0.6.2"),
        ("dsh-markdown-editor-typora", "2.1.11"),
        ("dsh-file-review", "0.9.1"),
        ("dsh-genui", "0.3.4"),
        ("dsh-message-rewind", "1.4.1"),
        ("@showin2333/dsh-plugin-share-image", "1.1.3"),
        ("gongwen-skill", "2.17.0"),
        ("dsh-drawai", "0.4.10"),
        ("dsh-mask", "0.2.29"),
        ("dsh-notify-me", "1.28.5"),
        ("dsh-deepread", "1.0.1"),
        ("dsh-agent-compare", "3.4.1"),
        ("meow-memory", "0.33.4"),
    ]
    assert cb.COMMUNITY_PLUGINS == expected_13_community

    # 3. 验证 community-bundles.py 元数据清洗（strip_client_inject / strip_engines / drop_client / drop_dependencies）与嵌套闭包
    stage_dir = tmp_path / "community-stage"
    nm = stage_dir / "node_modules"
    out_dir = tmp_path / "market-bundles"
    out_dir.mkdir(parents=True)

    # 预置 market-bundles.py 产出的 manifest.json（验证已在 manifest 中的包不重复覆盖）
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

    # dsh-univer-office：验证剥离 ui-plugin-manager / ui-settings-plugins 与过严 engines (node >=24.9)，保留合法 inject
    univer_dir = nm / "dsh-univer-office"
    univer_nested = univer_dir / "node_modules" / "nested-sheet-formula"
    univer_nested.mkdir(parents=True)
    (univer_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-univer-office",
                "version": "0.6.2",
                "engines": {"node": ">=24.9.0", "dsh": "^0.2.0"},
                "dependencies": {"nested-sheet-formula": "1.2.0", "already-in-market": "1.0.0"},
                "peerDependencies": {
                    "@deepseek-ai/dsh-service-agent": "^0.2.0",
                    "react": "^18.0.0",
                },
                "dsh": {
                    "bundle": {"patch": "./cordis.patch.yml"},
                    "client": {
                        "entry": "./dist/client.js",
                        "inject": [
                            "@deepseek-ai/dsh-client-ui-sidebar-documentpreview",
                            "@deepseek-ai/dsh-client-ui-plugin-manager",
                            "@deepseek-ai/dsh-client-ui-settings-plugins",
                        ],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    (univer_nested / "package.json").write_text(
        json.dumps({"name": "nested-sheet-formula", "version": "1.2.0", "main": "index.js"}),
        encoding="utf-8",
    )
    (univer_nested / "index.js").write_text("module.exports = {};\n", encoding="utf-8")

    # gongwen-skill：验证 drop_client 彻底剥离 dsh.client，清除 appKind / compatibility / engines / publishConfig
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

    # dsh-drawai：验证 drop_dependencies: ["npm"] 移除误声明依赖且跳过顶层 node_modules/npm
    draw_dir = nm / "dsh-drawai"
    draw_dir.mkdir(parents=True)
    (draw_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-drawai",
                "version": "0.4.10",
                "engines": {"node": ">=22.0.0"},
                "dependencies": {"npm": "^10.0.0", "mxgraph-lite": "1.0.0"},
                "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
            }
        ),
        encoding="utf-8",
    )
    fake_npm_cli = nm / "npm"
    fake_npm_cli.mkdir(parents=True)
    (fake_npm_cli / "package.json").write_text(json.dumps({"name": "npm", "version": "10.8.0"}), encoding="utf-8")

    # 已存在于 manifest.json 的依赖（不应重复打包）
    dup_dir = nm / "already-in-market"
    dup_dir.mkdir(parents=True)
    (dup_dir / "package.json").write_text(
        json.dumps({"name": "already-in-market", "version": "1.0.0"}),
        encoding="utf-8",
    )

    # scoped 社区插件（验证 scope__pkg-ver.tgz 零冲突命名）
    sp_dir = nm / "@showin2333" / "dsh-plugin-share-image"
    sp_dir.mkdir(parents=True)
    (sp_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "@showin2333/dsh-plugin-share-image",
                "version": "1.1.3",
                "engines": {"node": ">=20"},
                "peerDependencies": {"@deepseek-ai/dsh-client-ui-slots": "~0.2.0"},
                "dsh": {"client": {"entry": "./dist/client.js"}},
            }
        ),
        encoding="utf-8",
    )

    summary = cb.pack_stage_directory(stage_dir, out_dir)
    pkgs = summary["manifest"]["packages"]

    assert pkgs["dsh-univer-office"] == "dsh-univer-office-0.6.2.tgz"
    assert pkgs["nested-sheet-formula"] == "nested-sheet-formula-1.2.0.tgz"
    assert pkgs["gongwen-skill"] == "gongwen-skill-2.17.0.tgz"
    assert pkgs["dsh-drawai"] == "dsh-drawai-0.4.10.tgz"
    assert pkgs["@showin2333/dsh-plugin-share-image"] == "showin2333__dsh-plugin-share-image-1.1.3.tgz"
    assert "npm" not in pkgs
    assert not (out_dir / "already-in-market-1.0.0.tgz").exists()

    # 解压核验 dsh-univer-office tgz（剥离 ui-plugin-manager/ui-settings-plugins 与 engines，无嵌套 node_modules）
    with tarfile.open(out_dir / "dsh-univer-office-0.6.2.tgz", "r:gz") as tf:
        assert all("node_modules" not in n.split("/") for n in tf.getnames())
        univer_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert univer_pkg["dsh"]["kind"] == "plugin"
        assert "appKind" not in univer_pkg["dsh"]
        assert "engines" not in univer_pkg
        assert univer_pkg["dsh"]["client"]["inject"] == [
            "@deepseek-ai/dsh-client-ui-sidebar-documentpreview"
        ]
        assert univer_pkg["peerDependencies"]["@deepseek-ai/dsh-service-agent"] == "*"
        assert univer_pkg["peerDependenciesMeta"]["@deepseek-ai/dsh-service-agent"] == {"optional": True}
        assert univer_pkg["peerDependencies"]["react"] == "^18.0.0"
        assert univer_pkg["peerDependenciesMeta"]["react"] == {"optional": True}

    # 解压核验 gongwen-skill tgz 元数据清洗
    with tarfile.open(out_dir / "gongwen-skill-2.17.0.tgz", "r:gz") as tf:
        gw_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert "client" not in gw_pkg["dsh"]
        assert gw_pkg["dsh"]["kind"] == "plugin"
        assert "appKind" not in gw_pkg["dsh"]
        assert "compatibility" not in gw_pkg["dsh"]
        assert "engines" not in gw_pkg
        assert "publishConfig" not in gw_pkg
        assert gw_pkg["dsh"]["bundle"]["patch"] == "./cordis.patch.yml"

    # 解压核验 dsh-drawai 已剥离 npm 重依赖，且传递子依赖不注入 dsh.kind
    with tarfile.open(out_dir / "dsh-drawai-0.4.10.tgz", "r:gz") as tf:
        draw_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert "npm" not in draw_pkg["dependencies"]
        assert draw_pkg["dependencies"]["mxgraph-lite"] == "1.0.0"

    with tarfile.open(out_dir / "nested-sheet-formula-1.2.0.tgz", "r:gz") as tf:
        sub_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert "dsh" not in sub_pkg


def test_community_bundles_jupyterhub_subpath_and_slot_sanitization(tmp_path):
    """验证 community-bundles.py 为社区插件注入 /user/<name> 子路径前缀、屏蔽 Univer 底层路径并剥离 MarkPilot 多余入口。"""
    cb = _load_script_module("community_bundles_subpath", "deploy/instance/community-bundles.py")

    # 1. dsh-univer-office: client.js + viewer/index.html + viewer/assets/index-*.js
    u_dir = tmp_path / "dsh-univer-office"
    (u_dir / "lib").mkdir(parents=True)
    (u_dir / "artifacts" / "viewer" / "assets").mkdir(parents=True)
    (u_dir / "lib" / "client.js").write_text(
        """
    var UniverApiError = class extends Error {};
    async function request(path, init) {
      const response = await fetch(`${window.location.origin}${path}`, init);
      return response.json();
    }
    function localizeViewerUrl(url) {
      const target = new URL(url, window.location.origin);
      return target.toString();
    }
    const meta = { className: "uvf_panelMeta", title: props.file, children: props.file };
""",
        encoding="utf-8",
    )
    (u_dir / "artifacts" / "viewer" / "index.html").write_text(
        '<script type="module" src="/univer-viewer/assets/index-DYkymg9f.js"></script>'
        '<link rel="stylesheet" href="/univer-viewer/assets/index-C9QG__bR.css">',
        encoding="utf-8",
    )
    (u_dir / "artifacts" / "viewer" / "assets" / "index-DYkymg9f.js").write_text(
        'var LNe=`/univer-viewer`,RNe=`${LNe}/ws`,zNe=`${LNe}/runtime-config`;'
        'function KNe(){let e=location.pathname;return e===`/univer-viewer`||e.startsWith(`/univer-viewer/`)}'
        'function qNe(e){let t=new URL(e,location.origin),n=new URL(RNe,location.origin);return n.searchParams.set(`target`,`${t.pathname}${t.search}`),n.toString()}'
        'class aHr{static sameOriginGateway(t,n,r){return new aHr(t,location.origin,`/uf/${n}`,r)}}',
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(u_dir, "dsh-univer-office")
    first_u_client = (u_dir / "lib" / "client.js").read_text("utf-8")
    cb.patch_plugin_jupyterhub_subpath(u_dir, "dsh-univer-office")
    assert (u_dir / "lib" / "client.js").read_text("utf-8") == first_u_client
    assert "__dshWithSubpath(path)" in first_u_client
    assert "__dshWithSubpath(url)" in first_u_client
    assert "__dshCleanWorkspacePath(props.file)" in first_u_client
    assert "./assets/index-DYkymg9f.js" in (u_dir / "artifacts" / "viewer" / "index.html").read_text("utf-8")
    v_js = (u_dir / "artifacts" / "viewer" / "assets" / "index-DYkymg9f.js").read_text("utf-8")
    assert 'pathname.replace(/^\\/user\\/[^/]+/,"")' in v_js
    assert '(location.origin+(typeof location!=="undefined"' in v_js

    # 2. dsh-markdown-editor-typora & dsh-genui & meow-memory
    mp_dir = tmp_path / "dsh-markdown-editor-typora"
    (mp_dir / "lib").mkdir(parents=True)
    (mp_dir / "renderer-cm6").mkdir(parents=True)
    (mp_dir / "lib" / "client.js").write_text(
        'const API_BASE = "/dsh-markdown-editor-typora/api/";\n'
        'const FRAME_SRC = "/dsh-markdown-editor-typora/renderer-cm6/index.html";\n'
        'runEffect(() => ctx.slots.inject("sidebar.panellist", () => {}), "sidebar");\n'
        'runEffect(() => ctx.slots.inject("settings.section", () => {}), "settings");\n'
        'ctx.effect(() => installPanelEntryShortcut(), "panel");\n',
        encoding="utf-8",
    )
    (mp_dir / "renderer-cm6" / "dsh-bridge.js").write_text(
        "function img(){ return '/dsh-markdown-editor-typora/img/'; }\n",
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(mp_dir, "dsh-markdown-editor-typora")
    mp_js = (mp_dir / "lib" / "client.js").read_text("utf-8")
    assert 'false && runEffect(() => ctx.slots.inject("sidebar.panellist",' in mp_js
    assert 'false && runEffect(() => ctx.slots.inject("settings.section",' in mp_js
    assert '/dsh-markdown-editor-typora/renderer-cm6/index.html");' in mp_js
    assert "window.location.pathname.match" in (mp_dir / "renderer-cm6" / "dsh-bridge.js").read_text("utf-8")

    gen_dir = tmp_path / "dsh-genui"
    (gen_dir / "lib").mkdir(parents=True)
    (gen_dir / "lib" / "client.js").write_text(
        'const GENUI_RUNTIME_URL = "/dsh-genui/runtime.js";\n'
        'const GENUI_PROMPT_CONTROL_URL = "/api/dsh-genui/prompt";\n',
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(gen_dir, "dsh-genui")
    gen_js = (gen_dir / "lib" / "client.js").read_text("utf-8")
    assert 'window.location.pathname.match' in gen_js

    for check_js in (
        u_dir / "lib" / "client.js",
        u_dir / "artifacts" / "viewer" / "assets" / "index-DYkymg9f.js",
        mp_dir / "lib" / "client.js",
        mp_dir / "renderer-cm6" / "dsh-bridge.js",
        gen_dir / "lib" / "client.js",
    ):
        chk = subprocess.run(["node", "--check", str(check_js)], capture_output=True, text=True, check=False)
        assert chk.returncode == 0, f"JS syntax error in {check_js}: {chk.stderr}"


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
    )
    return {
        "client": TestClient(app),
        "engine": engine,
        "catalog": catalog,
        "library": library,
    }


def test_catalog_15_workbench_plugins_retired_cleanup_and_ops_governance(plugins_loop_env):
    """验证 15 款工作台插件种子（8 默认 + 7 按需）、退役项启动自动清零、员工端启停与实例履约对账及 /ops 治理。"""
    client: TestClient = plugins_loop_env["client"]
    engine = plugins_loop_env["engine"]
    catalog: CatalogStore = plugins_loop_env["catalog"]

    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"Authorization": "token inst-alice"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 验证 8 名内置数字员工、0 内置通用 MCP（toolkit_mcp 已退役）、全员默认内置 skill-platform-help
    assert len(BUILTIN_DIGITAL_EMPLOYEES) == 8
    assert all(b["item"] != "preset-platform-guide" for b in BUILTIN_DIGITAL_EMPLOYEES)
    assert BUILTIN_GENERAL_MCPS == []
    assert [s["item"] for s in BUILTIN_GENERAL_SKILLS] == ["skill-platform-help"]
    assert BUILTIN_GENERAL_SKILLS[0]["default_enabled"] is True

    # 模拟存量数据库残留已退役旧插件/旧专员/旧连接器与用户启用记录，调用 seed_builtins() 自动彻底清零
    legacy_retired_samples = [
        ("dsh-office-tools", "plugin"),
        ("dsh-excel-chat", "plugin"),
        ("@tt-a1i/archify-dsh", "plugin"),
        ("dsh-context", "plugin"),
        ("mcp-office-toolkit", "mcp"),
        ("preset-platform-guide", "preset"),
        ("skill-sgcc-gongwen", "skill"),
    ]
    with engine.begin() as conn:
        for r_id, r_cat in legacy_retired_samples:
            assert r_id in RETIRED_BUILTIN_IDS
            conn.execute(
                text(
                    "INSERT INTO catalog_items (item, category, kind, title, default_enabled, source)"
                    " VALUES (:it, :cat, :cat, :it, 1, 'builtin')"
                ),
                {"it": r_id, "cat": r_cat},
            )
            conn.execute(
                text("INSERT INTO user_enables (username, item, state) VALUES ('alice', :it, 'enabled')"),
                {"it": r_id},
            )
    catalog.seed_builtins()
    all_items_after_seed = {r["item"] for r in catalog.list_all()}
    assert all_items_after_seed.isdisjoint(RETIRED_BUILTIN_IDS)
    with engine.connect() as conn:
        leftover_enables = {
            row[0] for row in conn.execute(text("SELECT item FROM user_enables WHERE username = 'alice'")).all()
        }
    assert leftover_enables.isdisjoint(RETIRED_BUILTIN_IDS)

    # 2. 验证 15 款工作台插件（8 默认开启 + 7 按需开启）
    assert len(BUILTIN_WORKBENCH_PLUGINS) == 15
    plugin_rows = catalog.list_all(category="plugin")
    assert len(plugin_rows) == 15

    default_on = {r["item"] for r in plugin_rows if r["default_enabled"]}
    optional_off = {r["item"] for r in plugin_rows if not r["default_enabled"]}
    assert default_on == {
        "@deepseek-ai/dsh-experimental-session-titles-bundle",
        "@deepseek-ai/dsh-experimental-session-search",
        "dsh-univer-office",
        "dsh-markdown-editor-typora",
        "dsh-file-review",
        "dsh-genui",
        "dsh-message-rewind",
        "@showin2333/dsh-plugin-share-image",
    }
    assert optional_off == {
        "gongwen-skill",
        "dsh-drawai",
        "dsh-mask",
        "dsh-notify-me",
        "dsh-deepread",
        "dsh-agent-compare",
        "meow-memory",
    }

    # 上架一个业务应用（category='app'），确认业务应用绝不混入 GET /api/catalog，而 15 款工作台插件与 skill-platform-help 全部在列
    catalog.upsert_item(
        "admin",
        item="dsh-web-supervision",
        category="app",
        kind="plugin",
        title="智能督办",
        version="1.0.6",
        visibility_mode="public",
        default_enabled=True,
        spec={"version": "1.0.6", "appKind": "business-app"},
    )
    user_cat = client.get("/api/catalog", headers=alice_brw).json()["items"]
    user_cat_by_item = {r["item"]: r for r in user_cat}
    assert "dsh-web-supervision" not in user_cat_by_item
    assert user_cat_by_item["skill-platform-help"]["enabled"] is True
    for p in BUILTIN_WORKBENCH_PLUGINS:
        assert p["item"] in user_cat_by_item
        assert user_cat_by_item[p["item"]]["category"] == "plugin"
        assert user_cat_by_item[p["item"]]["enabled"] is p["default_enabled"]

    # 实例履约接口 GET /api/instance/market：初始包含 8 个默认开启插件 + 8 名数字员工 + skill-platform-help + 1 个业务应用，不含 7 个按需插件
    inst_mkt_1 = {r["item"]: r for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    assert inst_mkt_1["dsh-web-supervision"]["category"] == "app"
    assert inst_mkt_1["skill-platform-help"]["kind"] == "skill"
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
        "npm_name": "gongwen-skill",
        "registry": "http://verdaccio:4873",
    }
    assert "dsh-message-rewind" not in inst_mkt_2

    # 管理员在 /ops 按类别查询并更新带 @scope 的工作台插件组织可见范围
    adm_plugins = client.get("/api/admin/catalog?category=plugin", headers=adm_brw).json()["items"]
    assert len(adm_plugins) == 15
    r_patch = client.patch(
        "/api/admin/catalog/%40showin2333/dsh-plugin-share-image",
        headers=adm_brw,
        json={"visibility_mode": "orgs", "org_ids": ["d_xt"], "default_enabled": True},
    )
    assert r_patch.status_code == 200, r_patch.text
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


def test_host_app_vs_plugin_isolation_retired_pruning_and_fulfill_cleanup(tmp_path):
    """验证 dsh-web-market/host.js 隔离 app/plugin、自动清退退役技能/插件，以及 fulfill-plugins.sh 卸载存量退役插件。"""
    dsh_home = tmp_path / "dsh_home"
    web_profile = dsh_home / "profiles" / "web"
    web_profile.mkdir(parents=True)
    (web_profile / "package.json").write_text(
        json.dumps(
            {
                "dependencies": {
                    "dsh-web-market": "file:/opt/dsh-plugins/dsh-web-market/",
                    "dsh-web-supervision": "1.0.6",
                    "dsh-office-tools": "1.0.8",
                    "dsh-univer-office": "0.6.2",
                    "@showin2333/dsh-plugin-share-image": "1.1.3",
                }
            }
        ),
        encoding="utf-8",
    )

    # 模拟存量卷残留已退役空壳技能目录 ~/.dsh/skills/skill-sgcc-gongwen
    stale_skill_dir = dsh_home / "skills" / "skill-sgcc-gongwen"
    stale_skill_dir.mkdir(parents=True)
    (stale_skill_dir / "SKILL.md").write_text("legacy gongwen shell", encoding="utf-8")

    host_js = REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js"
    probe = f"""
import {{ pathToFileURL }} from 'node:url';

globalThis.fetch = async (url) => {{
  const u = String(url);
  if (u.endsWith('/api/instance/market')) {{
    return new Response(JSON.stringify({{
      items: [
        {{ item: 'dsh-web-supervision', category: 'app', kind: 'plugin', title: '智能督办', version: '1.0.6', spec: {{ version: '1.0.6', appKind: 'business-app' }} }},
        {{ item: 'dsh-univer-office', category: 'plugin', kind: 'plugin', title: 'Office 表格与文档可视化编辑 (Univer)', version: '0.6.2', spec: {{ version: '0.6.2', registry: 'http://verdaccio:4873' }} }},
        {{ item: '@showin2333/dsh-plugin-share-image', category: 'plugin', kind: 'plugin', title: '对话勾选导出分享长图', version: '1.1.3', spec: {{ version: '1.1.3', registry: 'http://verdaccio:4873' }} }},
        {{ item: 'dsh-office-tools', category: 'plugin', kind: 'plugin', title: '已退役旧Office插件', version: '1.0.8', spec: {{ version: '1.0.8', registry: 'http://verdaccio:4873' }} }},
        {{ item: 'skill-platform-help', category: 'skill', kind: 'skill', title: '平台使用帮助', version: '2.6.0', spec: {{ skill_md: '# 平台使用帮助\\n图文操作指引正文' }} }},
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
await new Promise((r) => setTimeout(r, 40));

const catData = await (await routes.get('/api/dsh-web-market/catalog')(new Request('http://127.0.0.1/api/dsh-web-market/catalog'))).json();
const appsData = await (await routes.get('/api/dsh-web-market/apps')(new Request('http://127.0.0.1/api/dsh-web-market/apps'))).json();
const pluginClientAttempt = await routes.get('/api/dsh-web-market/app-client')(new Request('http://127.0.0.1/api/dsh-web-market/app-client?item=dsh-univer-office'));

console.log(JSON.stringify({{
  catApps: catData.apps.map((a) => a.item),
  catPlugins: catData.plugins,
  catSkills: catData.skills.map((s) => s.id),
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
    assert set(out["catPlugins"]) == {"dsh-univer-office", "@showin2333/dsh-plugin-share-image"}
    assert "dsh-office-tools" not in out["catPlugins"]
    assert out["catSkills"] == ["skill-platform-help"]
    assert out["pluginClientStatus"] == 403

    # 已退役技能目录被自动清退，内置 skill-platform-help 自动补齐 YAML frontmatter 落盘
    assert not stale_skill_dir.exists()
    help_skill_md = (dsh_home / "skills" / "skill-platform-help" / "SKILL.md").read_text("utf-8")
    assert help_skill_md.startswith("---\nname: skill-platform-help\n")
    assert "图文操作指引正文" in help_skill_md

    # 2. 验证 fulfill-plugins.sh 启动履约对账：先 remove 存量卷里不在声明清单的旧包 dsh-office-tools，保留 file: 系统插件，安装新插件 dsh-file-review@0.9.1
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir(parents=True)
    dsh_calls_log = tmp_path / "dsh_cli_calls.log"
    fake_market_json = tmp_path / "market_resp.json"
    fake_market_json.write_text(
        json.dumps(
            {
                "items": [
                    {"item": "dsh-web-supervision", "kind": "plugin", "spec": {"version": "1.0.6"}},
                    {"item": "dsh-univer-office", "kind": "plugin", "spec": {"version": "0.6.2"}},
                    {"item": "@showin2333/dsh-plugin-share-image", "kind": "plugin", "spec": {"version": "1.1.3"}},
                    {"item": "dsh-file-review", "kind": "plugin", "spec": {"version": "0.9.1"}},
                ]
            }
        ),
        encoding="utf-8",
    )
    curl_shim = fake_bin / "curl"
    curl_shim.write_text(f"#!/bin/sh\ncat {json.dumps(str(fake_market_json))}\n", encoding="utf-8")
    curl_shim.chmod(0o755)

    dsh_shim = fake_bin / "dsh"
    dsh_shim.write_text(
        f"""#!/bin/sh
echo "$*" >> {json.dumps(str(dsh_calls_log))}
if [ "$1" = "plugin" ] && [ "$4" = "remove" ]; then
  python3 -c '
import json, sys
p, pkg = sys.argv[1], sys.argv[2]
d = json.load(open(p, encoding="utf-8"))
d.get("dependencies", {{}}).pop(pkg, None)
open(p, "w", encoding="utf-8").write(json.dumps(d, indent=2))
' "$DSH_HOME/profiles/web/package.json" "$5"
fi
exit 0
""",
        encoding="utf-8",
    )
    dsh_shim.chmod(0o755)

    fulfill_env = os.environ.copy()
    fulfill_env.update(
        {
            "PATH": f"{fake_bin}:{fulfill_env.get('PATH', '')}",
            "DSH_HOME": str(dsh_home),
            "DSH_PLATFORM_URL": "http://platform-mock:8000",
            "JUPYTERHUB_API_TOKEN": "inst-alice",
        }
    )
    subprocess.run(
        ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
        env=fulfill_env,
        check=True,
    )
    logged_cmds = dsh_calls_log.read_text("utf-8").splitlines()
    assert logged_cmds == [
        "plugin --profile web remove dsh-office-tools",
        "plugin --profile web add -w dsh-file-review@0.9.1",
    ]
    updated_deps = json.loads((web_profile / "package.json").read_text("utf-8"))["dependencies"]
    assert "dsh-office-tools" not in updated_deps
    assert updated_deps["dsh-web-market"] == "file:/opt/dsh-plugins/dsh-web-market/"

    # 3. 校验前端与 /ops 源码及编译包契约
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


def test_local_workspace_citation_staging_employee_folder_prompt_and_index_sync(plugins_loop_env, tmp_path):
    """验证 @个人资料库 同源本地文件引用落盘至 资料库引用/、越界路径拦截、专员文件夹提示词引导及索引同步跳过 资料库引用/。"""
    client: TestClient = plugins_loop_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"Authorization": "token inst-alice"}

    ws_root = tmp_path / "工作空间"
    dsh_home = tmp_path / "dsh_home"
    (ws_root / "个人上传与笔记").mkdir(parents=True)
    (ws_root / "技术方案与架构专员").mkdir(parents=True)
    dsh_home.mkdir(parents=True)

    xlsx_bytes = _make_xlsx_bytes()
    drawio_bytes = (
        '<mxfile host="intranet"><diagram name="审批流">'
        '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
        '<mxCell id="2" value="跨部门工单流转节点" vertex="1" parent="1"/></root></mxGraphModel>'
        "</diagram></mxfile>"
    ).encode("utf-8")
    (ws_root / "个人上传与笔记" / "项目进度与预算跟踪表.xlsx").write_bytes(xlsx_bytes)
    (ws_root / "技术方案与架构专员" / "工单审批流程图.drawio").write_bytes(drawio_bytes)

    outside_secret = tmp_path / "outside_secret.docx"
    outside_secret.write_bytes(b"PK\x03\x04secret")

    market_host_js = REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js"
    market_probe = f"""
import {{ pathToFileURL }} from 'node:url';

globalThis.fetch = async (url) => {{
  const u = String(url);
  if (u.endsWith('/api/instance/market')) {{
    return new Response(JSON.stringify({{
      items: [
        {{
          item: 'preset-doc-writer',
          category: 'preset',
          kind: 'preset',
          title: '公文拟稿专员',
          spec: {{ presetId: 'doc-writer', title: '公文拟稿专员', mcps: ['platform'] }},
        }},
      ]
    }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
  }}
  if (u.endsWith('/api/workshop/items')) {{
    return new Response(JSON.stringify({{ items: [] }}), {{ status: 200, headers: {{ 'content-type': 'application/json' }} }});
  }}
  return new Response(JSON.stringify({{ error: 'not_found' }}), {{ status: 404 }});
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
await routes.get('/api/dsh-web-market/hot-sync')(new Request('http://127.0.0.1/api/dsh-web-market/hot-sync', {{ method: 'POST', body: '{{}}' }}));

const equipRes = await routes.get('/api/dsh-web-market/session-equip')(
  new Request('http://127.0.0.1/api/dsh-web-market/session-equip', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{
      sessionId: 'sess-office-1',
      skills: [],
      mcps: [],
      citations: [
        {{ id: '个人上传与笔记/项目进度与预算跟踪表.xlsx', relPath: '个人上传与笔记/项目进度与预算跟踪表.xlsx', title: '项目进度与预算跟踪表.xlsx', ext: '.xlsx' }},
        {{ id: '技术方案与架构专员/工单审批流程图.drawio', relPath: '技术方案与架构专员/工单审批流程图.drawio', title: '../../工单审批流程图.drawio', ext: '.drawio' }},
        {{ id: '../outside_secret.docx', relPath: '../outside_secret.docx', title: 'outside_secret.docx', ext: '.docx' }},
      ],
    }}),
  }})
);
const equipJson = await equipRes.json();
const promptText = promptProvider.text({{
  sessionId: 'sess-office-1',
  session: {{ id: 'sess-office-1', header: {{ agentPreset: 'doc-writer' }} }},
}});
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

    # 1. 本人工作空间内的 .xlsx 与 .drawio 零网络开销同步至 资料库引用/<安全文件名>，越界 ../outside_secret.docx 绝不落盘
    staged_xlsx = ws_root / "资料库引用" / "项目进度与预算跟踪表.xlsx"
    staged_drawio = ws_root / "资料库引用" / "工单审批流程图.drawio"
    assert staged_xlsx.read_bytes() == xlsx_bytes
    assert staged_drawio.read_bytes() == drawio_bytes
    assert not (ws_root / "资料库引用" / "outside_secret.docx").exists()

    prompt_text = res_market["promptText"]
    assert "已在工作区 `资料库引用/项目进度与预算跟踪表.xlsx` 备好原文件工作副本" in prompt_text
    assert "已在工作区 `资料库引用/工单审批流程图.drawio` 备好原文件工作副本" in prompt_text
    assert "/home/dsh/工作空间/公文拟稿专员/" in prompt_text
    assert "严禁创建 YYYY-MM 日期文件夹" in prompt_text
    assert "资料库 → 公文拟稿专员" in prompt_text
    assert "切勿直接覆盖 `资料库引用/` 下的原件副本" in prompt_text
    assert "OnlyOffice" not in prompt_text
    assert "我的空间" not in prompt_text
    assert "outside_secret.docx` 备好原文件工作副本" not in prompt_text

    # 2. 模拟专员在 公文拟稿专员/ 下产出新 .drawio 与 .mm 导图，验证 dsh-web-library/host.js 严格跳过 资料库引用/ 并同步至平台个人检索库
    out_dir = ws_root / "公文拟稿专员"
    out_dir.mkdir(parents=True)
    new_drawio_bytes = drawio_bytes.replace(
        "跨部门工单流转节点".encode("utf-8"),
        "二期优化会签流转节点".encode("utf-8"),
    )
    new_mm_bytes = '<map version="1.0.1"><node TEXT="制度精读导图"><node TEXT="分级授权职责边界"/></node></map>'.encode(
        "utf-8"
    )
    (out_dir / "工单审批流程图_优化版.drawio").write_bytes(new_drawio_bytes)
    (out_dir / "制度核心要点导图.mm").write_bytes(new_mm_bytes)

    lib_host_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    lib_probe = f"""
import {{ createPersonalIndexSyncer }} from {json.dumps(lib_host_url)};

let capturedBody = null;
const syncer = createPersonalIndexSyncer({{
  platformUrl: 'http://platform:8000',
  token: 'inst-alice',
  wsRoot: {json.dumps(str(ws_root))},
  cacheFile: {json.dumps(str(dsh_home / '.lib-cache.json'))},
  fetchImpl: async (_url, init) => {{
    capturedBody = JSON.parse(init.body);
    return new Response(JSON.stringify({{ ok: true, synced: capturedBody.items.length, pruned: 0 }}), {{ status: 200 }});
  }},
}});

await syncer();
console.log(JSON.stringify(capturedBody));
"""
    proc_lib = subprocess.run(
        ["node", "--input-type=module", "-e", lib_probe],
        capture_output=True,
        text=True,
        check=True,
    )
    sync_body = json.loads(proc_lib.stdout.strip().splitlines()[-1])
    synced_paths = {it["rel_path"] for it in sync_body["items"]}
    assert {
        "个人上传与笔记/项目进度与预算跟踪表.xlsx",
        "技术方案与架构专员/工单审批流程图.drawio",
        "公文拟稿专员/工单审批流程图_优化版.drawio",
        "公文拟稿专员/制度核心要点导图.mm",
    } == synced_paths
    assert not any("资料库引用" in p for p in synced_paths)

    # 将同步载荷真实写入平台 /api/library/personal/sync，验证 .drawio / .mm / .xlsx 全文均可被 alice 检索
    r_sync = client.post("/api/library/personal/sync", headers=alice_inst, json=sync_body)
    assert r_sync.status_code == 200, r_sync.text
    assert r_sync.json()["synced"] == 4

    for q_kw, exp_path in [
        ("二期优化会签流转节点", "公文拟稿专员/工单审批流程图_优化版.drawio"),
        ("分级授权职责边界", "公文拟稿专员/制度核心要点导图.mm"),
        ("二期验收", "个人上传与笔记/项目进度与预算跟踪表.xlsx"),
    ]:
        hits = client.get(f"/api/library/personal/search?q={q_kw}", headers=alice_brw).json()["items"]
        assert any(h["rel_path"] == exp_path for h in hits), f"missing hit for {q_kw}: {hits}"


def test_subpath_wss_markpilot_and_delayed_connection_inject(tmp_path):
    """锁定 Univer WSS 不被 $He 降级为 ws:、HNe 携带 /user/<name>、MarkPilot 禁用双栏挤压抽屉，以及 dsh-web-recover/workspace 支持 Cordis 延迟 connection 注入。"""
    cb = _load_script_module("community_bundles_subpath", "deploy/instance/community-bundles.py")

    univer_dir = tmp_path / "dsh-univer-office"
    viewer_assets = univer_dir / "artifacts" / "viewer" / "assets"
    viewer_assets.mkdir(parents=True)
    (univer_dir / "lib").mkdir(parents=True)
    (univer_dir / "lib" / "client.js").write_text('fetch(`${window.location.origin}${path}`, init)\n', encoding="utf-8")
    (univer_dir / "artifacts" / "viewer" / "index.html").write_text(
        '<script src="/univer-viewer/assets/index-test.js"></script>\n',
        encoding="utf-8",
    )
    sample_viewer_js = (
        "function HNe(){if(location.protocol!==`dsh-app:`)return location.origin;return BNe}"
        "function $He(e){let t=new URL(e,window.location.origin);return t.protocol=t.protocol===`https:`?`wss:`:`ws:`,t.toString()}"
    )
    (viewer_assets / "index-test.js").write_text(sample_viewer_js, encoding="utf-8")
    cb.patch_plugin_jupyterhub_subpath(univer_dir, "dsh-univer-office")
    patched_viewer = (viewer_assets / "index-test.js").read_text("utf-8")
    assert "return(location.origin+(typeof location" in patched_viewer
    assert "t.protocol===`https:`||t.protocol===`wss:`" in patched_viewer

    mp_dir = tmp_path / "dsh-markdown-editor-typora"
    (mp_dir / "lib").mkdir(parents=True)
    (mp_dir / "renderer-cm6").mkdir(parents=True)
    (mp_dir / "renderer-cm6" / "dsh-bridge.js").write_text("return '/dsh-markdown-editor-typora/img/';\n", encoding="utf-8")
    (mp_dir / "lib" / "client.js").write_text(
        "function layoutEnabled(storage) {\n"
        "  try {\n"
        "    var store = storage === undefined ? window.localStorage : storage;\n"
        "    return readSettings(store).enabled === true;\n"
        "  } catch (e) { return SETTINGS_DEFAULTS.enabled === true; }\n"
        "}\n",
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(mp_dir, "dsh-markdown-editor-typora")
    patched_mp = (mp_dir / "lib" / "client.js").read_text("utf-8")
    assert "readSettings(store).enabled === true" not in patched_mp
    assert "SETTINGS_DEFAULTS.enabled === true" not in patched_mp
    assert patched_mp.count("return false;") == 2

    recover_url = (REPO_ROOT / "deploy/instance/dsh-web-recover.mjs").as_uri()
    workspace_url = (REPO_ROOT / "deploy/instance/dsh-web-workspace.mjs").as_uri()
    probe = f"""
import * as recover from {json.dumps(recover_url)};
import * as workspace from {json.dumps(workspace_url)};

const registered = [];
const makeDelayedCtx = () => ({{
  connection: undefined,
  on: () => {{}},
  inject: (deps, cb) => {{
    if (deps.includes('connection')) {{
      cb({{
        effect: (fn) => fn(),
        connection: {{
          fetch: {{
            register: (spec) => registered.push({{ path: spec.path, requestBody: spec.requestBody, methods: spec.methods }}),
          }},
        }},
      }});
    }}
  }},
}});

recover.apply(makeDelayedCtx());
workspace.apply(makeDelayedCtx());
console.log(JSON.stringify(registered));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", probe],
        capture_output=True,
        text=True,
        check=True,
    )
    routes = json.loads(proc.stdout.strip().splitlines()[-1])
    assert {"path": "/api/dsh-web-recover/ping", "requestBody": "buffered", "methods": ["GET"]} in routes
    assert {"path": "/api/dsh-web-workspace/delete-session", "requestBody": "buffered", "methods": ["POST"]} in routes

