"""覆盖本轮 5 大能力演进的端到端单元测试：
1. dsh-memory 后台专用记忆逻辑档位（visible_in_chat=False、老库升级自动补种、删除墓碑防复活、多跳回退 dsh-memory->dsh-fast->dsh-default 与成环防死循环）；
2. dsh-prime-memory SQLite l1_records/l1_fts/JSONL 双写、dsh_superseded 软删退场及旧版 .dsh-meow/memory.db 幂等一次迁移；
3. 诊断轨迹导出仅管理员门禁（front-proxy 剥离伪造头 + 401/403 拦截 + host.js isAdminTraceRequest 403 + TraceExportAction useIdentity）及性能与排错体检摘要；
4. 压力门控批量微压缩（低占用/低可回收跳剪护 KV 缓存；达 55% 占用或 >=20,000 字符一次性批量裁剪）；
5. 128K 中文上下文压缩后 contextPressure wire.view 按比例重锚（杜绝 UI 进度条卡在 53%~65%，压缩后立即回落至 ~24%）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"


@pytest.mark.unit
def test_dsh_memory_tier_seed_tombstone_and_multihop_fallback(tmp_path: Path, monkeypatch):
    if str(PLATFORM_DIR) not in sys.path:
        sys.path.insert(0, str(PLATFORM_DIR))
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "test-hub-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.test.local")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "test-secret-0123456789abcdef")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "test-plat-tok")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'platform_main.db'}")
    from sqlalchemy import create_engine
    from app.foundation import ConfigStore
    from app.model_orchestrator import (
        MODEL_TIER_DEFS_KEY,
        MODEL_TIER_SEED_TOMBSTONES_KEY,
        load_dynamic_tier_defs,
    )
    import app.main as main_mod

    engine = create_engine(f"sqlite:///{tmp_path / 'tiers.db'}", future=True)
    cs = ConfigStore(engine)
    cs.ensure()

    # 1. 老库已有仅含 dsh-fast / dsh-default 的 model_tier_defs，未墓碑删除时升级自动补种 dsh-memory（不在对话下拉展示）
    legacy_saved = json.dumps(
        [
            {"id": "dsh-fast", "name": "极速", "enabled": True, "visible_in_chat": True},
            {"id": "dsh-default", "name": "思考", "enabled": True, "visible_in_chat": True},
        ],
        ensure_ascii=False,
    )
    cs.set("admin", MODEL_TIER_DEFS_KEY, legacy_saved)
    cs.set("admin", MODEL_TIER_SEED_TOMBSTONES_KEY, "[]")
    tiers = load_dynamic_tier_defs(
        engine,
        default_seed_tiers=main_mod._DEFAULT_MODEL_TIERS,
        env_tiers_json="",
        default_env_model="dsh-fast",
        pool_map={},
    )
    by_id = {t["id"]: t for t in tiers}
    assert "dsh-memory" in by_id
    assert by_id["dsh-memory"]["visible_in_chat"] is False
    assert by_id["dsh-memory"]["reasoning_effort"] == "none"
    assert by_id["dsh-memory"]["fallbackTier"] == "dsh-fast"

    # 2. 若管理员主动删除过 dsh-memory（写入墓碑），升级/重启后不再复活
    cs.set("admin", MODEL_TIER_SEED_TOMBSTONES_KEY, '["dsh-memory"]')
    tiers_tombstoned = load_dynamic_tier_defs(
        engine,
        default_seed_tiers=main_mod._DEFAULT_MODEL_TIERS,
        env_tiers_json="",
        default_env_model="dsh-fast",
        pool_map={},
    )
    assert "dsh-memory" not in {t["id"] for t in tiers_tombstoned}

    # 3. 多跳回退链路（dsh-memory -> dsh-fast -> dsh-default）+ 成环保护（不死循环）
    defs = [
        {"id": "dsh-memory", "fallbackTier": "dsh-fast", "enabled": True},
        {"id": "dsh-fast", "fallbackTier": "dsh-default", "enabled": True},
        {"id": "dsh-default", "fallbackTier": "dsh-memory", "enabled": True},
    ]
    monkeypatch.setattr(main_mod, "_tier_defs", lambda: defs)
    monkeypatch.setattr(main_mod, "_pool", lambda: {"node-glm": {"id": "node-glm"}})
    monkeypatch.setattr(main_mod, "_primary_model_id", lambda: "dsh-default")

    # 当 dsh-memory 与 dsh-fast 均未绑定节点、仅 dsh-default 绑定时，dsh-memory 两跳命中 dsh-default
    monkeypatch.setattr(main_mod, "_tier_routes", lambda: {"dsh-default": ["node-glm"]})
    routes_2hop, inherited = main_mod._effective_tier_routes()
    assert routes_2hop["dsh-default"] == ["node-glm"]
    assert routes_2hop["dsh-fast"] == ["node-glm"]
    assert routes_2hop["dsh-memory"] == ["node-glm"]
    assert inherited["dsh-memory"] == "dsh-default"

    # 成环且全空时不死循环、安全返回空绑定
    monkeypatch.setattr(main_mod, "_pool", lambda: {})
    monkeypatch.setattr(main_mod, "_tier_routes", lambda: {})
    routes_empty, _ = main_mod._effective_tier_routes()
    assert routes_empty["dsh-memory"] == []


@pytest.mark.unit
def test_prime_memory_legacy_meow_migration_fts_and_soft_retire(tmp_path: Path):
    nav_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/host.js").as_uri()
    legacy_db = tmp_path / "workspace" / ".dsh-meow" / "memory.db"
    target_db = tmp_path / "dsh_home" / "memory" / "memory.db"
    legacy_db.parent.mkdir(parents=True)

    js = f"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {{ DatabaseSync }} from 'node:sqlite';
import {{
  migrateLegacyMeowMemories,
  listMemories,
  listMemoryTimeline,
  createMemory,
  deleteMemory,
  SUPERSEDE_METADATA_KEY,
}} from {json.dumps(nav_host)};

const legacyDbPath = {json.dumps(str(legacy_db))};
const targetDbPath = {json.dumps(str(target_db))};

// 1. 构造旧版 meow-memory 7 表存量数据（含 active 与 archived）
const ldb = new DatabaseSync(legacyDbPath);
ldb.exec(`
  CREATE TABLE user (id TEXT PRIMARY KEY, title TEXT, content TEXT NOT NULL, importance INTEGER, keywords TEXT, status TEXT, source_session TEXT, hit_count INTEGER, created_at INTEGER, updated_at INTEGER, last_accessed_at INTEGER, editHistory_infoFrom TEXT);
  CREATE TABLE rules (id TEXT PRIMARY KEY, title TEXT, content TEXT NOT NULL, importance INTEGER, keywords TEXT, status TEXT, source_session TEXT, hit_count INTEGER, created_at INTEGER, updated_at INTEGER, last_accessed_at INTEGER, editHistory_infoFrom TEXT, project TEXT);
`);
const now = Date.now();
ldb.prepare('INSERT INTO user VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)').run(
  'u1', '汇报风格', '先给结论再给数据支撑', 3, '["汇报","结论"]', 'active', 's-1', 2, now - 5000, now - 4000, null, 'reflect-20260401'
);
ldb.prepare('INSERT INTO rules VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)').run(
  'r1', '公文字体', '正文统一仿宋三号字', 2, '["公文","仿宋"]', 'active', 's-2', 1, now - 3000, now - 2000, null, 'user-create-20260402', '公文与材料助手'
);
ldb.prepare('INSERT INTO rules VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)').run(
  'r_old', '已归档', '不再使用的旧规范', 1, '[]', 'archived', 's-3', 0, now - 9000, now - 9000, null, '', ''
);
ldb.close();

// 2. 执行一次迁移 -> 仅迁入 2 条 active，写 .migrated-from-meow.json 与 JSONL 事实源，且不删除旧库
const m1 = migrateLegacyMeowMemories({{ dbPath: targetDbPath, legacyDbPath }});
assert.equal(m1.migrated, true);
assert.equal(m1.count, 2);
assert.equal(fs.existsSync(legacyDbPath), true);
assert.equal(fs.existsSync(path.join(path.dirname(targetDbPath), '.migrated-from-meow.json')), true);

// 3. 再次调用完全幂等（不会重复插入）
const m2 = migrateLegacyMeowMemories({{ dbPath: targetDbPath, legacyDbPath }});
assert.equal(m2.migrated, false);
assert.equal(m2.reason, 'already_migrated');

const listed = listMemories({{ dbPath: targetDbPath }});
assert.equal(listed.total, 2);
assert.equal(listed.counts.user, 1);
assert.equal(listed.counts.rules, 1);
const migratedUser = listed.items.find((i) => i.title === '汇报风格');
assert.ok(migratedUser && migratedUser.content === '先给结论再给数据支撑' && migratedUser.source_label === '旧记忆自动迁移');

// 3b. 验证 dsh-prime-memory 真实 distill_run（成功 newRecords + 失败 ok:false）时间线解析，且不向普通员工暴露 dsh-memory 内部技术名
const traceDir = path.join(path.dirname(targetDbPath), 'trace');
fs.mkdirSync(traceDir, {{ recursive: true }});
fs.writeFileSync(
  path.join(traceDir, 'trace-2026-12-19.jsonl'),
  [
    JSON.stringify({{ kind: 'distill_run', ts: now + 1000, layer: 'l1', newRecords: 4, byKind: {{ add: 3, update: 1 }}, ok: true }}),
    JSON.stringify({{ kind: 'distill_run', ts: now + 2000, layer: 'l2', newRecords: 0, ok: false, errorKind: 'timeout' }}),
  ].join('\\n') + '\\n',
  'utf8',
);
const tlPrime = listMemoryTimeline({{ dbPath: targetDbPath }});
const dFail = tlPrime.events.find((e) => e.summary.includes('timeout'));
const dOk = tlPrime.events.find((e) => e.summary.includes('新增 4 条'));
assert.ok(dFail && dFail.summary.includes('未完成'));
assert.ok(dOk && dOk.source_label === '后台自动蒸馏');
assert.ok(!dOk.source_label.includes('dsh-memory'));

// 4. 校验 FTS5 索引可检索中文二元组 + 软删（写 dsh_superseded 标记并同步从 l1_fts 摘除）
const created = createMemory({{
  category: 'fact',
  title: '调度指标',
  content: '迎峰度夏最大负荷统计按统调口径计算',
  importance: 3,
  keywords: ['迎峰度夏', '统调'],
}}, {{ dbPath: targetDbPath }});

const tdb = new DatabaseSync(targetDbPath);
const ftsHit = tdb.prepare("SELECT record_id FROM l1_fts WHERE l1_fts MATCH '迎峰'").all();
assert.ok(ftsHit.some((r) => r.record_id === created.item.id), 'FTS5 should match newly created CJK record');
tdb.close();

const delRes = deleteMemory({{ id: created.item.id }}, {{ dbPath: targetDbPath }});
assert.equal(delRes.deleted, true);

const tdb2 = new DatabaseSync(targetDbPath);
const rawRow = tdb2.prepare('SELECT metadata_json FROM l1_records WHERE record_id = ?').get(created.item.id);
assert.ok(rawRow, 'soft delete keeps row in l1_records with dsh_superseded marker');
const parsedMeta = JSON.parse(rawRow.metadata_json);
assert.ok(parsedMeta[SUPERSEDE_METADATA_KEY] && parsedMeta[SUPERSEDE_METADATA_KEY].reason === 'manual');
const ftsAfterDel = tdb2.prepare('SELECT record_id FROM l1_fts WHERE record_id = ?').all(created.item.id);
assert.equal(ftsAfterDel.length, 0, 'soft delete must detach record from l1_fts');
tdb2.close();

// JSONL 事实源与 retire-journal.jsonl 落盘验证
const recFiles = fs.readdirSync(path.join(path.dirname(targetDbPath), 'records')).filter((f) => f.endsWith('.jsonl'));
assert.ok(recFiles.length >= 1);
const retireJournalLines = fs
  .readFileSync(path.join(path.dirname(targetDbPath), 'retire-journal.jsonl'), 'utf8')
  .trim()
  .split('\\n')
  .map((l) => JSON.parse(l));
assert.equal(retireJournalLines.length, 1);
assert.equal(retireJournalLines[0].ev, 'retire');
assert.equal(retireJournalLines[0].id, created.item.id);
assert.equal(retireJournalLines[0].reason, 'manual');
assert.match(retireJournalLines[0].hash, /^[a-f0-9]{{64}}$/);

console.log('PRIME_MIGRATION_AND_RETIRE_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "PRIME_MIGRATION_AND_RETIRE_OK" in proc.stdout


@pytest.mark.unit
def test_admin_only_trace_export_guard_and_perf_health_summary(tmp_path: Path):
    nav_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/host.js").as_uri()
    trace_mod = (REPO_ROOT / "deploy/instance/trace-export.mjs").as_uri()
    front_proxy = str(REPO_ROOT / "deploy/instance/front-proxy.cjs")

    dsh_home = tmp_path / ".dsh"
    sdir = dsh_home / "sessions" / "ws-enc" / "session-perf-001"
    sdir.mkdir(parents=True)
    t0 = 1797600000000
    events = [
        {"type": "session", "id": "session-perf-001", "version": 4, "createdAt": t0, "agentPreset": "standard"},
        {"type": "user/message", "seq": 1, "time": t0 + 100, "data": {"message": {"role": "user", "content": [{"type": "text", "text": "汇总 200 页台账"}]}}},
        {"type": "request/header", "seq": 2, "time": t0 + 120, "data": {}},
        {
            "type": "assistant/message",
            "seq": 3,
            "time": t0 + 35120,
            "data": {
                "model": "dsh-default",
                "finishReason": "tool_calls",
                "durationMs": None,
                "usage": {"inputTokens": 40000, "cachedInputTokens": 4000, "outputTokens": 2000, "reasoningTokens": 1600},
                "message": {"content": [{"type": "tool-call", "id": "tc1", "name": "bash", "arguments": {"command": "python parse.py"}}]},
            },
        },
        {"type": "tool/ptc-dispatch", "seq": 3.5, "time": t0 + 36000, "data": {"name": "http_get", "isError": True, "error": "401 Unauthorized Authorization: Bearer sk-secret-ptc-leak-999999"}},
        {"type": "tool/result", "seq": 4, "time": t0 + 58120, "data": {"durationMs": "", "message": {"toolCallId": "tc1", "toolName": "bash", "content": [{"type": "text", "text": "ok 200 rows"}]}}},
        {"type": "compaction/prune", "seq": 5, "time": t0 + 58200, "data": {"shadowedSeqs": [4], "shadowedTokenCount": 3200}},
        {"type": "request/header", "seq": 6, "time": t0 + 58300, "data": {}},
        {
            "type": "assistant/message",
            "seq": 7,
            "time": t0 + 62300,
            "data": {
                "model": "dsh-default",
                "finishReason": "stop",
                "usage": {"inputTokens": 10000, "cacheReadTokens": 30000, "cacheWriteTokens": 2000, "outputTokens": 500, "reasoningTokens": 300},
                "message": {"content": [{"type": "text", "text": "已完成汇总。"}]},
            },
        },
    ]
    (sdir / "session.v4.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

    # 1. 验证 front-proxy 剥离伪造头 + 仅管理员放行轨迹导出 + 拦截 /dsh-memory 巡检写
    proxy_js = f"""
const assert = require('node:assert/strict');
const fp = require({json.dumps(front_proxy)});

const hdrs = {{ 'X-Dsh-Visitor-Admin': '1', 'x-dsh-visitor-user': 'spoof', 'x-dsh-inspect-mode': '1', host: 'dsh.500234.cn' }};
fp.stripSpoofedVisitorHeaders(hdrs);
assert.equal(hdrs['X-Dsh-Visitor-Admin'], undefined);
assert.equal(hdrs['x-dsh-visitor-user'], undefined);
assert.equal(hdrs['x-dsh-inspect-mode'], undefined);
assert.equal(hdrs.host, 'dsh.500234.cn');

assert.equal(fp.checkTraceExportAccess('/api/dsh-web-nav/session-trace/export', {{ authenticated: false, isAdmin: false }}).status, 401);
assert.equal(fp.checkTraceExportAccess('/api/dsh-web-nav/session-trace/export', {{ authenticated: true, isAdmin: false }}).status, 403);
assert.equal(fp.checkTraceExportAccess('/api/dsh-web-nav/session-trace/export', {{ authenticated: true, isAdmin: true }}).allowed, true);
assert.equal(fp.checkTraceExportAccess('/api/dsh-web-nav/memory', {{ authenticated: true, isAdmin: false }}).allowed, true);

const memGuard = fp.checkInspectGuardrail('POST', '/user/alice/dsh-memory/rpc/add', '/dsh-memory/rpc/add');
assert.equal(memGuard.blocked, true);

// 路径变体（尾斜杠、双斜杠、URL 百分号编码）不得绕过轨迹导出门禁或只读巡检防护
for (const variant of [
  '/user/alice/api/dsh-web-nav/session-trace/export/',
  '/user/alice//api/dsh-web-nav/session-trace/export',
  '/user/alice/api/dsh-web-nav/session-trace/%65xport',
]) {{
  const sp = fp.splitUrlPath(variant).subPath;
  assert.equal(sp, '/api/dsh-web-nav/session-trace/export', `failed to normalize ${{variant}} -> ${{sp}}`);
  assert.equal(fp.checkTraceExportAccess(sp, {{ authenticated: true, isAdmin: false }}).status, 403);
}}
const doubleSlashMem = fp.splitUrlPath('/user/alice//dsh-memory/rpc/add').subPath;
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice//dsh-memory/rpc/add', doubleSlashMem).blocked, true);
console.log('PROXY_ADMIN_TRACE_OK');
"""
    p1 = subprocess.run(["node", "-e", proxy_js], capture_output=True, text=True, check=False)
    assert p1.returncode == 0, p1.stderr + p1.stdout
    assert "PROXY_ADMIN_TRACE_OK" in p1.stdout

    # 2. 验证 host.js isAdminTraceRequest 门禁 + trace-export 性能与排错体检摘要
    esm_js = f"""
import assert from 'node:assert/strict';
import {{ isAdminTraceRequest }} from {json.dumps(nav_host)};
import {{ buildRedactedTraceExport }} from {json.dumps(trace_mod)};

assert.equal(isAdminTraceRequest(new Request('http://127.0.0.1/api/dsh-web-nav/session-trace/export')), false);
assert.equal(isAdminTraceRequest(new Request('http://127.0.0.1/api/dsh-web-nav/session-trace/export', {{ headers: {{ 'x-dsh-visitor-admin': '0' }} }})), false);
assert.equal(isAdminTraceRequest(new Request('http://127.0.0.1/api/dsh-web-nav/session-trace/export', {{ headers: {{ 'x-dsh-visitor-admin': '1' }} }})), true);

const mdRes = buildRedactedTraceExport({{ sessionId: 'session-perf-001', format: 'md', dshHome: {json.dumps(str(dsh_home))} }});
assert.equal(mdRes.ok, true);
assert.ok(mdRes.body.includes('## 性能与排错体检摘要'));
assert.ok(mdRes.body.includes('KV 缓存命中率'));
assert.ok(mdRes.body.includes('思考 Token 占比'));
assert.ok(mdRes.body.includes('最慢推理 Top-'));
assert.ok(mdRes.body.includes('最慢工具 Top-'));

const perf = mdRes.summary.perf;
assert.equal(perf.llm_total_ms, 39000);
assert.equal(perf.tool_total_ms, 23000);
assert.equal(perf.microcompact_count, 1);
assert.equal(perf.full_compaction_count, 0);
// DSH 原生互斥分桶（inputTokens=10000 + cacheReadTokens=30000 + cacheWriteTokens=2000 = 42000）+ 第 1 步 4000/40000 = 34000/82000 (~41.5%)
assert.equal(perf.input_tokens, 82000);
assert.equal(perf.cached_input_tokens, 34000);
assert.ok(perf.kv_cache_hit_ratio > 0.40 && perf.kv_cache_hit_ratio < 0.43, `expected ~0.4146, got ${{perf.kv_cache_hit_ratio}}`);
assert.ok(perf.reasoning_ratio > 0.7 && perf.reasoning_ratio <= 1.0);
assert.equal(perf.slowest_steps[0].duration_ms, 35000);
assert.equal(perf.slowest_tools[0].duration_ms, 23000);
assert.ok(!mdRes.body.includes('sk-secret-ptc-leak-999999'), 'tool/ptc-dispatch string error must redact secrets');
assert.ok(perf.hints.some((h) => h.includes('思考 Token 占比偏高')));
assert.ok(perf.hints.some((h) => h.includes('慢推理步骤')));
assert.ok(perf.hints.some((h) => h.includes('慢工具调用')));

const jsonRes = buildRedactedTraceExport({{ sessionId: 'session-perf-001', format: 'json', dshHome: {json.dumps(str(dsh_home))} }});
const parsed = JSON.parse(jsonRes.body);
assert.equal(parsed.summary.perf.llm_total_ms, 39000);
console.log('HOST_PERF_SUMMARY_OK');
"""
    p2 = subprocess.run(["node", "--input-type=module", "-e", esm_js], capture_output=True, text=True, check=False)
    assert p2.returncode == 0, p2.stderr + p2.stdout
    assert "HOST_PERF_SUMMARY_OK" in p2.stdout

    # 3. 前端 TraceExportAction.jsx 仅管理员可见，且 admin-patch.mjs 禁用上游未脱敏 session-log-download
    trace_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/TraceExportAction.jsx").read_text("utf-8")
    admin_patch = (REPO_ROOT / "deploy/instance/admin-patch.mjs").read_text("utf-8")
    cb_py = (REPO_ROOT / "deploy/instance/community-bundles.py").read_text("utf-8")
    assert "useIdentity" in trace_jsx
    assert "if (!isAdmin || !sid) return null;" in trace_jsx
    assert '"session-log-download"' in admin_patch
    assert '"dsh.internal"' in cb_py


@pytest.mark.unit
def test_128k_context_pressure_projection_reanchor_and_pressure_gated_microcompact():
    meter_mod = (REPO_ROOT / "deploy/instance/dsh-web-token-meter.mjs").as_uri()
    micro_mod = (REPO_ROOT / "deploy/instance/dsh-web-microcompact.mjs").as_uri()

    js = f"""
import assert from 'node:assert/strict';
import {{
  computeReanchoredProjectedTokens,
  patchContextPressureProjection,
}} from {json.dumps(meter_mod)};
import {{
  microcompactSession,
  resolveRuntimeContextWindow,
  DEFAULT_MICROCOMPACT_TRIGGER_RATIO,
  DEFAULT_MICROCOMPACT_CRITICAL_RATIO,
  DEFAULT_MICROCOMPACT_MODERATE_BATCH_CHARS,
  DEFAULT_MICROCOMPACT_MIN_RECLAIM_CHARS,
}} from {json.dumps(micro_mod)};

// 1. 复现真实 128K 中文会话压缩后上游 UI 百分比卡死在 53%~61% 的根因并验证修复后立即回落至 ~24%
const postCompactState72 = {{ pressureTokens: 91086, sampledSurfaceTokens: 29799, surfaceTokens: 6527 }};
const postCompactState82 = {{ pressureTokens: 105000, sampledSurfaceTokens: 34500, surfaceTokens: 6527 }};

// 上游原始线性相减：91086 + 6527 - 29799 = 67814 (53.0%)；105000 + 6527 - 34500 = 77027 (60.2%)
const fixed72 = computeReanchoredProjectedTokens(postCompactState72);
const fixed82 = computeReanchoredProjectedTokens(postCompactState82);
assert.ok(fixed72 >= 18000 && fixed72 <= 36000, `72%->compact should drop to ~24%, got ${{fixed72}} (${{(fixed72/128000*100).toFixed(1)}}%)`);
assert.ok(fixed82 >= 18000 && fixed82 <= 38000, `82%->compact should drop to ~25%, got ${{fixed82}} (${{(fixed82/128000*100).toFixed(1)}}%)`);

// 2. 验证 patchContextPressureProjection 包装 wire.view 并支持卸载无痕恢复
const wire = {{
  view(state) {{
    return {{
      pressureTokens: state.pressureTokens,
      projectedTokens: Math.max(0, state.pressureTokens + state.surfaceTokens - state.sampledSurfaceTokens),
    }};
  }},
}};
const fakeProj = {{
  registrations: new Map([['contextPressure', {{ def: {{ wire }} }}]]),
}};
const beforePct = wire.view(postCompactState82).projectedTokens / 128000;
assert.ok(beforePct > 0.58, `upstream bug should be >58%, got ${{beforePct}}`);

const restore = patchContextPressureProjection(fakeProj);
const afterView = wire.view(postCompactState82);
const afterPct = afterView.projectedTokens / 128000;
assert.ok(afterPct < 0.30 && afterPct > 0.14, `patched UI ring should be 14%~30%, got ${{(afterPct * 100).toFixed(1)}}%`);
assert.equal(afterView.pressureTokens, 105000);

restore();
const restoredPct = wire.view(postCompactState82).projectedTokens / 128000;
assert.ok(restoredPct > 0.58, 'dispose restore must bring back original wire.view');

// 3. 验证压力门控批量微压缩：默认阈值 55% / 75% / 8,000 / 20,000 字符 + 动态窗口解析
assert.equal(DEFAULT_MICROCOMPACT_TRIGGER_RATIO, 0.55);
assert.equal(DEFAULT_MICROCOMPACT_CRITICAL_RATIO, 0.75);
assert.equal(DEFAULT_MICROCOMPACT_MODERATE_BATCH_CHARS, 8000);
assert.equal(DEFAULT_MICROCOMPACT_MIN_RECLAIM_CHARS, 20000);

const winFromPressure = await resolveRuntimeContextWindow({{
  session: {{}},
  meter: {{ contextPressure: () => ({{ contextWindow: 200000 }}) }},
}});
assert.equal(winFromPressure, 200000);
const winFromLlm = await resolveRuntimeContextWindow({{
  session: {{}},
  modelSelection: {{ provider: 'intranet', model: 'dsh-fast' }},
  llm: {{ resolveModelInfo: async () => ({{ context: {{ contextWindow: 32768 }} }}) }},
}});
assert.equal(winFromLlm, 32768);

function makeSession(oldCount, charsEach) {{
  let seq = 0;
  const events = new Map();
  const nodes = [];
  const append = (type, data, opts = {{}}) => {{
    seq += 1;
    const ev = {{ seq, type, data }};
    events.set(seq, ev);
    if (opts.surfaceOp?.op === 'replace') {{
      const idx = nodes.indexOf(opts.surfaceOp.startSeq);
      if (idx >= 0) nodes.splice(idx, 1, seq);
    }} else if (type !== 'compaction/prune') {{
      nodes.push(seq);
    }}
    return ev;
  }};
  const big = '电'.repeat(charsEach);
  for (let i = 0; i < oldCount; i++) {{
    append('tool/result', {{ message: {{ role: 'tool', source: {{ toolName: 'bash' }}, content: [{{ type: 'text', text: big }}] }} }});
  }}
  for (let i = 0; i < 6; i++) {{
    append('tool/result', {{ message: {{ role: 'tool', source: {{ toolName: 'bash' }}, content: [{{ type: 'text', text: big }}] }} }});
  }}
  return {{
    surface: {{ nodes }},
    eventAt: (s) => events.get(s),
    deriveEventMessage: (ev) => ev.data.message,
    append,
  }};
}}

// 低占用（25%）+ 小可回收量（~6,000 字符）-> 跳过微压缩，保护 KV 缓存
const lowSess = makeSession(2, 4000);
const lowMeter = {{ measure: () => ({{ totalTokens: 32000 }}), estimateMessage: () => 1000 }};
const rLow = microcompactSession(lowSess, lowMeter, {{ contextWindow: 128000 }});
assert.equal(rLow.prunedCount, 0);
assert.equal(rLow.skippedByGate, true);

// 中等占用（60%，处于 55%~75% 之间）但仅有 1 条小输出（~3,000 字符 < 8,000）-> 仍跳过避免每步破坏前缀 KV 缓存
const tinyModSess = makeSession(1, 4000);
const modMeter = {{ measure: () => ({{ totalTokens: 76800 }}), estimateMessage: () => 1000 }};
const rModSkip = microcompactSession(tinyModSess, modMeter, {{ contextWindow: 128000 }});
assert.equal(rModSkip.prunedCount, 0);
assert.equal(rModSkip.skippedByGate, true);

// 中等占用（60%）且累积达到批量底线（3 条或 >=8,000 字符）-> 一次性批量裁剪
const modBatchSess = makeSession(3, 4000);
const rModBatch = microcompactSession(modBatchSess, modMeter, {{ contextWindow: 128000 }});
assert.equal(rModBatch.prunedCount, 3);
assert.equal(rModBatch.skippedByGate, false);

// 临界高占用（78% >= 75%）-> 立即裁剪避免临门一脚爆窗
const critMeter = {{ measure: () => ({{ totalTokens: 100000 }}), estimateMessage: () => 1000 }};
const rCrit = microcompactSession(tinyModSess, critMeter, {{ contextWindow: 128000 }});
assert.equal(rCrit.prunedCount, 1);
assert.equal(rCrit.skippedByGate, false);

// 低占用但可回收量 >= 20,000 字符（4 条 x 8,000 字符）-> 触发批量回收
const bigSess = makeSession(4, 8000);
const rBatch = microcompactSession(bigSess, lowMeter, {{ contextWindow: 128000 }});
assert.equal(rBatch.prunedCount, 4);
assert.ok(rBatch.charsSaved >= 20000);

console.log('CONTEXT_128K_AND_MICROCOMPACT_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "CONTEXT_128K_AND_MICROCOMPACT_OK" in proc.stdout
