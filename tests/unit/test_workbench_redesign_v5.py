"""工作台重塑 v5（17 插件精简、4 通用数字员工紧凑下拉与新会话点选、账户级个人记忆 UI、原生定时任务休眠按时唤醒与自动回收、3 卡片青衡启动页与工作步骤默认简洁）单元测试。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import types

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
HUB_DIR = REPO_ROOT / "deploy" / "hub"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from app.schedule_wake import ScheduleWakeStore, compute_schedule_plan  # noqa: E402


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_personal_memory_sqlite_crud_timeline_csrf_and_inspect_guard(tmp_path: Path):
    """验证账户级个人记忆 SQLite 7 表全量 CRUD/跨分类迁移/时间线、共享 CSRF 校验与只读巡检 403 拦截。"""
    nav_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/host.js").as_uri()
    csrf_mod = (REPO_ROOT / "deploy/instance/host-csrf.mjs").as_uri()
    front_proxy = str(REPO_ROOT / "deploy/instance/front-proxy.cjs")
    db_path = tmp_path / "memory.db"
    activity_file = tmp_path / "human-activity.txt"

    node_script = f"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {{ DatabaseSync }} from 'node:sqlite';
import {{
  listMemories,
  createMemory,
  updateMemory,
  deleteMemory,
  listMemoryTimeline,
}} from {json.dumps(nav_host)};
import {{ isCrossSiteWrite }} from {json.dumps(csrf_mod)};

const dbPath = {json.dumps(str(db_path))};

// 1. 未初始化时返回空列表而不报错
const empty = listMemories({{ dbPath }});
assert.equal(empty.ok, true);
assert.equal(empty.db_exists, false);
assert.equal(empty.total, 0);

// 2. 创建跨数字员工共享记忆与带数字员工标签的规则记忆
const c1 = createMemory({{
  category: 'user',
  title: '写作偏好',
  content: '所有汇报材料先给三点结论再展开支撑数据',
  importance: 3,
  keywords: ['汇报', '结论前置'],
}}, {{ dbPath }});
assert.equal(c1.ok, true);
assert.equal(c1.item.category, 'user');
assert.equal(c1.item.importance, 3);
assert.deepEqual(c1.item.keywords, ['汇报', '结论前置']);

const c2 = createMemory({{
  category: 'fact',
  title: '台账口径',
  content: '月度电量对账统一采用含税口径',
  project: '表格与数据助手',
  importance: 2,
  keywords: ['电量', '含税'],
}}, {{ dbPath }});
assert.equal(c2.item.project, '表格与数据助手');

// 3. 搜索、按分类筛选、按数字员工/全局作用域筛选
const allList = listMemories({{ dbPath }});
assert.equal(allList.total, 2);
assert.equal(allList.counts.user, 1);
assert.equal(allList.counts.fact, 1);
assert.deepEqual(allList.projects, ['表格与数据助手']);

const globalOnly = listMemories({{ dbPath, project: 'global' }});
assert.equal(globalOnly.items.length, 1);
assert.equal(globalOnly.items[0].id, c1.item.id);

const filteredQ = listMemories({{ dbPath, q: '含税' }});
assert.equal(filteredQ.items.length, 1);
assert.equal(filteredQ.items[0].id, c2.item.id);

// 4. 同分类修改 + 跨分类迁移（fact -> rules）
const u1 = updateMemory({{
  id: c2.item.id,
  category: 'fact',
  next_category: 'rules',
  title: '对账硬规则',
  content: '月度电量对账统一采用含税口径并核验公式错误',
  project: '表格与数据助手',
  importance: 3,
  keywords: ['电量', '公式核验'],
}}, {{ dbPath }});
assert.equal(u1.ok, true);
assert.equal(u1.item.category, 'rules');
assert.equal(u1.item.importance, 3);

const afterMove = listMemories({{ dbPath }});
assert.equal(afterMove.counts.fact, 0);
assert.equal(afterMove.counts.rules, 1);

// 5. 写入 dream_log 并在记忆时间线中与人工变更一起按时间倒序呈现
const rawDb = new DatabaseSync(dbPath);
rawDb.prepare('INSERT INTO dream_log (run_at, summary, changes, note) VALUES (?, ?, ?, ?)').run(
  Date.now() + 5000,
  'groups=3 stamped=2',
  JSON.stringify({{ groups: 3, stamped: 2 }}),
  '夜间整理完成',
);
rawDb.close();

const tl = listMemoryTimeline({{ dbPath }});
assert.equal(tl.ok, true);
assert.equal(tl.events[0].kind, 'dream');
assert.ok(tl.events[0].summary.includes('3'));
assert.ok(tl.events.some((e) => e.entry_id === c2.item.id));

// 6. 删除记忆
const del = deleteMemory({{ id: c1.item.id, category: 'user' }}, {{ dbPath }});
assert.equal(del.deleted, true);
assert.equal(listMemories({{ dbPath }}).total, 1);

// 7. 共享 CSRF 校验（host-csrf.mjs，基于标准 Fetch Request / Headers）
assert.equal(isCrossSiteWrite(new Request('https://dsh.500234.cn/api/dsh-web-nav/memory', {{ method: 'POST', headers: {{ 'sec-fetch-site': 'cross-site' }} }})), true);
assert.equal(isCrossSiteWrite(new Request('https://dsh.500234.cn/api/dsh-web-nav/memory', {{ method: 'PATCH', headers: {{ origin: 'https://evil.example', host: 'dsh.500234.cn' }} }})), true);
assert.equal(isCrossSiteWrite(new Request('https://dsh.500234.cn/api/dsh-web-nav/memory', {{ method: 'DELETE', headers: {{ 'sec-fetch-site': 'same-origin', origin: 'https://dsh.500234.cn', host: 'dsh.500234.cn' }} }})), false);

console.log('MEMORY_OK');
"""
    res = subprocess.run(["node", "--input-type=module", "-e", node_script], capture_output=True, text=True, check=True)
    assert "MEMORY_OK" in res.stdout

    # 验证 dsh-web-browser-sidebar/host.js 已同源复用共享 host-csrf.mjs（零重复实现）
    browser_host_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-browser-sidebar/host.js").read_text("utf-8")
    assert "host-csrf.mjs" in browser_host_src
    assert "function isCrossSiteWrite" not in browser_host_src

    # 验证 front-proxy.cjs 只读巡检拦截 /api/dsh-web-nav/memory 写操作 + recordHumanActivity 写入人类活动时间
    proxy_script = f"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fp = require({json.dumps(front_proxy)});
const block = fp.checkInspectGuardrail('POST', '/user/alice/api/dsh-web-nav/memory', '/api/dsh-web-nav/memory');
assert.equal(block.blocked, true);
assert.equal(block.reason, 'workspace_write_disabled_in_inspect_mode');
const allowGet = fp.checkInspectGuardrail('GET', '/user/alice/api/dsh-web-nav/memory', '/api/dsh-web-nav/memory');
assert.equal(allowGet.blocked, false);

const ok = fp.recordHumanActivity(200000, {json.dumps(str(activity_file))});
assert.equal(ok, true);
assert.equal(fs.existsSync({json.dumps(str(activity_file))}), true);
assert.ok(fs.readFileSync({json.dumps(str(activity_file))}, 'utf8').trim().includes('1970-01-01T00:03:20.000Z'));
console.log('PROXY_OK');
"""
    res_p = subprocess.run(["node", "-e", proxy_script], capture_output=True, text=True, check=True)
    assert "PROXY_OK" in res_p.stdout


def test_presets_strict_sort_order_and_compact_dropdown_and_new_session_picker(tmp_path: Path):
    """验证 4 位通用数字员工严格排在业务应用与个人自建之前、紧凑下拉无大段描述且 + 新会话弹出全部启用员工选择器。"""
    presets_uri = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").as_uri()
    node_script = f"""
import assert from 'node:assert/strict';
import {{ PresetHotManager }} from {json.dumps(presets_uri)};

const fakeRegistry = {{
  definitions: new Map([['standard', {{ config: {{ plugins: [{{ id: 'persona', name: '@deepseek-ai/dsh-persona', config: {{ prefix: '' }} }}] }} }}]]),
  register() {{ return () => {{}}; }},
}};
const mgr = new PresetHotManager({{ agentPresets: fakeRegistry }}, {json.dumps(str(tmp_path))});
await mgr.sync([
  {{ presetId: 'app-supervision', title: '智能督办专员', source: 'app', appKind: 'business-app', order: 1 }},
  {{ presetId: 'custom-mine', title: '个人助手', source: 'custom', order: 2 }},
  {{ presetId: 'data', title: '表格与数据助手', source: 'builtin', order: 30 }},
  {{ presetId: 'writing', title: '公文与材料助手', source: 'builtin', order: 10 }},
  {{ presetId: 'slides', title: 'PPT 助手', source: 'builtin', order: 20 }},
]);
const ids = mgr.getRoster().map((p) => p.presetId);
assert.deepEqual(ids, ['standard', 'writing', 'slides', 'data', 'app-supervision', 'custom-mine']);
console.log('SORT_OK');
"""
    res = subprocess.run(["node", "--input-type=module", "-e", node_script], capture_output=True, text=True, check=True)
    assert "SORT_OK" in res.stdout

    hero_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/hero/HeroPresetGrid.jsx").read_text("utf-8")
    picker_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/sidebar/NewSessionPicker.jsx").read_text("utf-8")
    market_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/lib/client.js").read_text("utf-8")
    nav_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/client.jsx").read_text("utf-8")
    cmd_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/CommandPalette.jsx").read_text("utf-8")
    cleanup_css = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js").read_text("utf-8")

    market_styles = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/marketStyles.js").read_text("utf-8")
    assert "hero-preset-dropdown" in hero_src
    assert "composer-integrated-header" in hero_src and "切换助手" in hero_src
    assert "q-hero-sep" not in hero_src and "q-hero-sep" not in market_styles
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in market_styles
    assert "q-equip-divider" not in market_styles
    cite_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/ComposerCitationStrip.jsx").read_text("utf-8")
    assert "composer-preset-tools" not in cite_src and "activePresetMeta.title" not in cite_src, "输入框上方能力条不得悬空渲染数字员工标题或重复工具灰签"
    assert "if (extraCount === 0) return null;" in cite_src
    assert "new-session-employee-picker" in picker_src
    assert "new-session-employee-picker" in market_bundle
    assert "transcriptView" in nav_src and "'compact'" in nav_src and "dsh:pref:transcript-view-compact-v2" in nav_src
    assert "for (const [field, nextVal, onDone] of queue)" in nav_src
    bake_src = (REPO_ROOT / "deploy/instance/bake-golden-profile.py").read_text("utf-8")
    assert "transcriptView: compact" in bake_src
    account_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/AccountSection.jsx").read_text("utf-8")
    assert "open-memory-section-btn" not in account_src
    assert not (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/session/HeaderBadge.jsx").exists()
    assert "q-header-preset" not in market_styles and "q-turn-speaker__role" not in market_styles
    turn_speaker_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/session/TurnSpeaker.jsx").read_text("utf-8")
    assert "q-turn-speaker__role" not in turn_speaker_src
    followups_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/session/TurnFollowUps.jsx").read_text("utf-8")
    assert "/api/chat/followups" in followups_src and "turn-followup-suggestions" in followups_src
    assert "turn-followup-suggestions" in market_bundle
    assert "'schedules'" in cmd_src and "定时任务" in nav_src
    assert "[data-meow-dreamed]" in cleanup_css and "[data-meow-memory-anchor]" in cleanup_css
    assert "header[data-window-drag]:has([data-conversation-tabs])" in cleanup_css
    assert "button[data-turn-process]" in cleanup_css and '[data-chat-flow-kind="user"] [data-message-bubble]' in cleanup_css
    assert '[data-nav-group-first="1"]' not in cleanup_css
    assert '[data-nav-group-container="1"]' in cleanup_css and '[data-nav-group="base"]' in cleanup_css
    assert '[data-nav-group="app-shelf"][data-nav-pinned="0"]' in cleanup_css
    assert '[data-nav-pinned-first="1"]::before' in cleanup_css
    assert 'button[class*="_newSession"]' in cleanup_css
    assert '.q-nav-apps-pill' not in cleanup_css and '.q-tb-flyout' in cleanup_css
    assert ".q-tb-flyout {\n  position: fixed;\n  z-index: 1200;" in cleanup_css
    assert ".q-cmdk-scrim {" in cleanup_css and "z-index: 1230;" in cleanup_css
    assert '[data-session-group-mode="employee"] [data-row-key^="session:"]' in cleanup_css

    hot_apps_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/apps/hotAppsManager.jsx").read_text("utf-8")
    assert "matchesPanelIdPrefix" in hot_apps_src
    assert "data-nav-group-container" in hot_apps_src
    assert "data-nav-pinned" in hot_apps_src
    assert "data-sidebar-rail" in hot_apps_src

    uikit_css = (REPO_ROOT / "deploy/instance/ui-kit/src/components.css").read_text("utf-8")
    assert ".q-scrim--modal {\n  z-index: 1249;" in uikit_css
    assert ".q-modal-wrap {\n" in uikit_css and "z-index: 1250;" in uikit_css
    uikit_utils = (REPO_ROOT / "deploy/instance/ui-kit/src/utils.js").read_text("utf-8")
    assert "slotId.startsWith(`${prefix}.`)" in uikit_utils
    assert "raw.replace(/^(@[^/]+\\/[^/]+)\\/.*$/, '$1')" in uikit_utils
    assert "navigateToolbox" in uikit_utils and "isRevokedSidebarPanel" in uikit_utils
    ver_m = re.search(r"QINGHENG_STYLE_VERSION\s*=\s*'(\d+)'", uikit_utils)
    assert ver_m and int(ver_m.group(1)) >= 14, "修改青衡基础弹窗层级后必须递增 QINGHENG_STYLE_VERSION 以覆盖旧版业务应用包样式"


def test_schedule_wake_plan_store_and_activity_snapshot(tmp_path: Path):
    """验证定时任务休眠按时唤醒、运行中防回收保护、任务完成后无人工介入自动关闭、有人交互取消自动关闭及 dsh-web-activity 快照采集。"""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    store = ScheduleWakeStore(engine)
    store.ensure()

    now = datetime(2026, 12, 13, 8, 0, 0, tzinfo=timezone.utc)

    def iso(dt: datetime) -> str:
        return dt.isoformat()

    # 1. alice 休眠中，45 秒后有定时任务 -> 应按时唤醒
    store.upsert_instance_state(
        "alice",
        {
            "pending_count": 1,
            "active_run_count": 0,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(seconds=45)),
            "last_run_completed_at": None,
            "last_human_activity_at": iso(now - timedelta(hours=2)),
        },
    )
    # 2. bob 休眠中，30 分钟后才有任务 -> 暂不唤醒
    store.upsert_instance_state(
        "bob",
        {
            "pending_count": 1,
            "active_run_count": 0,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(minutes=30)),
            "last_run_completed_at": None,
            "last_human_activity_at": iso(now - timedelta(hours=2)),
        },
    )
    # 3. carol 由定时任务唤醒，任务已完成 3 分钟且唤醒后无人交互 -> 应自动关闭
    store.upsert_instance_state(
        "carol",
        {
            "pending_count": 1,
            "active_run_count": 0,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(hours=23)),
            "last_run_completed_at": iso(now - timedelta(seconds=180)),
            "last_human_activity_at": iso(now - timedelta(hours=4)),
        },
    )
    store.mark_woken("carol", now_iso_str=iso(now - timedelta(minutes=5)))

    # 4. dave 由定时任务唤醒，但仍在执行中 -> 必须保护，不得关闭
    store.upsert_instance_state(
        "dave",
        {
            "pending_count": 1,
            "active_run_count": 1,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(hours=23)),
            "last_run_completed_at": None,
            "last_human_activity_at": iso(now - timedelta(hours=4)),
        },
    )
    store.mark_woken("dave", now_iso_str=iso(now - timedelta(minutes=4)))

    # 5. erin 由定时任务唤醒，但唤醒后有真人登录交互 -> mark_woken 标记被自动清除，不得关闭
    store.upsert_instance_state(
        "erin",
        {
            "pending_count": 1,
            "active_run_count": 0,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(hours=23)),
            "last_run_completed_at": iso(now - timedelta(seconds=200)),
            "last_human_activity_at": iso(now - timedelta(hours=4)),
        },
    )
    store.mark_woken("erin", now_iso_str=iso(now - timedelta(minutes=4)))
    store.upsert_instance_state(
        "erin",
        {
            "pending_count": 1,
            "active_run_count": 0,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(hours=23)),
            "last_run_completed_at": iso(now - timedelta(seconds=150)),
            "last_human_activity_at": iso(now - timedelta(seconds=30)),
        },
    )
    assert store.get("erin")["woken_for_schedule_at"] is None

    # 6. frank 由定时任务唤醒且任务完成，但在 keep-alive 名单内 -> 绝不关闭
    store.upsert_instance_state(
        "frank",
        {
            "pending_count": 1,
            "active_run_count": 0,
            "running_agents_count": 0,
            "next_run_at": iso(now + timedelta(hours=23)),
            "last_run_completed_at": iso(now - timedelta(seconds=240)),
            "last_human_activity_at": iso(now - timedelta(hours=4)),
        },
    )
    store.mark_woken("frank", now_iso_str=iso(now - timedelta(minutes=6)))

    plan = compute_schedule_plan(
        store.list_all(),
        running_users={"carol", "dave", "erin", "frank"},
        pending_users=set(),
        keep_alive_users={"frank"},
        allowed_fn=lambda u: u != "banned",
        now_dt=now,
    )
    assert plan["wake_users"] == ["alice"]
    assert plan["stop_users"] == ["carol"]
    assert "dave" in plan["protected_users"]
    assert "carol" not in plan["protected_users"]

    # 验证 dsh-web-activity.mjs 的 collectScheduleSnapshot 解析原生 Cordis schedule 服务
    activity_uri = (REPO_ROOT / "deploy/instance/dsh-web-activity.mjs").as_uri()
    act_script = f"""
import assert from 'node:assert/strict';
import {{ collectScheduleSnapshot }} from {json.dumps(activity_uri)};

const snap = await collectScheduleSnapshot(
  {{
    runtime: {{ executing: new Set(['job-1']) }},
    async catalog() {{
      return [
        {{ id: 'job-1', status: 'active', executionActive: true, scheduledAt: '2026-12-13T09:00:00Z', lastDelivery: {{ deliveredAt: '2026-12-12T09:00:00Z' }} }},
        {{ id: 'job-2', status: 'active', executionActive: false, scheduledAt: '2026-12-13T08:30:00Z', lastDelivery: {{ deliveredAt: '2026-12-13T08:00:00Z' }} }},
        {{ id: 'job-3', status: 'paused', executionActive: false, scheduledAt: '2026-12-13T08:10:00Z' }},
      ];
    }},
  }},
  {{ list() {{ return [{{ status: 'running' }}, {{ status: 'idle' }}]; }} }},
);
assert.equal(snap.pending_count, 2);
assert.equal(snap.active_run_count, 1);
assert.equal(snap.running_agents_count, 1);
assert.equal(snap.next_run_at, '2026-12-13T08:30:00.000Z');
assert.equal(snap.last_run_completed_at, '2026-12-13T08:00:00.000Z');
console.log('SNAP_OK');
"""
    res_a = subprocess.run(["node", "--input-type=module", "-e", act_script], capture_output=True, text=True, check=True)
    assert "SNAP_OK" in res_a.stdout


def test_platform_spawn_profile_and_schedule_routes_and_hub_guardian(tmp_path: Path, monkeypatch):
    """验证平台 spawn-profile、schedule-state/plan/wake-ack、keep-alive 并集接口以及 Hub guardian 定时唤醒回收循环。"""
    import importlib

    db_file = tmp_path / "v5_routes.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-v5")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "v5-secret-key-for-unit-tests-32b!")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    main_mod.catalog_store.ensure()
    main_mod.schedule_wake_store.ensure()
    main_mod.access_store.ensure()
    main_mod.user_status_store.ensure()
    main_mod.audit_store.ensure()
    main_mod._seed_internal_roles()
    main_mod.access_store.set_user_access_batch("admin", ["alice"], True)

    monkeypatch.setattr(
        main_mod,
        "_identify",
        lambda req: (req.headers.get("x-test-user"), req.headers.get("x-test-source")),
    )
    monkeypatch.setattr(main_mod, "_is_instance_account_disabled", lambda _u: False)
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice" else None)
    monkeypatch.setattr(
        main_mod,
        "_user_profile",
        lambda u: {"display_name": "张明", "dept": "数字化部 / AI班组", "position": "专责", "duty": ""},
    )

    tc = TestClient(main_mod.app)
    svc_h = {"Authorization": "token svc-tok-v5"}

    # 1. GET /api/me/spawn-profile（未登录 401，已授权返回完整 3 卡片能力画像）
    assert tc.get("/services/platform/api/me/spawn-profile").status_code == 401
    r_me = tc.get(
        "/services/platform/api/me/spawn-profile",
        headers={"x-test-user": "alice", "x-test-source": "browser"},
    )
    assert r_me.status_code == 200
    body = r_me.json()
    assert body["ok"] is True
    assert body["display_name"] == "张明"
    assert body["org_name"] == "数字化部 / AI班组"
    assert body["role_label"] == "专责"
    assert body["presets"][:1] == ["通用助手"]
    for retired_name in ("公文与材料助手", "PPT 助手", "表格与数据助手"):
        assert retired_name not in body["presets"]
    assert len(body["plugins"]) >= 14

    # 2. GET /api/internal/spawn-profile/{username}（需服务令牌）
    assert tc.get("/services/platform/api/internal/spawn-profile/alice").status_code == 403
    r_int = tc.get("/services/platform/api/internal/spawn-profile/alice", headers=svc_h)
    assert r_int.status_code == 200 and r_int.json()["display_name"] == "张明"

    # 3. 定时任务上报 + 计划计算 + 唤醒/回收回执 + keep-alive 并集保护
    near_due = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
    r_rep = tc.post(
        "/services/platform/api/instance/schedule-state",
        headers={"Authorization": "token inst-alice"},
        json={"pending_count": 1, "active_run_count": 0, "running_agents_count": 0, "next_run_at": near_due},
    )
    assert r_rep.status_code == 200 and r_rep.json()["ok"] is True

    r_plan = tc.get("/services/platform/api/internal/schedule-plan?running=&pending=", headers=svc_h)
    assert r_plan.status_code == 200
    assert "alice" in r_plan.json()["wake_users"]

    r_ka = tc.get("/services/platform/api/internal/keep-alive", headers=svc_h)
    assert r_ka.status_code == 200
    assert "alice" in r_ka.json()["usernames"]

    r_ack_w = tc.post(
        "/services/platform/api/internal/schedule-wake-ack",
        headers=svc_h,
        json={"username": "alice", "action": "woke"},
    )
    assert r_ack_w.status_code == 200
    assert main_mod.schedule_wake_store.get("alice")["woken_for_schedule_at"] is not None

    r_ack_s = tc.post(
        "/services/platform/api/internal/schedule-wake-ack",
        headers=svc_h,
        json={"username": "alice", "action": "stopped"},
    )
    assert r_ack_s.status_code == 200
    assert main_mod.schedule_wake_store.get("alice")["woken_for_schedule_at"] is None

    # 4. Hub guardian._schedule_wake_once 唤醒与回收闭环 + jupyterhub_config 权限与路由契约
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-v5")
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: None))
    guardian = _load_module("guardian_schedule_test", "deploy/hub/guardian.py")

    posted: list[str] = []
    deleted: list[str] = []
    acked: list[tuple[str, str]] = []
    monkeypatch.setattr(guardian, "_list_hub_server_states", lambda: ({"carol"}, set()))
    monkeypatch.setattr(
        guardian,
        "_fetch_schedule_plan",
        lambda _r, _p: {"wake_users": ["alice"], "stop_users": ["carol"], "protected_users": []},
    )
    monkeypatch.setattr(guardian, "_hub_post", lambda path, body=None: posted.append(path) or 202)
    monkeypatch.setattr(guardian, "_hub_delete", lambda path: deleted.append(path) or 204)
    monkeypatch.setattr(guardian, "_ack_schedule_action", lambda u, a: acked.append((u, a)) or True)

    out = guardian._schedule_wake_once()
    assert out == {"ok": True, "woke": ["alice"], "stopped": ["carol"]}
    assert posted == ["/users/alice/server"]
    assert deleted == ["/users/carol/server"]
    assert acked == [("alice", "woke"), ("carol", "stopped")]

    jhub_src = (HUB_DIR / "jupyterhub_config.py").read_text("utf-8")
    assert '"delete:servers"' in jhub_src and '"admin:servers"' in jhub_src
    assert "/dsh-spawn-profile" in jhub_src

    spawn_html = (HUB_DIR / "templates" / "spawn_pending.html").read_text("utf-8")
    assert "/hub/dsh-spawn-profile" in spawn_html
    assert "可用能力" in spawn_html
    assert "实时进度" in spawn_html
    assert "第 1 / 5 步" in spawn_html
    assert "授权并进入工作台" in spawn_html


def test_sidebar_session_folding_3_visible_and_expand_toggle_contracts():
    """验证左侧会话列表在按员工与按时间两种模式下默认仅展示 3 条，超出时展示「···」展开/「收起」切换按钮且使用青衡语义变量。"""
    grouped_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/sidebar/GroupedSessions.jsx"
    ).read_text("utf-8")
    styles_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/marketStyles.js"
    ).read_text("utf-8")
    assert "const DEFAULT_VISIBLE_SESSIONS = 3" in grouped_src
    assert "sidebar-group-more-" in grouped_src
    assert "sidebar-group-less-" in grouped_src
    assert "sidebar-time-more" in grouped_src
    assert "sidebar-time-less" in grouped_src
    assert "data-folded-session" in grouped_src
    assert "resolveActiveSessionId" in grouped_src
    assert ".dsh-emp-group-more" in styles_src
    assert ".dsh-emp-group-more__dots" in styles_src


def test_platform_instance_token_middleware_offloads_hub_lookup_no_event_loop_deadlock(
    tmp_path: Path, monkeypatch
):
    """回归测试：异步路由（如 POST /api/instance/schedule-state）携带实例令牌回查 Hub 时，
    必须通过 asyncio.to_thread 卸载出事件循环，避免 Hub refresh_user 反向回调 platform 时触发 8s 事件循环自死锁；
    同时 /api/idp/* 等仅收服务令牌的路由收到无效令牌时不得触发 Hub 令牌回查。"""
    import asyncio
    import threading
    import httpx

    platform_dir = str(REPO_ROOT / "deploy/platform")
    if platform_dir not in sys.path:
        sys.path.insert(0, platform_dir)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'platform-deadlock.db').as_posix()}")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-deadlock")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "session-secret-deadlock-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:9999/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok-deadlock")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.test.local")

    import app.main as main_mod
    from app.foundation import RoleStore, ServiceStore
    from sqlalchemy import text

    main_mod = importlib.reload(main_mod)
    RoleStore(main_mod.engine).ensure()
    ServiceStore(main_mod.engine).ensure()
    main_mod.schedule_wake_store.ensure()
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_users ("
                "user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, "
                "user_status TEXT DEFAULT '1', bizorg_id TEXT DEFAULT '', "
                "position_name TEXT DEFAULT '', position_code TEXT DEFAULT '', "
                "duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', "
                "base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', "
                "mobile TEXT DEFAULT '', job TEXT DEFAULT '', "
                "is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
    main_mod.access_store.set_policy("admin", mode="all")

    event_loop_tid = None
    lookup_tid = None
    lookup_tokens: list[str] = []
    healthz_inside_lookup = threading.Event()
    lookup_entered = threading.Event()
    allow_lookup_return = threading.Event()

    def _blocking_hub_lookup(tok: str):
        nonlocal lookup_tid
        lookup_tokens.append(tok)
        lookup_tid = threading.get_ident()
        lookup_entered.set()
        # 模拟 Hub refresh_user 阻塞等待 platform 回查；只有事件循环不被阻塞，healthz 才能立即响应并放行
        assert allow_lookup_return.wait(timeout=3.0), "事件循环被 _user_for_token 阻塞导致自死锁"
        return "alice" if tok == "inst-alice-deadlock" else None

    monkeypatch.setattr(main_mod, "_user_for_token", _blocking_hub_lookup)

    async def _run_concurrent():
        nonlocal event_loop_tid
        event_loop_tid = threading.get_ident()
        transport = httpx.ASGITransport(app=main_mod.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
            req_task = asyncio.create_task(
                ac.post(
                    "/services/platform/api/instance/schedule-state",
                    headers={"Authorization": "token inst-alice-deadlock"},
                    json={"pending_count": 1, "active_run_count": 0},
                )
            )
            try:
                # 等待中间件进入线程池中的 _blocking_hub_lookup
                for _ in range(100):
                    if lookup_entered.is_set():
                        break
                    await asyncio.sleep(0.01)
                assert lookup_entered.is_set(), "middleware did not invoke _user_for_token"
                # 在 _blocking_hub_lookup 阻塞期间，同一事件循环必须能即时响应 /healthz 与 /api/idp/user_groups/alice
                r_hz = await ac.get("/healthz")
                assert r_hz.status_code == 200 and r_hz.json()["ok"] is True
                r_ug = await ac.get(
                    "/api/idp/user_groups/alice",
                    headers={"Authorization": "token svc-tok-deadlock"},
                )
                assert r_ug.status_code == 200 and r_ug.json()["platform_allowed"] is True
                # /api/idp/* 收到错误 token 时直接 403，不得触发 Hub 实例令牌回查
                r_ug_bad = await ac.get(
                    "/api/idp/user_groups/alice",
                    headers={"Authorization": "token wrong-svc-tok"},
                )
                assert r_ug_bad.status_code == 403
                healthz_inside_lookup.set()
            finally:
                allow_lookup_return.set()
            r_sched = await req_task
            assert r_sched.status_code == 200 and r_sched.json()["ok"] is True

    asyncio.run(_run_concurrent())
    assert healthz_inside_lookup.is_set()
    assert lookup_tokens == ["inst-alice-deadlock"]
    assert lookup_tid is not None and event_loop_tid is not None
    assert lookup_tid != event_loop_tid, "_user_for_token 必须在工作线程池而非 asyncio 事件循环线程执行"


def test_chat_followups_endpoint_parsing_auth_and_fail_loud():
    """验证 POST /api/chat/followups 浏览器鉴权、<think>/序号清洗、3 条截断与网关故障 502 Fail-Loud。"""
    from fastapi import FastAPI
    from app.catalog import CatalogStore, register_catalog_routes

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    catalog_store = CatalogStore(engine)
    catalog_store.ensure()
    audit_store = types.SimpleNamespace(record=lambda *_a, **_k: None)

    dispatch_mode = {"state": "ok"}

    async def _fake_exact_dispatch(model_id: str, payload: dict, timeout_sec: float = 18.0):
        assert payload.get("reasoning_effort") == "minimal"
        if dispatch_mode["state"] == "fail":
            return 503, {"error": "upstream unavailable"}
        if dispatch_mode["state"] == "bad_json":
            return 200, {"choices": [{"message": {"content": "not json"}}]}
        return 200, {
            "choices": [
                {
                    "message": {
                        "content": (
                            "<think>分析上下文</think>\n"
                            "```json\n"
                            '{"suggestions": ["1. 先帮我做一份年度工作复盘 PPT 大纲", "2、按汇报场景推荐配色与版式", "“把现有 Word 材料转成 10 页演示稿”", "多余第四条"]}\n'
                            "```"
                        )
                    }
                }
            ]
        }

    def _identify(req):
        auth = req.headers.get("X-Test-Auth", "")
        if auth == "browser:alice":
            return "alice", "browser"
        if auth == "instance:alice":
            return "alice", "instance"
        return None, "none"

    app = FastAPI()
    register_catalog_routes(
        app,
        "",
        catalog=catalog_store,
        egress=types.SimpleNamespace(is_url_allowed=lambda *_a: (True, "ok")),
        services=types.SimpleNamespace(verify_token=lambda _t: False, list=lambda: []),
        audit=audit_store,
        identify=_identify,
        roles_of=lambda _u: [],
        exact_llm_dispatch_fn=_fake_exact_dispatch,
    )
    client = TestClient(app)

    # 1. 未登录 401 / 非浏览器来源 403 / 缺少回复内容 400
    assert client.post("/api/chat/followups", json={"assistant_text": "你好"}).status_code == 401
    assert (
        client.post(
            "/api/chat/followups",
            headers={"X-Test-Auth": "instance:alice"},
            json={"assistant_text": "你好，我是助手"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/chat/followups",
            headers={"X-Test-Auth": "browser:alice"},
            json={"assistant_text": "短"},
        ).status_code
        == 400
    )

    # 2. 正常解析 <think> + 代码块 + 序号/引号清洗 + 最多 3 条
    r_ok = client.post(
        "/api/chat/followups",
        headers={"X-Test-Auth": "browser:alice"},
        json={
            "user_text": "你好",
            "assistant_text": "你好！我是 PPT 助手，可以帮您策划汇报结构并生成 16:9 演示文稿。",
            "employee_title": "PPT 助手",
        },
    )
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["ok"] is True
    assert data["suggestions"] == [
        "先帮我做一份年度工作复盘 PPT 大纲",
        "按汇报场景推荐配色与版式",
        "把现有 Word 材料转成 10 页演示稿",
    ]

    # 3. 网关异常或非 JSON 输出严格 502 Fail-Loud（零静默假建议兜底）
    dispatch_mode["state"] = "fail"
    r_fail = client.post(
        "/api/chat/followups",
        headers={"X-Test-Auth": "browser:alice"},
        json={"assistant_text": "你好！我是 PPT 助手，可以帮您制作汇报课件。"},
    )
    assert r_fail.status_code == 502

    dispatch_mode["state"] = "bad_json"
    r_bad = client.post(
        "/api/chat/followups",
        headers={"X-Test-Auth": "browser:alice"},
        json={"assistant_text": "你好！我是 PPT 助手，可以帮您制作汇报课件。"},
    )
    assert r_bad.status_code == 502


def test_univer_compact_card_right_split_sidebar_and_queue_dock_memory_filter(tmp_path: Path):
    """验证 Univer 对话紧凑文件卡 + 右侧分屏宽画布自动展开（禁右上角悬浮小窗）以及 QueueDock [meow-memory-*] 静默过滤。"""
    import importlib.util
    import subprocess
    import tarfile

    spec = importlib.util.spec_from_file_location(
        "community_bundles_mod",
        REPO_ROOT / "deploy/instance/community-bundles.py",
    )
    assert spec and spec.loader
    cb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb)

    vendor_tgz = REPO_ROOT / "deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz"
    assert vendor_tgz.is_file()
    with tarfile.open(vendor_tgz, "r:gz") as tf:
        tf.extractall(tmp_path)
    pkg_dir = tmp_path / "package"
    cb._patch_dsh_univer_office(pkg_dir)

    client_js = (pkg_dir / "lib/client.js").read_text("utf-8")
    subprocess.run(["node", "--check", str(pkg_dir / "lib/client.js")], check=True)
    subprocess.run(["node", "--check", str(pkg_dir / "lib/index.js")], check=True)

    # 1. 对话流默认渲染青衡紧凑文件卡（不默认挂载内联大 iframe）且不暴露 /home/dsh/工作空间 或 .univer 后缀
    assert "univer-compact-review-card" in client_js
    assert "univer-open-right-sidebar-btn" in client_js
    assert "const open = fullscreen;" in client_js
    assert 'rawBase.replace(/\\.univer$/i, "")' in client_js
    assert 'bases.push("/home/dsh/工作空间")' in client_js

    # 2. UniverSessionDock 彻底移除右上角悬浮窗 Portal，运行期统一通过 __uvfOpenInRightSidebar 展开右侧分屏宽画布
    dock_slice = client_js[client_js.index("function UniverSessionDock") : client_js.index("function openWindowOf")]
    assert "createPortal" not in dock_slice
    assert "WorktreeWindow" not in dock_slice
    assert "__uvfOpenInRightSidebar" in dock_slice

    # 3. 右侧分屏 UniverPreviewBody 支持待确认/修改中 worktree 对比审阅、一键合入并编辑，且默认收起 Univer 内部冗余二级侧栏
    assert "univer-worktree-review-bar" in client_js
    assert "univer-worktree-merge-btn" in client_js
    assert '"/univer-api/worktree-action"' in client_js
    assert 'props.surface === "sidebar-right"' in client_js
    assert "自动在右侧分屏打开实时预览" in client_js

    # 4. dsh-web-nav 静默隐藏 QueueDock 中 [meow-memory-reflect] / [meow-memory-dream] 并恢复正常输入框占位语
    cleanup_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js").read_text("utf-8")
    nav_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/lib/client.js").read_text("utf-8")
    lib_bundle = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/lib/client.js").read_text("utf-8")
    _hc_m = re.search(r"HOST_CLEANUP_VER = '(\d+)'", cleanup_src)
    assert _hc_m and int(_hc_m.group(1)) >= 18
    assert "[meow-memory-reflect]" in cleanup_src and "[meow-memory-dream]" in cleanup_src
    assert 'data-dsh-internal-queue="1"' in cleanup_src and 'data-dsh-queue-all-internal="1"' in cleanup_src
    assert "data-dsh-mask-internal-queue" in cleanup_src
    assert "scrubInternalQueueDock" in nav_bundle
    assert "options.sessionId" in lib_bundle

