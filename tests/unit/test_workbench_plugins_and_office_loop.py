"""ADR 0006 单一清单 15 款工作台插件（8 默认 + 7 按需）、元数据净化、退役清理、app/plugin 隔离与个人资料库引用闭环单测。"""

from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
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
    """验证 plugins-manifest.json 驱动 2 款官方种子 + 8 款纯离线社区/定制插件（含去水印同源 dsh-univer-office@0.6.2 与 dsh-md-plus@0.6.2）、跨平台 optionalDependencies 裁剪、公网剥离与 SHA-1 重发。"""
    cb = _load_script_module("community_bundles", "deploy/instance/community-bundles.py")
    mb = _load_script_module("market_bundles", "deploy/instance/market-bundles.py")
    mpub = _load_script_module("market_publish", "deploy/instance/market-publish.py")

    dockerfile_txt = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    assert "COPY vendor-plugins /opt/dsh-web/vendor-plugins/" in dockerfile_txt
    assert "COPY community-bundles.py /opt/dsh-web/" in dockerfile_txt
    assert "RUN python3 /opt/dsh-web/community-bundles.py" in dockerfile_txt
    assert "/usr/bin/chromium" in dockerfile_txt
    assert "python-is-python3" in dockerfile_txt
    assert "python3-venv" in dockerfile_txt
    assert "ripgrep" in dockerfile_txt
    assert "PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright" in dockerfile_txt
    for pkg_kw in ("requests>=", "httpx>=", "python-dotenv>=", "jinja2>=", "chardet>=", "xlrd>=", "playwright>="):
        assert pkg_kw in dockerfile_txt
    pypi_df = (REPO_ROOT / "deploy/pypi/Dockerfile").read_text("utf-8")
    assert "--python-version 3.11 -d /opt/pypi-seed -r /tmp/seed-reqs.txt" in pypi_df
    assert "xlrd>=" in pypi_df
    assert dockerfile_txt.index("market-bundles.py") < dockerfile_txt.index("community-bundles.py")

    assert (REPO_ROOT / "deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz").is_file()
    assert (REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.2.0.tgz").is_file()

    verdaccio_cfg = (REPO_ROOT / "deploy/verdaccio/config.yaml").read_text("utf-8")
    assert "max_body_size: 150mb" in verdaccio_cfg

    # 1. 官方种子严格收敛为 4 款（0.3.0-rc.4 新增 session-auto-resume 与 timeline），剔除僵尸实验包
    assert mb.SEEDS == [
        "dsh-experimental-session-titles-bundle",
        "dsh-experimental-session-search",
        "dsh-session-auto-resume",
        "dsh-timeline",
    ]
    for official_name in (
        "@deepseek-ai/dsh-experimental-session-titles-bundle",
        "@deepseek-ai/dsh-experimental-session-search",
        "@deepseek-ai/dsh-session-auto-resume",
        "@deepseek-ai/dsh-timeline",
    ):
        seed_dir = tmp_path / official_name.split("/")[-1]
        seed_dir.mkdir(parents=True)
        (seed_dir / "package.json").write_text(
            json.dumps(
                {
                    "name": official_name,
                    "version": "0.3.0-rc.4",
                    "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
                }
            ),
            encoding="utf-8",
        )
        mb.enrich(seed_dir)
        enriched = json.loads((seed_dir / "package.json").read_text("utf-8"))
        assert enriched["dsh"]["kind"] == "plugin"
        assert enriched["dsh"]["market"]["title"]

    # 2. 社区/定制插件严格对齐 plugins-manifest.json 的 14 款纯离线版本（叠加 4 款官方扩展共 18 款）
    expected_14_community = [
        ("dsh-compaction-weave", "0.8.24"),
        ("dsh-univer-office", "0.6.2"),
        ("dsh-tool-search", "0.1.19"),
        ("dsh-md-plus", "0.6.2"),
        ("dsh-genui", "0.3.6"),
        ("dsh-message-rewind", "1.7.8"),
        ("@showin2333/dsh-plugin-share-image", "1.1.3"),
        ("dsh-prime-memory", "0.36.0"),
        ("dsh-sgcc-sso-auth", "2.2.0"),
        ("dsh-ask-selection", "0.2.1"),
        ("dsh-xmind-excel", "1.0.6"),
        ("dsh-ppt", "1.3.2"),
        ("@jeffreylong/dsh-mindmap", "0.2.1"),
        ("dsh-language-guard", "0.4.1"),
    ]
    assert cb.COMMUNITY_PLUGINS == expected_14_community

    # 2a. 验证 dsh-language-guard 内网净化：剥离客户端侧栏快切、写入 zh-CN / manual / C 档配置、清洗公网链接
    lg_dir = tmp_path / "sample-dsh-language-guard"
    (lg_dir / "lib").mkdir(parents=True)
    (lg_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-language-guard",
                "version": "0.4.1",
                "homepage": "https://github.com/58fly/dsh-language-guard#readme",
                "engines": {"node": "^22.19.0 || >=24.0.0", "dsh": ">=0.2.1-rc.2"},
                "peerDependencies": {
                    "@deepseek-ai/cordis": ">=4.0.5",
                    "@deepseek-ai/dsh-llm": ">=0.2.1-rc.2",
                    "@deepseek-ai/schemastery": ">=3.18.2",
                },
                "dsh": {
                    "bundle": {"patch": "./cordis.patch.yml"},
                    "client": {
                        "platform": "web",
                        "inject": [
                            "@deepseek-ai/dsh-client-ui-settings",
                            "@deepseek-ai/dsh-client-ui-sidebar",
                            "@deepseek-ai/dsh-client-ui-plugin-manager",
                        ],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    (lg_dir / "cordis.patch.yml").write_text("- insert:\n    - id: dsh-language-guard\n      name: dsh-language-guard\n", encoding="utf-8")
    (lg_dir / "lib" / "index.js").write_text(
        "export const Config = z.object({\n"
        "  languageMode: z\n"
        "    .union([z.const(''), z.const('auto'), z.const('manual')])\n"
        "    .default('')\n"
        "    .volatile(),\n"
        "  showQuickSwitch: z\n"
        "    .boolean()\n"
        "    .default(true)\n"
        "    .volatile(),\n"
        "});\n",
        encoding="utf-8",
    )
    lg_meta = cb.sanitize_package_meta(json.loads((lg_dir / "package.json").read_text("utf-8")), is_seed_plugin=True)
    assert "engines" not in lg_meta
    assert "client" not in lg_meta["dsh"]
    assert lg_meta["dsh"]["kind"] == "plugin"
    assert lg_meta["dsh"]["intranetSanitizeRev"] == cb._INTRANET_SANITIZE_REV
    assert lg_meta["peerDependencies"]["@deepseek-ai/dsh-llm"] == "*"
    (lg_dir / "package.json").write_text(json.dumps(lg_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    cb.sanitize_package_files(lg_dir, "dsh-language-guard")
    lg_patch_yml = (lg_dir / "cordis.patch.yml").read_text("utf-8")
    assert "languageMode: manual" in lg_patch_yml
    assert "targetLanguage: zh-CN" in lg_patch_yml
    assert "strength: B" in lg_patch_yml
    assert "preserveCodeTerms: true" in lg_patch_yml
    assert "showQuickSwitch: false" in lg_patch_yml
    lg_host_js = (lg_dir / "lib" / "index.js").read_text("utf-8")
    assert ".default('manual')" in lg_host_js
    assert ".default(false)" in lg_host_js
    assert "https://github.com" not in (lg_dir / "package.json").read_text("utf-8")

    # 2b. 验证 dsh-ppt / @jeffreylong/dsh-mindmap 离线与子路径补丁
    ppt_dir = tmp_path / "sample-dsh-ppt"
    (ppt_dir / "lib").mkdir(parents=True)
    (ppt_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-ppt",
                "version": "1.2.2",
                "dependencies": {"@stardustlc/dsh-updates": "^0.1.0", "zod": "^3.0.0"},
                "dsh": {"bundle": {"patch": "./cordis.patch.yml"}, "client": {"platform": "web"}},
            }
        ),
        encoding="utf-8",
    )
    (ppt_dir / "lib" / "index.js").write_text(
        "import { registerUpdates } from '@stardustlc/dsh-updates';\n"
        "export function apply(ctx) { registerUpdates(ctx, { name: 'dsh-ppt' }); installPptWorkbench(ctx, workbench); }\n",
        encoding="utf-8",
    )
    (ppt_dir / "lib" / "client.js").write_text(
        "function __stardustUpdatesJoin(host, React, require, participant) { poll(); }\n"
        "function footer(){ return React.createElement(__StardustPluginUpdatesFooter, { key: 'plugin-updates', React, name }); }\n"
        "export default { workbench: true };\n",
        encoding="utf-8",
    )
    ppt_meta = cb.sanitize_package_meta(json.loads((ppt_dir / "package.json").read_text("utf-8")), is_seed_plugin=True)
    assert "@stardustlc/dsh-updates" not in (ppt_meta.get("dependencies") or {})
    assert "client" in (ppt_meta.get("dsh") or {})
    cb.sanitize_package_files(ppt_dir, "dsh-ppt")
    assert (ppt_dir / "lib" / "client.js").is_file()
    ppt_host_out = (ppt_dir / "lib" / "index.js").read_text("utf-8")
    assert "@stardustlc/dsh-updates" not in ppt_host_out
    assert "installPptWorkbench(ctx, workbench);" in ppt_host_out
    ppt_client_out = (ppt_dir / "lib" / "client.js").read_text("utf-8")
    assert "return;" in ppt_client_out and "return null;" in ppt_client_out and "workbench" in ppt_client_out

    mm_dir = tmp_path / "sample-mindmap"
    mm_dir.mkdir(parents=True)
    (mm_dir / "package.json").write_text(json.dumps({"name": "@jeffreylong/dsh-mindmap", "version": "0.2.1"}), encoding="utf-8")
    (mm_dir / "client.js").write_text("export async function save(){ return fetch('/dsh-mindmap/save', {method:'POST'}); }\n", encoding="utf-8")
    cb.patch_plugin_jupyterhub_subpath(mm_dir, "@jeffreylong/dsh-mindmap")
    mm_out = (mm_dir / "client.js").read_text("utf-8")
    assert "__dshMindmapUrl" in mm_out and "fetch(__dshMindmapUrl('/dsh-mindmap/save')" in mm_out

    # 3. 验证 community-bundles.py 元数据清洗（跨平台 optionalDependencies 裁剪 / drop_client / engines / publishConfig）与嵌套闭包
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

    # dsh-univer-office + native binding：验证跨 OS optionalDependencies 仅保留实际存在的 linux-x64-gnu，裁剪未下载的 darwin-arm64
    univer_dir = nm / "dsh-univer-office"
    univer_dir.mkdir(parents=True)
    (univer_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-univer-office",
                "version": "0.6.2",
                "engines": {"node": ">=22.0.0", "dsh": "^0.2.0"},
                "dependencies": {
                    "@univerjs-pro/engine-formula-rust-binding": "1.3.1",
                    "already-in-market": "1.0.0",
                },
                "peerDependencies": {
                    "@deepseek-ai/dsh-service-agent": "^0.2.0",
                    "react": "^18.0.0",
                },
                "dsh": {
                    "bundle": {"patch": "./cordis.patch.yml"},
                    "client": {
                        "entry": "./lib/client.js",
                        "inject": [
                            "@deepseek-ai/dsh-client-ui-sidebar-documentpreview",
                        ],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    rust_bind = nm / "@univerjs-pro" / "engine-formula-rust-binding"
    rust_bind.mkdir(parents=True)
    (rust_bind / "package.json").write_text(
        json.dumps(
            {
                "name": "@univerjs-pro/engine-formula-rust-binding",
                "version": "1.3.1",
                "optionalDependencies": {
                    "@univerjs-pro/engine-formula-rust-binding-linux-x64-gnu": "1.3.1",
                    "@univerjs-pro/engine-formula-rust-binding-darwin-arm64": "1.3.1",
                },
            }
        ),
        encoding="utf-8",
    )
    rust_linux = nm / "@univerjs-pro" / "engine-formula-rust-binding-linux-x64-gnu"
    rust_linux.mkdir(parents=True)
    (rust_linux / "package.json").write_text(
        json.dumps({"name": "@univerjs-pro/engine-formula-rust-binding-linux-x64-gnu", "version": "1.3.1"}),
        encoding="utf-8",
    )

    # dsh-xmind-excel：验证 drop_client（规则驱动）与清除 appKind / compatibility / engines / publishConfig
    xmind_dir = nm / "dsh-xmind-excel"
    xmind_dir.mkdir(parents=True)
    (xmind_dir / "cordis.patch.yml").write_text("- insert:\n  - id: xmind\n    name: ./host.js\n", encoding="utf-8")
    (xmind_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-xmind-excel",
                "version": "1.0.6",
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
    orig_xmind_san = dict((cb.COMMUNITY_PLUGIN_SPECS.get("dsh-xmind-excel") or {}).get("sanitize") or {})
    cb.COMMUNITY_PLUGIN_SPECS["dsh-xmind-excel"]["sanitize"] = {**orig_xmind_san, "drop_client": True}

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

    try:
        summary = cb.pack_stage_directory(stage_dir, out_dir)
    finally:
        cb.COMMUNITY_PLUGIN_SPECS["dsh-xmind-excel"]["sanitize"] = orig_xmind_san
    pkgs = summary["manifest"]["packages"]

    assert pkgs["dsh-univer-office"] == "dsh-univer-office-0.6.2.tgz"
    assert pkgs["@univerjs-pro/engine-formula-rust-binding"] == "univerjs-pro__engine-formula-rust-binding-1.3.1.tgz"
    assert pkgs["@univerjs-pro/engine-formula-rust-binding-linux-x64-gnu"] == "univerjs-pro__engine-formula-rust-binding-linux-x64-gnu-1.3.1.tgz"
    assert pkgs["dsh-xmind-excel"] == "dsh-xmind-excel-1.0.6.tgz"
    assert pkgs["@showin2333/dsh-plugin-share-image"] == "showin2333__dsh-plugin-share-image-1.1.3.tgz"
    assert not (out_dir / "already-in-market-1.0.0.tgz").exists()

    # 解压核验 dsh-univer-office 与原生绑定 optionalDependencies 裁剪
    with tarfile.open(out_dir / "dsh-univer-office-0.6.2.tgz", "r:gz") as tf:
        assert all("node_modules" not in n.split("/") for n in tf.getnames())
        u_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert u_pkg["dsh"]["kind"] == "plugin"
        assert "appKind" not in u_pkg["dsh"]
        assert "engines" not in u_pkg
        assert u_pkg["peerDependencies"]["@deepseek-ai/dsh-service-agent"] == "*"
        assert u_pkg["peerDependenciesMeta"]["@deepseek-ai/dsh-service-agent"] == {"optional": True}
        assert u_pkg["peerDependenciesMeta"]["react"] == {"optional": True}

    with tarfile.open(out_dir / "univerjs-pro__engine-formula-rust-binding-1.3.1.tgz", "r:gz") as tf:
        rb_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert list(rb_pkg["optionalDependencies"].keys()) == [
            "@univerjs-pro/engine-formula-rust-binding-linux-x64-gnu"
        ]
        assert "dsh" not in rb_pkg

    # 解压核验 dsh-xmind-excel tgz 元数据清洗
    with tarfile.open(out_dir / "dsh-xmind-excel-1.0.6.tgz", "r:gz") as tf:
        xmind_pkg = json.loads(tf.extractfile("package/package.json").read())
        assert "client" not in xmind_pkg["dsh"]
        assert xmind_pkg["dsh"]["kind"] == "plugin"
        assert "appKind" not in xmind_pkg["dsh"]
        assert "compatibility" not in xmind_pkg["dsh"]
        assert "engines" not in xmind_pkg
        assert "publishConfig" not in xmind_pkg
        assert xmind_pkg["dsh"]["bundle"]["patch"] == "./cordis.patch.yml"

    # 验证 market-publish.py 按 SHA-1 比对同版本号补丁包强制重发
    sample_tgz = out_dir / "dsh-univer-office-0.6.2.tgz"
    assert len(mpub.tgz_sha1(sample_tgz)) == 40
    assert "dist.shasum" in (REPO_ROOT / "deploy/instance/market-publish.py").read_text("utf-8") or "remote_shasum" in (REPO_ROOT / "deploy/instance/market-publish.py").read_text("utf-8")


def test_community_bundles_jupyterhub_subpath_and_intranet_purification(tmp_path):
    """验证 community-bundles.py 对真实 dsh-univer-office-0.6.2.tgz（6 处子路径/WS隧道/零遥测/Chromium）、dsh-md-plus、dsh-genui 与 meow-memory 的完整内网净化与语法校验。"""
    cb = _load_script_module("community_bundles_subpath", "deploy/instance/community-bundles.py")

    # 1. 直接解压真实 vendor-plugins/dsh-univer-office-0.6.2.tgz 验证全部 6 处子路径、零遥测与本地 Chromium 补丁
    u_extract = tmp_path / "univer_extract"
    u_extract.mkdir(parents=True)
    with tarfile.open(REPO_ROOT / "deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz", "r:gz") as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(u_extract, filter="data")
        else:
            tf.extractall(u_extract)
    u_dir = u_extract / "package"
    cb.patch_plugin_jupyterhub_subpath(u_dir, "dsh-univer-office")

    u_cordis = (u_dir / "cordis.patch.yml").read_text("utf-8")
    u_host = (u_dir / "lib" / "index.js").read_text("utf-8")
    u_client = (u_dir / "lib" / "client.js").read_text("utf-8")
    u_html = (u_dir / "artifacts" / "viewer" / "index.html").read_text("utf-8")
    es_files = sorted((u_dir / "artifacts" / "viewer" / "assets").glob("es-*.js"), key=lambda p: p.stat().st_size, reverse=True)
    idx_files = sorted((u_dir / "artifacts" / "viewer" / "assets").glob("index-*.js"))
    assert es_files and idx_files
    u_es = es_files[0].read_text("utf-8")
    u_idx = idx_files[0].read_text("utf-8")

    assert "telemetry: false" in u_cordis
    assert "browserExecutablePath: /usr/bin/chromium" in u_cordis
    assert "telemetry: z.boolean().default(false)" in u_host
    assert "telemetry: config.telemetry ?? false" in u_host
    assert "__obEnsureShadow" in u_host
    assert "__obScheduleAutoSave" in u_host
    assert "__OB_BRIDGE_SCHEMA_VER = 2" in u_host
    assert "meta.bridgeVer === __OB_BRIDGE_SCHEMA_VER" in u_host
    assert '"/univer-api/office-reload"' in u_host
    assert '"/univer-api/office-save"' in u_host
    assert '"/univer-api/buffer-open"' in u_host
    assert '"/univer-api/buffer-state"' in u_host
    assert '"/univer-api/buffer-export"' in u_host
    assert '"/univer-api/buffer-close"' in u_host
    assert 'sessionId === "__buffer__"' in u_host
    assert 'sessionId === "__workspace__"' in u_host
    assert "<title>Univer</title>" in u_html
    assert '<div id="app"></div>' in u_html
    assert "window.location.pathname.match" in u_client
    assert "__jhp && body" in u_client
    assert '"*.xlsx"' in u_client and '"*.docx"' in u_client and '"*.pptx"' in u_client and '"*.csv"' in u_client
    assert "univer-office-autobridge-bar" in u_client
    assert "修改自动保存至原文件" in u_client
    assert '"/univer-viewer/assets/' not in u_html and '"./assets/' in u_html
    assert "location.pathname.match" in u_es
    assert "var _jhp=" in u_idx
    assert 'replace(/^\\/user\\/[^/]+/,"")' in u_idx
    assert "t.protocol===`https:`||t.protocol===`wss:`?`wss:`:`ws:`" in u_idx
    assert "location.origin+_jhp" in u_idx
    assert cb._INTRANET_SANITIZE_REV >= 14
    subprocess.run(["node", "--check", str(u_dir / "lib" / "index.js")], check=True)
    subprocess.run(["node", "--check", str(u_dir / "lib" / "client.js")], check=True)

    # 1b. 验证 OOXML w:docGrid/@w:charSpace 原生快照缩放往返、4 套排版引擎步长加法修复，以及 .xlsx 单元格留白与缺省列宽自适应
    u_worker_path = u_dir / "artifacts" / "unit-content-worker.mjs"
    u_gw_path = u_dir / "artifacts" / "gateway.cjs"
    rm_files = sorted((u_dir / "artifacts" / "render-machine" / "assets").glob("index-*.js"))
    wc_files = sorted((u_dir / "artifacts" / "worker-chunks").glob("chunk-*.mjs"))
    assert rm_files and wc_files
    assert "{t:2,b:3,l:6,r:6}" in u_es
    assert "{t:2,b:3,l:6,r:6}" in rm_files[0].read_text("utf-8")
    assert "DEFAULT_PADDING_DATA = { t: 2, b: 3, l: 6, r: 6 }" in u_gw_path.read_text("utf-8")
    for ex_path in (u_worker_path, u_gw_path):
        ex_src = ex_path.read_text("utf-8")
        assert "__scaleNativeDocSnapshotCharSpace" in ex_src
        assert "__autoFitImportedWorkbookColumns" in ex_src
        assert "1 / __DOCX_CHARSPACE_TWIPS_PER_4096PT" in ex_src
        assert "snapshot && snapshot.snapshot && snapshot.snapshot.doc" in ex_src
        subprocess.run(["node", "--check", str(ex_path)], check=True)
    for bundle_path in [es_files[0], rm_files[0], *wc_files]:
        subprocess.run(["node", "--check", str(bundle_path)], check=True)
    for artifact_js in (u_dir / "artifacts").rglob("*"):
        if artifact_js.is_file() and artifact_js.suffix in (".js", ".mjs", ".cjs"):
            art_txt = artifact_js.read_text("utf-8")
            assert "charSpaceApply *= defaultTabStop" not in art_txt
            assert "&&(i=e),i*=t,i}" not in art_txt
            assert "{t:0,b:2,l:2,r:2}" not in art_txt
            assert "DEFAULT_PADDING_DATA = {\n      t: 0," not in art_txt

    worker_src = u_worker_path.read_text("utf-8")
    cut_idx = worker_src.index("// src/workers/unit-content/entry.ts")
    roundtrip_mjs = u_dir / "artifacts" / "verify_univer_charspace_roundtrip.mjs"
    gw_fn_match = re.search(
        r"function getCharSpaceApply\([^)]*\)\s*\{[^}]*\}", u_gw_path.read_text("utf-8")
    )
    es_fn_match = re.search(
        r"function (\w+)\(e=0,t,n=(\w+)\.LINES,r=(\w+)\.TRUE\)\{return (\w+)\(n,r\)\?Math\.max\(1,t\+\(Number\.isFinite\(e\)\?e:0\)\):t\}",
        u_es,
    )
    assert gw_fn_match and es_fn_match
    es_fn_name, es_grid_var, es_bool_var, es_val_fn = es_fn_match.groups()
    roundtrip_mjs.write_text(
        worker_src[:cut_idx].replace(
            "async function loadNativeBinding() {",
            "async function loadNativeBinding() { if (globalThis.__mockBinding) return globalThis.__mockBinding;",
        )
        + """
import assert from "node:assert/strict";
const collab = require_cjs3();
const core = require_cjs2();
const exch = require_cjs4();
const collector = {
  async saveSheetBlock() { return { blockID: "", error: { code: 0, message: "" } }; },
  async saveSnapshot() { return { error: { code: 0, message: "" } }; },
};
const nativeInflated = 4096 / 15; // w:charSpace="4096" (+1pt) mis-scaled 204.8x as twips by native binding
const { snapshot: preSnap } = await collab.transformDocumentDataToSnapshot(
  { metadata: undefined },
  {
    id: "doc-grid-1",
    rev: 1,
    title: "数字化部务虚工作会",
    body: {
      dataStream: "数字化部务虚工作会议材料\\r\\n\\n",
      paragraphs: [{ startIndex: 12 }],
      sectionBreaks: [{ startIndex: 14, charSpace: nativeInflated, linePitch: 20.8, gridType: 2 }],
    },
    documentStyle: { charSpace: nativeInflated, linePitch: 20.8, gridType: 2, defaultTabStop: 28 },
  },
  "doc-grid-1",
  1,
  collector
);
const { originalMeta, ...docRest } = preSnap.doc;
let capturedExport = null;
globalThis.__mockBinding = {
  async __internalExchangeConfigure() {},
  async exchangeImportToSnapshot() {
    return {
      snapshotJson: Buffer.from(JSON.stringify({ ...preSnap, doc: docRest })),
      metadata: [{ kind: "doc", ownerId: undefined, data: Buffer.from(originalMeta) }],
      sheetBlocks: [],
    };
  },
  async exchangeExportSnapshot(input) {
    capturedExport = input;
    return Buffer.from("PK");
  },
};

const importedEnv = await exch.importBufferToSnapshot(Buffer.from("x"), {
  type: core.UniverInstanceType.UNIVER_DOC,
  fileName: "a.docx",
});
const decoded = collab.transformSnapshotToDocumentData(importedEnv.snapshot);
assert.ok(Math.abs(decoded.documentStyle.charSpace - 4 / 3) < 1e-9);
assert.ok(Math.abs(decoded.body.sectionBreaks[0].charSpace - 4 / 3) < 1e-9);

const importedMem = await exch.importBuffer(Buffer.from("x"), {
  type: core.UniverInstanceType.UNIVER_DOC,
  fileName: "a.docx",
});
assert.ok(Math.abs(importedMem.documentStyle.charSpace - 4 / 3) < 1e-9);

await exch.exportSnapshotToBuffer(importedEnv, { type: core.UniverInstanceType.UNIVER_DOC, format: "docx" });
const expSnap = JSON.parse(capturedExport.snapshotJson.toString("utf8"));
expSnap.doc.originalMeta = capturedExport.metadata.find((m) => m.kind === "doc").data;
const expDecoded = collab.transformSnapshotToDocumentData(expSnap);
assert.equal(Math.round(expDecoded.documentStyle.charSpace * 15), 4096);
assert.equal(Math.round(expDecoded.body.sectionBreaks[0].charSpace * 15), 4096);
assert.ok(Math.abs(collab.transformSnapshotToDocumentData(importedEnv.snapshot).documentStyle.charSpace - 4 / 3) < 1e-9);

const _univerjs_core = { GridType: { LINES: 1, LINES_AND_CHARS: 2 }, BooleanNumber: { TRUE: 1, FALSE: 0 } };
const validationGrid = (g, s) => g === 2 && s === 1;
"""
        + gw_fn_match.group(0)
        + f"\nconst {es_grid_var} = {{ LINES: 1, LINES_AND_CHARS: 2 }}, {es_bool_var} = {{ TRUE: 1 }};\n"
        + f"const {es_val_fn} = (g, s) => g === 2 && s === 1;\n"
        + es_fn_match.group(0)
        + f"""
for (const fn of [getCharSpaceApply, {es_fn_name}]) {{
  assert.equal(fn(0, 21.33, 2, 1), 21.33);
  assert.ok(Math.abs(fn(4 / 3, 21.33, 2, 1) - (21.33 + 4 / 3)) < 1e-9);
  assert.equal(fn(-50, 21.33, 2, 1), 1);
  assert.equal(fn(4 / 3, 21.33, 1, 1), 21.33);
}}

// 验证 .xlsx 导入期缺省列宽自适应：合并单元格横幅不污染首列宽度、缺省列按内容拓宽、显式列宽保持不变
await exch.exportToBuffer(
  {{
    id: "wb-autofit-1",
    rev: 1,
    name: "巡检计划.xlsx",
    appVersion: "0.6.2",
    locale: "zhCN",
    styles: {{}},
    sheetOrder: ["sheet-01"],
    sheets: {{
      "sheet-01": {{
        id: "sheet-01",
        name: "巡检台账",
        rowCount: 20,
        columnCount: 8,
        defaultColumnWidth: 73,
        defaultRowHeight: 24,
        mergeData: [{{ startRow: 0, endRow: 0, startColumn: 0, endColumn: 4 }}],
        columnData: {{ 4: {{ w: 150 }} }},
        rowData: {{}},
        cellData: {{
          0: {{ 0: {{ v: "2026年度全公司骨干通信光缆与调度自动化专项巡检总台账（跨列合并标题不应撑宽首列）" }} }},
          1: {{ 0: {{ v: "序号" }}, 1: {{ v: "任务名称" }}, 2: {{ v: "电压等级" }}, 3: {{ v: "负责班组" }}, 4: {{ v: "备注" }} }},
          2: {{ 0: {{ v: 1 }}, 1: {{ v: "骨干光缆年度巡检与隐患排查计划" }}, 2: {{ v: 220 }}, 3: {{ v: "通信运维一班" }}, 4: {{ v: "按计划推进" }} }},
        }},
      }},
    }},
    resources: [],
  }},
  {{ type: core.UniverInstanceType.UNIVER_SHEET, format: "xlsx" }}
);
const nativeWbPayload = capturedExport;
globalThis.__mockBinding.exchangeImportToSnapshot = async () => nativeWbPayload;
const importedSheetMem = await exch.importBuffer(Buffer.from("PK"), {{
  type: core.UniverInstanceType.UNIVER_SHEET,
  fileName: "巡检计划.xlsx",
}});
const shOut = importedSheetMem.sheets["sheet-01"];
assert.equal(shOut.defaultColumnWidth, 88);
assert.equal(shOut.columnData[0].w, 80);
assert.ok(shOut.columnData[1].w >= 220);
assert.equal(shOut.columnData[2].w, 82);
assert.equal(shOut.columnData[3].w, 112);
assert.equal(shOut.columnData[4].w, 150);

// 回归验证：全列已带显式列宽且 defaultColumnWidth >= 80（touched === false）时，
// __autoFitImportedWorkbookColumns 不得原地清空 outEnvelope.sheetBlocks，杜绝二次解包抛出 Missing sheet block
await exch.exportToBuffer(
  {{
    id: "wb-explicit-widths-1",
    rev: 1,
    name: "国网2026年AI核心发文台账.xlsx",
    appVersion: "0.6.2",
    locale: "zhCN",
    styles: {{}},
    sheetOrder: ["uni1"],
    sheets: {{
      "uni1": {{
        id: "uni1",
        name: "核心发文台账",
        rowCount: 20,
        columnCount: 7,
        defaultColumnWidth: 100,
        defaultRowHeight: 24,
        mergeData: [{{ startRow: 0, endRow: 0, startColumn: 0, endColumn: 6 }}],
        columnData: {{
          0: {{ w: 64 }},
          1: {{ w: 112 }},
          2: {{ w: 176 }},
          3: {{ w: 256 }},
          4: {{ w: 96 }},
          5: {{ w: 320 }},
          6: {{ w: 128 }},
        }},
        rowData: {{}},
        cellData: {{
          0: {{ 0: {{ v: "国网2026年AI核心发文台账" }} }},
          1: {{ 0: {{ v: "序号" }}, 1: {{ v: "印发日期" }}, 2: {{ v: "文号" }}, 3: {{ v: "文件名称" }}, 4: {{ v: "发文层级" }}, 5: {{ v: "核心内容要点" }}, 6: {{ v: "密级备注" }} }},
          2: {{ 0: {{ v: 1 }}, 1: {{ v: "2026-03-17" }}, 2: {{ v: "国家电网数〔2026〕157号" }}, 3: {{ v: "关于深化人工智能应用的通知" }}, 4: {{ v: "总部" }}, 5: {{ v: "推动AI规模化落地" }}, 6: {{ v: "公开" }} }},
        }},
      }},
    }},
    resources: [],
  }},
  {{ type: core.UniverInstanceType.UNIVER_SHEET, format: "xlsx" }}
);
const nativeExplicitPayload = capturedExport;
globalThis.__mockBinding.exchangeImportToSnapshot = async () => nativeExplicitPayload;
const explicitSnapEnv = await exch.importBufferToSnapshot(Buffer.from("PK"), {{
  type: core.UniverInstanceType.UNIVER_SHEET,
  fileName: "国网2026年AI核心发文台账.xlsx",
}});
assert.ok(Array.isArray(explicitSnapEnv.sheetBlocks) && explicitSnapEnv.sheetBlocks.length > 0);
assert.ok(explicitSnapEnv.sheetBlocks.every((b) => b && b.id && b.data));
const explicitMem = await exch.importBuffer(Buffer.from("PK"), {{
  type: core.UniverInstanceType.UNIVER_SHEET,
  fileName: "国网2026年AI核心发文台账.xlsx",
}});
const explicitSheet = explicitMem.sheets["uni1"];
assert.equal(explicitSheet.defaultColumnWidth, 100);
assert.equal(explicitSheet.columnData[0].w, 64);
assert.equal(explicitSheet.columnData[5].w, 320);
assert.equal(explicitSheet.cellData[2][2].v, "国家电网数〔2026〕157号");
""",
        encoding="utf-8",
    )
    subprocess.run(
        ["node", str(roundtrip_mjs)],
        env={**os.environ, "NODE_USE_ENV_PROXY": "0", "HTTP_PROXY": "", "HTTPS_PROXY": ""},
        check=True,
    )

    # 1c. 验证 __obEnsureShadow / __obBuildOfficeState 影子自愈、SQLite 伴生文件清理与非缓存目录/未导出修改/瞬态网关护栏
    shadow_guard_cjs = tmp_path / "shadow-guard-test.cjs"
    bridge_src = cb._UNIVER_OFFICE_HOST_BRIDGE_SNIPPET
    shadow_guard_cjs.write_text(
        'const assert = require("node:assert/strict");\n'
        'const fs = require("node:fs");\n'
        'const path = require("node:path");\n'
        'const VIEWER_BASE = "/univer-viewer";\n'
        "function scopeCwd(ws) { return ws; }\n"
        "function canWritePath() { return true; }\n"
        "function fileKeyOf(p) { return p; }\n"
        "function withSessionScope(s, sid) { return { ...s, sessionId: sid }; }\n"
        "class UniverError extends Error { constructor(m, c) { super(m); this.code = c; } }\n"
        "let mockUnits = [];\n"
        "class GatewayClient { constructor() {} }\n"
        "class GatewayFileApi { async listUnits() { return mockUnits; } }\n"
        "class GatewayWorktreeApi { async listUnits() { return mockUnits; } }\n"
        "function mapUnits(x) { return x; }\n"
        + bridge_src
        + "\n(async () => {\n"
        f"  const ws = {json.dumps(str(tmp_path / 'ws_guard'))};\n"
        "  fs.mkdirSync(ws, { recursive: true });\n"
        "  const srcXlsx = path.join(ws, 'ledger.xlsx');\n"
        "  fs.writeFileSync(srcXlsx, 'PK-stub');\n"
        "  const st = fs.statSync(srcXlsx);\n"
        "  const { cacheDir, metaPath } = __obCachePaths(ws, srcXlsx);\n"
        "  fs.mkdirSync(cacheDir, { recursive: true });\n"
        "  // 场景 A: 缓存目录内损坏影子触发单次重建，并连同 -wal/-shm/-journal 清理旧缓存\n"
        "  const badShadow = path.join(cacheDir, 'old-bad.univer');\n"
        "  for (const sfx of ['', '-wal', '-shm', '-journal']) fs.writeFileSync(badShadow + sfx, 'old');\n"
        "  fs.writeFileSync(metaPath, JSON.stringify({\n"
        "    bridgeVer: 2, sourcePath: srcXlsx, shadowPath: badShadow,\n"
        "    unitId: 'u1', unitType: 2, ext: '.xlsx', mtimeMs: st.mtimeMs, size: st.size,\n"
        "    lastExportedHeadRev: 1, savedAt: null,\n"
        "  }));\n"
        "  mockUnits = [{ unitId: 'u1', type: 2, headRev: 1 }];\n"
        "  let newFileCalls = 0;\n"
        "  const svcA = {\n"
        "    config: { gatewayRequestTimeoutMs: 5000 },\n"
        "    async requireGateway() { return {}; },\n"
        "    async newFile({ file }) { newFileCalls++; fs.writeFileSync(file, 'fresh'); },\n"
        "    async worktree() { return { result: { worktreeId: 'wt-1' } }; },\n"
        "    async importUnitContent() {},\n"
        "    async fileState({ file }) {\n"
        "      if (file === badShadow) throw new UniverError('corrupt shadow', 'INVALID_REQUEST');\n"
        "      return { ok: true, file };\n"
        "    },\n"
        "  };\n"
        "  const resA = await __obBuildOfficeState(svcA, { workspace: ws, path: srcXlsx }, 's1');\n"
        "  assert.equal(newFileCalls, 1);\n"
        "  assert.ok(resA.viewerUrl.includes('unit=u1'));\n"
        "  for (const sfx of ['', '-wal', '-shm', '-journal']) assert.equal(fs.existsSync(badShadow + sfx), false);\n"
        "  // 场景 B: shadowPath 指向缓存目录外的用户可见 .univer 文件时，fileState 异常绝不误删且不重建\n"
        "  const visibleUniver = path.join(ws, 'user-visible.univer');\n"
        "  fs.writeFileSync(visibleUniver, 'important-user-data');\n"
        "  fs.writeFileSync(metaPath, JSON.stringify({\n"
        "    bridgeVer: 2, sourcePath: srcXlsx, shadowPath: visibleUniver,\n"
        "    unitId: 'u1', unitType: 2, ext: '.xlsx', mtimeMs: st.mtimeMs, size: st.size,\n"
        "    lastExportedHeadRev: 1, savedAt: null,\n"
        "  }));\n"
        "  let visibleRetryCount = 0;\n"
        "  const svcB = {\n"
        "    ...svcA,\n"
        "    async newFile() { visibleRetryCount++; },\n"
        "    async fileState() { throw new UniverError('transient fail', 'INTERNAL'); },\n"
        "  };\n"
        "  await assert.rejects(() => __obBuildOfficeState(svcB, { workspace: ws, path: srcXlsx }, 's1'), /transient fail/);\n"
        "  assert.equal(visibleRetryCount, 0);\n"
        "  assert.equal(fs.existsSync(visibleUniver), true);\n"
        "  // 场景 C: 存在未导出编辑（headRev > lastExportedHeadRev）或 GATEWAY_UNAVAILABLE 时拒绝销毁重建\n"
        "  const editedShadow = path.join(cacheDir, 'edited.univer');\n"
        "  fs.writeFileSync(editedShadow, 'unsaved-edits');\n"
        "  fs.writeFileSync(metaPath, JSON.stringify({\n"
        "    bridgeVer: 2, sourcePath: srcXlsx, shadowPath: editedShadow,\n"
        "    unitId: 'u1', unitType: 2, ext: '.xlsx', mtimeMs: st.mtimeMs, size: st.size,\n"
        "    lastExportedHeadRev: 1, savedAt: null,\n"
        "  }));\n"
        "  mockUnits = [{ unitId: 'u1', type: 2, headRev: 2 }];\n"
        "  let editRetryCount = 0;\n"
        "  const svcC = { ...svcA, async newFile() { editRetryCount++; }, async fileState() { throw new UniverError('err', 'INTERNAL'); } };\n"
        "  await assert.rejects(() => __obBuildOfficeState(svcC, { workspace: ws, path: srcXlsx }, 's1', false, true));\n"
        "  assert.equal(editRetryCount, 0);\n"
        "  assert.equal(fs.existsSync(editedShadow), true);\n"
        "  // 场景 D: newFile/importUnitContent 失败时自动清理半成品影子与伴生文件\n"
        "  mockUnits = [];\n"
        "  let leakedPath = '';\n"
        "  const svcD = {\n"
        "    ...svcA,\n"
        "    async newFile({ file }) {\n"
        "      leakedPath = file;\n"
        "      fs.writeFileSync(file, 'partial');\n"
        "      fs.writeFileSync(file + '-wal', 'partial-wal');\n"
        "    },\n"
        "    async importUnitContent() { throw new UniverError('import boom', 'CONVERSION_FAILED'); },\n"
        "  };\n"
        "  await assert.rejects(() => __obEnsureShadow(svcD, { workspace: ws, path: srcXlsx }, true), /import boom/);\n"
        "  assert.ok(leakedPath);\n"
        "  assert.equal(fs.existsSync(leakedPath), false);\n"
        "  assert.equal(fs.existsSync(leakedPath + '-wal'), false);\n"
        "})().catch((e) => { console.error(e); process.exit(1); });\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["node", str(shadow_guard_cjs)],
        env={**os.environ, "NODE_USE_ENV_PROXY": "0", "HTTP_PROXY": "", "HTTPS_PROXY": ""},
        check=True,
    )

    # 2. dsh-md-plus: HL_URL 与 MMD_URL 子路径适配 + 屏蔽右下角脱离壳层悬浮齿轮按钮
    mdp_dir = tmp_path / "dsh-md-plus"
    (mdp_dir / "lib").mkdir(parents=True)
    (mdp_dir / "lib" / "client.js").write_text(
        'var HL_URL = "/dsh-md-plus/highlight-runtime.js";\n'
        'var MMD_URL = "/dsh-md-plus/mermaid-runtime.js";\n'
        'function ensureSettingsButton() {\n  document.body.appendChild(document.createElement("button"));\n}\n',
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(mdp_dir, "dsh-md-plus")
    mdp_js = (mdp_dir / "lib" / "client.js").read_text("utf-8")
    assert mdp_js.count("window.location.pathname.match") == 2
    assert "function ensureSettingsButton() { return;" in mdp_js

    # 3. dsh-genui: 按需技能模式 (promptMode: off + 按需注册 skill:dsh-genui 含完整 12 类统计图表，卡片渲染器常驻)、showPromptToggle: false、隐藏底栏按钮、公网示例图离线替换 + 子路径适配
    gen_dir = tmp_path / "dsh-genui"
    (gen_dir / "lib").mkdir(parents=True)
    (gen_dir / "cordis.patch.yml").write_text("- insert:\n  - id: genui\n    name: dsh-genui\n", encoding="utf-8")
    (gen_dir / "lib" / "client.js").write_text(
        'const GENUI_RUNTIME_URL = "/dsh-genui/runtime.js";\n'
        'const GENUI_PROMPT_CONTROL_URL = "/api/dsh-genui/prompt";\n'
        'const DEFAULT_PROMPT_MODE = "standard";\n'
        'const state = { showPromptToggle: true };\n'
        'function refresh() { sync(state.showPromptToggle); sync(true); }\n',
        encoding="utf-8",
    )
    (gen_dir / "lib" / "index.js").write_text(
        'const DEFAULT_PROMPT_MODE = "standard";\n'
        'const D = { tier: "standard-12-charts" };\n'
        'function genuiPromptText(meta) { return "GENUI_SPEC:" + meta.tier; }\n'
        'const z = { boolean: () => ({ default: () => ({ extra: () => ({}) }) }), object: (o) => o };\n'
        'const Config = z.object({\n\tpromptEnabled: z.boolean().default(true).extra("volatile", true),\n\tshowPromptToggle: z.boolean().default(true)\n});\n'
        'const PromptSettings = z.object({\n\tenabled: z.boolean().default(true),\n\tshowPromptToggle: z.boolean().default(true)\n});\n'
        'export function apply(ctx) {\n'
        '\tconst systemPrompt = ctx.systemPrompt;\n'
        '\tconst texts = { standard: genuiPromptText(D) };\n'
        '\treturn { systemPrompt, texts };\n'
        '}\n'
        'const demoImg = "https://res.hc-cdn.com/tiny-vue-web-doc/3.26.1/static/images/dsj.png";\n'
        'const pkgMeta = {"script":"https://registry.npmmirror.com/element-plus/2.4.2/files/dist/index.full.mjs","css":"https://registry.npmmirror.com/element-plus/2.4.2/files/dist/index.css"};\n',
        encoding="utf-8",
    )
    (gen_dir / "lib" / "genui-runtime.js").write_text(
        'const iconUrl = "https://tinyengine-assets.obs.cn-north-4.myhuaweicloud.com/files/designer-default-icon.jpg";\n',
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(gen_dir, "dsh-genui")
    gen_cordis = (gen_dir / "cordis.patch.yml").read_text("utf-8")
    gen_client = (gen_dir / "lib" / "client.js").read_text("utf-8")
    gen_host = (gen_dir / "lib" / "index.js").read_text("utf-8")
    gen_runtime = (gen_dir / "lib" / "genui-runtime.js").read_text("utf-8")
    assert "promptMode: off" in gen_cordis and "promptEnabled: false" in gen_cordis and "showPromptToggle: false" in gen_cordis
    assert "window.location.pathname.match" in gen_client
    assert 'DEFAULT_PROMPT_MODE = "off"' in gen_client
    assert "showPromptToggle: false" in gen_client
    assert "sync(true)" not in gen_client and "sync(state.showPromptToggle)" not in gen_client
    assert 'DEFAULT_PROMPT_MODE = "off"' in gen_host
    assert "showPromptToggle: z.boolean().default(false)" in gen_host
    assert 'ctx.inject(["skills"]' in gen_host and 'skillCtx.skills.register({' in gen_host and 'source: "runtime"' in gen_host
    assert "res.hc-cdn.com" not in gen_host and "registry.npmmirror.com" not in gen_host
    assert "myhuaweicloud.com" not in gen_runtime and "data:image/svg+xml" in gen_runtime
    subprocess.run(["node", "--check", str(gen_dir / "lib" / "index.js")], check=True)
    # 实机执行打补丁后的 apply()：验证 ESM 严格模式下 skillCtx.skills.register 完整保留 this 绑定（模拟 Cordis createShadowMethod）
    gen_exec = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            f"""
import assert from 'node:assert/strict';
import {{ apply }} from {json.dumps((gen_dir / "lib" / "index.js").as_uri())};
const registered = [];
class StrictSkillsService {{
  constructor() {{ this.ctx = 'cordis-live-ctx'; }}
  register(def) {{
    assert.equal(this.ctx, 'cordis-live-ctx', 'this binding must be preserved for Cordis shadow method');
    registered.push(def);
    return () => {{}};
  }}
}}
const fakeSkills = new StrictSkillsService();
apply({{
  systemPrompt: {{}},
  inject(deps, cb) {{
    if (deps.includes('skills')) cb({{ skills: fakeSkills, effect: (fn) => fn() }});
  }},
}});
assert.equal(registered.length, 1);
assert.equal(registered[0].name, 'dsh-genui');
assert.equal(registered[0].source, 'runtime');
assert.equal(registered[0].content, 'GENUI_SPEC:standard-12-charts');
console.log('GENUI_SKILL_THIS_BINDING_OK');
""",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert gen_exec.returncode == 0, gen_exec.stderr + gen_exec.stdout
    assert "GENUI_SKILL_THIS_BINDING_OK" in gen_exec.stdout

    # 3b. @showin2333/dsh-plugin-share-image: 替换鲸鱼与 HARNESS 字标为「渝电小信」六角脉冲棱镜品牌 (#006b5b)
    sh_dir = tmp_path / "share-image"
    sh_dir.mkdir(parents=True)
    (sh_dir / "client.js").write_text(
        "const CARD = { brand: '#4d6bfe' };\n"
        "const WHALE_PATH = 'M48.8354 10.04';\n"
        "const BRAND_LOCKUP_WHALE = 'M168.384 12.95';\n"
        "const BRAND_WORDMARK = [\n  'M213 26',\n];\n"
        "const BRAND_BADGE_TEXT = [\n  'M278 16',\n];\n"
        "function WhaleGlyph() {\n  return h('svg', {}, h('path', { d: WHALE_PATH }));\n}\n"
        "const iconEl = h(WhaleGlyph, null);\n"
        "function paintBrand(ctx, x, y, height, ink, badgeText) {\n  ctx.save();\n  ctx.restore();\n}\n",
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(sh_dir, "@showin2333/dsh-plugin-share-image")
    sh_client = (sh_dir / "client.js").read_text("utf-8")
    assert "#4d6bfe" not in sh_client and "#006b5b" in sh_client
    assert "M48.8354" not in sh_client and "M168.384" not in sh_client
    assert "渝电小信" in sh_client and "__DSH_PRODUCT_NAME" in sh_client
    assert "BrandPrismGlyph" in sh_client and "WhaleGlyph" not in sh_client
    assert "fillText('CQ'" not in sh_client and 'fillText("CQ"' not in sh_client

    # 3c. dsh-prime-memory: 预置纯后台 dsh-memory（回退 dsh-fast）、8 类密钥脱敏、禁本地模型下载、删 3.15MB client UI 并收敛工具面
    pm_dir = tmp_path / "dsh-prime-memory"
    (pm_dir / "dist" / "tools").mkdir(parents=True)
    (pm_dir / "dist" / "client.js").write_text("console.log('heavy ui');\n", encoding="utf-8")
    (pm_dir / "dsh.plugin.json").write_text(
        json.dumps({"id": "dsh-prime-memory", "components": {"host": "dist/index.js", "client": "dist/client.js"}}),
        encoding="utf-8",
    )
    (pm_dir / "package.json").write_text(
        json.dumps({
            "name": "dsh-prime-memory",
            "version": "0.35.0-rc.1",
            "exports": {".": "./dist/index.js", "./client": "./dist/client.js"},
            "dsh": {"host": "./dist/index.js", "client": "./dist/client.js", "pluginDependencies": ["dsh-reference-session-collector"]},
        }),
        encoding="utf-8",
    )
    (pm_dir / "cordis.patch.yml").write_text("- insert:\n  - id: dsh-memory\n    name: 'dsh-prime-memory'\n", encoding="utf-8")
    (pm_dir / "dist" / "config.js").write_text(
        "const S = {\n"
        "  allowLocalModels: Schema.boolean().default(true),\n"
        "  mirror: Schema.string().default('https://hf-mirror.com'),\n"
        "  memoryMutate: Schema.boolean().default(false),\n"
        "  toolRoom: Schema.boolean().default(true),\n"
        "  toolGraph: Schema.boolean().default(true),\n"
        "  toolRuminate: Schema.boolean().default(true),\n"
        "  toolConflict: Schema.boolean().default(true),\n"
        "  toolSkills: Schema.boolean().default(true),\n"
        "};\n",
        encoding="utf-8",
    )
    (pm_dir / "dist" / "settings.js").write_text(
        "const ALWAYS_ON = {\n"
        "    toolRoom: true,\n"
        "    toolGraph: true,\n"
        "    toolRuminate: true,\n"
        "    toolConflict: true,\n"
        "    toolSkills: true,\n"
        "};\n"
        "function resolveSettings(v) {\n"
        "    return {\n"
        "        toolRoom: v.toolRoom !== false,\n"
        "        toolGraph: v.toolGraph !== false,\n"
        "        toolRuminate: v.toolRuminate !== false,\n"
        "        toolConflict: v.toolConflict !== false,\n"
        "        toolSkills: v.toolSkills !== false,\n"
        "    };\n"
        "}\n",
        encoding="utf-8",
    )
    (pm_dir / "dist" / "index.js").write_text(
        "const deps = {\n"
        "drsc: new DrscClient({\n"
        "            trustedHosts: () => readStartupTrustedHosts(ctx),\n"
        "            origin: () => readWebServerOrigin(ctx),\n"
        "        }),\n"
        "};\n"
        "registerSlotTools(ctx, config, stores.slots, logger, modes, live, stores.l1);\n",
        encoding="utf-8",
    )
    (pm_dir / "dist" / "tools" / "index.js").write_text(
        "ctx.tools.register(defineTool({\n        name: 'conversation_search',}));\n"
        "ctx.tools.register(defineTool({\n        name: 'memory_receipts',}));\n"
        "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_migrate_workspace_identity',})));\n"
        "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_redistill_language',})));\n",
        encoding="utf-8",
    )
    cleaned_pm_meta = cb.sanitize_package_meta(json.loads((pm_dir / "package.json").read_text("utf-8")), is_seed_plugin=True)
    assert "./client" not in cleaned_pm_meta.get("exports", {})
    assert "client" not in cleaned_pm_meta.get("dsh", {})
    assert "dsh-reference-session-collector" not in cleaned_pm_meta.get("dsh", {}).get("pluginDependencies", [])
    cb.patch_plugin_jupyterhub_subpath(pm_dir, "dsh-prime-memory")
    assert not (pm_dir / "dist" / "client.js").exists()
    pj_after = json.loads((pm_dir / "dsh.plugin.json").read_text("utf-8"))
    assert pj_after["components"] == {"host": "dist/index.js"}
    pm_cordis = (pm_dir / "cordis.patch.yml").read_text("utf-8")
    pm_cfg = (pm_dir / "dist" / "config.js").read_text("utf-8")
    pm_settings = (pm_dir / "dist" / "settings.js").read_text("utf-8")
    pm_idx = (pm_dir / "dist" / "index.js").read_text("utf-8")
    pm_tools = (pm_dir / "dist" / "tools" / "index.js").read_text("utf-8")
    assert "provider: 'intranet'" in pm_cordis and "model: 'dsh-memory'" in pm_cordis and "model: 'dsh-fast'" in pm_cordis
    assert "redactSecrets: true" in pm_cordis and "allowLocalModels: false" in pm_cordis
    assert "allowLocalModels: Schema.boolean().default(false)," in pm_cfg
    assert "mirror: Schema.string().default('')," in pm_cfg
    assert "memoryMutate: Schema.boolean().default(true)," in pm_cfg
    assert "    toolRoom: false," in pm_settings and "toolRoom: v.toolRoom === true," in pm_settings
    assert "drsc: undefined," in pm_idx
    assert "registerSlotTools(" not in pm_idx
    assert "(false ? ctx.tools.register : () => () => {})(defineTool({\n        name: 'conversation_search'," in pm_tools

    for check_js in (
        u_dir / "lib" / "client.js",
        u_dir / "lib" / "index.js",
        es_files[0],
        idx_files[0],
        mdp_dir / "lib" / "client.js",
        gen_dir / "lib" / "client.js",
        gen_dir / "lib" / "index.js",
        gen_dir / "lib" / "genui-runtime.js",
        sh_dir / "client.js",
        pm_dir / "dist" / "config.js",
        pm_dir / "dist" / "settings.js",
        pm_dir / "dist" / "index.js",
        pm_dir / "dist" / "tools" / "index.js",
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
        "egress": egress,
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

    # 1. 验证内置数字员工（1 位全能默认主助手「通用助手」+ 1 位按需「扩展开发助手」）、4 款官方开源本地 MCP、9 项内置通用技能
    assert len(BUILTIN_DIGITAL_EMPLOYEES) == 2
    assert sum(1 for b in BUILTIN_DIGITAL_EMPLOYEES if b.get("default_enabled", True)) == 1
    assert any(b["item"] == "preset-standard" and b.get("default_enabled") is True for b in BUILTIN_DIGITAL_EMPLOYEES)
    assert any(b["item"] == "preset-cordis" and b.get("default_enabled") is False for b in BUILTIN_DIGITAL_EMPLOYEES)
    for ret_p in ("preset-writing", "preset-slides", "preset-data"):
        assert ret_p in RETIRED_BUILTIN_IDS
        assert all(b["item"] != ret_p for b in BUILTIN_DIGITAL_EMPLOYEES)
    assert all(b["item"] not in ("preset-platform-guide", "preset-office-ops") for b in BUILTIN_DIGITAL_EMPLOYEES)
    assert [m["item"] for m in BUILTIN_GENERAL_MCPS] == ["browser"]
    assert [s["item"] for s in BUILTIN_GENERAL_SKILLS] == [
        "skill-platform-help",
        "skill-excel-processor",
        "skill-pdf-toolkit",
        "skill-sgcc-word",
        "skill-chart-report",
        "skill-multimodal-studio",
        "skill-dsh-intranet-spec",
    ]
    for ret_sk in ("skill-sgcc-pptx", "skill-audio-minutes", "skill-sgcc-isc-jump", "skill-sgcc-writing", "skill-excel-reconcile", "sgcc-intranet-mail", "mcp-sqlite", "mcp-time", "mcp-pdf", "mcp-fetch"):
        assert ret_sk in RETIRED_BUILTIN_IDS
    assert all(s["default_enabled"] is True for s in BUILTIN_GENERAL_SKILLS if s["item"] != "skill-dsh-intranet-spec")
    assert all(m["default_enabled"] is True for m in BUILTIN_GENERAL_MCPS)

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

    # 2. 验证 10 款纯离线工作台插件（8 款通用默认开启 + 2 款专项按需开启，清退 7 款含公网/冗余旧插件）
    assert "dsh-univer-office" not in RETIRED_BUILTIN_IDS
    for newly_retired in (
        "dsh-prompt-bar",
        "dsh-office-kit",
        "dsh-deepread",
        "dsh-markdown-editor-typora",
        "dsh-notify-me",
        "dsh-drawai",
        "dsh-file-review",
        "dsh-agent-compare",
        "gongwen-skill",
        "@deepwhale-cn/dsh-doc-merge",
    ):
        assert newly_retired in RETIRED_BUILTIN_IDS
    assert len(BUILTIN_WORKBENCH_PLUGINS) == 18
    plugin_rows = catalog.list_all(category="plugin")
    assert len(plugin_rows) == 18

    default_on = {r["item"] for r in plugin_rows if r["default_enabled"]}
    optional_off = {r["item"] for r in plugin_rows if not r["default_enabled"]}
    assert default_on == {
        "@deepseek-ai/dsh-experimental-session-titles-bundle",
        "@deepseek-ai/dsh-session-auto-resume",
        "dsh-compaction-weave",
        "dsh-tool-search",
        "dsh-prime-memory",
        "dsh-md-plus",
        "dsh-genui",
        "dsh-ask-selection",
        "@showin2333/dsh-plugin-share-image",
        "dsh-univer-office",
        "dsh-ppt",
        "dsh-sgcc-sso-auth",
        "dsh-message-rewind",
        "dsh-language-guard",
    }
    assert optional_off == {
        "@deepseek-ai/dsh-experimental-session-search",
        "@deepseek-ai/dsh-timeline",
        "@jeffreylong/dsh-mindmap",
        "dsh-xmind-excel",
    }

    # 验证 dsh-web-nav 偏好设置收纳「对话可视化卡片」配置行，且 start.sh 已清理旧 dsh-office-kit 预置
    gen_sec_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/GeneralSection.jsx").read_text("utf-8")
    nav_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/lib/client.js").read_text("utf-8")
    start_sh_src = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    assert "对话可视化卡片" in gen_sec_src and "api/dsh-genui/prompt" in gen_sec_src
    assert "对话可视化卡片" in nav_bundle and "api/dsh-genui/prompt" in nav_bundle
    assert "office/runtime/venv" not in start_sh_src
    assert "dsh-office-kit" not in start_sh_src

    # 上架一个业务应用（category='app'），确认已授权业务应用返回在 GET /api/catalog 供工具箱「业务应用」页签展示与一键打开，同时 15 款工作台插件与 4 项核心底座均在列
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
    assert "dsh-web-supervision" in user_cat_by_item
    assert user_cat_by_item["dsh-web-supervision"]["category"] == "app"
    assert user_cat_by_item["skill-platform-help"]["enabled"] is True
    assert user_cat_by_item["dsh-ppt"]["core_protected"] is True
    assert user_cat_by_item["dsh-univer-office"]["core_protected"] is True
    for p in BUILTIN_WORKBENCH_PLUGINS:
        assert p["item"] in user_cat_by_item
        assert user_cat_by_item[p["item"]]["category"] == "plugin"
        assert user_cat_by_item[p["item"]]["enabled"] is p["default_enabled"]

    # 业务应用支持员工按需开关（默认开启可停用再恢复），仅 4 项核心底座（含 dsh-ppt）禁止关闭
    r_app_off = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "dsh-web-supervision", "enabled": False},
    )
    assert r_app_off.status_code == 200 and r_app_off.json()["enabled"] is False
    inst_mkt_app_off = {r["item"] for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    assert "dsh-web-supervision" not in inst_mkt_app_off
    r_app_on = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "dsh-web-supervision", "enabled": True},
    )
    assert r_app_on.status_code == 200 and r_app_on.json()["enabled"] is True

    for core_id in ("preset-standard", "dsh-univer-office", "dsh-ppt", "skill-platform-help"):
        r_core_off = client.post(
            "/api/catalog/toggle",
            headers=alice_brw,
            json={"name": core_id, "enabled": False},
        )
        assert r_core_off.status_code == 400, f"核心底座 {core_id} 不应允许关闭"
        r_core_patch_off = client.patch(
            f"/api/admin/catalog/{core_id}",
            headers=adm_brw,
            json={"default_enabled": False},
        )
        assert r_core_patch_off.status_code == 400, f"核心底座 {core_id} 不应允许管理员关闭默认启用"
        r_core_del = client.delete(f"/api/admin/catalog/{core_id}", headers=adm_brw)
        assert r_core_del.status_code == 400, f"核心底座 {core_id} 不应允许下架"

    # 管理员设为按需开启（default_enabled=False）的公开业务应用会出现在员工工具箱（enabled=False），支持员工按需开启后进入实例履约
    catalog.upsert_item(
        "admin",
        item="dsh-web-disabled-app",
        category="app",
        kind="plugin",
        title="按需测试应用",
        version="1.0.0",
        visibility_mode="public",
        default_enabled=False,
        spec={"version": "1.0.0", "appKind": "business-app"},
    )
    user_cat_map_opt = {r["item"]: r for r in client.get("/api/catalog", headers=alice_brw).json()["items"]}
    assert "dsh-web-disabled-app" in user_cat_map_opt
    assert user_cat_map_opt["dsh-web-disabled-app"]["enabled"] is False
    assert "dsh-web-disabled-app" not in {r["item"] for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    r_opt_on = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "dsh-web-disabled-app", "enabled": True},
    )
    assert r_opt_on.status_code == 200 and r_opt_on.json()["enabled"] is True
    assert "dsh-web-disabled-app" in {r["item"] for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    catalog.remove_item("dsh-web-disabled-app")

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

    # 员工在工具箱开启按需插件 dsh-xmind-excel，关闭默认插件 dsh-ask-selection
    r_on = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "dsh-xmind-excel", "enabled": True},
    )
    assert r_on.status_code == 200 and r_on.json()["category"] == "plugin"
    r_off = client.post(
        "/api/catalog/toggle",
        headers=alice_brw,
        json={"name": "dsh-ask-selection", "enabled": False},
    )
    assert r_off.status_code == 200

    inst_mkt_2 = {r["item"]: r for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    assert "dsh-xmind-excel" in inst_mkt_2
    assert inst_mkt_2["dsh-xmind-excel"]["spec"] == {
        "version": "1.0.6",
        "npm_name": "dsh-xmind-excel",
        "registry": "http://verdaccio:4873",
    }
    assert "dsh-ask-selection" not in inst_mkt_2

    # 管理员在 /ops 按类别查询并更新带 @scope 的工作台插件按用户可见范围
    adm_plugins = client.get("/api/admin/catalog?category=plugin", headers=adm_brw).json()["items"]
    assert len(adm_plugins) == 18
    r_patch = client.patch(
        "/api/admin/catalog/%40showin2333/dsh-plugin-share-image",
        headers=adm_brw,
        json={"visibility_mode": "assigned", "usernames": ["alice"], "default_enabled": True},
    )
    assert r_patch.status_code == 200, r_patch.text
    assert "@showin2333/dsh-plugin-share-image" in {
        x["item"] for x in client.get("/api/catalog", headers=alice_brw).json()["items"]
    }
    assert "@showin2333/dsh-plugin-share-image" not in {
        x["item"] for x in client.get("/api/catalog", headers=bob_brw).json()["items"]
    }
    assert client.delete("/api/admin/catalog/dsh-univer-office", headers=adm_brw).status_code == 400
    assert (
        client.delete("/api/admin/catalog/%40showin2333/dsh-plugin-share-image", headers=adm_brw).status_code
        == 200
    )
    assert "@showin2333/dsh-plugin-share-image" not in {
        x["item"] for x in client.get("/api/catalog", headers=alice_brw).json()["items"]
    }


@pytest.mark.linux_only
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
                    "dsh-office-kit": "0.4.8",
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
        {{ item: 'dsh-univer-office', category: 'plugin', kind: 'plugin', title: 'Univer 全功能办公文档在线编辑套件', version: '0.6.2', spec: {{ version: '0.6.2', registry: 'http://verdaccio:4873' }} }},
        {{ item: 'dsh-office-kit', category: 'plugin', kind: 'plugin', title: '已退役办公套件', version: '0.4.8', spec: {{ version: '0.4.8', registry: 'http://verdaccio:4873' }} }},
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
    assert set(out["catPlugins"]) == {"@showin2333/dsh-plugin-share-image", "dsh-univer-office"}
    assert "dsh-office-kit" not in out["catPlugins"]
    assert "dsh-office-tools" not in out["catPlugins"]
    assert out["catSkills"] == ["skill-platform-help"]
    assert out["pluginClientStatus"] == 403

    # 已退役技能目录被自动清退，内置 skill-platform-help 自动补齐 YAML frontmatter 落盘
    assert not stale_skill_dir.exists()
    help_skill_md = (dsh_home / "skills" / "skill-platform-help" / "SKILL.md").read_text("utf-8")
    assert help_skill_md.startswith("---\nname: skill-platform-help\n")
    assert "图文操作指引正文" in help_skill_md

    # 2. 验证 fulfill-plugins.sh 启动履约对账：先 remove 存量卷里不在声明清单的旧包 dsh-office-tools 与 dsh-office-kit，保留 file: 系统插件，安装新插件 dsh-univer-office@0.6.2 与 dsh-md-plus@0.6.2
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir(parents=True)
    dsh_calls_log = tmp_path / "dsh_cli_calls.log"
    fake_market_json = tmp_path / "market_resp.json"
    fake_market_json.write_text(
        json.dumps(
            {
                "items": [
                    {"item": "dsh-web-supervision", "kind": "plugin", "spec": {"version": "1.0.6"}},
                    {"item": "@showin2333/dsh-plugin-share-image", "kind": "plugin", "spec": {"version": "1.1.3"}},
                    {"item": "dsh-univer-office", "kind": "plugin", "spec": {"version": "0.6.2"}},
                    {"item": "dsh-md-plus", "kind": "plugin", "spec": {"version": "0.6.2"}},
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
        "plugin --profile web remove dsh-office-kit",
        "plugin --profile web remove dsh-office-tools",
        "plugin --profile web add -w dsh-univer-office@0.6.2 dsh-md-plus@0.6.2",
    ]
    updated_deps = json.loads((web_profile / "package.json").read_text("utf-8"))["dependencies"]
    assert "dsh-office-tools" not in updated_deps
    assert "dsh-office-kit" not in updated_deps
    assert updated_deps["dsh-web-market"] == "file:/opt/dsh-plugins/dsh-web-market/"

    # 3. 校验前端与 /ops 源码及编译包契约（单层五类工具箱、左侧三区定序与资料库「文档批处理」）
    market_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/lib/client.js").read_text("utf-8")
    library_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/lib/client.js").read_text("utf-8")
    nav_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/lib/client.js").read_text("utf-8")
    hot_apps_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/apps/hotAppsManager.jsx").read_text("utf-8")
    ops_cat_src = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/catalog.js").read_text("utf-8")

    for tok in (
        "工作台插件",
        "tab-app",
        "tab-preset",
        "tab-skill",
        "tab-mcp",
        "tab-plugin",
        "toolbox-developer-center-btn",
        "toolbox-source-filter",
        "toolbox-foundation-fold-",
        "catalog-open-app-",
        "立即重启工作台生效",
        "plugin-restart-notice",
    ):
        assert tok in market_bundle, f"market bundle missing {tok}"
    assert "folder-tree-doc-batch-btn" in library_bundle
    assert "文档批处理" in library_bundle
    assert "文档工具箱" not in library_bundle
    assert 'data-nav-group="base"' in nav_bundle
    assert 'data-nav-group="app-shelf"' in nav_bundle
    assert 'data-nav-pinned="0"' in nav_bundle
    assert 'data-nav-pinned-first="1"' in nav_bundle
    assert "sidebar-toolbox-flyout" in nav_bundle
    assert "sidebar-toolbox-more-btn" in nav_bundle
    assert "sidebar-apps-launcher-btn" not in nav_bundle
    assert "dsh.sidebar.pinnedApps.v1" in nav_bundle
    assert "isWorkbenchPluginId" in hot_apps_src
    assert "resolveBaseSidebarNavRank" in hot_apps_src
    assert "SIDEBAR_PINS_CHANGED_EVENT" in hot_apps_src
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
          item: '@workshop/preset-alice-weekly',
          category: 'preset',
          kind: 'preset',
          title: '项目周报汇总助手',
          spec: {{ presetId: 'alice-weekly', title: '项目周报汇总助手', mcps: ['platform'] }},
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
  session: {{ id: 'sess-office-1', header: {{ agentPreset: 'alice-weekly' }} }},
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
    assert 'file_path="资料库引用/项目进度与预算跟踪表.xlsx"' in prompt_text
    assert 'file_path="资料库引用/工单审批流程图.drawio"' in prompt_text
    assert "/home/dsh/工作空间/项目周报汇总助手/" in prompt_text
    assert "严禁创建 YYYY-MM 日期文件夹" in prompt_text
    assert "资料库 → 项目周报汇总助手" in prompt_text
    assert "切勿覆盖 `资料库引用/` 下的原件副本" in prompt_text
    assert "OnlyOffice" not in prompt_text
    assert "我的空间" not in prompt_text
    assert "outside_secret.docx" not in prompt_text

    # 2. 模拟在 通用助手/ 下产出新 .drawio 与 .mm 导图，验证 dsh-web-library/host.js 严格跳过 资料库引用/ 并同步至平台个人检索库
    out_dir = ws_root / "通用助手"
    out_dir.mkdir(parents=True, exist_ok=True)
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
        "通用助手/工单审批流程图_优化版.drawio",
        "通用助手/制度核心要点导图.mm",
    } == synced_paths
    assert not any("资料库引用" in p for p in synced_paths)

    # 将同步载荷真实写入平台 /api/library/personal/sync，验证 .drawio / .mm / .xlsx 全文均可被 alice 检索
    r_sync = client.post("/api/library/personal/sync", headers=alice_inst, json=sync_body)
    assert r_sync.status_code == 200, r_sync.text
    assert r_sync.json()["synced"] == 4

    for q_kw, exp_path in [
        ("二期优化会签流转节点", "通用助手/工单审批流程图_优化版.drawio"),
        ("分级授权职责边界", "通用助手/制度核心要点导图.mm"),
        ("二期验收", "个人上传与笔记/项目进度与预算跟踪表.xlsx"),
    ]:
        hits = client.get(f"/api/library/personal/search?q={q_kw}", headers=alice_brw).json()["items"]
        assert any(h["rel_path"] == exp_path for h in hits), f"missing hit for {q_kw}: {hits}"


def test_library_scopes_and_delayed_connection_inject(plugins_loop_env, tmp_path):
    """锁定全量资料库/文件夹范围检索与提示词注入、持久代理 cookie_secret 及延迟 connection 注入（且已下线的 /read 路由不再注册）。"""
    # 验证个人资料库 search_chunks 支持 path_prefix 子目录限定检索
    lib_store = plugins_loop_env["library"]
    lib_store.sync_personal_items(
        "alice",
        [
            {
                "rel_path": "数据分析与图表专家/配网巡检统计.md",
                "title": "配网巡检统计.md",
                "ext": ".md",
                "size_bytes": 120,
                "content_text": "# 配网巡检\n本季度光缆隐患整改完成率 98%。",
            },
            {
                "rel_path": "个人上传与笔记/日常备忘.md",
                "title": "日常备忘.md",
                "ext": ".md",
                "size_bytes": 120,
                "content_text": "# 备忘\n下周讨论光缆隐患台账归档。",
            },
        ],
    )
    all_hits = lib_store.search_chunks("alice", "光缆隐患")
    assert len(all_hits) == 2
    scoped_hits = lib_store.search_chunks("alice", "光缆隐患", path_prefix="数据分析与图表专家")
    assert [h["rel_path"] for h in scoped_hits] == ["数据分析与图表专家/配网巡检统计.md"]

    # 验证 dsh-web-market/host.js 对「全量个人资料库」与「指定文件夹」范围的提示词注入（不误复制虚拟范围项）
    ws_root = tmp_path / "工作空间"
    dsh_home = tmp_path / "dsh_home_scope"
    (ws_root / "数据分析与图表专家").mkdir(parents=True)
    (ws_root / "数据分析与图表专家" / "配网巡检统计.md").write_text("ok", encoding="utf-8")
    dsh_home.mkdir(parents=True)

    market_host_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js").as_uri()
    recover_url = (REPO_ROOT / "deploy/instance/dsh-web-recover.mjs").as_uri()
    workspace_url = (REPO_ROOT / "deploy/instance/dsh-web-workspace.mjs").as_uri()
    library_url = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri()
    probe = f"""
import * as recover from {json.dumps(recover_url)};
import * as workspace from {json.dumps(workspace_url)};
import * as libHost from {json.dumps(library_url)};
import * as marketHost from {json.dumps(market_host_url)};

globalThis.fetch = async () => new Response(JSON.stringify({{ items: [] }}), {{ status: 200 }});

const registered = [];
const makeDelayedCtx = () => ({{
  connection: undefined,
  effect: () => () => {{}},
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
await libHost.apply(makeDelayedCtx());

const mRoutes = new Map();
let promptProvider = null;
await marketHost.apply({{
  logger: {{ warn() {{}}, info() {{}} }},
  mcpManager: {{ register: () => () => {{}} }},
  pluginManager: {{}},
  effect: (fn) => {{ fn(); }},
  systemPrompt: {{ context: (spec) => {{ promptProvider = spec; return () => {{}}; }} }},
  connection: {{
    fetch: {{ register: (spec) => {{ mRoutes.set(spec.path, spec.fetch); return () => {{}}; }} }},
  }},
}});

await mRoutes.get('/api/dsh-web-market/session-equip')(
  new Request('http://127.0.0.1/api/dsh-web-market/session-equip', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{
      sessionId: 'sess-all',
      skills: [],
      mcps: [],
      citations: [{{ id: '__library_all__', scope: 'all', title: '全量个人资料库' }}],
    }}),
  }})
);
const allPrompt = promptProvider.text({{ sessionId: 'sess-all' }});

await mRoutes.get('/api/dsh-web-market/session-equip')(
  new Request('http://127.0.0.1/api/dsh-web-market/session-equip', {{
    method: 'POST',
    headers: {{ 'content-type': 'application/json' }},
    body: JSON.stringify({{
      sessionId: 'sess-folder',
      skills: [],
      mcps: [],
      citations: [{{ id: '__folder__:数据分析与图表专家', scope: 'folder', relPath: '数据分析与图表专家', title: '文件夹：数据分析与图表专家' }}],
    }}),
  }})
);
const folderPrompt = promptProvider.text({{ sessionId: 'sess-folder' }});

console.log(JSON.stringify({{ registered, allPrompt, folderPrompt }}));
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
        ["node", "--input-type=module", "-e", probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    res_obj = json.loads(proc.stdout.strip().splitlines()[-1])
    routes = res_obj["registered"]
    assert {"path": "/api/dsh-web-recover/ping", "requestBody": "buffered", "methods": ["GET"]} in routes
    assert {"path": "/api/dsh-web-workspace/delete-session", "requestBody": "buffered", "methods": ["POST"]} in routes
    assert {"path": "/api/dsh-web-library/tree", "requestBody": "buffered", "methods": ["GET"]} in routes
    assert any(r["path"] == "/api/dsh-web-library/download" and "GET" in (r.get("methods") or []) for r in routes)
    assert not any(r["path"] in ("/api/dsh-web-library/read", "/api/dsh-web-library/write", "/api/dsh-web-library/create-doc") for r in routes)
    assert "[本轮问答范围：全量个人与共享资料库]" in res_obj["allPrompt"]
    assert "数据分析与图表专家/配网巡检统计.md" in res_obj["allPrompt"]
    assert "[本轮限定检索的资料库文件夹]：「数据分析与图表专家」" in res_obj["folderPrompt"]
    assert 'path_prefix="数据分析与图表专家"' in res_obj["folderPrompt"]

    # 验证 deploy/instance/run-standaloneproxy.py 持久化 32 字节 0600 cookie_secret 跨重启不变
    proxy_mod = _load_script_module("run_standaloneproxy_unit", "deploy/instance/run-standaloneproxy.py")
    proxy_home = tmp_path / "proxy_home"
    os.environ["DSH_HOME"] = str(proxy_home)
    try:
        sec1 = proxy_mod._load_or_create_cookie_secret()
        sec2 = proxy_mod._load_or_create_cookie_secret()
        assert len(sec1) == 32
        assert sec1 == sec2
        sec_file = proxy_home / ".proxy-cookie-secret"
        assert sec_file.is_file()
        if os.name != "nt":
            assert (sec_file.stat().st_mode & 0o777) == 0o600
    finally:
        os.environ.pop("DSH_HOME", None)

    # 验证 run-standaloneproxy.py 为 manifest.webmanifest 提供静态直出，避免匿名拉取触发 OAuth/CORS 报错
    proxy_src = (REPO_ROOT / "deploy/instance/run-standaloneproxy.py").read_text(encoding="utf-8")
    assert "StaticManifestHandler" in proxy_src
    assert "/manifest\\\\.webmanifest$" in proxy_src
    assert "application/manifest+json" in proxy_src

    # 验证管理台 core.js 令牌复制按钮具备纯 HTTP 内网环境的 execCommand('copy') 兜底
    ops_core_src = (REPO_ROOT / "deploy/platform/app/ops_ui/core.js").read_text(encoding="utf-8")
    assert "document.execCommand('copy')" in ops_core_src


def test_dual_axis_plugin_governance_and_builtin_skill_scripts(plugins_loop_env, tmp_path, monkeypatch):
    """验证「5 类业务用途 × 2 种装载形式」统一插件治理契约（三态技能 .md/.zip/.tgz、连接器后台直建与测通、标准包自动分流）及内置确定性脚本可编译/运行。"""
    import base64
    import io
    import sys
    import tarfile
    import zipfile

    import httpx

    from app.builtin_capabilities import PDF_TOOLKIT_PY
    from app.catalog import parse_uploaded_skill_archive, sanitize_skill_frontmatter

    client: TestClient = plugins_loop_env["client"]
    catalog: CatalogStore = plugins_loop_env["catalog"]
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 内置确定性 Python 技能脚本 AST 语法校验 + 实际对账执行验证（excel_processor.py 替代旧 reconcile_excel.py）
    excel_proc_path = REPO_ROOT / "deploy/platform/app/builtin_scripts/excel_processor/scripts/excel_processor.py"
    excel_proc_src = excel_proc_path.read_text("utf-8")
    for name, src in (
        ("excel_processor.py", excel_proc_src),
        ("pdf_toolkit.py", PDF_TOOLKIT_PY),
    ):
        compile(src, name, "exec")

    try:
        import pandas  # noqa: F401
        import openpyxl  # noqa: F401

        csv_old = tmp_path / "old.csv"
        csv_new = tmp_path / "new.csv"
        out_diff = tmp_path / "diff_out.xlsx"
        csv_old.write_text("项目编号,预算万元\nP001,100\nP002,200\n", encoding="utf-8")
        csv_new.write_text("项目编号,预算万元\nP001,125\nP003,80\n", encoding="utf-8")
        r_rec = subprocess.run(
            [sys.executable, str(excel_proc_path), "diff", "--old", str(csv_old), "--new", str(csv_new), "--key", "项目编号", "--out", str(out_diff)],
            capture_output=True,
            text=True,
            check=True,
        )
        rec_json = json.loads(r_rec.stdout)
        assert rec_json["added_rows"] == 1
        assert rec_json["removed_rows"] == 1
        assert rec_json["changed_cells"] == 1
        assert out_diff.is_file()
    except ImportError:
        pass

    # 2. 三态技能归档解析（.md 纯规范 / .zip 模板资料 / .tgz 复合脚本）与 YAML @ 前缀净化
    sanitized_md = sanitize_skill_frontmatter(
        "---\nname: @workshop/skill-test\n---\n# 预算规范\n核查细则。",
        "@workshop/skill-test",
        "核查细则",
    )
    assert "name: @workshop" not in sanitized_md
    assert "name: skill-test" in sanitized_md

    md_pure, files_pure = parse_uploaded_skill_archive("# 纯规范 SOP\n直接遵循本清单审校。".encode("utf-8"), "sop.md")
    assert "纯规范 SOP" in md_pure and files_pure == []

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("pkg/SKILL.md", "# 模板技能\n参考 references/rule.md")
        zf.writestr("pkg/references/rule.md", "第一条 准入细则")
        zf.writestr("pkg/templates/tpl.txt", "模板正文")
    md_zip, files_zip = parse_uploaded_skill_archive(zbuf.getvalue(), "ref-skill.zip")
    assert "模板技能" in md_zip
    assert {f["path"] for f in files_zip} == {"references/rule.md", "templates/tpl.txt"}

    tbuf = io.BytesIO()
    with tarfile.open(fileobj=tbuf, mode="w:gz") as tf:
        for arc, content in (
            ("package/SKILL.md", b"# TGZ \xe8\x84\x9a\xe6\x9c\xac\xe6\x8a\x80\xe8\x83\xbd\n"),
            ("package/scripts/run.py", b"print('ok')\n"),
        ):
            ti = tarfile.TarInfo(arc)
            ti.size = len(content)
            tf.addfile(ti, io.BytesIO(content))
    with pytest.raises(ValueError, match="\\.tgz"):
        parse_uploaded_skill_archive(tbuf.getvalue(), "script-skill.tgz")

    # 3. 后台在线配置接口 POST /api/admin/catalog/visual 完整支持 preset（含 mcps）、skill（含多文件编辑）与 mcp（含单向掩码密钥保持）
    r_vis_skill = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "skill",
            "title": "制度模板与脚本复合包",
            "description": "",
            "archive_b64": base64.b64encode(zbuf.getvalue()).decode("ascii"),
            "filename": "ref-skill.zip",
            "visibility_mode": "public",
            "default_enabled": True,
        },
    )
    assert r_vis_skill.status_code == 200, r_vis_skill.text
    sk_item_id = r_vis_skill.json()["item"]["item"]
    assert len(catalog.get_item(sk_item_id)["spec"]["files"]) == 2
    # 编辑该技能并仅保留 references/rule.md
    rule_entry = next(f for f in catalog.get_item(sk_item_id)["spec"]["files"] if f["path"] == "references/rule.md")
    r_vis_skill_edit = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "skill",
            "item": sk_item_id,
            "title": "制度模板与脚本复合包",
            "description": "保留单份参考资料",
            "skill_md": "# 模板技能更新版\n参考 references/rule.md",
            "files": [rule_entry],
        },
    )
    assert r_vis_skill_edit.status_code == 200
    assert [f["path"] for f in catalog.get_item(sk_item_id)["spec"]["files"]] == ["references/rule.md"]

    # 后台直建远程 HTTP MCP 连接器 + 单向掩码回显 + 留空/****** 保持原密钥 + SSRF 拦截
    assert (
        client.post(
            "/api/admin/catalog/visual",
            headers=adm_brw,
            json={
                "category": "mcp",
                "title": "非法内网反控",
                "description": "测试拦截",
                "url": "http://mock-isc:9100/mcp-demo",
            },
        ).status_code
        == 403
    )
    # 未列入出站白名单的私有地址默认拒绝，显式放行后方可直建与在线探测
    assert (
        client.post(
            "/api/admin/catalog/visual",
            headers=adm_brw,
            json={
                "category": "mcp",
                "title": "设备台账查询连接器",
                "description": "连接部门设备台账系统查询资产状态",
                "url": "http://10.88.12.34:8200/mcp",
            },
        ).status_code
        == 403
    )
    plugins_loop_env["egress"].add_rule(
        "admin",
        "10.88.12.34:8200",
        rule_type="allow",
        description="部门设备台账 MCP",
    )
    r_vis_mcp = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "mcp",
            "title": "设备台账查询连接器",
            "description": "连接部门设备台账系统查询资产状态",
            "url": "http://10.88.12.34:8200/mcp",
            "headers": {"Authorization": "Bearer top-secret-token-888"},
            "visibility_mode": "public",
            "default_enabled": False,
        },
    )
    assert r_vis_mcp.status_code == 200, r_vis_mcp.text
    mcp_id = r_vis_mcp.json()["item"]["item"]
    assert r_vis_mcp.json()["item"]["spec"]["mcp"]["headers"]["Authorization"] == "******"
    assert catalog.get_item(mcp_id)["spec"]["mcp"]["headers"]["Authorization"] == "Bearer top-secret-token-888"

    # 编辑 MCP 时传入 ****** 自动保持原密文不丢失
    r_vis_mcp_2 = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "mcp",
            "item": mcp_id,
            "title": "设备台账查询连接器（升级版）",
            "description": "连接部门设备台账系统",
            "url": "http://10.88.12.34:8200/mcp",
            "headers": {"Authorization": "******"},
        },
    )
    assert r_vis_mcp_2.status_code == 200
    assert catalog.get_item(mcp_id)["spec"]["mcp"]["headers"]["Authorization"] == "Bearer top-secret-token-888"

    # 在线创建并编辑 stdio MCP 的说明与默认开启状态，保留底层 stdio command 不变
    r_vis_stdio_create = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "mcp",
            "item": "mcp-custom-stdio-test",
            "title": "本地脚本连接器",
            "description": "测试本地 stdio MCP",
            "transport": "stdio",
            "command": "python3",
            "args": ["-m", "http.server"],
            "default_enabled": False,
        },
    )
    assert r_vis_stdio_create.status_code == 200, r_vis_stdio_create.text
    orig_stdio_cmd = catalog.get_item("mcp-custom-stdio-test")["spec"]["mcp"]["command"]
    assert orig_stdio_cmd == "python3"
    r_vis_stdio = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "mcp",
            "item": "mcp-custom-stdio-test",
            "title": "本地脚本连接器（更新）",
            "description": "保留原 command",
            "transport": "stdio",
            "default_enabled": True,
        },
    )
    assert r_vis_stdio.status_code == 200
    assert catalog.get_item("mcp-custom-stdio-test")["spec"]["mcp"]["command"] == orig_stdio_cmd

    # 4. POST /api/admin/catalog/test-mcp 在线探测远程 MCP 握手与工具列表（自动复用已存密文请求头）
    seen_probe_auth: list[str] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, *, headers=None, json=None):
            seen_probe_auth.append((headers or {}).get("Authorization", ""))
            method = (json or {}).get("method")
            if method == "initialize":
                return httpx.Response(
                    200,
                    headers={"content-type": "application/json", "Mcp-Session-Id": "sess-1"},
                    json={"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "equip-mcp", "version": "1.2.0"}}},
                )
            if method == "notifications/initialized":
                return httpx.Response(202)
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "result": {"tools": [{"name": "get_asset_ledger", "description": "查询设备台账"}]},
                },
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    r_probe = client.post(
        "/api/admin/catalog/test-mcp",
        headers=adm_brw,
        json={"item": mcp_id, "url": "http://10.88.12.34:8200/mcp", "headers": {"Authorization": "******"}},
    )
    assert r_probe.status_code == 200, r_probe.text
    assert r_probe.json()["tool_count"] == 1
    assert r_probe.json()["tools"][0]["name"] == "get_asset_ledger"
    assert seen_probe_auth[0] == "Bearer top-secret-token-888"

    # 5. 统一「导入标准包 (.tgz)」自动分流：普通 DSH 插件归入 plugin，business-app 归入 app
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "unit-bot-pw")
    monkeypatch.setattr(
        httpx,
        "put",
        lambda *a, **k: type("R", (), {"status_code": 201, "json": lambda self: {"token": "t", "ok": True}, "text": "{}"})(),
    )
    monkeypatch.setattr(httpx, "get", lambda *a, **k: type("R", (), {"status_code": 404, "json": lambda self: {}})())

    def _pack_tgz(manifest_obj: dict) -> bytes:
        b = io.BytesIO()
        raw_m = json.dumps(manifest_obj, ensure_ascii=False).encode("utf-8")
        with tarfile.open(fileobj=b, mode="w:gz") as tf:
            ti = tarfile.TarInfo("package/package.json")
            ti.size = len(raw_m)
            tf.addfile(ti, io.BytesIO(raw_m))
        return b.getvalue()

    r_plug_tgz = client.post(
        "/api/admin/catalog",
        headers=adm_brw,
        content=_pack_tgz({"name": "dsh-custom-viewer", "version": "1.0.0", "dsh": {"kind": "plugin", "title": "自定义视图插件"}}),
    )
    assert r_plug_tgz.status_code == 200
    assert r_plug_tgz.json()["category"] == "plugin"

    r_app_tgz = client.post(
        "/api/admin/catalog",
        headers=adm_brw,
        content=_pack_tgz(
            {
                "name": "dsh-web-ledger-pro",
                "version": "1.0.0",
                "dsh": {"kind": "plugin", "appKind": "business-app", "title": "资产台账应用"},
            }
        ),
    )
    assert r_app_tgz.status_code == 200
    assert r_app_tgz.json()["category"] == "app"

    ops_cat_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/catalog.js").read_text(encoding="utf-8")
    for required_tok in (
        'data-cat-tab="skills"',
        'data-cat-tab="mcps"',
        "导入标准包 (.tgz)",
        "+ 新建连接器",
        "一键测试连通并预览工具",
    ):
        assert required_tok in ops_cat_js


def test_univer_single_office_engine_disables_legacy_office_and_hides_shadow_univer(tmp_path):
    """验证内核冗余 office-kit/skill-office/tool-office 已彻底关停，且资料库在存在同名标准 Office 交付物时自动隐藏 .univer 底层容器。"""
    admin_out = tmp_path / "admin.patch.json"
    headless_out = tmp_path / "headless.patch.json"
    env = {
        **os.environ,
        "DSH_MODEL_BASE_URL": "http://model-gateway:4000/v1",
        "DSH_MODEL_LIST": json.dumps([{"id": "dsh-default", "name": "渝电小信", "contextWindow": 131072}]),
        "ADMIN_PATCH_PATH": str(admin_out),
        "HEADLESS_PATCH_PATH": str(headless_out),
    }
    subprocess.run(["node", str(REPO_ROOT / "deploy/instance/admin-patch.mjs")], env=env, check=True)
    patch_rows = json.loads(admin_out.read_text("utf-8"))
    disabled_ids = {r.get("id") for r in patch_rows if isinstance(r, dict) and r.get("disabled") is True}
    assert {"office-kit", "skill-office", "tool-office", "message-feedback", "command-feedback"}.issubset(disabled_ids)
    assert "ui-sidebar-documentpreview" not in disabled_ids
    assert "ui-sidebar-files" not in disabled_ids

    # 验证 presets.mjs 克隆数字员工插件树时自动剥离顶层与分组内的 tool-office / tool-plugin-manager / tool-plugin-market / tool-schedule，并注入正交分工提示词
    node_script = f"""
import {{ PresetHotManager }} from {json.dumps((REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").as_uri())};
import {{ buildWorkspaceTree }} from {json.dumps((REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").as_uri())};

const captured = [];
const fakeRegistry = {{
  definitions: new Map([[
    "standard",
    {{
      config: {{
        plugins: [
          {{ id: "persona", name: "@deepseek-ai/dsh-persona", config: {{ prefix: "" }} }},
          {{ id: "tool-office", name: "@deepseek-ai/dsh-tool-office" }},
          {{ id: "tool-plugin-manager", name: "@deepseek-ai/dsh-plugin-manager/tools" }},
          {{ id: "tool-schedule", name: "@deepseek-ai/dsh-tool-schedule" }},
          {{ id: "grp", group: true, config: [{{ id: "tool-office", name: "@deepseek-ai/dsh-tool-office" }}, {{ id: "tool-plugin-market", name: "@deepseek-ai/dsh-plugin-market/tools" }}, {{ id: "tool-fs", name: "@deepseek-ai/dsh-tool-fs" }}] }},
        ],
      }},
    }},
  ]]),
  register(def) {{
    captured.push(def);
    return () => {{}};
  }},
}};
const mgr = new PresetHotManager({{ agentPresets: fakeRegistry }}, {json.dumps(str(tmp_path))});
await mgr.sync([{{ presetId: "emp-table", title: "运检台账核对专员", roleTitle: "数据稽核" }}]);
const ws = {json.dumps(str(tmp_path / "ws"))};
import fs from "node:fs";
fs.mkdirSync(ws + "/运检台账核对专员", {{ recursive: true }});
fs.mkdirSync(ws + "/.univer-office-cache", {{ recursive: true }});
fs.writeFileSync(ws + "/.univer-office-cache/shadow.univer", "u");
fs.writeFileSync(ws + "/运检台账核对专员/负荷台账.xlsx", "x");
fs.writeFileSync(ws + "/运检台账核对专员/负荷台账.univer", "u");
fs.writeFileSync(ws + "/运检台账核对专员/独立多维画板.univer", "u");
const tree = buildWorkspaceTree(ws);
console.log(JSON.stringify({{ captured, flatNames: tree.flatFiles.map(f => f.relPath) }}));
"""
    res = subprocess.run(["node", "--input-type=module", "-e", node_script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout.strip())
    assert len(out["captured"]) == 4
    for preset_def in out["captured"]:
        flat_ids = []
        for p in preset_def["plugins"]:
            flat_ids.append(p.get("id"))
            if p.get("group") and isinstance(p.get("config"), list):
                flat_ids.extend(c.get("id") for c in p["config"])
        for stripped_id in ("tool-office", "tool-plugin-manager", "tool-plugin-market"):
            assert stripped_id not in flat_ids
        assert "tool-schedule" in flat_ids
        persona = next(p for p in preset_def["plugins"] if p.get("id") == "persona")
        assert ".univer-office-cache" in persona["config"]["prefix"]
        assert "univer_export" in persona["config"]["prefix"]
        assert "skill-excel-processor" in persona["config"]["prefix"]

    # 同名 负荷台账.univer 与 .univer-office-cache 均自动隐藏，独立多维画板.univer 与 负荷台账.xlsx 正常可见
    assert "运检台账核对专员/负荷台账.xlsx" in out["flatNames"]
    assert "运检台账核对专员/独立多维画板.univer" in out["flatNames"]
    assert "运检台账核对专员/负荷台账.univer" not in out["flatNames"]
    assert not any(".univer-office-cache" in p for p in out["flatNames"])


def test_prime_memory_idempotent_patch_and_legacy_turn_speaker_suppression(tmp_path: Path):
    """验证 dsh-prime-memory 内网净化幂等性以及 TurnSpeaker 对历史旧版后台记忆反思轮次的兼容静默抑制。"""
    import shutil

    cb_spec = importlib.util.spec_from_file_location(
        "community_bundles_pm_test",
        REPO_ROOT / "deploy/instance/community-bundles.py",
    )
    assert cb_spec and cb_spec.loader
    cb = importlib.util.module_from_spec(cb_spec)
    cb_spec.loader.exec_module(cb)
    pkg_dir = tmp_path / "dsh-prime-memory"
    (pkg_dir / "dist" / "tools").mkdir(parents=True)
    (pkg_dir / "package.json").write_text('{"name":"dsh-prime-memory","version":"0.35.0-rc.1"}\n', encoding="utf-8")
    (pkg_dir / "dsh.plugin.json").write_text('{"id":"dsh-prime-memory","components":{"host":"dist/index.js","client":"dist/client.js"}}\n', encoding="utf-8")
    (pkg_dir / "dist" / "client.js").write_text("export default 1;\n", encoding="utf-8")
    (pkg_dir / "dist" / "config.js").write_text(
        "allowLocalModels: Schema.boolean().default(true),\n"
        "mirror: Schema.string().default('https://hf-mirror.com'),\n"
        "memoryMutate: Schema.boolean().default(false),\n"
        "toolRoom: Schema.boolean().default(true),\n"
        "toolGraph: Schema.boolean().default(true),\n"
        "toolRuminate: Schema.boolean().default(true),\n"
        "toolConflict: Schema.boolean().default(true),\n"
        "toolSkills: Schema.boolean().default(true),\n",
        encoding="utf-8",
    )
    (pkg_dir / "dist" / "settings.js").write_text(
        "const ALWAYS_ON = {\n"
        "    toolRoom: true,\n"
        "    toolGraph: true,\n"
        "    toolRuminate: true,\n"
        "    toolConflict: true,\n"
        "    toolSkills: true,\n"
        "};\n"
        "function resolveSettings(v) {\n"
        "    return {\n"
        "        toolRoom: v.toolRoom !== false,\n"
        "        toolGraph: v.toolGraph !== false,\n"
        "        toolRuminate: v.toolRuminate !== false,\n"
        "        toolConflict: v.toolConflict !== false,\n"
        "        toolSkills: v.toolSkills !== false,\n"
        "    };\n"
        "}\n",
        encoding="utf-8",
    )
    (pkg_dir / "dist" / "index.js").write_text(
        "const x = { drsc: new DrscClient({\n"
        "            trustedHosts: () => readStartupTrustedHosts(ctx),\n"
        "            origin: () => readWebServerOrigin(ctx),\n"
        "        }), };\n"
        "registerSlotTools(ctx, config, stores.slots, logger, modes, live, stores.l1);\n",
        encoding="utf-8",
    )
    (pkg_dir / "dist" / "tools" / "index.js").write_text(
        "ctx.tools.register(defineTool({\n        name: 'conversation_search',}));\n"
        "ctx.tools.register(defineTool({\n        name: 'memory_receipts',}));\n"
        "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_migrate_workspace_identity',})));\n"
        "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_redistill_language',})));\n",
        encoding="utf-8",
    )

    # 连续执行两次验证幂等性
    cb.sanitize_package_files(pkg_dir, "dsh-prime-memory")
    cb.sanitize_package_files(pkg_dir, "dsh-prime-memory")
    assert not (pkg_dir / "dist" / "client.js").exists()
    assert "dsh-memory" in (pkg_dir / "cordis.patch.yml").read_text("utf-8")

    # 验证 TurnSpeaker 兼容回放历史旧版后台记忆反思/梦境轮次，且编译产物已同步
    turn_speaker_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/session/TurnSpeaker.jsx"
    ).read_text(encoding="utf-8")
    market_bundle = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/lib/client.js"
    ).read_text(encoding="utf-8")
    for src_text in (turn_speaker_src, market_bundle):
        assert "dsh-memory-bg-turn" in src_text
        assert "plugin:meow-memory" in src_text
        assert "[meow-memory-reflect]" in src_text
        assert "isMemoryBgTurn" in src_text

    # 回归验证：dsh-memory-bg-turn 绝不直接声明 buildLocationData（杜绝同轮多条反思触发
    # ConversationLocationIndex.setHeadData "is already owned by" 崩溃）；
    # 且经 dsh-turn-opening 单属主传递：独立后台反思轮隐藏说话人，正常人类提问+同轮多条反思保留说话人。
    assert "key: 'dsh-memory-bg-turn'" not in turn_speaker_src
    if shutil.which("node"):
        probe = r"""
import fs from 'node:fs';
import vm from 'node:vm';

const src = fs.readFileSync('deploy/instance/plugins/dsh-web-market/src/session/TurnSpeaker.jsx', 'utf8');
const startIdx = src.indexOf('function resolveTurnLocation(');
const fnCode = src.slice(startIdx).replace('export function registerTurnSpeakerConversationNodes', 'function registerTurnSpeakerConversationNodes') + '\n;globalThis.__reg = registerTurnSpeakerConversationNodes;';
const sandbox = { console };
vm.runInNewContext(fnCode, sandbox);

const regs = [];
sandbox.__reg({
  uiConversation: {
    events: {
      register(def) { regs.push(def); },
    },
  },
});

const byKind = Object.fromEntries(regs.map((r) => [r.kind, r]));
if (byKind['dsh-memory-bg-turn'].buildLocationData) {
  throw new Error('dsh-memory-bg-turn must NOT define buildLocationData');
}

// 模拟 DSH ConversationLocationIndex.setHeadData 单属主硬约束
const turnLocations = new Map();
function getTurnLoc(turn) {
  if (!turnLocations.has(turn)) {
    turnLocations.set(turn, { turn, data: new Map(), owners: new Map() });
  }
  return turnLocations.get(turn);
}
const historyByKind = new Map();
const nodesByKey = new Map();
const reader = {
  previous(kind) {
    const arr = historyByKind.get(kind);
    return arr && arr.length ? arr[arr.length - 1] : undefined;
  },
};

function feed(event, turn, step) {
  const turnLoc = getTurnLoc(turn);
  const loc = step !== undefined
    ? { kind: 'step', turn: turnLoc, step: { step } }
    : { kind: 'turn', turn: turnLoc };
  for (const reg of regs) {
    const matcher = reg.match && reg.match[event.type];
    if (!matcher) continue;
    const m = matcher(event);
    if (!m) continue;
    const key = `./${reg.kind}/${m.id}`;
    const matchObj = { event, location: loc, ...m };
    let ctx = nodesByKey.get(key);
    if (!ctx && m.role === 'start') {
      ctx = { key, kind: reg.kind, id: m.id, start: matchObj, matches: [matchObj], current: new Map() };
      ctx.state = reg.start(ctx, matchObj, reader);
      nodesByKey.set(key, ctx);
      if (!historyByKind.has(reg.kind)) historyByKind.set(reg.kind, []);
      historyByKind.get(reg.kind).push(ctx);
    } else if (ctx) {
      ctx.matches.push(matchObj);
      ctx.state = reg.update(ctx, matchObj, reader);
    } else {
      continue;
    }
    if (reg.buildLocationData) {
      const ld = reg.buildLocationData(ctx, 'turn', undefined);
      if (ld) {
        const target = getTurnLoc(ld.turn);
        const existingOwner = target.owners.get(ld.key);
        if (existingOwner && existingOwner !== ctx.key) {
          throw new Error(`conversation location data "${ld.key}" is already owned by ${existingOwner}`);
        }
        target.owners.set(ld.key, ctx.key);
        target.data.set(ld.key, ld.value);
      }
    }
  }
}

// 轮次 1：正常人类提问 + 同轮触发两次 meow-memory 反思（复现线上多反思同轮场景）
feed({ seq: 1, type: 'turn/start', data: { turn: 1 } }, 1, undefined);
feed({ seq: 2, type: 'user/message', surfaceOp: 'append', data: { id: 'u1', source: { kind: 'user' }, content: [{ type: 'text', text: '做表' }] } }, 1, 1);
feed({ seq: 3, type: 'request/header', data: { turn: 1 } }, 1, 1);
feed({ seq: 4, type: 'user/message', surfaceOp: 'append', data: { id: 'm1', source: { kind: 'plugin:meow-memory' }, content: [{ type: 'text', text: '[meow-memory-reflect] r1' }] } }, 1, 2);
feed({ seq: 5, type: 'request/header', data: { turn: 1 } }, 1, 2);
feed({ seq: 6, type: 'user/message', surfaceOp: 'append', data: { id: 'm2', source: { kind: 'plugin:meow-memory' }, content: [{ type: 'text', text: '[meow-memory-reflect] r2' }] } }, 1, 3);
feed({ seq: 7, type: 'request/header', data: { turn: 1 } }, 1, 3);

// 轮次 2：纯后台记忆反思轮（同轮两条反思消息，无人类提问）
feed({ seq: 8, type: 'turn/start', data: { turn: 2 } }, 2, undefined);
feed({ seq: 9, type: 'user/message', surfaceOp: 'append', data: { id: 'm3', source: { kind: 'plugin:meow-memory' }, content: [{ type: 'text', text: '[meow-memory-reflect] bg1' }] } }, 2, 1);
feed({ seq: 10, type: 'user/message', surfaceOp: 'append', data: { id: 'm4', source: { kind: 'plugin:meow-memory' }, content: [{ type: 'text', text: '[meow-memory-reflect] bg2' }] } }, 2, 1);
feed({ seq: 11, type: 'request/header', data: { turn: 2 } }, 2, 1);

const speaker1 = byKind['dsh-turn-speaker'].buildViewNode(nodesByKey.get('./dsh-turn-speaker/1'));
const speaker2 = byKind['dsh-turn-speaker'].buildViewNode(nodesByKey.get('./dsh-turn-speaker/2'));
if (!speaker1 || speaker1.anchorSeq !== 2) {
  throw new Error('Human turn with in-turn reflections should preserve speaker anchored at seq 2: ' + JSON.stringify(speaker1));
}
if (speaker2 !== null) {
  throw new Error('Standalone meow-memory background turn should suppress speaker: ' + JSON.stringify(speaker2));
}
console.log('TURN_SPEAKER_MULTI_REFLECT_OK');
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", probe],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout
        assert "TURN_SPEAKER_MULTI_REFLECT_OK" in proc.stdout


def test_business_app_bundled_native_digital_employee_passthrough_and_revocation(
    plugins_loop_env, monkeypatch, tmp_path: Path
):
    """验证业务应用自带原生数字员工（dsh.digitalEmployee）目录原样透传、静态装载判定、原生工具树零覆盖及撤权同步移除。"""
    import app.catalog as cat_mod

    monkeypatch.setattr(cat_mod, "publish_tgz_to_registry", lambda data, manifest, reg: (True, "ok"))

    client: TestClient = plugins_loop_env["client"]
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    alice_inst = {"Authorization": "token inst-alice"}
    bob_inst = {"Authorization": "token inst-bob"}

    def _pack_app_tgz(manifest_obj: dict, patch_yml: str = "") -> bytes:
        raw_manifest = json.dumps(manifest_obj, ensure_ascii=False, indent=2).encode("utf-8")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            ti = tarfile.TarInfo("package/package.json")
            ti.size = len(raw_manifest)
            tf.addfile(ti, io.BytesIO(raw_manifest))
            if patch_yml:
                raw_patch = patch_yml.encode("utf-8")
                tp = tarfile.TarInfo("package/cordis.patch.yml")
                tp.size = len(raw_patch)
                tf.addfile(tp, io.BytesIO(raw_patch))
        return buf.getvalue()

    native_patch_yml = (
        "- insert:\n"
        "    - id: preset-equip-desktop\n"
        "      name: '@deepseek-ai/dsh-agent-preset'\n"
        "      config:\n"
        "        id: equip-desktop\n"
        "        name: 设备巡检专员\n"
        "        avatar: 巡\n"
        "        roleTitle: 现场核查 · 缺陷定级与底稿成稿\n"
        "        description: 围绕同一巡检项目与左侧业务工作台同源协作。\n"
        "        welcomePrompt: 支持导入巡检记录、核验缺陷等级并生成正式底稿。\n"
        "        order: 25\n"
        "        starterPrompts:\n"
        "          - 导入最新机房巡检记录并核查严重缺陷项\n"
        "          - 汇总当前项目待消缺清单并生成复核底稿\n"
        "          - 按标准模板导出正式巡检通报文档\n"
    )

    # 1. 上传在 cordis.patch.yml 声明原生 @deepseek-ai/dsh-agent-preset + requiresHostBoot 的业务应用 .tgz 并授权给 alice 所在部门 d_xt
    r_pub = client.post(
        "/api/admin/catalog?visibility_mode=assigned&usernames=alice&default_enabled=true",
        headers=adm_brw,
        content=_pack_app_tgz(
            {
                "name": "dsh-web-equip",
                "version": "0.5.0",
                "dsh": {
                    "kind": "plugin",
                    "appKind": "business-app",
                    "category": "app",
                    "title": "设备巡检",
                    "requiresHostBoot": True,
                    "bundle": {"patch": "./cordis.patch.yml"},
                    "market": {"title": "设备巡检工作台", "summary": "设备巡检全流程工作台"},
                },
            },
            native_patch_yml,
        ),
    )
    assert r_pub.status_code == 200, r_pub.text
    pub_resp = r_pub.json()
    assert pub_resp["category"] == "app"
    pub_item = pub_resp["item"]
    assert pub_item["category"] == "app"
    assert pub_item["description"] == "设备巡检全流程工作台"
    assert any(p["presetId"] == "equip-desktop" for p in pub_item["spec"]["nativePresets"])
    assert pub_item["spec"]["requiresHostBoot"] is True

    # 获权实例 alice 收到应用与自动提取合入数字员工目录的 preset-equip-desktop；未获权部门 bob 完全不可见
    alice_mkt = {r["item"]: r for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]}
    bob_mkt = {r["item"]: r for r in client.get("/api/instance/market", headers=bob_inst).json()["items"]}
    assert "dsh-web-equip" in alice_mkt
    assert "preset-equip-desktop" in alice_mkt
    assert "dsh-web-equip" not in bob_mkt
    assert "preset-equip-desktop" not in bob_mkt

    # 2. 在真实 Node ESM 中驱动 dsh-web-market/host.js 与 presets.mjs 全链路同步：
    #    Case A: definitions 未装载 equip-desktop 时不透出；
    #    Case B: definitions 已静态装载 equip-desktop 且 nativePreset===true 时透出至 getRoster() 与 activeEmployeeFolders，且绝不调用 register / clonePluginsWithPersona 覆盖原生工具树；
    #    Case C: 部门撤权或下架后同步从 getRoster() 与 activeEmployeeFolders 移除，同时保留原生 definitions 不误删。
    market_app_items_json = json.dumps(
        [alice_mkt["dsh-web-equip"], alice_mkt["preset-equip-desktop"]],
        ensure_ascii=False,
    )
    host_uri = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js").as_uri()
    dsh_home = tmp_path / "dsh-home"
    ws_root = tmp_path / "ws-root"
    token_file = tmp_path / "hub.tok"
    token_file.write_text("inst-alice\n", encoding="utf-8")

    node_probe = f"""
import http from 'node:http';
import fs from 'node:fs';

let authorizedItems = [];
const srv = http.createServer((req, res) => {{
  res.setHeader('content-type', 'application/json');
  if (req.url === '/api/instance/market') {{
    res.end(JSON.stringify({{ items: authorizedItems, workshop: [], banned_workshop_slugs: [] }}));
    return;
  }}
  res.end(JSON.stringify({{ items: [] }}));
}});
await new Promise((r) => srv.listen(0, '127.0.0.1', r));
const port = srv.address().port;

process.env.DSH_HOME = {json.dumps(str(dsh_home))};
process.env.DSH_WORKSPACE_ROOT = {json.dumps(str(ws_root))};
process.env.DSH_PLATFORM_URL = `http://127.0.0.1:${{port}}`;
process.env.DSH_HOST_HUB_TOKEN_FILE = {json.dumps(str(token_file))};
process.env.DSH_GLOBAL_BROWSER_MCP = '0';

const registeredDefs = [];
const unregisteredIds = [];
const nativePluginTree = Object.freeze([
  Object.freeze({{ id: 'equip-native-tool', name: './tools/equip-native.js', config: Object.freeze({{ strict: true }}) }}),
]);
const definitions = new Map([
  [
    'standard',
    {{
      config: {{
        plugins: [{{ id: 'persona', name: '@deepseek-ai/dsh-persona', config: {{ prefix: '' }} }}],
      }},
    }},
  ],
]);

const routes = new Map();
const fakeCtx = {{
  logger: {{ info() {{}}, warn() {{}}, error() {{}} }},
  mcpManager: {{ register: () => () => {{}} }},
  pluginManager: {{}},
  agentPresets: {{
    definitions,
    async register(def) {{
      registeredDefs.push(def);
      return async () => {{
        unregisteredIds.push(def.id);
      }};
    }},
  }},
  connection: {{
    fetch: {{
      register(spec) {{
        routes.set(spec.path, spec.fetch);
        return () => routes.delete(spec.path);
      }},
    }},
  }},
  effect(fn) {{
    fn();
  }},
}};

const mod = await import({json.dumps(host_uri)});
await mod.apply(fakeCtx);
await new Promise((r) => setTimeout(r, 30));

// Case A: 应用虽已授权，但当前实例未静态装载 equip-desktop -> 不进入名录与文件夹
authorizedItems = {market_app_items_json};
let rSyncA = await (await routes.get('/api/dsh-web-market/hot-sync')(new Request('http://127.0.0.1/api/dsh-web-market/hot-sync', {{ method: 'POST' }}))).json();
const foldersFile = {json.dumps(str(dsh_home / "storages/enabled-employee-folders.json"))};
const foldersA = JSON.parse(fs.readFileSync(foldersFile, 'utf8'));

// Case B: 实例静态装载了原生预设 equip-desktop -> 进入 getRoster() 与 activeEmployeeFolders，且零 register 覆盖
const nativeRecord = {{ id: 'equip-desktop', config: {{ name: '设备巡检专员', plugins: nativePluginTree }} }};
definitions.set('equip-desktop', nativeRecord);
let rSyncB = await (await routes.get('/api/dsh-web-market/hot-sync')(new Request('http://127.0.0.1/api/dsh-web-market/hot-sync', {{ method: 'POST' }}))).json();
const foldersB = JSON.parse(fs.readFileSync(foldersFile, 'utf8'));
const diskFolderExistsB = fs.existsSync({json.dumps(str(ws_root / "设备巡检专员"))});

// Case C: 部门撤权（authorizedItems 清空），前端轮询 GET /api/dsh-web-market/catalog 即刻同步移除卡片，且原生 definitions 完好无损
authorizedItems = [];
let rCatC = await (await routes.get('/api/dsh-web-market/catalog')(new Request('http://127.0.0.1/api/dsh-web-market/catalog'))).json();
const foldersC = JSON.parse(fs.readFileSync(foldersFile, 'utf8'));

srv.close();
console.log(JSON.stringify({{
  rosterIdsA: (rSyncA.roster || rSyncA.presets).map((p) => p.presetId),
  foldersA,
  rosterB: rSyncB.roster || rSyncB.presets,
  foldersB,
  diskFolderExistsB,
  registeredIds: registeredDefs.map((d) => d.id),
  unregisteredIds,
  nativePluginsSameRef: definitions.get('equip-desktop').config.plugins === nativePluginTree,
  nativeStillDefinedAfterRevoke: definitions.has('equip-desktop'),
  rosterIdsC: (rCatC.presets || rCatC.roster).map((p) => p.presetId),
  foldersC,
}}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_probe],
        cwd=str(REPO_ROOT),
        env={
            **os.environ,
            "NODE_USE_ENV_PROXY": "0",
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "NO_PROXY": "127.0.0.1,localhost",
        },
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    probe_out = json.loads(proc.stdout.strip())

    # Case A 断言：未静态装载时不透出
    assert "equip-desktop" not in probe_out["rosterIdsA"]
    assert "设备巡检专员" not in probe_out["foldersA"]

    # Case B 断言：静态装载后透出名录与专属文件夹，且绝不调用 register / clonePluginsWithPersona 覆盖专属工具树
    equip_entry = next((p for p in probe_out["rosterB"] if p["presetId"] == "equip-desktop"), None)
    assert equip_entry is not None
    assert equip_entry["nativePreset"] is True
    assert equip_entry["title"] == "设备巡检专员"
    assert equip_entry["avatarChar"] == "巡"
    assert equip_entry["order"] == 25
    assert len(equip_entry["starterPrompts"]) == 3
    assert "设备巡检专员" in probe_out["foldersB"]
    assert probe_out["diskFolderExistsB"] is False, "员工专属目录按需懒创建，启动/热同步不得预建空文件夹"
    assert "equip-desktop" not in probe_out["registeredIds"]
    assert probe_out["nativePluginsSameRef"] is True

    # Case C 断言：撤权或下架后从名录与 activeEmployeeFolders 同步移除，原生 definitions 不被误卸载
    assert "equip-desktop" not in probe_out["rosterIdsC"]
    assert "设备巡检专员" not in probe_out["foldersC"]
    assert "equip-desktop" not in probe_out["unregisteredIds"]
    assert probe_out["nativeStillDefinedAfterRevoke"] is True

    # 3. 用户撤权与新包移除 digitalEmployee 均不残留旧元数据
    r_revoke = client.patch(
        "/api/admin/catalog/dsh-web-equip",
        headers=adm_brw,
        json={"visibility_mode": "assigned", "usernames": [], "default_enabled": True},
    )
    assert r_revoke.status_code == 200
    assert "dsh-web-equip" not in {
        r["item"] for r in client.get("/api/instance/market", headers=alice_inst).json()["items"]
    }

    r_pub_v2 = client.post(
        "/api/admin/catalog?visibility_mode=assigned&usernames=alice&default_enabled=true",
        headers=adm_brw,
        content=_pack_app_tgz(
            {
                "name": "dsh-web-equip",
                "version": "0.6.0",
                "dsh": {"kind": "plugin", "appKind": "business-app", "title": "设备巡检"},
            }
        ),
    )
    assert r_pub_v2.status_code == 200
    assert "digitalEmployee" not in r_pub_v2.json()["item"]["spec"]


def test_univer_viewer_html_patch_preserves_gateway_healthcheck_markers(tmp_path):
    """回归门禁：dsh-univer-office viewer index.html 注入青衡骨架时必须完整保留 <title>Univer</title> 与 verbatim <div id=\"app\"></div>，确保上游 gatewayIsHealthy() 探活通过。"""
    import importlib.util

    cb_path = REPO_ROOT / "deploy" / "instance" / "community-bundles.py"
    spec = importlib.util.spec_from_file_location("community_bundles_mod", cb_path)
    cb = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(cb)

    pkg_dir = tmp_path / "dsh-univer-office"
    viewer_dir = pkg_dir / "artifacts" / "viewer"
    viewer_dir.mkdir(parents=True)
    (pkg_dir / "lib").mkdir(parents=True)
    (pkg_dir / "lib" / "index.js").write_text("", encoding="utf-8")
    (pkg_dir / "lib" / "client.js").write_text(
        "const timer = window.setInterval(() => void poll(), 900);",
        encoding="utf-8",
    )
    html_file = viewer_dir / "index.html"
    html_file.write_text(
        '<!doctype html><html><head><title>Univer</title></head><body><div id="app"></div></body></html>',
        encoding="utf-8",
    )

    cb._patch_dsh_univer_office(pkg_dir)
    patched_html = html_file.read_text(encoding="utf-8")
    assert "<title>Univer</title>" in patched_html
    assert '<div id="app"></div>' in patched_html
    assert 'id="uvf-boot-skel"' in patched_html
    assert "#app:not(:empty)~#uvf-boot-skel" in patched_html
    patched_client = (pkg_dir / "lib" / "client.js").read_text(encoding="utf-8")
    assert "void poll(), 3000" in patched_client


def test_start_sh_bundle_reset_and_preinstall_guards_contract(tmp_path):
    """回归：镜像指纹重置/存量卷 node_modules 缺失 .modules.yaml 时，
    start.sh 与 preinstall-plugins.sh 必须清掉 .deploy-plugins 与镜像预装插件依赖，
    迫使走同步真实 `dsh plugin add` 重建 pnpm 托管 node_modules，防止裸 cp -a 后被 pnpm 整目录清退。"""
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    preinstall_sh = (REPO_ROOT / "deploy/instance/preinstall-plugins.sh").read_text("utf-8")

    assert '"$DSH_HOME/.deploy-plugins"' in start_sh
    assert 'not v.startswith("file:/opt/dsh-plugins/")' in start_sh
    assert '[ "${DSH_BUNDLE_CACHE_RESET:-0}" != "1" ]' in start_sh
    assert '[ -f "$DSH_HOME/profiles/web/node_modules/.modules.yaml" ]' in start_sh
    assert '[ -f "$DSH_HOME/profiles/web/node_modules/.modules.yaml" ]' in preinstall_sh
    assert '[ -d "$_installed" ]' in preinstall_sh

    # 真实执行 start.sh 0.4 中的 package.json 重置脚本片段，核验镜像预装件与市场件都被清干净且不伤及基础包与自定义本地包
    start_idx = start_sh.index("检测到镜像插件制品指纹变更")
    py_start = start_sh.index("python3 -c '", start_idx) + len("python3 -c '")
    py_end = start_sh.index('\' "$DSH_HOME/profiles/web/package.json"', py_start)
    reset_py = start_sh[py_start:py_end]

    pkg_path = tmp_path / "package.json"
    pkg_path.write_text(
        json.dumps(
            {
                "dependencies": {
                    "dsh-web-sample": "file:/opt/dsh-plugins/dsh-web-sample",
                    "dsh-web-nav": "file:///opt/dsh-plugins/dsh-web-nav/",
                    "dsh-univer-office": "0.6.2",
                    "custom-local-pkg": "file:/tmp/custom-local-pkg",
                },
                "dsh": {
                    "profile": {
                        "bundles": [
                            "@deepseek-ai/dsh-base",
                            "@deepseek-ai/dsh-web-app",
                            "dsh-web-sample",
                            "dsh-web-nav",
                            "dsh-univer-office",
                            "custom-local-pkg",
                        ]
                    }
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-c", reset_py, str(pkg_path)],
        env={**os.environ, "DSH_PLUGINS": "dsh-web-sample dsh-web-nav"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0
    after = json.loads(pkg_path.read_text("utf-8"))
    assert after["dependencies"] == {"custom-local-pkg": "file:/tmp/custom-local-pkg"}
    assert after["dsh"]["profile"]["bundles"] == [
        "@deepseek-ai/dsh-base",
        "@deepseek-ai/dsh-web-app",
        "custom-local-pkg",
    ]


@pytest.mark.linux_only
def test_preinstall_plugins_sh_rebuilds_when_modules_yaml_missing(tmp_path):
    """Linux/POSIX 实跑 preinstall-plugins.sh：缺 .modules.yaml 时必走 dsh plugin add，完整时走原地 cp -a 快路径。"""
    dsh_home = tmp_path / "dsh_home"
    web_profile = dsh_home / "profiles" / "web"
    web_profile.mkdir(parents=True)
    plugins_dir = tmp_path / "opt_plugins"
    sample_src = plugins_dir / "dsh-web-sample"
    sample_src.mkdir(parents=True)
    (sample_src / "host.js").write_text("// v2\n", encoding="utf-8")

    # 场景 1：package.json 仍记录依赖，但 node_modules/.modules.yaml 缺失（模拟升级清缓存或残缺卷）
    (web_profile / "package.json").write_text(
        json.dumps({"dependencies": {"dsh-web-sample": f"file:{sample_src}"}}, indent=2),
        encoding="utf-8",
    )
    fake_bin = tmp_path / "fake_bin"
    fake_bin.mkdir()
    dsh_log = tmp_path / "dsh_calls.log"
    dsh_shim = fake_bin / "dsh"
    dsh_shim.write_text(
        f"""#!/bin/sh
echo "$*" >> {json.dumps(str(dsh_log))}
mkdir -p "$DSH_HOME/profiles/web/node_modules/dsh-web-sample"
printf 'storeDir: /tmp/store\\n' > "$DSH_HOME/profiles/web/node_modules/.modules.yaml"
cp -a {json.dumps(str(sample_src))}/. "$DSH_HOME/profiles/web/node_modules/dsh-web-sample/"
exit 0
""",
        encoding="utf-8",
    )
    dsh_shim.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{env.get('PATH', '')}",
            "DSH_HOME": str(dsh_home),
            "DSH_PLUGINS": "dsh-web-sample",
            "DSH_PLUGINS_DIR": str(plugins_dir),
        }
    )
    subprocess.run(
        ["sh", str(REPO_ROOT / "deploy/instance/preinstall-plugins.sh")],
        env=env,
        check=True,
    )
    calls_1 = dsh_log.read_text("utf-8").splitlines()
    assert len(calls_1) == 1
    assert calls_1[0].startswith("plugin --profile web add -w file://")
    assert (web_profile / "node_modules" / ".modules.yaml").is_file()

    # 场景 2：pnpm node_modules 与 .modules.yaml 均完整就绪时，走原地同步快路径不再重复调用 dsh plugin add
    (sample_src / "host.js").write_text("// v3\n", encoding="utf-8")
    subprocess.run(
        ["sh", str(REPO_ROOT / "deploy/instance/preinstall-plugins.sh")],
        env=env,
        check=True,
    )
    calls_2 = dsh_log.read_text("utf-8").splitlines()
    assert calls_2 == calls_1, f"完整 pnpm node_modules 下不应重复调用 dsh plugin add: {calls_2}"
    assert (web_profile / "node_modules" / "dsh-web-sample" / "host.js").read_text("utf-8") == "// v3\n"


def test_document_surface_page_renders_ofd_pdf_without_pdfium_iframe(tmp_path):
    """验证 DocumentSurface 对 .ofd/.pdf/.doc 采用免 PDFium 的逐页 PNG 渲染缓存，兼容 Electron webview 与只读巡检。"""
    import base64

    doc_jsx = (REPO_ROOT / "deploy/instance/ui-kit/src/document.jsx").read_text("utf-8")
    assert "api/dsh-web-library/preview-pages?path=" in doc_jsx
    assert "api/dsh-web-library/preview-page-image?key=" in doc_jsx
    assert 'data-testid="q-doc-pages"' in doc_jsx
    assert "api/dsh-web-library/ofd-preview-pdf?path=" not in doc_jsx

    ws = tmp_path / "ws"
    ws.mkdir()
    sample_ofd = ws / "国网重庆电力正式通报.ofd"
    sample_ofd.write_bytes(b"PK\x03\x04fake-ofd-bytes")
    fake_png = base64.b64encode(b"\x89PNG\r\n\x1a\nfake-page-png").decode("ascii")

    host_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").resolve()
    script = f"""
import http from 'node:http';
import assert from 'node:assert/strict';

const srv = http.createServer((req, res) => {{
  let raw = '';
  req.on('data', (c) => {{ raw += c; }});
  req.on('end', () => {{
    const body = JSON.parse(raw || '{{}}');
    assert.equal(body.target_format, 'png_pages');
    res.writeHead(200, {{ 'content-type': 'application/json' }});
    res.end(JSON.stringify({{
      ok: true,
      page_count: 1,
      pages: [{{ page: 1, width: 1240, height: 1754, content_base64: {json.dumps(fake_png)} }}],
    }}));
  }});
}});

await new Promise((r) => srv.listen(0, '127.0.0.1', r));
const port = srv.address().port;
process.env.DSH_OPEN_API_URL = `http://127.0.0.1:${{port}}`;

const mod = await import({json.dumps(host_js.as_uri())});
const first = await mod.renderDocumentPreviewPages({json.dumps(str(ws))}, '国网重庆电力正式通报.ofd');
assert.equal(first.cached, false);
assert.equal(first.pageCount, 1);
assert.match(first.cacheKey, /^[0-9a-f]{{24}}$/);

const second = await mod.renderDocumentPreviewPages({json.dumps(str(ws))}, '国网重庆电力正式通报.ofd');
assert.equal(second.cached, true);
assert.equal(second.cacheKey, first.cacheKey);

const pngPath = mod.resolveCachedPreviewPagePng({json.dumps(str(ws))}, first.cacheKey, '1');
assert.ok(pngPath.endsWith('page-0001.png'));
assert.throws(() => mod.resolveCachedPreviewPagePng({json.dumps(str(ws))}, '../escape', '1'));
srv.close();
"""
    env = {
        **os.environ,
        "HTTP_PROXY": "",
        "HTTPS_PROXY": "",
        "http_proxy": "",
        "https_proxy": "",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    }
    res = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Node test failed: {res.stderr}\n{res.stdout}"


@pytest.mark.linux_only
def test_golden_profile_cross_device_clone_and_corrupted_skeleton_self_heal(tmp_path):
    """回归 2526339 跨挂载点 cp -al EXDEV 嵌套 golden-profile 缺陷与存量坏卷启动自愈。"""
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    assert 'cp -al "$_GOLDEN_DIR/." "$DSH_HOME/profiles/web/"' in start_sh
    assert 'cp -a "$_GOLDEN_DIR/." "$DSH_HOME/profiles/web/"' in start_sh
    assert 'cp -a "$_GOLDEN_DIR" "$DSH_HOME/profiles/web"' not in start_sh

    fulfill_sh = (REPO_ROOT / "deploy/instance/fulfill-plugins.sh").read_text("utf-8")
    assert 'cp -a "$GOLDEN_DIR/." "$DSH_HOME/profiles/web/"' in fulfill_sh
    assert 'cp -a "$GOLDEN_DIR" "$DSH_HOME/profiles/web"' not in fulfill_sh
    assert "IFS=$'\\t'" not in fulfill_sh

    golden_dir = tmp_path / "golden-profile"
    sys_pkgs = [
        "dsh-web-nav",
        "dsh-web-library",
        "dsh-web-market",
        "dsh-web-browser-sidebar",
        "dsh-web-entry-menu",
        "dsh-web-default-model",
    ]
    (golden_dir / "node_modules").mkdir(parents=True)
    (golden_dir / "node_modules" / ".modules.yaml").write_text(
        "storeDir: /opt/dsh-web/pnpm-store/v3\n", encoding="utf-8"
    )
    for sp in sys_pkgs:
        pdir = golden_dir / "node_modules" / sp
        pdir.mkdir(parents=True)
        (pdir / "package.json").write_text(json.dumps({"name": sp, "version": "0.1.0"}), encoding="utf-8")
    (golden_dir / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-profile-web",
                "dependencies": {sp: f"file:/opt/dsh-plugins/{sp}/" for sp in sys_pkgs},
                "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app", *sys_pkgs]}},
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    dsh_home = tmp_path / "user_vol"
    corrupted_web = dsh_home / "profiles" / "web"
    # 模拟 2526339 跨卷 cp -al 失败残留嵌套 golden-profile 且仅剩业务应用 dsh-web-supervision 的坏卷
    (corrupted_web / "golden-profile").mkdir(parents=True)
    (corrupted_web / "node_modules").mkdir(parents=True)
    (corrupted_web / "node_modules" / ".modules.yaml").write_text("storeDir: /tmp\n", encoding="utf-8")
    (corrupted_web / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-profile-web",
                "dependencies": {"dsh-web-supervision": "2.2.0"},
                "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base", "dsh-web-supervision"]}},
            }
        ),
        encoding="utf-8",
    )

    fn_start = start_sh.index("_clone_golden_profile() {")
    fn_end = start_sh.index("_NEED_GOLDEN_CLONE=0")
    extracted_fns = start_sh[fn_start:fn_end]

    harness = f"""#!/bin/bash
set -euo pipefail
_GOLDEN_DIR={json.dumps(str(golden_dir))}
DSH_HOME={json.dumps(str(dsh_home))}
_REQ={json.dumps(" ".join(sys_pkgs))}
{extracted_fns}
if _check_sys_plugins_intact "$_REQ"; then
    echo "UNEXPECTED_OK_ON_CORRUPTED"
    exit 1
fi
rm -rf "$DSH_HOME/profiles/web"
mkdir -p "$DSH_HOME/profiles/web"
cp -a "$_GOLDEN_DIR/." "$DSH_HOME/profiles/web/"
_check_sys_plugins_intact "$_REQ"
test ! -e "$DSH_HOME/profiles/web/golden-profile"
_clone_golden_profile
_check_sys_plugins_intact "$_REQ"
test ! -e "$DSH_HOME/profiles/web/golden-profile"
"""
    proc = subprocess.run(["bash", "-c", harness], capture_output=True, text=True)
    assert proc.returncode == 0, f"Self-heal harness failed: {proc.stderr}\n{proc.stdout}"


@pytest.mark.linux_only
def test_fulfill_plugins_sh_posix_tab_parsing_preserves_t_in_package_names(tmp_path):
    """实跑 /bin/sh fulfill-plugins.sh：验证含字母 t 的包名不被截断。"""
    import http.server
    import socketserver
    import threading

    market_payload = {
        "profile_reset_nonce": "nonce-heal-1",
        "items": [
            {"kind": "plugin", "item": "dsh-web-audit", "title": "项目全过程智能审计", "spec": {"version": "0.7.0"}},
            {"kind": "plugin", "item": "dsh-sgcc-sso-auth", "title": "内网认证", "spec": {"version": "1.0.0"}},
            {"kind": "plugin", "item": "dsh-web-supervision", "title": "重点工作督办", "spec": {"version": "2.2.0"}},
        ],
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = json.dumps(market_payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class ReusableServer(socketserver.TCPServer):
        allow_reuse_address = True

    srv = ReusableServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    try:
        dsh_home = tmp_path / "dsh_home"
        ws_root = tmp_path / "ws"
        dsh_home.mkdir()
        ws_root.mkdir()
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        dsh_log = tmp_path / "dsh.log"
        dsh_shim = fake_bin / "dsh"
        dsh_shim.write_text(
            f"""#!/bin/sh
echo "$*" >> {json.dumps(str(dsh_log))}
exit 0
""",
            encoding="utf-8",
        )
        dsh_shim.chmod(0o755)

        env = {
            **os.environ,
            "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(tmp_path),
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_PLATFORM_URL": f"http://127.0.0.1:{port}",
            "JUPYTERHUB_API_TOKEN": "tok-test",
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "http_proxy": "",
            "https_proxy": "",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
        proc = subprocess.run(
            ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"fulfill-plugins.sh failed: {proc.stderr}\n{proc.stdout}"
        calls = dsh_log.read_text("utf-8").splitlines()
        assert calls == [
            "plugin --profile web add -w dsh-web-audit@0.7.0 dsh-sgcc-sso-auth@1.0.0 dsh-web-supervision@2.2.0"
        ], f"Expected intact package specs (no split on 't'), got: {calls}"
        fulfilled = set((dsh_home / ".market-fulfilled").read_text("utf-8").splitlines())
        assert fulfilled == {"dsh-web-audit", "dsh-sgcc-sso-auth", "dsh-web-supervision"}
    finally:
        srv.shutdown()
        srv.server_close()


def test_univer_unhydrated_session_resolution_4xx_cooldown_and_retired_presets(tmp_path):
    """验证未水合历史 sessionId 回退工作空间解析（消除 400 轮询风暴）、.docx/.xlsx 默认直编与 .pptx 页图预览、已退役数字员工折叠归位、OAuth 并发 state 隔离及 start.sh 零僵尸派生。"""
    import types

    cb = _load_script_module("community_bundles_v4_fix", "deploy/instance/community-bundles.py")

    # 1. 解压真实 dsh-univer-office-0.6.2.tgz 并用 Node 实测未水合 session-... 解析工作空间文件与越界拦截
    u_extract = tmp_path / "univer_v4"
    u_extract.mkdir(parents=True)
    with tarfile.open(REPO_ROOT / "deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz", "r:gz") as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(u_extract, filter="data")
        else:
            tf.extractall(u_extract)
    u_dir = u_extract / "package"
    cb.patch_plugin_jupyterhub_subpath(u_dir, "dsh-univer-office")

    u_host = (u_dir / "lib" / "index.js").read_text("utf-8")
    u_client = (u_dir / "lib" / "client.js").read_text("utf-8")
    assert "__uvf4xxCooldown" in u_client
    assert "rejectedFiles.add(file)" in u_client
    assert "const isPptxDoc = /\\.pptx$/i.test(rawPathStr);" in u_client
    assert "const readOnlyPreview = inspectActive;" in u_client

    ws_root = tmp_path / "工作空间"
    (ws_root / "个人上传与笔记").mkdir(parents=True)
    (ws_root / "公文与汇报成稿专员").mkdir(parents=True)
    (ws_root / ".trash").mkdir(parents=True)
    doc_a = ws_root / "个人上传与笔记" / "渝电小信试运行方案.docx"
    doc_b = ws_root / "公文与汇报成稿专员" / "周度总结.docx"
    doc_trash = ws_root / ".trash" / "已删方案.docx"
    for p in (doc_a, doc_b, doc_trash):
        p.write_bytes(b"PK\x03\x04fake-docx")

    resolve_start = u_host.index("// === DSH Intranet Office Bridge:")
    resolve_end = u_host.index("async function stateRoute(")
    resolve_snippet = u_host[resolve_start:resolve_end]

    uikit_src_dir = (REPO_ROOT / "deploy/instance/ui-kit/src").resolve()
    utils_raw = (uikit_src_dir / "utils.js").read_text("utf-8")
    utils_tmp = tmp_path / "utils_test.mjs"
    utils_tmp.write_text(
        utils_raw.replace(
            "import { useEffect, useRef, useState } from 'react';",
            "const useEffect = () => {}, useRef = () => ({}), useState = () => [];",
        )
        .replace("'./brand.js'", json.dumps((uikit_src_dir / "brand.js").as_uri()))
        .replace("'./generatedStyles.js'", json.dumps((uikit_src_dir / "generatedStyles.js").as_uri()))
        .replace("'./officeBuffer.js'", json.dumps((uikit_src_dir / "officeBuffer.js").as_uri())),
        encoding="utf-8",
    )
    defaults_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/defaults.js").read_text("utf-8")
    defaults_tmp = tmp_path / "defaults_test.mjs"
    defaults_tmp.write_text(
        defaults_src.replace("'@dsh-web/ui'", json.dumps(utils_tmp.as_uri())),
        encoding="utf-8",
    )

    node_test = tmp_path / "verify_univer_and_presets.mjs"
    node_test.write_text(
        f"""
import assert from "node:assert/strict";
import {{ createRequire }} from "node:module";
import path from "node:path";
import fs from "node:fs/promises";
const require = createRequire(import.meta.url);

class UniverError extends Error {{
  constructor(message, code) {{
    super(message);
    this.code = code;
  }}
}}
const SessionId = (s) => s;
const workspacePath = (w) => w;
const scopeCwd = (s) => (typeof s === "string" ? s : s.cwd);
function sessionFileScope(session) {{
  if (!session || !session.header?.cwd) {{
    throw new UniverError("A live session with a workspace is required.", "SESSION_SCOPE_UNAVAILABLE");
  }}
  return session.header.cwd;
}}
async function resolveReadableFile(scope, val) {{
  const root = await fs.realpath(scope);
  const cand = path.isAbsolute(val) ? path.resolve(val) : path.resolve(root, val);
  const real = await fs.realpath(cand).catch(() => {{
    throw new UniverError("path does not exist", "INVALID_FILE_PATH");
  }});
  if (!real.startsWith(root + path.sep)) {{
    throw new UniverError("outside workspace", "SESSION_SCOPE_DENIED");
  }}
  return {{ workspace: root, path: real }};
}}

process.env.DSH_WORKSPACE_DIR = {json.dumps(str(ws_root))};
{resolve_snippet}

// a) 历史未水合会话（sessions.get 返回 undefined）访问工作空间相对路径 -> 200 OK 解析成功
const emptySessions = {{ get: () => undefined }};
const resA = await resolveAuthorizedFile(
  "个人上传与笔记/渝电小信试运行方案.docx",
  "session-48ad6994-6a10-40a7-a479-f1acbf501784",
  emptySessions,
  resolveReadableFile,
  () => undefined,
);
assert.equal(resA.path, await fs.realpath({json.dumps(str(doc_a))}));

// b) 活跃会话 cwd 在子目录，但打开另一子目录的工作空间相对路径 -> 自动回退工作空间根解析成功
const subCwdSessions = {{
  get: () => ({{ header: {{ cwd: {json.dumps(str(ws_root / "公文与汇报成稿专员"))} }} }}),
}};
const resB = await resolveAuthorizedFile(
  "个人上传与笔记/渝电小信试运行方案.docx",
  "session-live-sub",
  subCwdSessions,
  resolveReadableFile,
  () => undefined,
);
assert.equal(resB.path, await fs.realpath({json.dumps(str(doc_a))}));

// c) 越界与回收站路径严格返回 SESSION_SCOPE_DENIED (403)
await assert.rejects(
  () => resolveAuthorizedFile(".trash/已删方案.docx", "session-48ad", emptySessions, resolveReadableFile, () => undefined),
  (err) => err.code === "SESSION_SCOPE_DENIED",
);
await assert.rejects(
  () => resolveAuthorizedFile("../../etc/passwd", "session-48ad", emptySessions, resolveReadableFile, () => undefined),
  (err) => err.code === "SESSION_SCOPE_DENIED" || err.code === "INVALID_FILE_PATH",
);

// d) 已退役数字员工 ID 统一由 @dsh-web/ui 同源折叠为 standard（通用助手），活跃自建与业务应用原生员工原样保留
const {{ DEFAULT_PRESETS }} = await import({json.dumps(defaults_tmp.as_uri())});
const {{ resolveActivePresetMeta, sanitizeServerErrorText }} = await import({json.dumps(utils_tmp.as_uri())});
const activeRoster = [
  ...DEFAULT_PRESETS,
  {{ presetId: "custom-grid-helper", title: "电网台账助手", source: "workshop" }},
  {{ presetId: "audit-specialist", title: "项目审计专员", nativePreset: true, source: "app" }},
];
for (const retired of [
  "doc-publisher",
  "doc-publisher--ptc",
  "intranet-mail",
  "table-reconciler",
  "spreadsheet-analyst",
  "meeting-secretary",
  "slide-designer",
  "browser-operator",
  "preset-platform-guide",
]) {{
  const folded = resolveActivePresetMeta(retired, activeRoster);
  assert.equal(folded.presetId, "standard");
  assert.equal(folded.title, "办公助手");
  const foldedFromRuntimeObj = resolveActivePresetMeta(retired, {{ presets: activeRoster }});
  assert.equal(foldedFromRuntimeObj.presetId, "standard");
  assert.equal(foldedFromRuntimeObj.title, "办公助手");
}}
assert.equal(resolveActivePresetMeta("custom-grid-helper--ptc", activeRoster).presetId, "custom-grid-helper");
assert.equal(resolveActivePresetMeta("audit-specialist", {{ presets: activeRoster }}).title, "项目审计专员");
assert.equal(resolveActivePresetMeta("doc-publisher", null).presetId, "standard");
assert.equal(resolveActivePresetMeta("doc-publisher", null).title, "办公助手");

// e) sanitizeServerErrorText 过滤 HTML 门户错误页，杜绝 <!DOCTYPE html> 进入 UI 横幅
assert.equal(sanitizeServerErrorText("<!DOCTYPE html><html lang='zh-CN'><title>访问提示</title></html>"), "");
assert.equal(sanitizeServerErrorText("服务连接超时，请稍后重试"), "服务连接超时，请稍后重试");
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", str(node_test)],
        env={**os.environ, "HTTP_PROXY": "", "HTTPS_PROXY": ""},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"Node verification failed:\n{proc.stderr}\n{proc.stdout}"

    # 2. 验证 run-standaloneproxy.py 冷加载并发 state Cookie 独立后缀签发（无入站 Cookie 时亦写 extra_state['cookie_name']）
    proxy_mod = _load_script_module("run_standaloneproxy_race_test", "deploy/instance/run-standaloneproxy.py")
    issued_cookies: list[tuple[str, str]] = []

    class _FakeHubAuth:
        state_cookie_name = "jupyterhub-user-dengjunlin-oauth-state"
        cookie_path = "/user/dengjunlin/"
        cookie_options: dict[str, object] = {}

        def set_state_cookie(self, handler, next_url=None):
            return "legacy"

        def generate_state(self, next_url=None, **extra_state):
            return json.dumps({"next_url": next_url or "", **extra_state})

        def _clear_cookie(self, *_args, **_kwargs):
            pass

    def _make_empty_handler():
        return types.SimpleNamespace(
            request=types.SimpleNamespace(cookies={}, headers={}, protocol="https"),
            set_secure_cookie=lambda name, val, **kw: issued_cookies.append((name, val, kw)),
        )

    fake_auth = _FakeHubAuth()
    proxy_mod._install_concurrent_safe_state_cookies(fake_auth)
    empty_handler_a = _make_empty_handler()
    empty_handler_b = _make_empty_handler()
    st_a = fake_auth.set_state_cookie(empty_handler_a, next_url="/user/dengjunlin/")
    st_b = fake_auth.set_state_cookie(empty_handler_b, next_url="/user/dengjunlin/api/ping")
    assert len(issued_cookies) == 2
    name_a, _, kw_a = issued_cookies[0]
    name_b, _, _ = issued_cookies[1]
    assert kw_a.get("httponly") is True and kw_a.get("max_age") == 600 and kw_a.get("secure") is True
    assert name_a.startswith("jupyterhub-user-dengjunlin-oauth-state-")
    assert name_b.startswith("jupyterhub-user-dengjunlin-oauth-state-")
    assert name_a != name_b
    assert json.loads(st_a)["cookie_name"] == name_a
    assert json.loads(st_b)["cookie_name"] == name_b

    # 3. 验证 start.sh 确保 tini PID 1 托管并对后台子进程执行子 shell 双重派生，杜绝 [python3] <defunct>；工作坊界面零（PTC）黑话
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    assert 'exec tini -g -- "$0" "$@"' in start_sh
    assert 'wait "$_pre_pid" 2>/dev/null || true' in start_sh
    subprocess.run(["bash", "-n", str(REPO_ROOT / "deploy/instance/start.sh")], check=True)
    workshop_editor = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/workshop/WorkshopEditorPage.jsx").read_text("utf-8")
    assert "（PTC）" not in workshop_editor and "(PTC)" not in workshop_editor


@pytest.mark.linux_only
def test_fulfill_plugins_sh_reinstalls_same_version_when_tarball_sha256_changes(tmp_path):
    """实跑 /bin/sh fulfill-plugins.sh：同版本 .tgz 重发（tarballSha256 变更或存量老卷未记录摘要）时自动清缓存重装，摘要一致时零开销跳过。"""
    import http.server
    import socketserver
    import threading

    sha_v1 = "1" * 64
    sha_v2 = "2" * 64
    state = {
        "items": [
            {
                "kind": "plugin",
                "item": "dsh-web-demo-app",
                "title": "示例应用",
                "spec": {"version": "0.7.0", "tarballSha256": sha_v1},
            },
            {
                "kind": "plugin",
                "item": "dsh-univer-office",
                "title": "办公组件",
                "spec": {"version": "0.6.2"},
            },
        ]
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = json.dumps({"profile_reset_nonce": "", "items": state["items"]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class ReusableServer(socketserver.TCPServer):
        allow_reuse_address = True

    srv = ReusableServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    try:
        dsh_home = tmp_path / "dsh_home"
        ws_root = tmp_path / "ws"
        web_prof = dsh_home / "profiles" / "web"
        stale_pnpm_dir = web_prof / "node_modules" / ".pnpm" / "dsh-web-demo-app@0.7.0"
        stale_pnpm_dir.mkdir(parents=True)
        (stale_pnpm_dir / "stale.js").write_text("readonly-old", encoding="utf-8")
        ws_root.mkdir()
        (web_prof / "package.json").write_text(
            json.dumps(
                {
                    "name": "dsh-profile-web",
                    "dependencies": {
                        "dsh-web-nav": "file:/opt/dsh-plugins/dsh-web-nav/",
                        "dsh-web-demo-app": "0.7.0",
                        "dsh-univer-office": "0.6.2",
                    },
                    "dsh": {"profile": {"bundles": ["dsh-web-nav", "dsh-web-demo-app", "dsh-univer-office"]}},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (dsh_home / ".market-fulfilled").write_text("dsh-web-demo-app\ndsh-univer-office\n", encoding="utf-8")

        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        dsh_log = tmp_path / "dsh.log"
        dsh_shim = fake_bin / "dsh"
        dsh_shim.write_text(
            f"""#!/bin/sh
echo "$*" >> {json.dumps(str(dsh_log))}
if [ "$1" = "plugin" ] && [ "$4" = "add" ]; then
  python3 -c '
import json, sys
p = sys.argv[1]
d = json.load(open(p, encoding="utf-8"))
deps = d.setdefault("dependencies", {{}})
bundles = d.setdefault("dsh", {{}}).setdefault("profile", {{}}).setdefault("bundles", [])
for sp in sys.argv[2:]:
    at = sp.rfind("@")
    nm, vr = sp[:at], sp[at + 1 :]
    deps[nm] = vr
    if nm not in bundles:
        bundles.append(nm)
open(p, "w", encoding="utf-8").write(json.dumps(d, indent=2))
' "$DSH_HOME/profiles/web/package.json" "$6"
fi
exit 0
""",
            encoding="utf-8",
        )
        dsh_shim.chmod(0o755)

        env = {
            **os.environ,
            "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(tmp_path),
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_PLATFORM_URL": f"http://127.0.0.1:{port}",
            "JUPYTERHUB_API_TOKEN": "tok-test",
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "http_proxy": "",
            "https_proxy": "",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }

        # 1) 存量老卷同版本 0.7.0 但尚无 .market-pkg-digests.json：仅重装含 tarballSha256 的包并清退残留 .pnpm 虚拟存储
        proc1 = subprocess.run(
            ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc1.returncode == 0, proc1.stderr
        assert not stale_pnpm_dir.exists()
        assert dsh_log.read_text("utf-8").splitlines() == [
            "plugin --profile web remove dsh-web-demo-app",
            "plugin --profile web add -w dsh-web-demo-app@0.7.0",
        ]
        digests1 = json.loads((dsh_home / ".market-pkg-digests.json").read_text("utf-8"))
        assert digests1 == {"dsh-web-demo-app": sha_v1}

        # 2) 摘要未变再次启动：0 次 dsh CLI 调用直接跳过
        dsh_log.write_text("", encoding="utf-8")
        proc2 = subprocess.run(
            ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc2.returncode == 0, proc2.stderr
        assert dsh_log.read_text("utf-8").splitlines() == []

        # 3) 同版本 0.7.0 重新发布新制品（sha_v2）：自动卸载旧包重装并更新摘要
        state["items"][0]["spec"]["tarballSha256"] = sha_v2
        proc3 = subprocess.run(
            ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc3.returncode == 0, proc3.stderr
        assert dsh_log.read_text("utf-8").splitlines() == [
            "plugin --profile web remove dsh-web-demo-app",
            "plugin --profile web add -w dsh-web-demo-app@0.7.0",
        ]
        digests3 = json.loads((dsh_home / ".market-pkg-digests.json").read_text("utf-8"))
        assert digests3 == {"dsh-web-demo-app": sha_v2}

        # 4) 全新安装包（have_ver 为空，防 POSIX IFS 折叠空列）：记录「声明履约安装」并写入新包摘要
        sha_new_pkg = "3" * 64
        state["items"].append(
            {
                "kind": "plugin",
                "item": "dsh-web-fresh-app",
                "title": "新装应用",
                "spec": {"version": "1.0.0", "tarballSha256": sha_new_pkg},
            }
        )
        dsh_log.write_text("", encoding="utf-8")
        proc4 = subprocess.run(
            ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc4.returncode == 0, proc4.stderr
        assert "声明履约安装 dsh-web-fresh-app@1.0.0" in proc4.stderr
        digests4 = json.loads((dsh_home / ".market-pkg-digests.json").read_text("utf-8"))
        assert digests4 == {"dsh-web-demo-app": sha_v2, "dsh-web-fresh-app": sha_new_pkg}
    finally:
        srv.shutdown()
        srv.server_close()


def test_frontend_table_cell_alignment_and_zero_flex_on_table_cells():
    """回归门禁：全平台前端表格严禁在 <th>/<td> 上直接挂载 display:flex，表头与单元格对齐类一致，且样式版本已同步更新。"""
    ui_src_dirs = [
        REPO_ROOT / "deploy/instance/ui-kit/src",
        REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src",
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src",
        REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src",
        REPO_ROOT / "deploy/instance/plugins/dsh-web-browser-sidebar/src",
        REPO_ROOT / "deploy/platform/app/ops_ui",
    ]
    inline_cell_flex_re = re.compile(
        r"<(?:th|td)\b[^>]*?(?:style\s*=\s*(?:\"[^\"]*display\s*:\s*(?:inline-)?flex|{{[^}]*display\s*:\s*['\"](?:inline-)?flex))",
        re.IGNORECASE | re.DOTALL,
    )
    css_cell_flex_re = re.compile(
        r"(?:^|[},])\s*(?:\.q-table\s+)?(?:th|td)\s*\{[^}]*display\s*:\s*(?:inline-)?flex",
        re.IGNORECASE | re.MULTILINE,
    )

    for root in ui_src_dirs:
        for fp in sorted(root.rglob("*")):
            if not fp.is_file() or fp.suffix not in {".js", ".jsx", ".css", ".html"}:
                continue
            txt = fp.read_text("utf-8")
            assert not inline_cell_flex_re.search(txt), f"禁止在 <th>/<td> 上直接设置 flex: {fp}"
            if fp.suffix == ".css":
                assert not css_cell_flex_re.search(txt), f"禁止在 CSS th/td 规则上设置 flex: {fp}"

    # 1. @dsh-web/ui 版本号与表格对齐样式令牌门禁
    ui_utils = (REPO_ROOT / "deploy/instance/ui-kit/src/utils.js").read_text("utf-8")
    ver_m = re.search(r"QINGHENG_STYLE_VERSION\s*=\s*'(\d+)'", ui_utils)
    assert ver_m and int(ver_m.group(1)) >= 7

    built_css = (REPO_ROOT / "deploy/instance/ui-kit/dist/qingheng.css").read_text("utf-8")
    ops_qingheng_css = (REPO_ROOT / "deploy/platform/app/ops_ui/qingheng.css").read_text("utf-8")
    assert built_css == ops_qingheng_css
    for required_rule in (
        ".q-table th.q-col-num",
        ".q-table td.q-col-num",
        ".q-table th.q-col-center",
        ".q-table td.q-col-center",
        ".q-table th.q-col-check",
        ".q-table td.q-col-check",
        ".q-table tfoot td",
        '.q-table input[type="checkbox"]',
        '.q-prose table:not(.q-table) th:not([align]):not([style*="text-align"])',
        '.q-tag[data-tone="brand"]',
    ):
        assert required_rule in built_css, f"qingheng.css 缺失关键表格对齐规则: {required_rule}"

    # 2. 工作台内置插件表格、会议纪要状态保持、分屏标签与菜单去重门禁
    doc_table_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/list/DocTable.jsx"
    ).read_text("utf-8")
    assert "key: 'size_bytes'" in doc_table_jsx and "align: 'right'" in doc_table_jsx
    assert "key: 'askFolder'" not in doc_table_jsx and "key: 'subfolder'" not in doc_table_jsx
    assert "key: 'open'" not in doc_table_jsx and "key: 'cite'" not in doc_table_jsx
    lib_page_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx"
    ).read_text("utf-8")
    assert "align: 'right'" in lib_page_jsx
    assert 'testId="library-index-detail-drawer"' in lib_page_jsx
    assert 'testId="lib-maint-more-btn"' in lib_page_jsx
    assert not (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/MeetingMinutesDrawer.jsx"
    ).exists()
    meetings_wb_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/meetings/MeetingWorkbenchPage.jsx"
    ).read_text("utf-8")
    assert "meeting-wb-template-seg" not in meetings_wb_jsx
    assert "STANDARD_MEETING_TEMPLATE_ID" in meetings_wb_jsx
    equip_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/EquipmentBar.jsx"
    ).read_text("utf-8")
    assert "w < 500 ? 'tight' : w < 610 ? 'compact'" in equip_jsx
    assert 'data-testid="composer-model-mode-pill"' in equip_jsx
    assert 'data-testid="composer-model-mode-menu"' in equip_jsx
    assert "快速获取答案与日常办公" in equip_jsx and "擅长复杂推理与深度分析" in equip_jsx
    for tool_tid in (
        "composer-cite-library-btn",
        "composer-browser-toggle-btn",
        "composer-intranet-mail-btn",
        "composer-tools-menu",
    ):
        assert tool_tid in equip_jsx
    for removed_tid in (
        "composer-scene-minutes-btn",
        "more-item-sgcc-sso",
        "more-item-pdf-toolkit",
        "composer-upload-file-btn",
    ):
        assert removed_tid not in equip_jsx
    assert 'data-testid="composer-more-btn"' in equip_jsx
    assert "composer-voice-btn" not in equip_jsx
    assert "dictation-finish-btn" not in equip_jsx
    assert "window.__dshComposerInputBridge" in equip_jsx
    assert "dsh-sgcc-sso-auth-btn" in equip_jsx
    assert "q-equip-divider" not in equip_jsx
    cite_strip_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/ComposerCitationStrip.jsx"
    ).read_text("utf-8")
    assert "if (extraCount === 0) return null;" in cite_strip_jsx
    assert 'data-testid="composer-preset-tools"' not in cite_strip_jsx
    host_cleanup = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js"
    ).read_text("utf-8")
    assert '[data-chat-group-part="response"] table:not(.q-table)' in host_cleanup
    assert "#dsh-sgcc-sso-auth-btn" in host_cleanup
    assert "_heroWorkspaceRow" in host_cleanup and ":not(:empty)" in host_cleanup
    nav_client_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/client.jsx"
    ).read_text("utf-8")
    assert "installInspectModeSsoGuard" in nav_client_jsx and "dsh-sgcc-sso" in nav_client_jsx
    hero_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/hero/HeroPresetGrid.jsx"
    ).read_text("utf-8")
    assert "只读巡检视图 · 成员" in hero_jsx
    assert 'data-testid="composer-integrated-header"' in hero_jsx
    assert 'data-testid="composer-preset-tools"' in hero_jsx
    cat_drawer_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/CatalogItemDrawer.jsx"
    ).read_text("utf-8")
    assert "<details" in cat_drawer_jsx and "查看技能底层执行说明（SKILL.md）" in cat_drawer_jsx
    toolbox_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/ToolboxPage.jsx"
    ).read_text("utf-8")
    assert "activePubRequests" in toolbox_jsx and "<HelpTip" in toolbox_jsx and "toolbox-tab-guide" not in toolbox_jsx
    assert "开放接口手册" in toolbox_jsx and "内网离线软件源" in toolbox_jsx and "扩展包离线自测与脚手架" in toolbox_jsx
    fb_modal = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/FeedbackModal.jsx"
    ).read_text("utf-8")
    assert "description=" not in fb_modal and 'desc="您提交的问题反馈与管理员处理回复将在此处集中展示。"' in fb_modal

    # 2b. 纯底座边界门禁：前端插件与管理台零督办/审计垂直场景硬编码耦合
    for fe_root in (
        REPO_ROOT / "deploy/instance/plugins",
        REPO_ROOT / "deploy/instance/ui-kit/src",
        REPO_ROOT / "deploy/platform/app/ops_ui",
    ):
        for p in fe_root.rglob("*"):
            if not p.is_file() or p.suffix not in {".js", ".jsx", ".mjs", ".css", ".html"}:
                continue
            if "node_modules" in p.parts:
                continue
            txt = p.read_text("utf-8")
            for forbidden_biz in ("supervision", "督办", "项目审计", "数字化审计"):
                assert forbidden_biz not in txt, f"{p} 残留业务耦合字样: {forbidden_biz}"

    # 3. /ops 管理台缓存指纹、暗色粘性列背景同步、Excel 预检、Cherry/Dify 模型接入与关键列对齐门禁
    ops_html = (REPO_ROOT / "deploy/platform/app/ops_ui/index.html").read_text("utf-8")
    assert re.search(r"ops-assets/qingheng\.css\?v=202612(?:0[7-9]|[12][0-9])[a-z]", ops_html)
    assert re.search(r"ops-assets/ops\.css\?v=202612(?:0[7-9]|[12][0-9])[a-z]", ops_html)
    assert re.search(r"ops-assets/core\.js\?v=202612(?:0[7-9]|[12][0-9])[a-z]", ops_html)

    ops_css = (REPO_ROOT / "deploy/platform/app/ops_ui/ops.css").read_text("utf-8")
    assert (
        ".ops-main .q-table td.q-col-actions" in ops_css
        and ".ops-card--subtle .q-table td.q-col-actions" in ops_css
    )
    for retired_sel in (
        "ops-card-pair",
        "ops-split-layout",
        "ops-tree-panel",
        "ops-tree-head",
        "ops-tree-row",
        "ops-tree-toggle",
        "ops-tree-label",
        "ops-tree-count",
    ):
        assert retired_sel not in ops_css, f"ops.css 残留已退役组织树孤立选择器: {retired_sel}"

    ext_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/external.js").read_text("utf-8")
    assert "width:264px;min-width:252px;" in ext_js
    assert '<th class="q-col-actions">节点治理</th>' in ext_js
    assert 'data-testid="ops-native-services-table"' in ext_js
    assert 'data-testid="ops-model-pool-table"' in ext_js
    assert 'id="model-instances-editor"' in ext_js and 'id="svc-instances-editor"' in ext_js
    assert 'data-testid="provider-preset-bar"' not in ext_js
    assert 'data-testid="discovered-models-checklist"' not in ext_js
    assert "data-probe-node=" in ext_js and "data-clone-endpoint=" in ext_js
    assert "打开服务中心（接口手册）" not in ext_js

    models_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/models.js").read_text("utf-8")
    assert 'data-testid="ak-scope-presets"' in models_js
    assert 'data-testid="system-one-jev-card"' in models_js
    assert 'data-testid="decision-pool-node-select"' not in models_js
    assert 'data-orch-tab="slots"' not in models_js
    assert "reasoning_effort" in models_js
    assert 'data-testid="ops-playground-card"' in models_js
    assert "inferThinkingDialect" not in models_js
    assert "dsh-vl" not in models_js
    assert "btn-swap-backup" not in models_js and 'name="backup_pool"' not in models_js

    cat_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/catalog.js").read_text("utf-8")
    assert "needCatalog" in cat_js and "needMirrors" in cat_js
    assert "@deepseek-ai/dsh-agent-preset" not in cat_js

    ov_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/overview.js").read_text("utf-8")
    assert ov_js.count('class="q-col-num"') >= 20

    users_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/users.js").read_text("utf-8")
    assert '<th class="q-col-check">' in users_js and '<td class="q-col-check">' in users_js
    assert 'data-testid="excel-perm-dryrun"' in users_js and "fd.append('dry_run', '1')" in users_js


def test_open_gateway_decision_bind_pool_node_env_and_secret_credentials(monkeypatch):
    """回归门禁：decision 绑定池内轻量模型同时兼容 env 预置模型（走 model-gateway/v1）与控制台带密钥/自定义头模型（服务端无损复制鉴权）。"""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.foundation import ConfigStore
    from app.open_gateway import OpenCapabilityRegistry, _assemble_catalog_snapshot

    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps([{"id": "doubao-seed-2-0-mini", "name": "豆包极速小模型", "upstream": "ep-mini-001"}]),
    )
    monkeypatch.setenv("DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000")
    monkeypatch.delenv("DSH_LLM_GATEWAY_URL", raising=False)

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    cfg = ConfigStore(eng)
    cfg.ensure()
    cfg.set(
        "admin",
        "model_pool",
        json.dumps(
            [
                {
                    "id": "qwen3-mini-ark",
                    "name": "千问3轻量节点",
                    "upstream": "Qwen3-4B-Instruct",
                    "endpoint_url": "http://10.88.12.9:8000/v1",
                    "api_key": "sk-secret-pool-key",
                    "headers": {"X-App-Key": "intranet-secret-hdr"},
                }
            ]
        ),
    )

    reg = OpenCapabilityRegistry(eng)
    reg.ensure()

    # 1. 绑定 env 预置模型（无 endpoint_url -> 自动指向 model-gateway/v1 且 upstream_model = node.id）
    saved_env = reg.upsert_service(
        "admin",
        {"id": "decision", "bind_pool_node": "doubao-seed-2-0-mini", "adapter": "openai_structured"},
    )
    assert saved_env["urls"] == ["http://model-gateway:4000/v1"]
    assert saved_env["upstream_model"] == "doubao-seed-2-0-mini"
    assert saved_env["adapter"] == "openai_structured"
    assert saved_env["health_path"] == "/models"
    assert saved_env["bound_pool_node"] == "doubao-seed-2-0-mini"
    assert saved_env["auth_token"] == ""

    snap = _assemble_catalog_snapshot(
        reg,
        reg.list_definitions(),
        {},
        public_origin="https://dsh.example",
        include_node_details=True,
    )
    dec_snap = next(s for s in snap if s["id"] == "decision")
    assert dec_snap["bound_pool_node"] == "doubao-seed-2-0-mini"

    # 2. 绑定管理台添加的带密钥与自定义 Header 节点 -> 服务端无损复制真实凭据，不丢失密钥
    saved_console = reg.upsert_service(
        "admin",
        {"id": "decision", "bind_pool_node": "qwen3-mini-ark", "adapter": "openai_structured"},
    )
    assert saved_console["urls"] == ["http://10.88.12.9:8000/v1"]
    assert saved_console["upstream_model"] == "Qwen3-4B-Instruct"
    assert saved_console["auth_token"] == "sk-secret-pool-key"
    assert saved_console["headers"] == {"X-App-Key": "intranet-secret-hdr"}
    assert saved_console["bound_pool_node"] == "qwen3-mini-ark"
    assert saved_console["health_path"] == "/models"

    # 3. 切换为外部独立 System-One 服务或清空时自动清除 bound_pool_node
    saved_ext = reg.upsert_service(
        "admin",
        {"id": "decision", "urls": ["http://10.88.99.2:8090"], "adapter": "system_one"},
    )
    assert saved_ext["bound_pool_node"] == ""
    assert saved_ext["adapter"] == "system_one"


def test_native_dsh_speech_parallel_proxy_and_wave3_workbench_convergence(tmp_path, monkeypatch):
    """验证原生 DSH 语音组件复用（dsh-web-speech.mjs + admin-patch.mjs）、inputActions 桥接、
    run-standaloneproxy.py 并行预启动动态 Cookie 注入与动态产品名/UI 收敛契约。"""
    # 1. admin-patch.mjs: 仅在 web 模式插入官方 speech-to-text / api-speech-to-text / ui-voice-input 与 dsh-web-speech
    admin_out = tmp_path / "admin.patch.json"
    headless_out = tmp_path / "headless.patch.json"
    env = {
        **os.environ,
        "DSH_MODEL_BASE_URL": "http://model-gateway:4000/v1",
        "DSH_MODEL_LIST": json.dumps([{"id": "dsh-fast", "name": "极速模型", "contextWindow": 131072}]),
        "ADMIN_PATCH_PATH": str(admin_out),
        "HEADLESS_PATCH_PATH": str(headless_out),
    }
    subprocess.run(["node", str(REPO_ROOT / "deploy/instance/admin-patch.mjs")], env=env, check=True)
    web_patch = json.loads(admin_out.read_text("utf-8"))
    headless_patch = json.loads(headless_out.read_text("utf-8"))
    web_inserts = {
        row["id"]: row
        for item in web_patch
        if isinstance(item, dict) and "insert" in item
        for row in item["insert"]
    }
    headless_insert_ids = {
        row["id"]
        for item in headless_patch
        if isinstance(item, dict) and "insert" in item
        for row in item["insert"]
    }
    assert web_inserts["speech-to-text"] == {
        "id": "speech-to-text",
        "name": "@deepseek-ai/dsh-experimental-speech-to-text",
        "config": {"defaultProvider": "intranet-speech", "language": "auto"},
    }
    assert web_inserts["dsh-web-speech"] == {
        "id": "dsh-web-speech",
        "name": "/opt/dsh-web/dsh-web-speech.mjs",
    }
    assert web_inserts["api-speech-to-text"] == {
        "id": "api-speech-to-text",
        "name": "@deepseek-ai/dsh-experimental-api-speech-to-text",
        "config": {"maxAudioBytes": 16 * 1024 * 1024, "maxDurationSeconds": 180},
    }
    assert web_inserts["ui-voice-input"] == {
        "id": "ui-voice-input",
        "name": "@deepseek-ai/dsh-experimental-client-ui-voice-input",
    }
    assert {"speech-to-text", "dsh-web-speech", "api-speech-to-text", "ui-voice-input"}.isdisjoint(
        headless_insert_ids
    )

    # 2. 真实在 Node 22 执行 dsh-web-speech.mjs：动态产品名、零 preparation、WAV 时长测算与 Fail-Loud 503 提示
    cfg_file = tmp_path / "dsh-platform-config.json"
    cfg_file.write_text(json.dumps({"product_name": "渝电智联"}, ensure_ascii=False), encoding="utf-8")
    speech_mod_url = (REPO_ROOT / "deploy/instance/dsh-web-speech.mjs").as_uri()
    speech_probe = f"""
import * as speechMod from {json.dumps(speech_mod_url)};

const calls = [];
const provider = speechMod.createIntranetSpeechProvider({{
  configPath: {json.dumps(str(cfg_file))},
  fetchImpl: async (url, init) => {{
    const fd = init.body;
    const file = fd.get('file');
    calls.push({{
      url,
      method: init.method,
      hasSignal: Boolean(init.signal),
      fileName: file && file.name,
      fileType: file && file.type,
      fileBytes: file ? (await file.arrayBuffer()).byteLength : 0,
      model: fd.get('model'),
      language: fd.get('language'),
    }});
    if (calls.length === 1) {{
      return new Response(JSON.stringify({{ text: '  迎峰度冬保电方案已定稿  ' }}), {{ status: 200 }});
    }}
    if (calls.length === 2) {{
      return new Response(JSON.stringify({{ code: 'service_unconfigured' }}), {{ status: 503 }});
    }}
    if (calls.length === 3) {{
      return new Response(JSON.stringify({{ detail: 'ASR 引擎正忙（对齐任务运行中），请稍后重试' }}), {{ status: 503 }});
    }}
    return new Response(JSON.stringify({{ detail: '音频采样率不受支持' }}), {{ status: 400 }});
  }},
}});

const pcmSampleBytes = 32000 * 2 + 44; // 2.0s 16kHz mono PCM16 WAV
const wav = new Uint8Array(pcmSampleBytes);
const ac = new AbortController();
const okRes = await provider.transcribe({{ audio: wav, language: 'auto' }}, ac.signal);

let err503 = '';
try {{
  await provider.transcribe({{ audio: wav, language: 'zh' }}, ac.signal);
}} catch (e) {{
  err503 = e.message;
}}

let err503Busy = '';
try {{
  await provider.transcribe({{ audio: wav, language: 'zh' }}, ac.signal);
}} catch (e) {{
  err503Busy = e.message;
}}

let err400 = '';
try {{
  await provider.transcribe({{ audio: wav, language: 'en' }}, ac.signal);
}} catch (e) {{
  err400 = e.message;
}}

let registeredInfo = null;
speechMod.apply({{
  effect(fn) {{ return fn(); }},
  speechToText: {{
    register(p) {{
      registeredInfo = {{ id: p.info.id, hasPrep: 'preparation' in p }};
      return async () => {{}};
    }},
  }},
}});

console.log(JSON.stringify({{
  exportName: speechMod.name,
  inject: speechMod.inject,
  info: provider.info,
  hasPreparation: 'preparation' in provider,
  calls,
  okRes,
  err503,
  err503Busy,
  err400,
  registeredInfo,
}}));
"""
    proc_speech = subprocess.run(
        ["node", "--input-type=module", "-e", speech_probe],
        capture_output=True,
        text=True,
        check=True,
    )
    sp_out = json.loads(proc_speech.stdout.strip().splitlines()[-1])
    assert sp_out["exportName"] == "dsh-web-speech"
    assert sp_out["inject"] == ["speechToText"]
    assert sp_out["info"] == {
        "id": "intranet-speech",
        "name": "渝电智联语音识别",
        "location": "cloud",
        "languages": ["auto", "zh", "en"],
    }
    assert sp_out["hasPreparation"] is False
    assert sp_out["registeredInfo"] == {"id": "intranet-speech", "hasPrep": False}
    assert sp_out["calls"][0] == {
        "url": "http://127.0.0.1:18935/api/open/v1/speech/v1/audio/transcriptions",
        "method": "POST",
        "hasSignal": True,
        "fileName": "speech.wav",
        "fileType": "audio/wav",
        "fileBytes": 64044,
        "model": "whisper-1",
        "language": None,
    }
    assert sp_out["calls"][1]["language"] == "zh"
    assert sp_out["calls"][2]["language"] == "zh"
    assert sp_out["calls"][3]["language"] == "en"
    assert sp_out["okRes"]["text"] == "迎峰度冬保电方案已定稿"
    assert abs(sp_out["okRes"]["audioSeconds"] - 2.0) < 1e-6
    assert sp_out["okRes"]["inferenceSeconds"] >= 0
    assert (
        sp_out["err503"]
        == "语音识别服务尚未接入，请联系管理员在「运营管理台 → 服务与模型 → HTTP 服务与基础引擎」中配置语音识别算力节点"
    )
    assert sp_out["err503Busy"] == "ASR 引擎正忙（对齐任务运行中），请稍后重试"
    assert sp_out["err400"] == "音频采样率不受支持"

    # 3. 验证 start.sh 并行预启动 standaloneproxy 与 run-standaloneproxy.py 动态 Cookie 缓存 + 210MB WS + 动态 Manifest
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    dsh_pos = start_sh.index("env -u JUPYTERHUB_API_TOKEN dsh web")
    sp_pos = start_sh.index("python3 /opt/dsh-web/run-standaloneproxy.py")
    tok_wait_pos = start_sh.index('TOKEN_URL=""')
    cookie_write_pos = start_sh.index('mv -f "${_UPSTREAM_COOKIE_FILE}.tmp.$$" "${_UPSTREAM_COOKIE_FILE}"')
    port_wait_pos = start_sh.index("/dev/tcp/127.0.0.1/8889")
    front_exec_pos = start_sh.index("exec env -u JUPYTERHUB_API_TOKEN")
    assert dsh_pos < sp_pos < tok_wait_pos < cookie_write_pos < port_wait_pos < front_exec_pos

    proxy_mod = _load_script_module("run_standaloneproxy_wave3_test", "deploy/instance/run-standaloneproxy.py")
    assert proxy_mod.DEFAULT_WS_MAX_MESSAGE_SIZE == 210 * 1024 * 1024
    cookie_file = tmp_path / ".dsh-upstream-cookie"
    dyn_headers = proxy_mod.DynamicUpstreamHeaders(
        {"Host": "dsh.example", "Origin": "https://dsh.example"},
        cookie_file=cookie_file,
    )
    assert dict(dyn_headers.items()) == {"Host": "dsh.example", "Origin": "https://dsh.example"}
    cookie_file.write_text("dsh_session=tok-abc-123\n", encoding="utf-8")
    assert dyn_headers["Cookie"] == "dsh_session=tok-abc-123"
    assert dict(dyn_headers.items()) == {
        "Host": "dsh.example",
        "Origin": "https://dsh.example",
        "Cookie": "dsh_session=tok-abc-123",
    }
    # 验证首次读到非空 Cookie 后即常驻内存缓存，后续不再重复读盘
    cookie_file.unlink()
    assert dyn_headers.get("Cookie") == "dsh_session=tok-abc-123"

    manifest_obj = proxy_mod._build_manifest_payload(cfg_file)
    assert manifest_obj["name"] == "渝电智联"
    assert manifest_obj["short_name"] == "渝电智联"
    assert manifest_obj["icons"] == [
        {"src": proxy_mod.BRAND_LOGO_DATA_URI, "sizes": "any", "type": "image/svg+xml"}
    ]

    # 4. 验证 Dockerfile、@dsh-web/ui、动态产品名链路与工作台术语收敛
    dockerfile_txt = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    assert "dsh-web-speech.mjs" in dockerfile_txt
    assert "/opt/dsh-web/brand-logo.png" not in dockerfile_txt
    assert "UmFyIRoHAQAzkrXlCgEFBgAFAQGAgACHVkikNgIDC6cABKcApIMCsHlRoYAAARjn" in dockerfile_txt

    ui_utils = (REPO_ROOT / "deploy/instance/ui-kit/src/utils.js").read_text("utf-8")
    ver_m = re.search(r"QINGHENG_STYLE_VERSION = '(\d+)'", ui_utils)
    assert ver_m and int(ver_m.group(1)) >= 12
    assert "window.__dshComposerInputBridge" in ui_utils
    assert "inputActions.setDraft" in ui_utils
    assert "inputActions.insertText" in ui_utils and "inputActions.captureInsertion" in ui_utils
    assert "inputActions.submit" in ui_utils
    assert "document.querySelector('[contenteditable=\"true\"]')" not in ui_utils
    assert "document.querySelector('textarea')" not in ui_utils

    comp_css = (REPO_ROOT / "deploy/instance/ui-kit/src/components.css").read_text("utf-8")
    assert ".q-modal__body {" in comp_css and "white-space: normal;" in comp_css
    assert ".q-confirm-body { white-space: pre-wrap; }" in comp_css
    assert ".q-notice:not(:has(> .q-notice__icon))" in comp_css
    assert "position: static;" in comp_css

    comp_jsx = (REPO_ROOT / "deploy/instance/ui-kit/src/components.jsx").read_text("utf-8")
    assert "spaceBelow < 328" in comp_jsx
    assert ".q-pop, .q-modal-wrap, .q-cmdk-scrim" in comp_jsx
    assert "document.querySelectorAll('.q-drawer')" in comp_jsx

    branding_mjs = (REPO_ROOT / "deploy/instance/dsh-web-branding.mjs").read_text("utf-8")
    assert "window.__DSH_PRODUCT_NAME__||t" in branding_mjs

    identity_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/identity.js").read_text("utf-8")
    assert "'--dsh-product-text'" in identity_js and "document.title = merged.product_name" in identity_js

    brand_name_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/BrandName.jsx").read_text("utf-8")
    assert "<span>运营管理台</span>" in brand_name_jsx and "管理后台" not in brand_name_jsx

    cmdk_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/CommandPalette.jsx").read_text("utf-8")
    assert "打开运营管理台" in cmdk_jsx
    assert "在线编辑 Word/Excel/PPT" not in cmdk_jsx
    assert "scrollIntoView" not in cmdk_jsx and "container.scrollTop +=" in cmdk_jsx
    assert "findNextEnabledIndex" in cmdk_jsx

    tour_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/OnboardingTour.jsx").read_text("utf-8")
    for retired_phrase in ("公文成稿", "表格对账", "合同审校", "在线预览与编辑 Word、Excel、PPT"):
        assert retired_phrase not in tour_jsx
    assert "办公助手" in tour_jsx and "极速 › / 思考 ›" in tour_jsx and "会议纪要" in tour_jsx

    host_cleanup = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js").read_text("utf-8")
    assert "[data-composer-card] [hidden]" in host_cleanup
    assert "z-index: 1100;" in host_cleanup

    lib_picker = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/picker/LibraryPickerModal.js"
    ).read_text("utf-8")
    assert "q-scrim q-scrim--modal" in lib_picker
    assert "ev.preventDefault();" in lib_picker and "ev.stopPropagation();" in lib_picker

    cat_drawer = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/CatalogItemDrawer.jsx"
    ).read_text("utf-8")
    for builtin_slug in (
        "skill-platform-help",
        "skill-sgcc-word",
        "skill-excel-processor",
        "skill-pdf-toolkit",
        "dsh-sgcc-sso-auth",
        "browser",
    ):
        assert builtin_slug in cat_drawer
    assert "mcp-pdf" not in cat_drawer and "mcp-fetch" not in cat_drawer

    ws_editor = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/workshop/WorkshopEditorPage.jsx"
    ).read_text("utf-8")
    assert "能力广场" not in ws_editor and "申请上架至平台工具箱" in ws_editor
    assert "mcpHeaders: draftHeaders" in ws_editor

    mirrors_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/IntranetMirrorsPanel.jsx"
    ).read_text("utf-8")
    assert "应用与能力中心" not in mirrors_jsx
    assert "运营管理台 → 运维与安全 → 离线源与备份" in mirrors_jsx

    toolbox_jsx = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/ToolboxPage.jsx"
    ).read_text("utf-8")
    assert "height: 'calc(100vh - var(--q-top-banner-h, 0px) - 230px)'" in toolbox_jsx
    assert "/api-docs?theme=" in toolbox_jsx

    presets_mjs = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").read_text("utf-8")
    assert "resolveRuntimeProductName" in presets_mjs
    doc_spec_md = (REPO_ROOT / "deploy/instance/templates/official-document-spec.md").read_text("utf-8")
    assert "「办公助手」" in doc_spec_md and "公文拟稿专员" not in doc_spec_md

    # 8. Portal .q-root 幽灵撑高修复（overlay / body:not(.q-root) > .q-root，position: static 不产生层叠上下文陷阱）与工作台滚动隔离护栏
    base_css = (REPO_ROOT / "deploy/instance/ui-kit/src/base.css").read_text("utf-8")
    assert "body:not(.q-root) > .q-root" in base_css and ".q-root--overlay" in base_css
    overlay_rule = base_css.split("body:not(.q-root) > .q-root", 1)[1].split("}", 1)[0]
    assert "position: static;" in overlay_rule and "position: fixed" not in overlay_rule
    assert "q-root--overlay" in comp_jsx and "overlay = false" in comp_jsx
    for overlay_rel in (
        "deploy/instance/plugins/dsh-web-nav/src/WorkbenchTopBanners.jsx",
        "deploy/instance/plugins/dsh-web-nav/src/OnboardingTour.jsx",
        "deploy/instance/plugins/dsh-web-nav/src/CommandPalette.jsx",
        "deploy/instance/plugins/dsh-web-nav/src/FeedbackModal.jsx",
        "deploy/instance/plugins/dsh-web-nav/src/SettingsPanel.jsx",
    ):
        assert "<QinghengRoot overlay>" in (REPO_ROOT / overlay_rel).read_text("utf-8"), overlay_rel
    assert "overflow: hidden !important;" in host_cleanup and "installViewportScrollClamp" in host_cleanup
    assert "overscroll-behavior: contain;" in host_cleanup and "scroll-padding-top: 32px;" in host_cleanup
    assert "container.scrollTop = 0" in cmdk_jsx or "listRef.current.scrollTop = 0" in cmdk_jsx

    # 9. /ops ES 模块单实例 importmap 与防双重 boot 护栏 + admin-patch 原生语音包绝对路径解析
    ops_index_html = (REPO_ROOT / "deploy/platform/app/ops_ui/index.html").read_text("utf-8")
    ops_core_js = (REPO_ROOT / "deploy/platform/app/ops_ui/core.js").read_text("utf-8")
    assert '<script type="importmap">' in ops_index_html and '"./ops-assets/core.js"' in ops_index_html
    assert "window.__dshOpsBooted" in ops_core_js

    fake_nm = tmp_path / "dsh-shipped-nm"
    for vp in (
        "@deepseek-ai/dsh-experimental-speech-to-text",
        "@deepseek-ai/dsh-experimental-api-speech-to-text",
        "@deepseek-ai/dsh-experimental-client-ui-voice-input",
    ):
        entry_f = fake_nm / vp / "lib" / "index.js"
        entry_f.parent.mkdir(parents=True, exist_ok=True)
        entry_f.write_text("export function apply() {}\n", encoding="utf-8")
    subprocess.run(
        ["node", str(REPO_ROOT / "deploy/instance/admin-patch.mjs")],
        env={
            **os.environ,
            "DSH_SHIPPED_NODE_MODULES": str(fake_nm),
            "DSH_MODEL_BASE_URL": "http://model-gateway:4000/v1",
            "DSH_MODEL_LIST": json.dumps(
                [{"id": "dsh-fast", "name": "极速", "contextWindow": 128000}]
            ),
        },
        check=True,
    )
    shipped_patch = json.loads(Path("/tmp/dsh-admin.patch.yml").read_text("utf-8"))
    shipped_inserts = {
        row["id"]: row["name"]
        for item in shipped_patch
        if isinstance(item, dict) and "insert" in item
        for row in item["insert"]
    }
    assert shipped_inserts["speech-to-text"] == str(
        fake_nm / "@deepseek-ai/dsh-experimental-speech-to-text/lib/index.js"
    )
    assert shipped_inserts["api-speech-to-text"] == str(
        fake_nm / "@deepseek-ai/dsh-experimental-api-speech-to-text/lib/index.js"
    )
    assert shipped_inserts["ui-voice-input"] == str(
        fake_nm / "@deepseek-ai/dsh-experimental-client-ui-voice-input/lib/index.js"
    )


def test_intranet_cluster_daily_flows_and_security_hardening(tmp_path: Path, monkeypatch):
    """验证内网跨节点集群、员工日常工作流与网安安评加固契约。"""
    import sys
    import types

    sys.path.insert(0, str(REPO_ROOT / "deploy/platform"))
    from sqlalchemy import create_engine
    from app import catalog as cat_mod
    from app import foundation as fnd_mod
    from app import model_orchestrator as mo_mod
    from app import open_gateway as og_mod

    # 1. /ops 前置路由保存枚举契约 + bound_pool_node 兼容 + 自定义服务转 MCP 保留多节点与 health_path
    models_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/models.js").read_text("utf-8")
    assert "decision_service" not in models_js
    assert "s1Router.provider_mode === 'pool_node' ? 'pool_node' : 'open_service'" in models_js
    assert "syncSubTabHash(activeOrchTab === 'tiers' ? 'orchestration' : `orchestration/${activeOrchTab}`)" in models_js
    assert 'max="300" id="gw-cooldown-inp"' in models_js

    users_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/users.js").read_text("utf-8")
    assert 'max="1440" name="idle_timeout_minutes"' in users_js

    eng = create_engine(f"sqlite:///{tmp_path / 'router.db'}")
    fnd_mod.ConfigStore(eng, ensure_on_init=True)
    tiers = [{"id": "dsh-fast", "name": "极速模式"}, {"id": "dsh-default", "name": "思考模式"}]
    saved_r = mo_mod.save_system_one_router_config(
        eng,
        "admin",
        {"enabled": False, "provider_mode": "open_service", "service_id": "decision"},
        tiers=tiers,
        pool_map={},
    )
    assert saved_r["provider_mode"] == "open_service" and saved_r["enabled"] is False

    reg = og_mod.OpenCapabilityRegistry(eng)
    reg._lookup_model_pool_node = (
        lambda nid: {"id": nid, "upstream": "jev-mini", "endpoint_url": "http://10.10.1.9:8000/v1"}
        if nid == "node-jev"
        else None
    )
    reg.upsert_service("admin", {"id": "decision", "bound_pool_node": "node-jev"})
    dec_def = reg.get_definition("decision")
    assert dec_def is not None and dec_def["bound_pool_node"] == "node-jev" and dec_def["urls"] == ["http://10.10.1.9:8000/v1"]

    reg.upsert_service(
        "admin",
        {
            "id": "ext_api",
            "title": "内网台账服务",
            "urls": ["http://10.10.2.1:9000", "http://10.10.2.2:9000"],
            "health_path": "/api/ping",
            "upstream_mcp_path": "/mcp-ext",
        },
    )
    reg.upsert_service(
        "admin",
        {
            "id": "ext_api",
            "title": "内网台账服务",
            "urls": ["http://10.10.2.1:9000", "http://10.10.2.2:9000"],
            "expose_as_plugin": True,
        },
    )
    ext_def = reg.get_definition("ext_api")
    assert ext_def is not None
    assert ext_def["urls"] == ["http://10.10.2.1:9000", "http://10.10.2.2:9000"]
    assert ext_def["health_path"] == "/api/ping"
    assert ext_def["upstream_mcp_path"] == "/mcp-ext"

    # 2. 下划线服务 ID 联动、数据分析技能 ID、带点号域账号 302 跳转、dsh-vl 清退与打包脚本默认参数
    assert cat_mod._resolve_item_required_services("open-svc-ext_api", {}) == ["ext_api"]
    assert cat_mod._normalize_required_services(["ext_api", "openapi_svc"]) == ["ext_api", "openapi_svc"]

    eq_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/EquipmentBar.jsx").read_text("utf-8")
    defaults_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/defaults.js").read_text("utf-8")
    assert "'skill-excel-diff'" not in eq_jsx
    assert "'skill-excel-processor'" in defaults_js and "'skill-excel-diff'" not in defaults_js
    assert "tier.reasoning_effort" in eq_jsx

    proxy_src = (REPO_ROOT / "deploy/instance/run-standaloneproxy.py").read_text("utf-8")
    assert 'raw_base = self.base_url.rstrip("/")' in proxy_src
    assert 'dict(url=f"{raw_base}/")' in proxy_src

    env_ex = (REPO_ROOT / "deploy/.env.example").read_text("utf-8")
    jhub_cfg = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text("utf-8")
    assert "dsh-vl" not in env_ex and "dsh-vl" not in jhub_cfg
    assert '"DSH_PREWARM_ENABLED": os.environ.get("DSH_PREWARM_ENABLED", "1")' in jhub_cfg

    build_sh = (REPO_ROOT / "deploy/build-offline.sh").read_text("utf-8")
    assert 'ISC_BASE="${ISC_BASE:-http://cas.cq.sgcc.com.cn}"' in build_sh
    build_ps1 = (REPO_ROOT / "deploy/build-offline.ps1").read_text("utf-8")
    assert "Join-Path $StageDeploy 'tls'" in build_ps1

    # 3. 5 节点跨机 guardian Core Docker 路由 + DSH_PREWARM_ENABLED + dsh-web-speech 503 忙时透传
    if "docker" not in sys.modules:
        monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace())
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "test-guardian-tok")
    guardian_mod = _load_script_module("guardian_intranet_test", "deploy/hub/guardian.py")
    assert guardian_mod._is_auto_prewarm_enabled({"DSH_PREWARM_ENABLED": "0", "DSH_PREWARM_AUTO": "1"}) is False
    assert guardian_mod._is_auto_prewarm_enabled({"DSH_PREWARM_ENABLED": "1", "DSH_PREWARM_AUTO": "1"}) is True
    guardian_src = (REPO_ROOT / "deploy/hub/guardian.py").read_text("utf-8")
    for fn_header in ("def _remove_app(", "def _apps_status("):
        seg = guardian_src.split(fn_header, 1)[1][:360]
        assert "= _core_docker_client()" in seg and "= _docker_client()" not in seg

    speech_url = (REPO_ROOT / "deploy/instance/dsh-web-speech.mjs").as_uri()
    proc_sp = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            f"""
import * as sp from {json.dumps(speech_url)};
let n = 0;
const p = sp.createIntranetSpeechProvider({{
  fetchImpl: async () => {{
    n += 1;
    if (n === 1) return new Response(JSON.stringify({{ code: 'service_unconfigured' }}), {{ status: 503 }});
    return new Response(JSON.stringify({{ detail: 'ASR 引擎正忙（对齐任务运行中），请稍后重试' }}), {{ status: 503 }});
  }},
}});
const wav = new Uint8Array(44);
let e1 = '', e2 = '';
try {{ await p.transcribe({{ audio: wav, language: 'zh' }}); }} catch (e) {{ e1 = e.message; }}
try {{ await p.transcribe({{ audio: wav, language: 'zh' }}); }} catch (e) {{ e2 = e.message; }}
console.log(JSON.stringify({{ e1, e2 }}));
""",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    sp_res = json.loads(proc_sp.stdout.strip().splitlines()[-1])
    assert "运营管理台 → 服务与模型 → HTTP 服务与基础引擎" in sp_res["e1"]
    assert sp_res["e2"] == "ASR 引擎正忙（对齐任务运行中），请稍后重试"

    # 4. 网安安评三项加固：端点密钥脱敏、容器 iptables 过滤 deny 黑名单 + -w 锁、automation/verify-inspector 鉴权
    main_src = (REPO_ROOT / "deploy/platform/app/main.py").read_text("utf-8")
    assert '"endpoints": _node_endpoints(m),' not in main_src
    assert '"endpoints": _node_endpoints(m, mask_keys=True),' in main_src
    assert 'AutomationKeyStore.allows_subject(matched_key, target_uname)' in main_src
    assert 'matched_key.get("_rate_limited_reason")' in main_src
    assert "if not inspector and (is_service_caller or is_owner_instance_caller):" in main_src
    assert "_prune_bounded_cache(" in main_src and "max_entries=1024" in main_src

    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    assert 'if str(r.get("rule_type") or "allow").strip().lower() != "allow":' in start_sh
    assert '["iptables", "-w", "5", "-A", "DSH_EGRESS_WL"' in start_sh


def test_dsh_ppt_patch_allows_https_reverse_proxy_and_blocks_cross_origin(tmp_path):
    """dsh-ppt 补丁须剥离公网更新检查并兼容 HTTPS 反向代理（TLS 终结 -> 内部 HTTP），同时保留跨源与协议降级硬拦截。"""
    cb_mod = _load_script_module("community_bundles_ppt_test", "deploy/instance/community-bundles.py")
    pkg_dir = tmp_path / "dsh-ppt"
    lib_dir = pkg_dir / "lib"
    lib_dir.mkdir(parents=True)
    (pkg_dir / "package.json").write_text('{"name":"dsh-ppt"}', encoding="utf-8")
    (lib_dir / "index.js").write_text(
        "import { registerUpdates } from '@stardustlc/dsh-updates';\nregisterUpdates();\n",
        encoding="utf-8",
    )
    (lib_dir / "client.js").write_text(
        "function __stardustUpdatesJoin(host, React, require, participant) { return 1; }\n"
        "function f(){ return React.createElement(__StardustPluginUpdatesFooter, { key: 'plugin-updates', React, name }); }\n",
        encoding="utf-8",
    )
    (lib_dir / "workbench.js").write_text(
        """function fail(status, msg) { return { status, msg }; }
export function originVerdict(request) {
    const site = request.headers.get('sec-fetch-site'), origin = request.headers.get('origin'), desktop = origin === 'dsh-app://app';
    if (site && !['same-origin', 'none'].includes(site) && !desktop)
        return fail(403, '拒绝跨站操作');
    if (origin && !desktop) {
        try {
            const source = new URL(origin), target = new URL(request.url);
            if (!['http:', 'https:'].includes(source.protocol) || source.protocol !== target.protocol || source.host !== (request.headers.get('host') || target.host)) {
                return fail(403, '拒绝跨源操作');
            }
        }
        catch {
            return fail(403, '无效来源');
        }
    }
}
""",
        encoding="utf-8",
    )

    cb_mod.patch_plugin_jupyterhub_subpath(pkg_dir, "dsh-ppt")

    assert "@stardustlc/dsh-updates" not in (lib_dir / "index.js").read_text("utf-8")
    assert "return null; /* intranet-offline */" in (lib_dir / "client.js").read_text("utf-8")

    wb_url = (lib_dir / "workbench.js").as_uri()
    proc = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            f"""
import {{ originVerdict }} from {json.dumps(wb_url)};
const mkReq = (url, hdrs) => ({{ url, headers: new Headers(hdrs) }});
process.env.DSH_PUBLIC_ORIGIN = 'https://dsh.500234.cn';
const r1 = originVerdict(mkReq('http://127.0.0.1:8889/api/dsh-ppt/workbench', {{
  origin: 'https://dsh.500234.cn',
  'sec-fetch-site': 'same-origin',
  host: 'dsh.500234.cn',
  'x-forwarded-proto': 'https',
}}));
const r2 = originVerdict(mkReq('http://127.0.0.1:8889/api/dsh-ppt/workbench', {{
  origin: 'https://dsh.500234.cn',
  'sec-fetch-site': 'same-origin',
  host: '127.0.0.1:8889',
}}));
const r3 = originVerdict(mkReq('http://127.0.0.1:8889/api/dsh-ppt/workbench', {{
  origin: 'http://dsh.500234.cn',
  'sec-fetch-site': 'same-origin',
  host: 'dsh.500234.cn',
}}));
const r4 = originVerdict(mkReq('http://127.0.0.1:8889/api/dsh-ppt/workbench', {{
  origin: 'https://evil.example.com',
  'sec-fetch-site': 'same-origin',
  host: 'dsh.500234.cn',
}}));
const r5 = originVerdict(mkReq('http://127.0.0.1:8889/api/dsh-ppt/workbench', {{
  origin: 'https://dsh.500234.cn',
  'sec-fetch-site': 'cross-site',
  host: 'dsh.500234.cn',
}}));
console.log(JSON.stringify({{ r1: r1 || null, r2: r2 || null, r3, r4, r5 }}));
""",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(proc.stdout.strip().splitlines()[-1])
    assert res["r1"] is None, f"HTTPS proxy with x-forwarded-proto should pass: {res['r1']}"
    assert res["r2"] is None, f"HTTPS proxy with DSH_PUBLIC_ORIGIN should pass: {res['r2']}"
    assert res["r3"]["status"] == 403, f"HTTP downgrade must stay blocked: {res['r3']}"
    assert res["r4"]["status"] == 403, f"Cross-origin host must stay blocked: {res['r4']}"
    assert res["r5"]["status"] == 403, f"Cross-site sec-fetch-site must stay blocked: {res['r5']}"


def test_library_host_declares_cordis_inject_under_strict_ctx_proxy(tmp_path):
    """回归保护：dsh-web-library/host.js 在 Cordis 严格依赖注入 Proxy 下激活不得访问未声明 inject 属性。"""
    host_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").resolve().as_uri()
    ws_dir = tmp_path / "ws"
    dsh_dir = tmp_path / "dsh"
    ws_dir.mkdir()
    dsh_dir.mkdir()
    proc = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            f"""
process.env.DSH_WORKSPACE_ROOT = {json.dumps(str(ws_dir))};
process.env.DSH_HOME = {json.dumps(str(dsh_dir))};
const mod = await import({json.dumps(host_js)});
const declared = new Set([
  ...Object.keys(mod.inject || {{}}),
  'effect', 'inject', 'on', 'dispose',
]);
const routes = [];
const handlers = new Map();
let wrappedDelete = false;
const cleanups = [];
const rawCtx = {{
  connection: {{ fetch: {{ register: (spec) => {{
    routes.push(spec.path || spec);
    if (spec && spec.path && typeof spec.fetch === 'function') handlers.set(spec.path, spec.fetch);
    return () => {{}};
  }} }} }},
  fs: {{ deleteFile: async () => {{}} }},
  effect: (fn) => {{ const c = fn(); if (typeof c === 'function') cleanups.push(c); return () => {{}}; }},
  inject: () => {{}},
}};
const strictCtx = new Proxy(rawCtx, {{
  get(target, prop, receiver) {{
    if (typeof prop === 'string' && !declared.has(prop)) {{
      throw new Error(`cannot get property "${{prop}}" without inject`);
    }}
    return Reflect.get(target, prop, receiver);
  }},
}});
mod.apply(strictCtx);
wrappedDelete = Boolean(rawCtx.fs.__dshWorkspaceTrashWrapped);

const exportFn = handlers.get('/api/dsh-web-library/meetings/export');
const expResp = await exportFn(new Request('http://127.0.0.1/api/dsh-web-library/meetings/export', {{
  method: 'POST',
  headers: {{ 'content-type': 'application/json' }},
  body: JSON.stringify({{
    title: '迎峰度夏通信保障会',
    templateId: 'gbt9704',
    exportFormat: 'both',
    summaryData: {{
      meeting_date: '2026-12-14',
      host: '邓钧霖',
      attendees: '邓钧霖、何闯',
      overview: '部署迎峰度夏信息通信保障工作。',
      topics: [{{ title: '骨干光缆巡检', discussion: '已完成双路由排查', conclusion: '按周复核' }}],
      action_items: [{{ task: '输出巡检台账', owner: '何闯', dept: '信通公司', deadline: '2026-12-20' }}],
    }},
  }}),
}}));
const expJson = await expResp.json();
console.log(JSON.stringify({{
  injectKeys: Object.keys(mod.inject || {{}}),
  routeCount: routes.length,
  wrappedDelete,
  expStatus: expResp.status,
  expOk: expJson.ok,
  docxRel: expJson.docxFile?.relPath || '',
  xlsxRel: expJson.xlsxFile?.relPath || '',
}}));
""",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert "fs" in out["injectKeys"], f"fs must be declared in export const inject: {out}"
    assert out["wrappedDelete"] is True
    assert out["routeCount"] >= 20
    assert out["expStatus"] == 200 and out["expOk"] is True, f"meetings/export failed: {out}"
    assert out["docxRel"].endswith(".docx") and out["xlsxRel"].endswith(".xlsx")







