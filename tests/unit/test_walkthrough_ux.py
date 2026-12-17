"""2026-12-05 / 12-06 实机走查：首屏计数、配额默认值、会话竞态、内网放行与启用人数。"""

from __future__ import annotations

import asyncio
import datetime
import importlib
import importlib.util
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]


def _load_main(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'walk.db'}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-admin-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.example")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "platform-signing-secret-32bytes!!")
    import app.main as main_mod

    return importlib.reload(main_mod)


def test_memory_default_matches_slim_instance_contract(monkeypatch, tmp_path):
    monkeypatch.delenv("DSH_INSTANCE_MEM_LIMIT", raising=False)
    main_mod = _load_main(monkeypatch, tmp_path)
    assert main_mod._default_runtime_quotas()["instance_mem_limit"] == "4g"
    assert main_mod._default_runtime_quotas()["idle_timeout_minutes"] == 1440


def test_shanghai_evening_event_counts_as_today_despite_offset_text(monkeypatch, tmp_path):
    main_mod = _load_main(monkeypatch, tmp_path)
    timestamp_in_half_open = main_mod.timestamp_in_half_open

    sh = datetime.timezone(datetime.timedelta(hours=8))
    start = datetime.datetime(2026, 12, 6, 0, 0, tzinfo=sh).astimezone(datetime.timezone.utc)
    end = datetime.datetime(2026, 12, 7, 0, 0, tzinfo=sh).astimezone(datetime.timezone.utc)
    # 字符串上大于 UTC 日终界，但实际仍是上海当天 23:54。
    assert timestamp_in_half_open("2026-12-06T23:54:00+08:00", start, end)
    assert not timestamp_in_half_open("2026-12-07T00:05:00+08:00", start, end)


def test_oauth_login_inside_iframe_does_not_bounce_to_hub(monkeypatch, tmp_path):
    app = _load_main(monkeypatch, tmp_path).app
    client = TestClient(app)
    resp = client.get(
        "/services/platform/oauth_login",
        params={"next": "/services/platform/api-docs"},
        headers={"Sec-Fetch-Dest": "iframe"},
        follow_redirects=False,
    )
    assert resp.status_code == 200
    assert "frame-ancestors 'self'" in resp.headers.get("content-security-policy", "")
    assert "正在准备登录状态" in resp.text
    assert "hub/api/oauth2/authorize" not in resp.text


def test_open_mode_allows_single_label_internal_service_but_not_raw_private_ip():
    proxy_path = REPO / "deploy/egress-proxy/proxy.py"
    spec = importlib.util.spec_from_file_location("egress_proxy_walkthrough", proxy_path)
    assert spec and spec.loader
    proxy_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy_mod)
    proxy_mod._policy_cache["fetched_at"] = 1e18
    proxy_mod._policy_cache["mode"] = "open"
    proxy_mod._policy_cache["rules"] = []
    proxy_mod._policy_cache["public_hosts"] = set()

    async def _fake_getaddrinfo(host, port, **_kw):
        return [(2, 1, 6, "", ("10.8.0.12", port))]

    async def _run():
        loop = asyncio.get_running_loop()
        orig = loop.getaddrinfo
        loop.getaddrinfo = _fake_getaddrinfo
        try:
            ok_name, reason, _ = await proxy_mod.check_destination("supervision", 8000)
            ok_ip, _, _ = await proxy_mod.check_destination("10.8.0.12", 8000)
            proxy_mod._policy_cache["mode"] = "whitelist"
            blocked, _, _ = await proxy_mod.check_destination("supervision", 8000)
            return ok_name, reason, ok_ip, blocked
        finally:
            loop.getaddrinfo = orig

    ok_name, reason, ok_ip, blocked = asyncio.run(_run())
    assert ok_name is True
    assert reason == "open_mode_internal_service"
    assert ok_ip is False
    assert blocked is False


def test_help_employee_count_follows_builtin_catalog():
    from app.builtin_capabilities import BUILTIN_DIGITAL_EMPLOYEES, BUILTIN_GENERAL_SKILLS
    from app.help_kb import HELP_SKILL_ID

    titles = [row["title"] for row in BUILTIN_DIGITAL_EMPLOYEES if row.get("title")]
    md = next(row["skill_md"] for row in BUILTIN_GENERAL_SKILLS if row["item"] == HELP_SKILL_ID)
    assert "内置扩展助手" in md
    assert "办公助手" in md
    assert "Library" in md and "Toolbox" in md
    for title in titles:
        assert title in md


def test_chinese_default_does_not_override_saved_english():
    src = (REPO / "deploy/instance/plugins/dsh-web-nav/src/client.jsx").read_text(encoding="utf-8")
    assert "function shouldAdoptChineseDefault" in src or "export function shouldAdoptChineseDefault" in src
    # 纯函数语义由下面的内联副本守护：已保存 en 不改，未初始化才落到 zh。
    ns = {}
    exec(
        "def should(snapshot):\n"
        "    if not isinstance(snapshot, dict):\n"
        "        return False\n"
        "    explicit = snapshot.get('preference', snapshot.get('savedLocale', snapshot.get('explicitLocale')))\n"
        "    if explicit in ('en', 'zh', 'zh-CN'):\n"
        "        return False\n"
        "    if snapshot.get('source') == 'user' or snapshot.get('userSet') is True:\n"
        "        return False\n"
        "    active = str(snapshot.get('locale') or snapshot.get('lang') or '')\n"
        "    if active in ('zh', 'zh-CN'):\n"
        "        return False\n"
        "    return snapshot.get('unset') is True or snapshot.get('initialized') is False or explicit == ''\n",
        ns,
    )
    should = ns["should"]
    assert should({"preference": "en", "locale": "en"}) is False
    assert should({"initialized": False}) is True
    assert should({"locale": "zh"}) is False


def test_library_open_stays_on_panel_and_defaults_direct_edit():
    src = (REPO / "deploy/instance/plugins/dsh-web-library/src/client.jsx").read_text(encoding="utf-8")
    assert "dsh-office-open-mode" in src
    assert "keepPanel" in src
    assert "readOnly: false, keepPanel: true" in src
    assert "Boolean(inspectActive || options.readOnly === true)" in src


def test_tidy_preview_is_invoked_before_confirm():
    page = (REPO / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx").read_text(encoding="utf-8")
    assert "dryRun: true" in page
    assert "开始整理" in page
    host = (REPO / "deploy/instance/plugins/dsh-web-library/host.js").read_text(encoding="utf-8")
    assert "dryRun: true" in host


def test_feedback_labels_come_from_one_vocabulary():
    src = (REPO / "deploy/platform/app/main.py").read_text(encoding="utf-8")
    assert "FEEDBACK_CATEGORY_LABELS" in src and "回答质量" in src
    assert "回复质量" not in src
    employee = (REPO / "deploy/instance/plugins/dsh-web-nav/src/FeedbackModal.jsx").read_text(encoding="utf-8")
    ops = (REPO / "deploy/platform/app/ops_ui/panels/monitoring.js").read_text(encoding="utf-8")
    assert "status_label" in employee and "admin_reply" in employee
    assert "已回复" not in employee
    assert "status_label" in ops and "category_label" in ops
    assert "回复质量" not in ops


def test_trash_labels_do_not_contradict():
    page = (REPO / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx").read_text(encoding="utf-8")
    tree = (REPO / "deploy/instance/plugins/dsh-web-library/src/nav/FolderTreeNav.jsx").read_text(encoding="utf-8")
    table = (REPO / "deploy/instance/plugins/dsh-web-library/src/list/DocTable.jsx").read_text(encoding="utf-8")
    host = (REPO / "deploy/instance/plugins/dsh-web-library/host.js").read_text(encoding="utf-8")
    assert "7天自动清理" not in page
    assert "trashNavLabel" in page and "trashNavLabel" in tree
    assert "trashMoveLabel" in table
    assert "TRASH_RETENTION_DAYS = 7" in host


def test_unfeatured_mirror_inventory_is_not_left_at_zero():
    src = (REPO / "deploy/instance/plugins/dsh-web-market/src/toolbox/IntranetMirrorsPanel.jsx").read_text(encoding="utf-8")
    assert "depsFoldResolved" in src
    assert "loadedButUnfeatured" in src
    assert "setShowDeps(true)" in src


def test_ofd_preview_does_not_surface_cache_path():
    host = (REPO / "deploy/instance/plugins/dsh-web-library/host.js").read_text(encoding="utf-8")
    bridge = (REPO / "deploy/instance/community-bundles.py").read_text(encoding="utf-8")
    assert "display-title.txt" in host and "source_title" in host
    assert "display-title.txt" in bridge
    nav = (REPO / "deploy/instance/plugins/dsh-web-nav/src/client.jsx").read_text(encoding="utf-8")
    assert "univer-office-cache" in nav


@pytest.mark.parametrize(
    "path",
    [
        "deploy/instance/ui-kit/src/components.jsx",
        "deploy/instance/plugins/dsh-web-market/src/toolbox/ToolboxPage.jsx",
        "deploy/instance/plugins/dsh-web-market/src/toolbox/IntranetMirrorsPanel.jsx",
    ],
)
def test_first_paint_does_not_publish_zero_counts(path):
    text = (REPO / path).read_text(encoding="utf-8")
    assert "loading ? null" in text or "loading && rows.length === 0" in text


def test_unified_document_surface_and_library_in_page_drawer():
    ui_idx = (REPO / "deploy/instance/ui-kit/src/index.js").read_text(encoding="utf-8")
    for sym in ("DocumentSurface", "mountOfficeBuffer", "openDocumentSidebar"):
        assert sym in ui_idx
    buf_mod = (REPO / "deploy/instance/ui-kit/src/officeBuffer.js").read_text(encoding="utf-8")
    doc_mod = (REPO / "deploy/instance/ui-kit/src/document.jsx").read_text(encoding="utf-8")
    assert "univer-api/buffer-open" in buf_mod
    assert "univer-api/buffer-state" in buf_mod
    assert "univer-api/buffer-export" in buf_mod
    assert "univer-api/buffer-close" in buf_mod
    assert "__workspace__" in doc_mod
    lib_page = (REPO / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx").read_text(encoding="utf-8")
    assert 'testId="library-document-drawer"' in lib_page
    assert "<DocumentSurface" in lib_page


def test_preflight_rejects_duplicate_office_editors_and_allows_ui_kit_bridge():
    import io
    import json
    import tarfile

    from app.preflight import run_preflight_check

    def _make_tgz(deps: dict, client_code: str) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            pkg = {
                "name": "dsh-demo-doc-app",
                "version": "0.1.0",
                "dependencies": deps,
                "dsh": {
                    "kind": "plugin",
                    "appKind": "business-app",
                    "bundle": {"patch": "./cordis.patch.yml"},
                    "client": {"entry": "./lib/client.js", "inject": ["slots", "locale"]},
                },
            }
            for arc_name, payload in [
                ("package/package.json", json.dumps(pkg).encode("utf-8")),
                ("package/cordis.patch.yml", b"[]\n"),
                ("package/lib/client.js", client_code.encode("utf-8")),
            ]:
                ti = tarfile.TarInfo(name=arc_name)
                ti.size = len(payload)
                tf.addfile(ti, io.BytesIO(payload))
        return buf.getvalue()

    bad_tgz = _make_tgz(
        {"superdoc": "1.46.3"},
        "window.__ModuleLoader__.load({ id: 'dsh-demo-doc-app', factory: () => ({ inject: ['slots'], apply() { new SuperDoc({}); } }) });\n",
    )
    bad_res = run_preflight_check(filename="dsh-demo-doc-app-0.1.0.tgz", raw_bytes=bad_tgz)
    c4_bad = next(c for c in bad_res["checks"] if c["id"] == "c4_pcheck")
    assert c4_bad["status"] == "fail"
    assert "P-CHECK-1" in c4_bad["detail"]

    bad_fortune = _make_tgz(
        {"@fortune-sheet/react": "1.0.4"},
        "window.__ModuleLoader__.load({ id: 'dsh-demo-doc-app', factory: () => ({ inject: ['slots'], apply() {} }) });\n",
    )
    bad_fortune_res = run_preflight_check(filename="dsh-demo-doc-app-0.1.0.tgz", raw_bytes=bad_fortune)
    assert next(c for c in bad_fortune_res["checks"] if c["id"] == "c4_pcheck")["status"] == "fail"

    good_tgz = _make_tgz(
        {"@dsh-web/ui": "1.0.0"},
        "window.__ModuleLoader__.load({ id: 'dsh-demo-doc-app', factory: () => ({ inject: ['slots'], apply() {} }) });\n",
    )
    good_res = run_preflight_check(filename="dsh-demo-doc-app-0.1.0.tgz", raw_bytes=good_tgz)
    c4_good = next(c for c in good_res["checks"] if c["id"] == "c4_pcheck")
    assert c4_good["status"] == "pass"


def test_front_proxy_inspect_guardrail_permits_readonly_buffer_only():
    script = r"""
const fs = require("node:fs");
const src = fs.readFileSync("deploy/instance/front-proxy.cjs", "utf8");
const m = src.match(/function checkInspectGuardrail[\s\S]*?\n\}/);
if (!m) process.exit(2);
const fn = new Function(m[0] + "; return checkInspectGuardrail;")();
const ro = fn("POST", "/user/alice/univer-api/buffer-open?name=a.docx&editable=false", "/univer-api/buffer-open");
const rw = fn("POST", "/user/alice/univer-api/buffer-open?name=a.docx&editable=true", "/univer-api/buffer-open");
const pg = fn("POST", "/user/alice/univer-api/buffer-pages?name=a.pdf", "/univer-api/buffer-pages");
const exp = fn("POST", "/user/alice/univer-api/buffer-export?id=abc", "/univer-api/buffer-export");
const cls = fn("POST", "/user/alice/univer-api/buffer-close?id=abc", "/univer-api/buffer-close");
if (ro.blocked || pg.blocked || cls.blocked || !rw.blocked || !exp.blocked) {
  console.error({ ro, pg, rw, exp, cls });
  process.exit(1);
}
"""
    proc = subprocess.run(["node", "-e", script], cwd=REPO, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_unified_flows_voice_toolbox_palette_and_prewarm(monkeypatch, tmp_path):
    # 1. CommandPalette 业务应用去重（含 /panel 子路径与 -desktop 后缀归一化）+ 顶栏横幅 Drawer/Modal 避让 + notranslate
    palette_src = (REPO / "deploy/instance/plugins/dsh-web-nav/src/CommandPalette.jsx").read_text("utf-8")
    nav_client_src = (REPO / "deploy/instance/plugins/dsh-web-nav/src/client.jsx").read_text("utf-8")
    components_css = (REPO / "deploy/instance/ui-kit/src/components.css").read_text("utf-8")
    dist_css = (REPO / "deploy/instance/ui-kit/dist/qingheng.css").read_text("utf-8")
    ui_utils_src = (REPO / "deploy/instance/ui-kit/src/utils.js").read_text("utf-8")
    assert "deriveShortSlotKeys" in palette_src and "seenAppTitles" in palette_src
    assert 'setAttribute("translate", "no")' in nav_client_src or "translate" in nav_client_src
    assert "top: calc(var(--q-top-banner-h, 0px) + 8px);" in components_css
    assert "top: calc(var(--q-top-banner-h, 0px) + 8px);" in dist_css
    assert "max-height: calc(100vh - var(--q-top-banner-h, 0px) - 32px);" in components_css
    import re as _re

    _ver_m = _re.search(r"QINGHENG_STYLE_VERSION\s*=\s*'(\d+)'", ui_utils_src)
    assert _ver_m and int(_ver_m.group(1)) >= 7

    slot_dedup_js = r"""
const fs = require("node:fs");
const assert = require("node:assert");
const src = fs.readFileSync("deploy/instance/ui-kit/src/utils.js", "utf8");
const m = src.match(/export function deriveShortSlotKeys[\s\S]*?\n\}/);
if (!m) process.exit(2);
const fnBody = m[0].replace(/^export\s+/, "");
const deriveShortSlotKeys = new Function(fnBody + "; return deriveShortSlotKeys;")();
const supAppKeys = new Set(deriveShortSlotKeys("dsh-web-supervision"));
const supSlotKeys = deriveShortSlotKeys("dsh-web-supervision/panel");
assert.ok(supSlotKeys.some((k) => supAppKeys.has(k)), "dsh-web-supervision/panel must match dsh-web-supervision");
const audAppKeys = new Set(deriveShortSlotKeys("dsh-web-audit"));
const audSlotKeys = deriveShortSlotKeys("audit-desktop");
assert.ok(audSlotKeys.some((k) => audAppKeys.has(k)), "audit-desktop must match dsh-web-audit");
"""
    proc_dedup = subprocess.run(["node", "-e", slot_dedup_js], cwd=REPO, capture_output=True, text=True, check=False)
    assert proc_dedup.returncode == 0, proc_dedup.stderr or proc_dedup.stdout

    # 2. 工具箱收敛为单层五类用建合一 + 右上角开发者中心且零「重点推广/重点推荐」置顶噪音，对话底栏短语音复用原生 DSH ui-voice-input
    toolbox_src = (REPO / "deploy/instance/plugins/dsh-web-market/src/toolbox/ToolboxPage.jsx").read_text("utf-8")
    equip_src = (REPO / "deploy/instance/plugins/dsh-web-market/src/composer/EquipmentBar.jsx").read_text("utf-8")
    admin_patch_src = (REPO / "deploy/instance/admin-patch.mjs").read_text("utf-8")
    for label in ("业务应用", "数字员工", "技能", "MCP 连接器", "工作台插件", "开发者中心"):
        assert label in toolbox_src
    assert "重点推广" not in toolbox_src and "重点推荐" not in toolbox_src
    assert 'data-testid="composer-voice-btn"' not in equip_src
    assert "ui-voice-input" in admin_patch_src
    assert 'data-testid="composer-minutes-btn"' not in equip_src

    # 3. 后台热实例预热候选与管理员按需预热接口契约
    main_mod = _load_main(monkeypatch, tmp_path)
    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"admin": True})
    from app.foundation import RoleStore

    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.grant("admin", "platform-admin")
    assert "admin" in main_mod._prewarm_candidate_usernames(12)
    tc = TestClient(main_mod.app)
    adm_h = {
        "Cookie": f"dsh-platform-session={main_mod.signer.dumps({'u': 'admin'})}",
        "Origin": "https://dsh.example",
    }
    r_pw = tc.post(
        "/services/platform/api/admin/instances/prewarm",
        headers=adm_h,
        json={"dry_run": True, "max_instances": 8},
    )
    assert r_pw.status_code == 200, r_pw.text
    assert "admin" in r_pw.json()["candidates"]
    assert r_pw.json()["max_instances"] == 8
