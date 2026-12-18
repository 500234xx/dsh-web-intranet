"""v1.2.11 全量 14 项生产缺陷修复与能力演进专项单测（覆盖 Issue #121 全部 4 条轨道）：
1. Track 1：LLM 网关思考耗尽空正文自动降档扩容自愈重试、180s 默认超时与视觉/OCR 节点 32×32 RGB PNG 测速；
2. Track 2：四层上下文工程（CJK 精准计费 + 压缩后按比例重锚、步前确定性微压缩及 skill/memory_* 白名单排除、
   0.82/0.12 动态配置与 PTC 300s 预算、隐藏 缓存命中 0%）+ PTC 保持开启与直调兼容桥/JSON 解包/file_path 修复；
3. Track 3：受控浏览器 Chromium 159 HttpsUpgrades 修复、迷你浏览器地址栏/前进后退/标签页/自动解锁、
   国网内网 SSO 短信二次认证 CDP Cookie 一键导入同步（dsh-sgcc-sso-auth@2.1.0）；
4. Track 4：零耗时临时文件 /tmp/dsh-scratch 隔离 + 资料库多选批量移入回收站、assigned 能力默认自动开启与
   专员绑定技能级联自动放行、preload-tool.py --dry-run 静态校验、security.py 出站探活 HTTP 自动回退、
   dshctl.sh doctor DSH_EXTRA_FONTS_DIR 优先与 rollout 标签解析/重启策略清理。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

pytestmark = pytest.mark.unit


# ── Track 1: LLM 网关思考耗尽空内容自愈 & OCR PNG 测速 ────────────────────────────────


def test_v1211_thinking_exhausted_empty_response_detection_and_recovery_retry():
    from app.model_orchestrator import (
        DEFAULT_GATEWAY_RESILIENCE,
        build_thinking_recovery_retry_request,
        detect_thinking_exhausted_empty_response,
        load_gateway_resilience,
        save_gateway_resilience,
    )

    assert DEFAULT_GATEWAY_RESILIENCE["timeout_sec"] == 180
    assert DEFAULT_GATEWAY_RESILIENCE["ptc_timeout_sec"] == 300
    assert DEFAULT_GATEWAY_RESILIENCE["compact_threshold_pct"] == 82
    assert DEFAULT_GATEWAY_RESILIENCE["compact_retain_pct"] == 12

    # 1. 典型生产报错：非流式 HTTP 200 但思考耗尽 max_tokens 导致 content=null 且 finish_reason="length"
    exhausted = {
        "id": "chatcmpl-a1dfa638a54f5d24",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "finish_reason": "length",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning": "深度分析变电操作票步骤..." * 30,
                },
            }
        ],
    }
    diag = detect_thinking_exhausted_empty_response(json.dumps(exhausted).encode("utf-8"))
    assert diag is not None
    assert diag["finish_reason"] == "length"
    assert diag["has_reasoning"] is True

    # 2. 正常返回 content、multimodal images 或含 tool_calls 时严禁误判
    normal_ok = {
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "已完成文档生成"}}],
    }
    assert detect_thinking_exhausted_empty_response(json.dumps(normal_ok).encode("utf-8")) is None

    multimodal_ok = {
        "choices": [
            {
                "finish_reason": "length",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}}],
                    "reasoning": "image gen",
                },
            }
        ]
    }
    assert detect_thinking_exhausted_empty_response(json.dumps(multimodal_ok).encode("utf-8")) is None

    tool_call_ok = {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read", "arguments": "{}"}}],
                },
            }
        ]
    }
    assert detect_thinking_exhausted_empty_response(json.dumps(tool_call_ok).encode("utf-8")) is None

    # 3. 重试构造：显著放大 max_tokens / max_completion_tokens 并下调思考强度，避免二次撞顶
    retry_body = build_thinking_recovery_retry_request(
        {
            "model": "qwen38-flash-next",
            "messages": [{"role": "user", "content": "生成标准办公方案"}],
            "max_tokens": 1024,
            "reasoning_effort": "medium",
        },
        node_obj={"id": "qwen38-flash-next", "context_window": 131072, "thinking_protocol": "qwen_chat_template"},
        tier_def={"id": "dsh-default", "reasoning_effort": "medium"},
        diag=diag,
    )
    assert retry_body["max_tokens"] >= 4096
    assert retry_body["max_tokens"] <= 16384
    assert retry_body.get("reasoning_effort") != "medium"

    # 3b. max_completion_tokens + ark_thinking 协议 + 上下文余量不足保护
    retry_ark = build_thinking_recovery_retry_request(
        {
            "model": "ark-reasoning",
            "messages": [{"role": "user", "content": "test"}],
            "max_completion_tokens": 2048,
            "reasoning_effort": "medium",
        },
        node_obj={"id": "ark-reasoning", "context_window": 32768, "thinking_protocol": "ark_thinking"},
        tier_def={"id": "dsh-default", "reasoning_effort": "medium"},
        diag={"prompt_tokens": 1000},
    )
    assert retry_ark is not None
    assert "max_tokens" not in retry_ark
    assert retry_ark["max_completion_tokens"] >= 8192
    assert retry_ark.get("thinking") == {"type": "disabled"}

    assert (
        build_thinking_recovery_retry_request(
            {"model": "small", "messages": [], "max_tokens": 1024},
            node_obj={"id": "small", "context_window": 4096},
            diag={"prompt_tokens": 3900},
        )
        is None
    )

    # 4. 网关韧性与上下文/PTC 预算配置落库及边界校验
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    from app.foundation import ConfigStore

    ConfigStore(eng).ensure()
    saved = save_gateway_resilience(
        eng,
        "admin",
        {
            "timeout_sec": 240,
            "num_retries": 3,
            "allowed_fails": 4,
            "cooldown_sec": 20,
            "ptc_timeout_sec": 420,
            "compact_threshold_pct": 85,
            "compact_retain_pct": 15,
        },
    )
    assert saved["timeout_sec"] == 240
    assert saved["ptc_timeout_sec"] == 420
    assert saved["compact_threshold_pct"] == 85
    assert saved["compact_retain_pct"] == 15
    assert load_gateway_resilience(eng) == saved

    with pytest.raises(ValueError):
        save_gateway_resilience(eng, "admin", {"compact_threshold_pct": 50, "compact_retain_pct": 50})


def test_v1211_vision_ocr_probe_uses_multimodal_png_payload(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "test-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8081")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "test-svc-tok")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'pf_v1211.db'}")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "test-secret")
    monkeypatch.setenv("DSH_TEST_AUTH", "1")
    import app.main as main_mod

    assert main_mod._is_vision_ocr_probe_node("paddleocr-vl", "PaddleOCR-VL-1.5") is True
    assert main_mod._is_vision_ocr_probe_node("qwen38-flash-next", "Qwen38 Flash") is False
    # 验证 CapabilityBindingStore 真实 schema (slot_id / target_type / model_node_id)
    monkeypatch.setattr(
        main_mod.CapabilityBindingStore,
        "list_bindings",
        lambda self: [{"slot_id": "vision_ocr", "target_type": "model_node", "model_node_id": "custom-vl-node"}],
    )
    assert main_mod._is_vision_ocr_probe_node("custom-vl-node", "Custom VL") is True

    import base64
    import struct

    msgs = main_mod._build_vision_ocr_probe_messages("openai")
    assert len(msgs) == 1
    assert msgs[0]["role"] == "user"
    parts = msgs[0]["content"]
    assert isinstance(parts, list) and any(p.get("type") == "image_url" for p in parts)
    img_part = next(p for p in parts if p.get("type") == "image_url")
    assert img_part["image_url"]["url"].startswith("data:image/png;base64,")
    png_bytes = base64.b64decode(img_part["image_url"]["url"].split(",", 1)[1])
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, bit_depth, color_type = struct.unpack(">IIBB", png_bytes[16:26])
    assert (w, h, bit_depth, color_type) == (32, 32, 8, 2)

    anth_msgs = main_mod._build_vision_ocr_probe_messages("anthropic")
    assert anth_msgs[0]["content"][1]["type"] == "image"
    assert anth_msgs[0]["content"][1]["source"]["media_type"] == "image/png"


# ── Track 2: 4 层上下文工程 & PTC 兼容桥/语法修复 ─────────────────────────────────────


def test_v1211_cjk_token_meter_microcompact_and_ptc_direct_bridge():
    js_script = r"""
import assert from 'node:assert/strict';
import {
  estimateCjkAwareText,
  estimateCjkAwareMessage,
  reanchorMeasuredPressure,
  patchTokenMeterInstance,
} from './deploy/instance/dsh-web-token-meter.mjs';
import {
  microcompactSession,
  MICROCOMPACT_MARKER_PREFIX,
} from './deploy/instance/dsh-web-microcompact.mjs';
import {
  PTC_PROMPT_SYNTAX_DISCIPLINE,
  enrichPtcSyntaxErrorMessage,
  coerceDoubleEncodedToolArgs,
  patchPtcExecutor,
  patchPtcProviderRun,
} from './deploy/instance/ptc-syntax-guard.mjs';
import { resolvePtcTimeoutMs } from './deploy/instance/compaction-policy.mjs';

// 1. CJK 精准计费：中文 1000 字约 900 tokens（绝非上游 1000/4 = 250 tokens 的 3.6x 低估）
const zhSample = '国网重庆市电力公司数字化供电所运营分析报告'.repeat(50); // 1000 CJK chars
const zhEst = estimateCjkAwareText(zhSample);
assert.ok(zhEst >= 850 && zhEst <= 950, `unexpected CJK estimate: ${zhEst}`);
const enEst = estimateCjkAwareText('hello world '.repeat(80));
assert.ok(enEst >= 200 && enEst <= 340, `unexpected ASCII estimate: ${enEst}`);

// 2. 压缩后按比例重锚：真实 vLLM 92500 tokens（上游锚点启发式 25000）压到 6000 启发式（delta -19000）
//    上游算法会卡在 92500 - 19000 = 73500 (57.4%)，重锚后应骤降至 ~32745 (25.6%)
const reanchored = reanchorMeasuredPressure({
  raw: {
    logRevision: 120,
    baseline: { kind: 'usage', tokens: 92500 },
    surfaceDeltaTokens: -19000,
    totalTokens: 73500,
    surfaceTokens: 6000,
    nodes: [{ seq: 1, tokens: 6000 }],
  },
  cjkNodes: [{ seq: 1, tokens: 18000 }],
  cjkSurfaceTokens: 18000,
});
assert.ok(reanchored.totalTokens < 40000, `expected drop below 40k, got ${reanchored.totalTokens}`);
assert.ok(reanchored.totalTokens >= 18000, `expected >= cjkSurfaceTokens, got ${reanchored.totalTokens}`);

// 3. patchTokenMeterInstance 装饰与完整还原（保持 estimateMessage 原始 CHARS_PER_TOKEN=4 不破坏 durable 投影，仅在 measure/contextPressure 重估与重锚）
const fakeMeter = {
  estimateMessage: () => 250,
  measure: () => ({
    logRevision: 10,
    baseline: { kind: 'usage', tokens: 90000 },
    surfaceDeltaTokens: -18000,
    totalTokens: 72000,
    surfaceTokens: 5000,
    nodes: [{ seq: 1, tokens: 5000 }],
  }),
  contextPressure: () => ({ pressureTokens: 90000, contextWindow: 128000 }),
};
const undoMeter = patchTokenMeterInstance(fakeMeter);
assert.equal(fakeMeter.estimateMessage({ role: 'user', content: [{ type: 'text', text: zhSample }] }), 250);
const measuredZh = fakeMeter.measure({
  eventAt: () => ({ seq: 1 }),
  deriveEventMessage: () => ({ role: 'user', content: [{ type: 'text', text: zhSample }] }),
});
assert.ok(measuredZh.totalTokens < 45000, `measure should reanchor: ${measuredZh.totalTokens}`);
const cp = fakeMeter.contextPressure({ eventAt: () => null, deriveEventMessage: () => null });
assert.ok(cp.pressureTokens < 45000, `contextPressure should drop after compaction: ${cp.pressureTokens}`);
undoMeter();
assert.equal(fakeMeter.estimateMessage({}), 250);

// 4. 步前零模型开销微压缩 + skill / memory_* 严格豁免保护
const events = new Map();
const surfaceNodes = [];
let nextSeq = 1;
const appendEv = (type, data, meta) => {
  const seq = nextSeq++;
  const ev = { seq, type, data, meta };
  events.set(seq, ev);
  if (meta?.surfaceOp?.op === 'replace') {
    const idx = surfaceNodes.indexOf(meta.surfaceOp.startSeq);
    if (idx !== -1) surfaceNodes.splice(idx, 1, seq);
  } else if (type !== 'compaction/prune') {
    surfaceNodes.push(seq);
  }
  return ev;
};
// 模拟 10 条历史 tool/result（含 skill 与 memory_recall 必须豁免，其余旧的 >2400 字大输出须被微压缩，最近 6 条保留原文）
const longText = '设备清单巡检明细行数据内容记录。'.repeat(260); // > 4000 chars
appendEv('assistant/message', {
  message: {
    role: 'assistant',
    content: [
      { type: 'tool-call', id: 'c_skill', name: 'skill', arguments: '{"name":"skill-sgcc-word"}' },
      { type: 'tool-call', id: 'c_mem', name: 'memory_recall', arguments: '{}' },
      { type: 'tool-call', id: 'c_bash1', name: 'bash', arguments: '{"command":"cat dump"}' },
      { type: 'tool-call', id: 'c_read1', name: 'read', arguments: '{"file_path":"a.txt"}' },
    ],
  },
});
const seqSkill = appendEv('tool/result', { message: { role: 'tool', source: { callId: 'c_skill' }, content: [{ type: 'text', text: '<skill_content>' + longText }] } }).seq;
const seqMem = appendEv('tool/result', { message: { role: 'tool', source: { callId: 'c_mem' }, content: [{ type: 'text', text: longText }] } }).seq;
const seqOldBash = appendEv('tool/result', { message: { role: 'tool', source: { callId: 'c_bash1' }, content: [{ type: 'text', text: longText }] } }).seq;
const seqOldRead = appendEv('tool/result', { message: { role: 'tool', source: { callId: 'c_read1' }, content: [{ type: 'text', text: longText }] } }).seq;
const recentSeqs = [];
for (let i = 0; i < 6; i++) {
  recentSeqs.push(appendEv('tool/result', { message: { role: 'tool', source: { callId: `c_recent_${i}` }, content: [{ type: 'text', text: longText }] } }).seq);
}
const mockSession = {
  surface: { nodes: surfaceNodes },
  eventAt: (s) => events.get(s),
  deriveEventMessage: (ev) => ev.data.message,
  append: appendEv,
};
// 先验证压力门控：低占用且可回收字符不足 20,000 时跳过裁剪，保护 GPU Prefix KV 缓存
const skippedRes = microcompactSession(mockSession, null, { keepRecent: 6 });
assert.equal(skippedRes.prunedCount, 0);
assert.equal(skippedRes.skippedByGate, true);
assert.ok(skippedRes.reclaimableChars > 4000);
// 超过压力门控（或显式 force / 达批量阈值）时一次性批量裁剪全部可回收旧输出
const mcRes = microcompactSession(mockSession, null, { keepRecent: 6, force: true });
assert.equal(mcRes.prunedCount, 2, `expected exactly 2 pruned (old bash + old read), got ${mcRes.prunedCount}`);
assert.equal(mcRes.skippedByGate, false);
assert.ok(mcRes.charsSaved > 4000);
// skill 与 memory_recall 原位保留，绝不被裁剪
assert.ok(surfaceNodes.includes(seqSkill), 'skill tool result must NEVER be microcompacted');
assert.ok(surfaceNodes.includes(seqMem), 'memory_recall tool result must NEVER be microcompacted');
// 旧 bash 与 old read 已被替换为微压缩存根
assert.ok(!surfaceNodes.includes(seqOldBash));
assert.ok(!surfaceNodes.includes(seqOldRead));
const prunedEvs = surfaceNodes.map((s) => events.get(s)).filter((e) => e.type === 'tool/result' && e.data.message.content[0].text.includes(MICROCOMPACT_MARKER_PREFIX));
assert.equal(prunedEvs.length, 2);
// 最近 6 条完整保留
for (const rs of recentSeqs) assert.ok(surfaceNodes.includes(rs));
// 幂等再跑一次：0 变更
const mcRes2 = microcompactSession(mockSession, null, { keepRecent: 6 });
assert.equal(mcRes2.prunedCount, 0);

// 5. PTC 语法纪律修复（file_path、stdout.slice 提示、300s 默认超时）+ 直调兼容桥 & 双重 JSON 参数解包
assert.ok(PTC_PROMPT_SYNTAX_DISCIPLINE.includes('file_path:'));
assert.ok(!PTC_PROMPT_SYNTAX_DISCIPLINE.includes('filePath:'));
assert.equal(resolvePtcTimeoutMs(), 300000);
const errStdout = enrichPtcSyntaxErrorMessage('Error: code run failed (exception): TypeError: r.stdout.slice is not a function');
assert.ok(errStdout.includes('[语法修正提示]') && errStdout.includes('r?.text'));
const errFilePath = enrichPtcSyntaxErrorMessage('ToolCallError: invalid arguments: missing required property "file_path"');
assert.ok(errFilePath.includes('[语法修正提示]') && errFilePath.includes('file_path'));

const coerced = coerceDoubleEncodedToolArgs(
  { files: '[{"path":"通知函.docx","description":"21份合订"}]', note: 'plain' },
  { type: 'object', properties: { files: { type: 'array' }, note: { type: 'string' } } },
);
assert.ok(Array.isArray(coerced.files) && coerced.files[0].path === '通知函.docx');
assert.equal(coerced.note, 'plain');

let executedCalls = null;
const mockToolsSvc = {
  get: (name) => name === 'present' ? { parameters: { type: 'object', properties: { files: { type: 'array' } } } } : null,
};
const fakePtcExec = {
  pipeline: { source: { reject: (name, nested) => (!nested && name !== 'run_code' ? new Error('only run_code') : undefined) } },
  execute: (input) => { executedCalls = input.calls; return Promise.resolve({ ok: true }); },
};
const undoExec = patchPtcExecutor(fakePtcExec, mockToolsSvc);
assert.equal(fakePtcExec.pipeline.source.reject('present', false), undefined);
await fakePtcExec.execute({ calls: [{ name: 'present', arguments: { files: '[{"path":"a.docx"}]' } }] });
assert.ok(Array.isArray(executedCalls[0].arguments.files) && executedCalls[0].arguments.files[0].path === 'a.docx');
// 同步校验真实 dsh-agent-loop 传入的 JSON 字符串化 arguments 解包
await fakePtcExec.execute({ calls: [{ name: 'present', arguments: JSON.stringify({ files: '[{"path":"b.docx"}]' }) }] });
assert.equal(typeof executedCalls[0].arguments, 'string');
const reparsedArgs = JSON.parse(executedCalls[0].arguments);
assert.ok(Array.isArray(reparsedArgs.files) && reparsedArgs.files[0].path === 'b.docx');
undoExec();
assert.ok(fakePtcExec.pipeline.source.reject('present', false) instanceof Error);

// 6. patchPtcProviderRun 注入默认 300s 超时且尊重显式 timeoutMs: null
let receivedSpec = null;
const fakeProv = {
  language: 'typescript',
  run: async (spec) => { receivedSpec = spec; return { ok: true }; },
};
const undoProv = patchPtcProviderRun(fakeProv);
await fakeProv.run({ code: '1+1' });
assert.equal(receivedSpec.timeoutMs, 300000);
await fakeProv.run({ code: '1+1', timeoutMs: null });
assert.equal(receivedSpec.timeoutMs, null);
undoProv();

console.log('V1211_TRACK2_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "V1211_TRACK2_OK" in proc.stdout

    # 校验 dsh-web-nav 隐藏「缓存命中 0%」规则与 admin-patch 注入新模块 + ptc-runtime 300s
    nav_css = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/hostCleanupCss.js").read_text("utf-8")
    assert "data-dsh-zero-cache" in nav_css
    dockerfile = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    assert "dsh-web-token-meter.mjs" in dockerfile and "dsh-web-microcompact.mjs" in dockerfile
    admin_patch = (REPO_ROOT / "deploy/instance/admin-patch.mjs").read_text("utf-8")
    assert '"dsh-web-token-meter"' in admin_patch and '"dsh-web-microcompact"' in admin_patch
    assert '"ptc-runtime"' in admin_patch


# ── Track 3: 受控浏览器 Chromium 159 修复、迷你浏览器与 SSO MFA CDP Cookie 同步 ──────


def test_v1211_browser_chromium159_flags_mini_browser_and_sgcc_cdp_sync(tmp_path: Path, monkeypatch):
    # 1. browser-start.sh 必须禁用 Chromium 159 HttpsUpgrades / LocalNetworkAccessChecks
    bstart = (REPO_ROOT / "deploy/instance/browser-start.sh").read_text("utf-8")
    assert "HttpsUpgrades" in bstart
    assert "HttpsFirstBalancedModeAutoEnable" in bstart
    assert "LocalNetworkAccessChecks" in bstart
    assert "--ignore-certificate-errors" in bstart

    # 2. browser-gate.mjs 校验 normalizeUserNavUrl 与新导航/标签页/自动解锁逻辑
    js_browser = r"""
import assert from 'node:assert/strict';
process.env.DSH_BROWSER_GATE_NO_LISTEN = '1';
const { normalizeUserNavUrl, isLoopbackNavUrl } = await import('./deploy/instance/browser-gate.mjs');
assert.equal(normalizeUserNavUrl('portalnew.cq.sgcc.com.cn'), 'http://portalnew.cq.sgcc.com.cn/');
assert.equal(normalizeUserNavUrl('portalnew.cq.sgcc.com.cn:8080/login'), 'http://portalnew.cq.sgcc.com.cn:8080/login');
assert.equal(normalizeUserNavUrl('http://10.185.3.151/'), 'http://10.185.3.151/');
assert.equal(normalizeUserNavUrl('https://example.com/a?x=1'), 'https://example.com/a?x=1');
assert.equal(normalizeUserNavUrl('javascript:alert(1)'), '');
assert.equal(normalizeUserNavUrl('file:///etc/passwd'), '');
assert.equal(normalizeUserNavUrl('chrome://settings'), '');
assert.equal(isLoopbackNavUrl('http://127.0.0.1:8080/'), true);
assert.equal(isLoopbackNavUrl('http://localhost:8000/'), true);
assert.equal(isLoopbackNavUrl('http://10.185.3.151/'), false);
console.log('BROWSER_NAV_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_browser],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "BROWSER_NAV_OK" in proc.stdout

    # 3. 迷你浏览器路由与前端地址栏/多标签/自动让回控制权契约
    bgate = (REPO_ROOT / "deploy/instance/browser-gate.mjs").read_text("utf-8")
    bhost = (REPO_ROOT / "deploy/instance/plugins/dsh-web-browser-sidebar/host.js").read_text("utf-8")
    blive = (REPO_ROOT / "deploy/instance/plugins/dsh-web-browser-sidebar/src/LivePanel.jsx").read_text("utf-8")
    for ep in (
        "/api/dsh-web-browser/interact/navigate",
        "/api/dsh-web-browser/interact/nav-action",
        "/api/dsh-web-browser/interact/tabs",
        "/api/dsh-web-browser/interact/tab",
    ):
        assert ep in bgate, f"missing {ep} in browser-gate.mjs"
        assert ep in bhost, f"missing {ep} in dsh-web-browser-sidebar/host.js"
    assert "lastManualInteractAt" in bgate
    assert 'data-testid="browser-address-input"' in blive
    assert 'data-testid="browser-nav-back"' in blive
    assert 'data-testid="browser-mode-live"' in blive

    # 4. sgcc_auth.py import_cookies_from_cdp（模拟本地 CDP Cookie 响应，零网络依赖验证同步闭环）
    spec = importlib.util.spec_from_file_location(
        "sgcc_auth_v1211",
        REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_mail/sgcc_auth.py",
    )
    assert spec and spec.loader
    sgcc_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sgcc_mod)
    monkeypatch.setenv("SGCC_SSO_STATE_DIR", str(tmp_path / "sso-state"))
    monkeypatch.setattr(
        sgcc_mod,
        "_cdp_list_targets",
        lambda ports, timeout=3.0: [
            {
                "id": "p1",
                "type": "page",
                "url": "http://portalnew.cq.sgcc.com.cn/up/pweb/desktop/index",
                "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/p1",
            }
        ],
    )
    monkeypatch.setattr(
        sgcc_mod,
        "_cdp_ws_call",
        lambda ws_url, method, params=None, timeout=8.0: {
            "cookies": [
                {"name": "TGC", "value": "TGT-MOCK-123", "domain": "cas.cq.sgcc.com.cn", "path": "/isc_sso"},
                {"name": "JSESSIONID", "value": "JSESS-MOCK", "domain": "portalnew.cq.sgcc.com.cn", "path": "/"},
                {"name": "OTHER", "value": "ignored", "domain": "unrelated.example.com", "path": "/"},
            ]
        },
    )
    monkeypatch.setattr(
        sgcc_mod,
        "acquire_mailgw_session",
        lambda state, verbose=True: {
            "cookies": "EMPHPSID=abc",
            "zid": "deadbeef" * 4,
            "addr": "tester@cq.sgcc.com.cn",
            "display": "测试用户",
            "maillist_url": "http://mailgw.sgcc.com.cn/user/?q=base",
            "source": "api-login",
            "exported_at": "2026-12-18 12:00:00",
        },
    )
    sess = sgcc_mod.import_cookies_from_cdp(verbose=False)
    assert sess["source"] == "cdp-browser-sync"
    assert sess["addr"] == "tester@cq.sgcc.com.cn"
    sso_saved = json.loads((tmp_path / "sso-state/sso_session.json").read_text("utf-8"))
    saved_domains = {c["domain"] for c in sso_saved["cookies"]}
    assert "cas.cq.sgcc.com.cn" in saved_domains
    assert "unrelated.example.com" not in saved_domains

    # 5. 验证 dsh-sgcc-sso-auth-2.2.0.tgz 包含浏览器 MFA 兜底与会话导入
    tgz = REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.2.0.tgz"
    assert tgz.is_file()
    with tarfile.open(tgz, "r:gz") as tf:
        client_js = tf.extractfile("package/lib/client.js").read().decode("utf-8")
        assert "sgcc-sso-browser-auth-btn" in client_js
        assert "sgcc-sso-import-browser-btn" in client_js
        assert "api/dsh-sgcc-sso/import-browser-session" in client_js


# ── Track 4: 零耗时临时隔离、资料库批量删除、目录级联与运维脚本修复 ──────────────────


def test_v1211_scratch_isolation_and_library_batch_delete(tmp_path: Path):
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")
    assert 'DSH_SCRATCH_DIR="${DSH_SCRATCH_DIR:-/tmp/dsh-scratch}"' in start_sh
    assert 'export TMPDIR="${DSH_SCRATCH_DIR}"' in start_sh
    assert "/tmp/dsh-scratch/" in start_sh

    lib_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/host.js").read_text("utf-8")
    assert "'.scratch'" in lib_host
    assert "/api/dsh-web-library/batch-delete" in lib_host

    lib_page = (REPO_ROOT / "deploy/instance/plugins/dsh-web-library/src/LibraryPage.jsx").read_text("utf-8")
    assert 'data-testid="library-batch-bar"' in lib_page
    assert 'data-testid="lib-batch-delete-btn"' in lib_page

    # 真实运行 batch-delete 后端逻辑验证批量移入 .trash/
    ws = tmp_path / "ws"
    (ws / "办公助手").mkdir(parents=True)
    (ws / "办公助手" / "a.out").write_text("tmp1", "utf-8")
    (ws / "办公助手" / "b.out").write_text("tmp2", "utf-8")
    (ws / "办公助手" / "keep.docx").write_text("keep", "utf-8")
    js_batch = f"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
process.env.DSH_WORKSPACE_ROOT = {json.dumps(str(ws))};
const mod = await import('./deploy/instance/plugins/dsh-web-library/host.js');
const routes = new Map();
const fakeCtx = {{
  connection: {{
    fetch: {{
      register: (def) => {{ routes.set(def.path, def.fetch); return () => {{}}; }},
    }},
  }},
  effect: (fn) => fn(),
  logger: {{ info() {{}}, warn() {{}} }},
}};
mod.apply(fakeCtx);
const handler = routes.get('/api/dsh-web-library/batch-delete');
assert.ok(typeof handler === 'function');
const resp = await handler(new Request('http://127.0.0.1/api/dsh-web-library/batch-delete', {{
  method: 'POST',
  headers: {{ 'content-type': 'application/json' }},
  body: JSON.stringify({{ paths: ['办公助手/a.out', '办公助手/b.out'] }}),
}}));
const data = await resp.json();
assert.equal(resp.status, 200);
assert.equal(data.ok, true);
assert.equal(data.count, 2);
assert.equal(fs.existsSync(path.join({json.dumps(str(ws))}, '办公助手/a.out')), false);
assert.equal(fs.existsSync(path.join({json.dumps(str(ws))}, '办公助手/b.out')), false);
assert.equal(fs.existsSync(path.join({json.dumps(str(ws))}, '办公助手/keep.docx')), true);
console.log('BATCH_DELETE_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_batch],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "BATCH_DELETE_OK" in proc.stdout


def test_v1211_catalog_assigned_auto_enable_and_preset_skill_cascade():
    from app.catalog import CatalogStore
    from app.foundation import ConfigStore, PlatformAccessStore, UserStatusStore

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    ConfigStore(eng).ensure()
    PlatformAccessStore(eng).ensure()
    UserStatusStore(eng).ensure()
    store = CatalogStore(eng)
    store.ensure()

    # 1. 上架一个 assigned 技能（未授权给 alice）、一个 public 按需技能 + 一个 assigned 专员绑定两者（仅授权专员给 alice）
    store.upsert_item(
        "admin",
        item="skill-office-sample-only",
        category="skill",
        kind="skill",
        title="专项办公核验技能",
        visibility_mode="assigned",
        usernames=[],
        default_enabled=False,
        spec={"content": "# 专项办公核验"},
    )
    store.upsert_item(
        "admin",
        item="skill-public-optin-sample",
        category="skill",
        kind="skill",
        title="公共按需整理技能",
        visibility_mode="public",
        default_enabled=False,
        spec={"content": "# 公共按需整理"},
    )
    store.upsert_item(
        "admin",
        item="preset-office-sample",
        category="preset",
        kind="preset",
        title="专项办公助手",
        visibility_mode="assigned",
        usernames=["alice"],
        default_enabled=False,  # 模拟历史存量库 default_enabled=0
        spec={"systemPrompt": "你是专项办公助手", "skills": ["skill-office-sample-only", "skill-public-optin-sample"]},
    )

    # alice 仅被授予了专员：专员自动启用（无需再去工具箱手动点），且绑定技能（含 public 按需技能）级联自动放行并激活！
    alice_items = {r["item"]: r for r in store.list_authorized_for_user("alice", include_apps=True)}
    assert "preset-office-sample" in alice_items
    assert alice_items["preset-office-sample"]["enabled"] is True
    assert "skill-office-sample-only" in alice_items
    assert alice_items["skill-office-sample-only"]["enabled"] is True
    assert alice_items["skill-office-sample-only"].get("auto_bundled") is True
    assert alice_items["skill-public-optin-sample"]["enabled"] is True
    assert alice_items["skill-public-optin-sample"].get("auto_bundled") is True

    # 校验级联有效授权 helper 与管理台启用人数统计一致
    skill_row = store.get_item("skill-office-sample-only")
    assert skill_row is not None
    assert store.is_user_effectively_authorized(skill_row, "alice") is True
    assert store.is_user_effectively_authorized(skill_row, "bob") is False
    counts = store.enabled_user_counts()
    assert counts["preset-office-sample"] == 1
    assert counts["skill-office-sample-only"] == 1

    # 实例履约清单同样包含两者
    fulfill_ids = {r["item"] for r in store.list_instance_fulfillment("alice")["items"]}
    assert "preset-office-sample" in fulfill_ids
    assert "skill-office-sample-only" in fulfill_ids
    assert "skill-public-optin-sample" in fulfill_ids

    # 未获权用户 bob 不可见专属专员与专属技能
    bob_items = {r["item"] for r in store.list_authorized_for_user("bob", include_apps=True)}
    assert "preset-office-sample" not in bob_items
    assert "skill-office-sample-only" not in bob_items

    # 尊重员工本人手动关闭偏好
    store.set_user_enable("alice", "preset-office-sample", False)
    alice_after_off = {r["item"]: r for r in store.list_authorized_for_user("alice", include_apps=True)}
    assert alice_after_off["preset-office-sample"]["enabled"] is False
    # 专员关闭后，仅靠级联挂接的专属技能不再自动暴露
    assert "skill-office-sample-only" not in alice_after_off


def test_v1211_preload_dry_run_static_validation_and_ops_scripts(tmp_path: Path):
    # 1. preload-tool.py --dry-run 提前拦截缺失 title / systemPrompt 的 presets/*.json
    spec = importlib.util.spec_from_file_location("preload_v1211", REPO_ROOT / "deploy/preload-tool.py")
    assert spec and spec.loader
    preload_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preload_mod)

    bad_dir = tmp_path / "preload-bad"
    (bad_dir / "presets").mkdir(parents=True)
    (bad_dir / "presets" / "broken.json").write_text(
        json.dumps({"item": "preset-broken", "title": "缺提示词专员"}, ensure_ascii=False),
        encoding="utf-8",
    )
    res_bad = preload_mod.apply_preload_bundle(
        bad_dir,
        http_request=lambda *a, **kw: (500, {}),
        default_visibility="assigned",
        dry_run=True,
    )
    assert res_bad["ok"] is False
    assert any("systemPrompt" in e for e in res_bad["errors"])

    good_dir = tmp_path / "preload-good"
    (good_dir / "presets").mkdir(parents=True)
    (good_dir / "presets" / "ok.json").write_text(
        json.dumps({"item": "preset-ok", "title": "合规专员", "systemPrompt": "执行分析"}, ensure_ascii=False),
        encoding="utf-8",
    )
    res_good = preload_mod.apply_preload_bundle(
        good_dir,
        http_request=lambda *a, **kw: (500, {}),
        default_visibility="assigned",
        dry_run=True,
    )
    assert res_good["ok"] is True and res_good["errors"] == []

    # 2. security.py 出站探活非 443 端口自动走 http:// 与 https 失败自动回退 http://
    sec_src = (REPO_ROOT / "deploy/platform/app/security.py").read_text("utf-8")
    assert "explicit_port != 443" in sec_src
    assert "scheme_fallback" in sec_src

    # 3. dshctl.sh doctor 优先检查 DSH_EXTRA_FONTS_DIR，rollout 读取容器标签并清理 restart_policy
    dshctl = (REPO_ROOT / "deploy/dshctl.sh").read_text("utf-8")
    assert 'cfg("DSH_EXTRA_FONTS_DIR"' in dshctl
    assert "hub.jupyter.org/username" in dshctl
    assert 'restart_policy={"Name": "no"}' in dshctl
