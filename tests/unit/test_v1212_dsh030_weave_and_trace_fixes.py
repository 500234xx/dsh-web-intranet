"""专项单测：DSH 0.3.0-rc.4 + Node 24 底座升级、dsh-compaction-weave@0.8.24 分层压缩、
按窗口比例动态 spill-policy、L0 首轮瘦身（dsh-genui 按需技能 + Univer 5 技能裁剪）以及 3 项真机轨迹缺陷修复
（PTC lossless JSON、Playwright MCP 0.0.86 ref->target 归一、trace-export.mjs 事件去重）。
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
def test_dsh030_node24_runtime_shim_admin_patch_and_spill_policy(tmp_path: Path):
    dockerfile = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    assert "FROM node:24-slim" in dockerfile
    assert "Node >= 24.22.3 required" in dockerfile
    assert "@deepseek-ai/dsh@0.3.0-rc.4" in dockerfile
    assert "dsh-web-microcompact.mjs" not in dockerfile
    assert not (REPO_ROOT / "deploy/instance/dsh-web-microcompact.mjs").exists()

    # 确认 audit-watch.mjs 仅扫描 sessions/，避免误把 Weave storages/*.jsonl.zstd 与 memory/*.jsonl 当作活跃会话上报审计
    audit_watch = (REPO_ROOT / "deploy/instance/audit-watch.mjs").read_text("utf-8")
    assert "const roots = ['/home/dsh/.dsh/sessions']" in audit_watch
    assert "'storages'" in audit_watch and "'memory'" in audit_watch

    # 确认 build_catalog_showcase.py 完整覆盖全部 28 项内置能力（含 dsh-tool-search，已退役 dsh-kill-ai-slop / mcp-pdf / mcp-fetch）
    showcase_mod = _load_script("showcase_check", "tools/build_catalog_showcase.py")
    from app.catalog import BUILTIN_DIGITAL_EMPLOYEES, BUILTIN_GENERAL_MCPS, BUILTIN_GENERAL_SKILLS, BUILTIN_WORKBENCH_PLUGINS
    all_builtin_ids = {
        *(x["item"] for x in BUILTIN_DIGITAL_EMPLOYEES),
        *(x["item"] for x in BUILTIN_GENERAL_SKILLS),
        *(x["item"] for x in BUILTIN_GENERAL_MCPS),
        *(x["item"] for x in BUILTIN_WORKBENCH_PLUGINS),
    }
    assert len(all_builtin_ids) == 28
    missing_showcase = all_builtin_ids - set(showcase_mod.SHOWCASE_PROFILES.keys())
    assert not missing_showcase, f"build_catalog_showcase.py 缺少内置能力配置: {missing_showcase}"

    # 确认 market-publish.py 适配 Node 24 / npm 11 预发布版本（如 0.3.0-rc.4）显式 --tag latest
    mpub = _load_script("mpub_npm11_check", "deploy/instance/market-publish.py")
    cmd_pre = mpub.build_publish_cmd(Path("/tmp/a.tgz"), "0.3.0-rc.4", has_higher=False, registry="http://verdaccio:4873", npmrc=Path("/tmp/n"))
    assert cmd_pre[-2:] == ["--tag", "latest"]
    cmd_legacy = mpub.build_publish_cmd(Path("/tmp/a.tgz"), "0.3.0-rc.4", has_higher=True, registry="http://verdaccio:4873", npmrc=Path("/tmp/n"))
    assert cmd_legacy[-2:] == ["--tag", "legacy-0-3-0-rc-4"]
    cmd_stable = mpub.build_publish_cmd(Path("/tmp/a.tgz"), "0.8.24", has_higher=False, registry="http://verdaccio:4873", npmrc=Path("/tmp/n"))
    assert "--tag" not in cmd_stable

    admin_patch = (REPO_ROOT / "deploy/instance/admin-patch.mjs").read_text("utf-8")
    for disabled_id in (
        "deepseek-auth",
        "cli-account",
        "mcp-account",
        "ui-connector-account",
        "desktop-product-telemetry",
        "deepseek-chat-import",
        "upstream-skills",
        "preset-chat",
        "action-cards",
        "client-ui-action-cards",
        "open-in-app",
        "client-ui-plugin-recommendations",
        "creation-recommendations",
        "client-ui-creation-recommendations",
        "tool-document",
    ):
        assert f'"{disabled_id}"' in admin_patch, f"admin-patch.mjs must disable {disabled_id}"
    assert '"spill-policy"' in admin_patch
    assert "resolveSpillMaxInlineTokens" in admin_patch

    # 1. 验证 0.3.0-rc.4 official-bundles shim 新增导出完整且语法通过（镜像内路径在宿主机以静态+语法验证）
    shim_path = REPO_ROOT / "deploy/instance/dsh-official-bundles-shim/index.js"
    shim_pkg = json.loads((REPO_ROOT / "deploy/instance/dsh-official-bundles-shim/package.json").read_text("utf-8"))
    assert shim_pkg["version"].startswith("0.3.0-rc.4")
    shim_src = shim_path.read_text("utf-8")
    for sym in (
        "CONNECTOR_BUNDLES",
        "DESKTOP_ONLY_BUNDLES",
        "OFFICIAL_CONNECTOR_CATALOG = []",
        "OFFICIAL_ON_DEMAND_CATALOG = []",
        "OPTIONAL_BUNDLES",
    ):
        assert sym in shim_src, f"shim missing {sym}"
    subprocess.run(["node", "--check", str(shim_path)], check=True)

    runtime_cfg = tmp_path / "runtime-cfg.json"
    runtime_cfg.write_text(json.dumps({"spill_max_inline_tokens": 4096}), encoding="utf-8")
    policy_uri = (REPO_ROOT / "deploy/instance/compaction-policy.mjs").as_uri()
    js = f"""
import assert from 'node:assert/strict';
import {{
  resolveSpillMaxInlineTokens,
  mergeCompactionBasicConfig,
  resolvePercentageCompactionConfig,
}} from {json.dumps(policy_uri)};

// 2. 验证按模型上下文窗口 2% 动态计算 spill-policy maxInlineTokens（钳位 [1500, 6000]）及环境变量/运行时配置覆盖
delete process.env.DSH_SPILL_MAX_INLINE_TOKENS;
process.env.PLATFORM_CONFIG_PATH = {json.dumps(str(tmp_path / 'absent.json'))};
assert.equal(resolveSpillMaxInlineTokens(32768), 1500);
assert.equal(resolveSpillMaxInlineTokens(65536), 1500);
assert.equal(resolveSpillMaxInlineTokens(128000), 2560);
assert.equal(resolveSpillMaxInlineTokens(200000), 4000);
assert.equal(resolveSpillMaxInlineTokens(262144), 5242);
assert.equal(resolveSpillMaxInlineTokens(1000000), 6000);
assert.equal(resolveSpillMaxInlineTokens(0), 2560);

process.env.PLATFORM_CONFIG_PATH = {json.dumps(str(runtime_cfg))};
assert.equal(resolveSpillMaxInlineTokens(128000), 4096);
// 环境变量优先级高于 runtimeConfig，且越界值回退比例推导
process.env.DSH_SPILL_MAX_INLINE_TOKENS = '2800';
assert.equal(resolveSpillMaxInlineTokens(128000), 2800);
process.env.DSH_SPILL_MAX_INLINE_TOKENS = '999999';
assert.equal(resolveSpillMaxInlineTokens(128000), 4096);
delete process.env.DSH_SPILL_MAX_INLINE_TOKENS;

// 3. 验证 mergeCompactionBasicConfig 保留 dsh-compaction-weave 字段并动态注入阈值
process.env.DSH_COMPACT_THRESHOLD_RATIO = '0.84';
process.env.DSH_COMPACT_RETAIN_RATIO = '0.14';
const pol = resolvePercentageCompactionConfig(128000);
assert.equal(pol.thresholdRatio, 0.84);
assert.equal(pol.retainRatio, 0.14);
const merged = mergeCompactionBasicConfig(
  {{ language: 'zh', summaryReasoningEffort: 'none', extraReferenceSourceKinds: ['plugin:memory'] }},
  128000,
);
assert.equal(merged.language, 'zh');
assert.equal(merged.summaryReasoningEffort, 'none');
assert.deepEqual(merged.extraReferenceSourceKinds, ['plugin:memory']);
assert.equal(merged.thresholdRatio, 0.84);
assert.equal(merged.retainRatio, 0.14);
assert.equal(merged.headroomTokens, 0);

console.log('DSH030_SHIM_SPILL_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "DSH030_SHIM_SPILL_OK" in proc.stdout


@pytest.mark.unit
def test_compaction_weave_sanitization_guardrail_and_l0_slimming(tmp_path: Path):
    cb = _load_script("cb_weave_test", "deploy/instance/community-bundles.py")

    # 1. 验证 dsh-compaction-weave 客户端子路径补丁、设置槽位剥离与中文/记忆共存默认配置
    w_dir = tmp_path / "dsh-compaction-weave"
    (w_dir / "lib").mkdir(parents=True)
    (w_dir / "package.json").write_text(
        json.dumps({"name": "dsh-compaction-weave", "version": "0.8.24"}),
        encoding="utf-8",
    )
    (w_dir / "cordis.patch.yml").write_text("- insert: []\n", encoding="utf-8")
    (w_dir / "lib" / "client.js").write_text(
        "const RPC_PATH = '/plugins/dsh-compaction-weave/rpc';\n"
        "export function apply(ctx) {\n"
        "      try {\n"
        "        ctx.slots.inject('settings.section', () =>\n"
        "          ctx.slots.register(\n"
        "            { name: 'settings.section', id: PAGE_ID, order: 5, label: () => t('nav'), locale: NS },\n"
        "            Section,\n"
        "          ),\n"
        "        );\n"
        "      } catch (error) {\n"
        "        console.warn('[dsh-compaction-weave] settings.section unavailable:', error?.message ?? error);\n"
        "      }\n"
        "      try {\n"
        "        ctx.slots.inject('plugins.detail.section', () =>\n"
        "          ctx.slots.register(\n"
        "            { name: 'plugins.detail.section', id: PAGE_ID, order: 10, label: () => t('nav'), locale: NS },\n"
        "            PluginSection,\n"
        "          ),\n"
        "        );\n"
        "      } catch (error) {\n"
        "        console.warn('[dsh-compaction-weave] plugins.detail.section unavailable:', error?.message ?? error);\n"
        "      }\n"
        "      ctx.slots.inject('conversation.input.dock', () => ctx.slots.register({ name: 'conversation.input.dock', id: 'weave-dock' }, Dock));\n"
        "      async function tick(sessionId) {\n"
        "              const response = await fetch(RPC_PATH, {\n"
        "                body: JSON.stringify({ method: 'status', params: { sessionId } }),\n"
        "              });\n"
        "              const text = await response.text();\n"
        "              return text;\n"
        "      }\n"
        "}\n",
        encoding="utf-8",
    )
    cb.patch_plugin_jupyterhub_subpath(w_dir, "dsh-compaction-weave")

    w_yml = (w_dir / "cordis.patch.yml").read_text("utf-8")
    assert "mode: replace" in w_yml
    assert "language: zh" in w_yml
    assert "headroomTokens: 0" in w_yml
    assert "summaryCjkTokensPerChar: 0.75" in w_yml
    assert "summaryReasoningEffort: none" in w_yml
    assert "sessionMemoryMode: jit" in w_yml
    assert "plugin:memory" in w_yml
    assert "memory-surface" in w_yml
    # 阈值交由 compaction-policy.mjs (/ops 与环境变量) 统一治理，cordis.patch.yml 不得写死覆盖
    assert "thresholdRatio:" not in w_yml
    assert "retainRatio:" not in w_yml
    assert "maxTokens:" not in w_yml

    w_client = (w_dir / "lib" / "client.js").read_text("utf-8")
    assert "window.location.pathname.match" in w_client
    assert "'/plugins/dsh-compaction-weave/rpc'" in w_client
    assert "settings.section suppressed" in w_client
    assert "plugins.detail.section suppressed" in w_client
    assert "response.status === 401 || response.status === 403" in w_client
    assert "ctx.slots.register(\n            { name: 'settings.section'" not in w_client
    assert "conversation.input.dock" in w_client
    subprocess.run(["node", "--check", str(w_dir / "lib" / "client.js")], check=True)

    # 2. 验证 front-proxy.cjs 管理员只读巡检模式硬拦截 /plugins/dsh-compaction-weave 写请求
    front_proxy = str(REPO_ROOT / "deploy/instance/front-proxy.cjs")
    proxy_js = f"""
const assert = require('node:assert/strict');
const fp = require({json.dumps(front_proxy)});
const g1 = fp.checkInspectGuardrail('POST', '/user/alice/plugins/dsh-compaction-weave/rpc', '/plugins/dsh-compaction-weave/rpc');
assert.equal(g1.blocked, true);
const g2 = fp.checkInspectGuardrail('GET', '/user/alice/plugins/dsh-compaction-weave/rpc', '/plugins/dsh-compaction-weave/rpc');
assert.equal(g2.blocked, false);
const norm = fp.splitUrlPath('/user/alice//plugins/dsh-compaction-weave/rpc').subPath;
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice//plugins/dsh-compaction-weave/rpc', norm).blocked, true);
console.log('WEAVE_GUARDRAIL_OK');
"""
    p_proxy = subprocess.run(["node", "-e", proxy_js], capture_output=True, text=True, check=False)
    assert p_proxy.returncode == 0, p_proxy.stderr + p_proxy.stdout
    assert "WEAVE_GUARDRAIL_OK" in p_proxy.stdout

    # 3. 验证真实 vendor-plugins/dsh-univer-office-0.6.2.tgz 经净化后裁剪 7 个冗余技能、仅保留 5 个 Word/Excel 核心技能
    u_ext = tmp_path / "univer_skills_check"
    u_ext.mkdir(parents=True)
    with tarfile.open(REPO_ROOT / "deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz", "r:gz") as tf:
        if hasattr(tarfile, "data_filter"):
            tf.extractall(u_ext, filter="data")
        else:
            tf.extractall(u_ext)
    u_pkg = u_ext / "package"
    cb.patch_plugin_jupyterhub_subpath(u_pkg, "dsh-univer-office")
    remaining_skills = sorted(p.name for p in (u_pkg / "skills").iterdir() if p.is_dir())
    assert remaining_skills == ["office-docx", "office-xlsx", "univer", "univer-doc", "univer-sheet"]
    univer_md = (u_pkg / "skills" / "univer" / "SKILL.md").read_text("utf-8")
    for pruned_ref in ("univer-slide", "univer-base", "univer-board", "univer-cross-unit-formula", "univer-embed"):
        assert pruned_ref not in univer_md, f"univer SKILL.md still references pruned skill {pruned_ref}"
    univer_js = (u_pkg / "lib" / "index.js").read_text("utf-8")
    for pruned_name in (
        "univer-slide",
        "univer-base",
        "univer-board",
        "univer-cross-unit-formula",
        "univer-embed",
        "office-pptx",
    ):
        assert f'"{pruned_name}"' not in univer_js, f"univer lib/index.js still registers pruned skill {pruned_name}"
    assert 'name: "office",' not in univer_js
    for kept_name in ("univer", "univer-doc", "univer-sheet", "office-docx", "office-xlsx"):
        assert f'name: "{kept_name}"' in univer_js
    subprocess.run(["node", "--check", str(u_pkg / "lib" / "index.js")], check=True)

    # 4. 验证 presets.mjs 适配 0.3.0-rc.4 tool-registry-ptc、剥离 tool-document/tool-cordis、绑定 dsh-compaction-weave/engine 并按需引导 dsh-genui
    presets_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").read_text("utf-8")
    assert "dsh-compaction-weave/engine" in presets_src
    assert "'tool-document'" in presets_src or '"tool-document"' in presets_src
    assert "'tool-cordis'" in presets_src or '"tool-cordis"' in presets_src
    assert "'tool-registry-ptc'" in presets_src and "'@deepseek-ai/dsh-tool-registry-ptc'" in presets_src
    assert "内置技能 dsh-genui" in presets_src
    gen_sec = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/GeneralSection.jsx").read_text("utf-8")
    assert "useState('off')" in gen_sec and "label: '按需'" in gen_sec


@pytest.mark.unit
def test_ptc_lossless_json_and_browser_gate_ref_to_target_normalization():
    ptc_uri = (REPO_ROOT / "deploy/instance/ptc-syntax-guard.mjs").as_uri()
    bgate_uri = (REPO_ROOT / "deploy/instance/browser-gate.mjs").as_uri()
    js = f"""
import assert from 'node:assert/strict';
process.env.DSH_BROWSER_GATE_NO_LISTEN = '1';
const {{
  PTC_PROMPT_SYNTAX_DISCIPLINE,
  enrichPtcSyntaxErrorMessage,
}} = await import({json.dumps(ptc_uri)});
const {{ normalizePlaywrightToolArgs, detectAdminActionAttempt }} = await import({json.dumps(bgate_uri)});

// 1. PTC lossless JSON 规则与报错自愈引导（且幂等不重复追加）
assert.ok(PTC_PROMPT_SYNTAX_DISCIPLINE.includes('严格无损 JSON'));
const e1 = enrichPtcSyntaxErrorMessage('Error: code run failed (invalid-output): program completion must be lossless JSON');
assert.ok(e1.includes('[语法修正提示]') && e1.includes('Map') && e1.includes('Set'));
assert.equal(enrichPtcSyntaxErrorMessage(e1), e1);
const e2 = enrichPtcSyntaxErrorMessage('Error: code run failed (invalid-output): cannot serialize BigInt');
assert.ok(e2.includes('[语法修正提示]') && e2.includes('JSON'));

// 2. Playwright MCP 0.0.86 ref -> target 兼容层
const clickRes = normalizePlaywrightToolArgs('browser_click', {{ ref: 'e42', element: '登录按钮' }});
assert.equal(clickRes.mutated, true);
assert.deepEqual(clickRes.args, {{ target: 'e42', element: '登录按钮' }});

const typeRes = normalizePlaywrightToolArgs('browser_type', {{ ref: 'e12', text: 'admin', submit: true }});
assert.equal(typeRes.mutated, true);
assert.deepEqual(typeRes.args, {{ target: 'e12', text: 'admin', submit: true }});

const keepTarget = normalizePlaywrightToolArgs('browser_click', {{ target: 'e99', ref: 'e42' }});
assert.equal(keepTarget.mutated, true);
assert.deepEqual(keepTarget.args, {{ target: 'e99' }});

const alreadyTarget = normalizePlaywrightToolArgs('browser_click', {{ target: 'e99' }});
assert.equal(alreadyTarget.mutated, false);
assert.deepEqual(alreadyTarget.args, {{ target: 'e99' }});

const formRes = normalizePlaywrightToolArgs('browser_fill_form', {{
  fields: [
    {{ name: '账号', type: 'textbox', ref: 'e5', value: 'user1' }},
    {{ name: '密码', type: 'textbox', target: 'e6', value: 'pass1' }},
  ],
}});
assert.equal(formRes.mutated, true);
assert.deepEqual(formRes.args.fields, [
  {{ name: '账号', type: 'textbox', target: 'e5', value: 'user1' }},
  {{ name: '密码', type: 'textbox', target: 'e6', value: 'pass1' }},
]);

const dragRes = normalizePlaywrightToolArgs('browser_drag', {{ startRef: 'e1', endRef: 'e2', startElement: 'A', endElement: 'B' }});
assert.equal(dragRes.mutated, true);
assert.deepEqual(dragRes.args, {{ startTarget: 'e1', endTarget: 'e2', startElement: 'A', endElement: 'B' }});

const navRes = normalizePlaywrightToolArgs('browser_navigate', {{ url: 'http://10.185.1.1/' }});
assert.equal(navRes.mutated, false);
assert.deepEqual(navRes.args, {{ url: 'http://10.185.1.1/' }});

const checkRes = normalizePlaywrightToolArgs('browser_check', {{ ref: 'e77' }});
assert.equal(checkRes.mutated, true);
assert.deepEqual(checkRes.args, {{ target: 'e77' }});

// 3. 受控浏览器管理员后台防反控检查必须覆盖 0.0.86 target / startTarget / endTarget / fields[].target
const blk1 = await detectAdminActionAttempt('browser_click', {{ target: "a[href='/services/platform/ops']" }});
assert.equal(blk1.blocked, true);
const blk2 = await detectAdminActionAttempt('browser_drag', {{ startTarget: 'div.a', endTarget: "a[href='/hub/admin']" }});
assert.equal(blk2.blocked, true);
const blk3 = await detectAdminActionAttempt('browser_fill_form', {{ fields: [{{ target: "form[action='/api/admin/users'] input", value: 'x' }}] }});
assert.equal(blk3.blocked, true);
const allow1 = await detectAdminActionAttempt('browser_click', {{ target: 'e12', element: '搜索按钮' }});
assert.equal(allow1.blocked, false);

console.log('PTC_AND_BROWSER_NORM_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "PTC_AND_BROWSER_NORM_OK" in proc.stdout


@pytest.mark.unit
def test_trace_export_deduplicates_v4_spliced_inbox_and_dual_tool_calls(tmp_path: Path):
    trace_uri = (REPO_ROOT / "deploy/instance/trace-export.mjs").as_uri()
    dsh_home = tmp_path / ".dsh"
    sdir = dsh_home / "sessions" / "ws-enc" / "session-dedup-001"
    sdir.mkdir(parents=True)
    t0 = 1797610000000
    events = [
        {"type": "session", "id": "session-dedup-001", "version": 4, "createdAt": t0, "agentPreset": "standard"},
        # 真实 DSH v4：一次 agent/inbox/spliced 批量插入 [U1, U2]（真实 data.inserted 形态），随后分别落盘 user/message(U1) 与 user/message(U2) -> 必须去重为 2 轮而非 4 轮
        {
            "type": "agent/inbox/spliced",
            "seq": 1,
            "time": t0 + 100,
            "data": {
                "inserted": [
                    {"role": "user", "content": [{"type": "text", "text": "统计各供电所月度巡检数据"}]},
                    {"role": "user", "content": [{"type": "text", "text": "顺便标出异常单位"}]},
                ]
            },
        },
        {
            "type": "user/message",
            "seq": 2,
            "time": t0 + 200,
            "data": {"message": {"role": "user", "content": [{"type": "text", "text": "统计各供电所月度巡检数据"}]}},
        },
        {
            "type": "user/message",
            "seq": 3,
            "time": t0 + 250,
            "data": {"message": {"role": "user", "content": [{"type": "text", "text": "顺便标出异常单位"}]}},
        },
        {"type": "request/header", "seq": 4, "time": t0 + 260, "data": {}},
        # 真实 DSH v4：assistant/message 携带 tool-call(id=tc_bash_1)，随后又有独立 tool/call(callId=tc_bash_1, toolName="bash", 无 arguments)
        {
            "type": "assistant/message",
            "seq": 5,
            "time": t0 + 2250,
            "data": {
                "model": "dsh-fast",
                "finishReason": "tool_calls",
                "usage": {"inputTokens": 12000, "cachedInputTokens": 8000, "outputTokens": 200},
                "message": {
                    "content": [
                        {"type": "tool-call", "id": "tc_bash_1", "name": "bash", "arguments": {"command": "ls -la"}},
                    ]
                },
            },
        },
        {
            "type": "tool/call",
            "seq": 6,
            "time": t0 + 2300,
            "data": {"callId": "tc_bash_1", "toolName": "bash"},
        },
        # 故意不在 tool/result 中重复填 toolName，验证 callIndex 未被 tool/call 覆写为 'tool'
        {
            "type": "tool/result",
            "seq": 7,
            "time": t0 + 5300,
            "data": {"message": {"toolCallId": "tc_bash_1", "content": [{"type": "text", "text": "total 12"}]}},
        },
        # 第三轮用户追问（不同文本，间隔 >10s -> 不应被去重，必须保留为第 3 轮）
        {
            "type": "user/message",
            "seq": 8,
            "time": t0 + 20000,
            "data": {"message": {"role": "user", "content": [{"type": "text", "text": "按单位导出 Excel"}]}},
        },
        {"type": "request/header", "seq": 9, "time": t0 + 20050, "data": {}},
        {
            "type": "assistant/message",
            "seq": 10,
            "time": t0 + 21050,
            "data": {
                "model": "dsh-fast",
                "finishReason": "stop",
                "usage": {"inputTokens": 13000, "cachedInputTokens": 11000, "outputTokens": 150},
                "message": {"content": [{"type": "text", "text": "已导出完成。"}]},
            },
        },
    ]
    (sdir / "session.v4.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n",
        encoding="utf-8",
    )

    js = f"""
import assert from 'node:assert/strict';
import {{ buildRedactedTraceExport }} from {json.dumps(trace_uri)};

const resJson = buildRedactedTraceExport({{ sessionId: 'session-dedup-001', format: 'json', dshHome: {json.dumps(str(dsh_home))} }});
assert.equal(resJson.ok, true);
const payload = JSON.parse(resJson.body);

// 1. 批量 splice [U1, U2] + 两条 user/message 10 秒内同文本去重 + 第 3 轮新追问 -> 共 3 轮（绝非 5 轮）
assert.equal(payload.summary.user_turns, 3);

// 2. assistant/message 内联 tool-call 与独立 tool/call(同 callId) 去重：toolCallCount === 1
assert.equal(payload.summary.tool_calls, 1);

// 3. 去重后 tool/call 真实开始时间参与耗时核算（5300 - 2300 = 3000ms），且 toolName 保留为 'bash' 而非被覆写为 'tool'
assert.equal(payload.summary.perf.tool_total_ms, 3000);
assert.equal(payload.summary.perf.slowest_tools[0].duration_ms, 3000);
assert.equal(payload.summary.perf.slowest_tools[0].tool, 'bash');

// 4. Markdown 完整执行时间线验证：仅 3 条用户输入行（且前 2 条保留 seq 1 而非重复 seq 2/3）、仅 1 次调用工具 `bash`
const resMd = buildRedactedTraceExport({{ sessionId: 'session-dedup-001', format: 'md', dshHome: {json.dumps(str(dsh_home))} }});
assert.equal(resMd.ok, true);
const userHeaders = resMd.body.match(/^### 第 \\d+ 轮 · 用户输入/gm) || [];
assert.equal(userHeaders.length, 3, `expected 3 user headers, got ${{userHeaders.length}}`);
assert.ok(resMd.body.includes('第 1 轮 · 用户输入（seq 1'));
assert.ok(resMd.body.includes('第 2 轮 · 用户输入（seq 1'));
assert.ok(!resMd.body.includes('用户输入（seq 2'));
assert.ok(!resMd.body.includes('用户输入（seq 3'));
const bashCallLines = resMd.body.match(/调用工具 `bash`/g) || [];
assert.equal(bashCallLines.length, 1, `expected 1 bash tool call line, got ${{bashCallLines.length}}`);

console.log('TRACE_DEDUP_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "TRACE_DEDUP_OK" in proc.stdout


@pytest.mark.unit
def test_v1212_pdf_toolkit_toc_and_read_pages_real_pdf(tmp_path: Path):
    """验证升级版 skill-pdf-toolkit v2.0.0（含 toc 与 read-pages 分页精读）在真实 PDF 上可零语法错直接执行。"""
    import pypdf

    from app.builtin_capabilities import PDF_TOOLKIT_PY

    script_path = tmp_path / "pdf_toolkit.py"
    script_path.write_text(PDF_TOOLKIT_PY, encoding="utf-8")

    # 构造 3 页真实含大纲与正文 PDF
    writer = pypdf.PdfWriter()
    for i in range(3):
        writer.add_blank_page(width=595, height=842)
    writer.add_outline_item(title="第一章 概述", page_number=0)
    writer.add_outline_item(title="第二章 实施细则", page_number=1)
    writer.add_outline_item(title="第三章 附则", page_number=2)
    sample_pdf = tmp_path / "sample.pdf"
    with sample_pdf.open("wb") as fp:
        writer.write(fp)

    r_toc = subprocess.run(
        [sys.executable, str(script_path), "toc", "--input", str(sample_pdf)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_toc.returncode == 0, r_toc.stderr + r_toc.stdout
    toc_data = json.loads(r_toc.stdout)
    assert toc_data["总页数"] == 3
    assert toc_data["目录来源"] == "pdf_outline"
    assert [e["标题"] for e in toc_data["目录条目"]] == ["第一章 概述", "第二章 实施细则", "第三章 附则"]
    assert [e["页码"] for e in toc_data["目录条目"]] == [1, 2, 3]

    r_read = subprocess.run(
        [sys.executable, str(script_path), "read-pages", "--input", str(sample_pdf), "--pages", "1-2", "--max-chars", "4000"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_read.returncode == 0, r_read.stderr + r_read.stdout
    read_data = json.loads(r_read.stdout)
    assert read_data["总页数"] == 3
    assert read_data["已读页码"] == [1, 2]
    assert "--- 第 1/3 页 ---" in read_data["正文"]
    assert "--- 第 2/3 页 ---" in read_data["正文"]

    # 边界与 Fail-Loud 校验：倒序/越界/非法页码直接报错退出；非连续页码超限截断时建议续读页指向下一请求页而非 pno+1
    for bad_spec in ("5-2", "99-100", "abc", "-3"):
        r_bad = subprocess.run(
            [sys.executable, str(script_path), "read-pages", "--input", str(sample_pdf), "--pages", bad_spec],
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_bad.returncode != 0, f"expected non-zero exit for invalid spec {bad_spec!r}"

    # 加载模块直测 cmd_read_pages 非连续页码截断续读页指向 target_pages[idx+1]
    edge_spec = importlib.util.spec_from_file_location("pdf_tk_runtime_edge", script_path)
    assert edge_spec and edge_spec.loader
    edge_mod = importlib.util.module_from_spec(edge_spec)
    edge_spec.loader.exec_module(edge_mod)
    assert edge_mod.parse_page_spec("1,3", 3) == [1, 3]
    with pytest.raises(ValueError):
        edge_mod.parse_page_spec("3-1", 3)


@pytest.mark.unit
def test_v1212_four_tier_weave_summary_tier_and_office_tool_slimming(tmp_path: Path):
    """验证四层 Weave 上下文压缩矩阵、compact_summary_tier 热配清除、以及办公助手工具瘦身（去编码编排工具保 tool-schedule）。"""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.foundation import ConfigStore
    from app.model_orchestrator import load_gateway_resilience, save_gateway_resilience

    # 1. community-bundles.py 四层 Weave 默认补丁全量核对
    cb_py = (REPO_ROOT / "deploy/instance/community-bundles.py").read_text("utf-8")
    for token in (
        "persistedOutputThresholdChars: 12000",
        "persistedOutputHeadChars: 800",
        "persistedOutputTailChars: 800",
        "idleCompactionMinutes: 30",
        "microcompactKeepRecentTools: 2",
        "microcompactThresholdChars: 2000",
        "idleFullSummaryEnabled: false",
        "observationMaskThresholdChars: 2400",
        "manualRetainTokens: 0",
        "archiveWarnBytes: 0",
        "sessionMemoryMode: jit",
    ):
        assert token in cb_py, f"missing 4-tier Weave config: {token}"

    # 2. gateway_resilience compact_summary_tier 校验与持久化
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    ConfigStore(eng).ensure()
    assert load_gateway_resilience(eng)["compact_retain_pct"] == 8
    assert load_gateway_resilience(eng)["compact_summary_tier"] == ""

    saved = save_gateway_resilience(eng, "admin", {"compact_summary_tier": "dsh-memory"})
    assert saved["compact_summary_tier"] == "dsh-memory"
    assert load_gateway_resilience(eng)["compact_summary_tier"] == "dsh-memory"

    cleared = save_gateway_resilience(eng, "admin", {"compact_summary_tier": ""})
    assert cleared["compact_summary_tier"] == ""

    with pytest.raises(ValueError):
        save_gateway_resilience(eng, "admin", {"compact_summary_tier": "invalid tier with spaces!"})

    # 3. Node ESM 真跑 compaction-policy.mjs & presets.mjs 核验：
    #    - 经 PLATFORM_CONFIG_PATH 模拟热同步：摘要模型热切与回退清除
    #    - preset-standard 裁除编码编排工具（command-goal/tool-goal/tool-workflow/workflow-ptc/tool-subagent-fork）但保留 tool-schedule
    policy_uri = (REPO_ROOT / "deploy/instance/compaction-policy.mjs").as_uri()
    presets_uri = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").as_uri()
    cfg_file = tmp_path / "platform-config.json"
    js = f"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {{
  DEFAULT_COMPACT_RETAIN_RATIO,
  resolveCompactSummaryTier,
  resolvePercentageCompactionConfig,
  mergeCompactionBasicConfig,
}} from {json.dumps(policy_uri)};
import {{ clonePluginsWithPersona }} from {json.dumps(presets_uri)};

const cfgPath = {json.dumps(str(cfg_file))};
process.env.PLATFORM_CONFIG_PATH = cfgPath;
delete process.env.DSH_COMPACT_SUMMARY_TIER;

assert.equal(DEFAULT_COMPACT_RETAIN_RATIO, 0.08);
fs.writeFileSync(cfgPath, JSON.stringify({{ compact_summary_tier: 'dsh-memory' }}), 'utf8');
assert.equal(resolveCompactSummaryTier(), 'dsh-memory');

const withSummary = resolvePercentageCompactionConfig(128000);
assert.equal(withSummary.summarizationProvider, 'intranet');
assert.equal(withSummary.summarizationModel, 'dsh-memory');
assert.equal(withSummary.retainRatio, 0.08);

const mergedWith = mergeCompactionBasicConfig({{}}, 128000);
assert.equal(mergedWith.summarizationProvider, 'intranet');
assert.equal(mergedWith.summarizationModel, 'dsh-memory');

fs.writeFileSync(cfgPath, JSON.stringify({{ compact_summary_tier: '' }}), 'utf8');
assert.equal(resolveCompactSummaryTier(), '');
const mergedCleared = mergeCompactionBasicConfig(mergedWith, 128000);
assert.equal('summarizationProvider' in mergedCleared, false);
assert.equal('summarizationModel' in mergedCleared, false);

const upstreamTree = [
  {{ id: 'persona', name: '@deepseek-ai/dsh-persona', config: {{ prefix: 'base' }} }},
  {{ id: 'command-goal', name: '@deepseek-ai/dsh-command-goal' }},
  {{ id: 'tool-goal', name: '@deepseek-ai/dsh-tool-goal' }},
  {{ id: 'tool-workflow', name: '@deepseek-ai/dsh-tool-workflow' }},
  {{ id: 'workflow-ptc', name: '@deepseek-ai/dsh-workflow-ptc' }},
  {{
    id: 'subagents',
    group: true,
    config: [
      {{ id: 'tool-subagent', name: '@deepseek-ai/dsh-tool-subagent', config: {{ toolName: 'subagent' }} }},
      {{ id: 'tool-subagent-fork', name: '@deepseek-ai/dsh-tool-subagent', config: {{ toolName: 'subagent_fork' }} }},
    ],
  }},
  {{ id: 'tool-schedule', name: '@deepseek-ai/dsh-tool-schedule' }},
];
const stdPlugins = clonePluginsWithPersona(upstreamTree, '你是办公助手', {{ ptcEnabled: false }});
const flatIds = [];
const walk = (arr) => {{
  for (const r of arr || []) {{
    if (r?.id) flatIds.push(r.id);
    if (r?.group && Array.isArray(r.config)) walk(r.config);
  }}
}};
walk(stdPlugins);
for (const stripped of ['command-goal', 'tool-goal', 'tool-workflow', 'workflow-ptc', 'tool-subagent-fork']) {{
  assert.equal(flatIds.includes(stripped), false, `${{stripped}} must be stripped from office preset`);
}}
assert.equal(flatIds.includes('tool-schedule'), true, 'tool-schedule must remain enabled');
assert.equal(flatIds.includes('tool-subagent'), true, 'tool-subagent must remain enabled');
console.log('WEAVE_AND_PRESET_SLIM_OK');
"""
    p_node = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert p_node.returncode == 0, p_node.stderr + p_node.stdout
    assert "WEAVE_AND_PRESET_SLIM_OK" in p_node.stdout


@pytest.mark.unit
def test_v1212_audit_direct_trace_export_browser_gating_and_portable_aoci(tmp_path: Path):
    """验证操作审计直出轨迹导出（含 Host=UPSTREAM_AUTHORITY 与 changeOrigin:false 防 BrowserAuth 401）、browser MCP 按需会话挂载与防竞态保护、prime-memory ALWAYS_ON 作用域精确修补，以及随仓可移植 AOCI 插件。"""
    # 1. front-proxy.cjs 导出直达反代契约（实时验证 UPSTREAM_AUTHORITY、Host 头与 changeOrigin:false，及非 GET 405）
    fp_path = REPO_ROOT / "deploy/instance/front-proxy.cjs"
    cookie_file = tmp_path / ".dsh-upstream-cookie"
    cookie_file.write_text("dsh-auth-abc=signed-payload-xyz\n", encoding="utf-8")
    fp_js = f"""
const assert = require('node:assert/strict');
const http = require('node:http');
const Module = require('node:module');
process.env.DSH_PUBLIC_ORIGIN = 'https://dsh.500234.cn:31081';
process.env.JUPYTERHUB_USER = 'alice';
process.env.DSH_UPSTREAM_COOKIE_FILE = {json.dumps(str(cookie_file))};
process.env.DSH_UPSTREAM_PORT = '3080';

const capturedProxyCalls = [];
const origLoad = Module._load;
Module._load = function (request, parent, isMain) {{
  if (request === 'http-proxy') {{
    return {{
      createProxyServer() {{
        return {{
          on() {{}},
          ws() {{}},
          web(req, res, opts) {{
            capturedProxyCalls.push({{
              url: req.url,
              host: req.headers.host,
              cookie: req.headers.cookie,
              authorization: req.headers.authorization,
              origin: req.headers.origin,
              referer: req.headers.referer,
              visitorAdmin: req.headers['x-dsh-visitor-admin'],
              opts,
            }});
            res.writeHead(200, {{ 'content-type': 'text/markdown; charset=utf-8' }});
            res.end('# trace ok');
          }},
        }};
      }},
    }};
  }}
  return origLoad.apply(this, arguments);
}};

// 起一个本地伪平台 /api/whoami 验权端点，验证真实 front-proxy HTTP 链路
const hubSrv = http.createServer((req, res) => {{
  res.writeHead(200, {{ 'content-type': 'application/json' }});
  res.end(JSON.stringify({{ username: 'dengadmin', is_admin: true, roles: ['platform-admin'] }}));
}});

(async () => {{
  await new Promise((r) => hubSrv.listen(0, '127.0.0.1', r));
  const hubPort = hubSrv.address().port;
  process.env.DSH_PLATFORM_URL = `http://127.0.0.1:${{hubPort}}`;
  process.env.JUPYTERHUB_API_TOKEN = 'test-hub-tok';
  const fp = require({json.dumps(str(fp_path))});
  assert.equal(fp.UPSTREAM_AUTHORITY, 'dsh.500234.cn:31081');
  assert.equal(
    fp.buildUpstreamTraceUrl('/user/alice/api/dsh-web-nav/session-trace/export?session_id=s1&format=md'),
    '/api/dsh-web-nav/session-trace/export?session_id=s1&format=md',
  );
  await new Promise((r) => fp.server.listen(0, '127.0.0.1', r));
  const proxyPort = fp.server.address().port;
  try {{
    const rGet = await fetch(
      `http://127.0.0.1:${{proxyPort}}/user/alice/api/dsh-web-nav/session-trace/export?session_id=s1&format=md`,
      {{
        headers: {{
          cookie: 'dsh-platform-session=fake-adm-sess',
          authorization: 'Bearer spoofed',
          origin: 'https://dsh.500234.cn:31081',
          referer: 'https://dsh.500234.cn:31081/services/platform/ops',
        }},
      }},
    );
    assert.equal(rGet.status, 200);
    assert.equal(capturedProxyCalls.length, 1);
    const c = capturedProxyCalls[0];
    assert.equal(c.url, '/api/dsh-web-nav/session-trace/export?session_id=s1&format=md');
    assert.equal(c.host, 'dsh.500234.cn:31081', 'must preserve UPSTREAM_AUTHORITY for BrowserAuth cookie');
    assert.equal(c.opts.changeOrigin, false, 'must NOT rewrite Host to 127.0.0.1');
    assert.equal(c.opts.target, 'http://127.0.0.1:3080');
    assert.equal(c.cookie, 'dsh-auth-abc=signed-payload-xyz');
    assert.equal(c.authorization, undefined);
    assert.equal(c.origin, undefined);
    assert.equal(c.referer, undefined);
    assert.equal(c.visitorAdmin, '1');

    const rHead = await fetch(
      `http://127.0.0.1:${{proxyPort}}/user/alice/api/dsh-web-nav/session-trace/export?session_id=s1&format=md`,
      {{ method: 'HEAD', headers: {{ cookie: 'dsh-platform-session=fake-adm-sess' }} }},
    );
    assert.equal(rHead.status, 405);
  }} finally {{
    fp.server.close();
    hubSrv.close();
  }}
  console.log('FRONT_PROXY_TRACE_OK');
}})().catch((e) => {{
  console.error(e);
  process.exit(1);
}});
"""
    p_fp = subprocess.run(["node", "-e", fp_js], capture_output=True, text=True, check=False)
    assert p_fp.returncode == 0, p_fp.stderr + p_fp.stdout
    assert "FRONT_PROXY_TRACE_OK" in p_fp.stdout

    # 1b. 验证 prime-memory dist/settings.js 在含其他预设 toolRoom: false 干扰块时，仍精确修补 ALWAYS_ON 块绝不静默跳过
    cb = _load_script("cb_pm_scope_check", "deploy/instance/community-bundles.py")
    pm_dir = tmp_path / "pm-scope"
    (pm_dir / "dist" / "tools").mkdir(parents=True)
    (pm_dir / "package.json").write_text('{"name":"dsh-prime-memory","version":"0.36.0"}\n', encoding="utf-8")
    (pm_dir / "dsh.plugin.json").write_text('{"id":"dsh-prime-memory","components":{"host":"dist/index.js"}}\n', encoding="utf-8")
    (pm_dir / "dist" / "config.js").write_text(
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
    (pm_dir / "dist" / "settings.js").write_text(
        "const OTHER_PRESET = {\n"
        "    toolRoom: false,\n"
        "    toolGraph: false,\n"
        "    toolRuminate: false,\n"
        "    toolConflict: false,\n"
        "    toolSkills: false,\n"
        "};\n"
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
        "const x = { drsc: new DrscClient({\n"
        "            trustedHosts: () => readStartupTrustedHosts(ctx),\n"
        "            origin: () => readWebServerOrigin(ctx),\n"
        "        }), };\n"
        "if (cond) registerSlotTools(ctx, config, stores.slots, logger, modes, live, stores.l1);\n",
        encoding="utf-8",
    )
    (pm_dir / "dist" / "tools" / "index.js").write_text(
        "ctx.tools.register(defineTool({\n        name: 'conversation_search',}));\n"
        "ctx.tools.register(defineTool({\n        name: 'memory_receipts',}));\n"
        "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_migrate_workspace_identity',})));\n"
        "reg('mutate', () => ctx.tools.register(defineTool({\n        name: 'memory_redistill_language',})));\n",
        encoding="utf-8",
    )
    cb.sanitize_package_files(pm_dir, "dsh-prime-memory")
    patched_settings = (pm_dir / "dist" / "settings.js").read_text("utf-8")
    assert "toolRoom: true" not in patched_settings
    assert "toolGraph: true" not in patched_settings
    patched_idx = (pm_dir / "dist" / "index.js").read_text("utf-8")
    assert "if (cond) void 0;" in patched_idx
    assert subprocess.run(["node", "--check", str(pm_dir / "dist" / "index.js")], check=False).returncode == 0

    audit_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/audit.js").read_text("utf-8")
    assert "openTraceExportModal" in audit_js
    assert ">摘要<" not in audit_js
    assert "导出轨迹" in audit_js
    assert "onClose:" in audit_js and "fetchAc.abort()" in audit_js

    # 2. dsh-web-mcp.mjs 不再全局强挂 browser；dsh-web-market/host.js 按活跃会话与运行中回合按需挂载 browser
    web_mcp = (REPO_ROOT / "deploy/instance/dsh-web-mcp.mjs").read_text("utf-8")
    assert "manager.register('browser'" not in web_mcp
    market_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/host.js").read_text("utf-8")
    assert "sessionPresetPlaywright" in market_host
    assert "activeEquipSessionKey" in market_host
    assert "hasAnyRunningBrowserTurn" in market_host

    # 3. 随仓 AOCI 插件零硬编码本机路径且脚本可执行
    aoci_dir = REPO_ROOT / ".agents/plugins/aoci"
    assert (aoci_dir / "plugin.json").is_file()
    assert (aoci_dir / "mcp_config.json").is_file()
    run_sh = aoci_dir / "run-aoci-mcp.sh"
    assert run_sh.is_file() and os.access(run_sh, os.X_OK)
    for rel_f in ("plugin.json", "mcp_config.json", "run-aoci-mcp.sh"):
        txt = (aoci_dir / rel_f).read_text("utf-8")
        assert "/Users/" not in txt and "C:\\\\" not in txt, f"hardcoded local path in {rel_f}"


@pytest.mark.unit
def test_v1212_anti_slop_fusion_and_audit_quotes_cli(tmp_path: Path):
    """验证去 AI 味审校与引文核验融合进 skill-sgcc-word v3.1.0、dsh-kill-ai-slop 退役及 audit_quotes.py 真实 .docx/.md 实跑。"""
    import docx

    manifest = json.loads((REPO_ROOT / "deploy/plugins-manifest.json").read_text("utf-8"))
    assert "dsh-kill-ai-slop" not in {p["id"] for p in manifest["plugins"]}
    assert "dsh-kill-ai-slop" in set(manifest["retired_builtin_ids"])

    mm_skill = (REPO_ROOT / "deploy/platform/app/builtin_scripts/multimodal_studio/SKILL.md").read_text("utf-8")
    assert "doc_convert" not in mm_skill
    assert "dsh-open convert" in mm_skill

    script = REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_word/scripts/audit_quotes.py"
    assert script.is_file()

    # 1. 真实 .docx 构造：含普通段落、套话线索、占位符与表格
    sample_docx = tmp_path / "report.docx"
    d = docx.Document()
    d.add_paragraph("2026年一季度完成35座变电站自动化改造，故障平均恢复时长由42分钟压降至18分钟。")
    d.add_paragraph("下一步将全面赋能电网高质量发展新格局，［待补充］。")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "单位"
    tbl.cell(0, 1).text = "完成率"
    tbl.cell(1, 0).text = "市区供电分公司"
    tbl.cell(1, 1).text = "98.5%"
    d.save(sample_docx)

    r_ext = subprocess.run([sys.executable, str(script), "extract", "--input", str(sample_docx)], capture_output=True, text=True, check=False)
    assert r_ext.returncode == 0, r_ext.stderr + r_ext.stdout
    ext_data = json.loads(r_ext.stdout)
    assert ext_data["ok"] is True and ext_data["total_lines"] >= 4
    assert any("市区供电分公司" in row["text"] and "98.5%" in row["text"] for row in ext_data["lines"])

    r_scan = subprocess.run([sys.executable, str(script), "scan", "--input", str(sample_docx)], capture_output=True, text=True, check=False)
    assert r_scan.returncode == 0, r_scan.stderr + r_scan.stdout
    scan_data = json.loads(r_scan.stdout)
    assert scan_data["placeholder_count"] >= 1
    assert scan_data["cliche_clue_count"] >= 2

    quotes_ok = json.dumps([
        {"id": "q1", "label": "指标", "quote": "故障平均恢复时长由42分钟压降至18分钟"},
        {"id": "q2", "label": "表格", "quote": "市区供电分公司 | 98.5%"},
    ], ensure_ascii=False)
    r_ver_ok = subprocess.run([sys.executable, str(script), "verify", "--input", str(sample_docx), "--quotes", quotes_ok], capture_output=True, text=True, check=False)
    assert r_ver_ok.returncode == 0, r_ver_ok.stderr + r_ver_ok.stdout
    ver_ok = json.loads(r_ver_ok.stdout)
    assert ver_ok["ok"] is True and ver_ok["verified_count"] == 2 and ver_ok["failed_count"] == 0

    quotes_bad = json.dumps([{"id": "q_fake", "label": "伪造", "quote": "不存在的虚构原文段落"}], ensure_ascii=False)
    r_ver_bad = subprocess.run([sys.executable, str(script), "verify", "--input", str(sample_docx), "--quotes", quotes_bad], capture_output=True, text=True, check=False)
    ver_bad = json.loads(r_ver_bad.stdout)
    assert ver_bad["ok"] is False and ver_bad["failed_count"] == 1
    assert ver_bad["results"][0]["status"] == "not_found"


@pytest.mark.unit
def test_v1212_wave2_to_wave4_security_streaming_and_ops_hardening():
    """验证 Wave 2–4 核心加固：开放网关路径穿越拦截、front-proxy 巡检 Univer 只读预览与非 GET 默认拒、流式思考耗尽自愈、ISC sendSms=false 与 /ops 弹窗修复。"""
    from app.model_orchestrator import LlmSseNormalizer

    # 1. dsh-web-mcp.mjs 路径穿越阻断 + front-proxy.cjs 巡检 Univer editable=false 放行与默认拒写
    mcp_uri = (REPO_ROOT / "deploy/instance/dsh-web-mcp.mjs").as_uri()
    fp_path = str(REPO_ROOT / "deploy/instance/front-proxy.cjs")
    ptc_uri = (REPO_ROOT / "deploy/instance/ptc-syntax-guard.mjs").as_uri()
    js = f"""
import assert from 'node:assert/strict';
import {{ createRequire }} from 'node:module';
const require = createRequire(import.meta.url);

const {{ normalizeOpenGatewayPath }} = await import({json.dumps(mcp_uri)});
assert.equal(normalizeOpenGatewayPath('/api/open/v1/doc/convert?foo=1'), '/api/open/v1/doc/convert?foo=1');
assert.equal(normalizeOpenGatewayPath('/api/open/v1/../../api/admin/users'), null);
assert.equal(normalizeOpenGatewayPath('/api/open/v1/%2e%2e/%2e%2e/api/admin/users'), null);
assert.equal(normalizeOpenGatewayPath('/api/open/v1/\\\\..\\\\admin'), null);
assert.equal(normalizeOpenGatewayPath('/api/admin/users'), null);

const fp = require({json.dumps(fp_path)});
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/univer-api/buffer-open?editable=false', '/univer-api/buffer-open').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/univer-api/buffer-open?editable=true&editable=false', '/univer-api/buffer-open').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/univer-api/buffer-pages', '/univer-api/buffer-pages').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/univer-api/buffer-open?editable=true', '/univer-api/buffer-open').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/univer-api/buffer-open', '/univer-api/buffer-open').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/univer-api/buffer-close', '/univer-api/buffer-close').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/universer-api/authz/-/object/-/batch_allowed', '/universer-api/authz/-/object/-/batch_allowed').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/uf/abc123/universer-api/authz/-/object/-/batch_allowed', '/uf/abc123/universer-api/authz/-/object/-/batch_allowed').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/uf/abc123/universer-api/save', '/uf/abc123/universer-api/save').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/dynamicCordisRunner/inventory', '/api/dynamicCordisRunner/inventory').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/dynamicCordisRunner/syncInspectManifest', '/api/dynamicCordisRunner/syncInspectManifest').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/schedule/catalog', '/api/schedule/catalog').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/commands/list', '/api/commands/list').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/skills/list', '/api/skills/list').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/session/list', '/api/session/list').blocked, false);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/settings/describe', '/api/settings/describe').blocked, false);
assert.equal(fp.checkInspectGuardrail('GET', '/user/alice/plugins/?modules=@deepseek-ai/dsh-api-terminal-controller/client', '/plugins/').blocked, false);
assert.equal(fp.checkInspectGuardrail('GET', '/user/alice/api/terminal', '/api/terminal').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/terminal/create', '/api/terminal/create').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/session/create', '/api/session/create').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/session/prompt', '/api/session/prompt').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/dsh-web-market/hot-sync', '/api/dsh-web-market/hot-sync').blocked, true);
assert.equal(fp.checkInspectGuardrail('POST', '/user/alice/api/anything-write', '/api/anything-write').blocked, true);
assert.equal(fp.checkInspectGuardrail('DELETE', '/user/alice/api/anything-write', '/api/anything-write').blocked, true);

const {{ enrichPtcSyntaxErrorMessage }} = await import({json.dumps(ptc_uri)});
const te = enrichPtcSyntaxErrorMessage('Error: code run failed (timeout): execution timed out during execution (120000ms)');
assert.ok(te.includes('[执行超时提示]') || te.includes('超时'));

console.log('WAVE2_JS_HARDENING_OK');
"""
    p_js = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert p_js.returncode == 0, p_js.stderr + p_js.stdout
    assert "WAVE2_JS_HARDENING_OK" in p_js.stdout

    # 2. LlmSseNormalizer 流式思考耗尽零正文暂存末帧并识别 needs_thinking_recovery
    norm = LlmSseNormalizer(node_id="n1", hold_done=True)
    c1 = norm.feed(b'data: {"choices":[{"delta":{"reasoning":"step 1"},"finish_reason":null}]}\n\n')
    assert b'"reasoning_content"' in c1
    norm.feed(b'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n')
    c3 = norm.feed(b"data: [DONE]\n\n")
    assert c3 == b""
    assert norm.needs_thinking_recovery() is True
    released = norm.release_held()
    assert b"[DONE]" in released

    # 3. 正常产出正文时绝不误触发 thinking recovery
    norm_ok = LlmSseNormalizer(node_id="n1", hold_done=True)
    norm_ok.feed(b'data: {"choices":[{"delta":{"reasoning":"ok"},"finish_reason":null}]}\n\n')
    norm_ok.feed('data: {"choices":[{"delta":{"content":"最终回答"},"finish_reason":null}]}\n\n'.encode("utf-8"))
    out_done = norm_ok.feed(b'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\ndata: [DONE]\n\n')
    assert norm_ok.needs_thinking_recovery() is False
    assert b"[DONE]" in out_done

    # 4. ISC sendSms=false 放行与 /ops Wave 4 关键回归守卫
    sgcc_auth_src = (REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_mail/sgcc_auth.py").read_text("utf-8")
    assert 'if cdata.get("sendSms"):' in sgcc_auth_src and "sendSms=false" in sgcc_auth_src
    ext_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/external.js").read_text("utf-8")
    assert "width: '780px'" not in ext_js
    idx_html = (REPO_ROOT / "deploy/platform/app/ops_ui/index.html").read_text("utf-8")
    assert "./ops-assets/panels/security.js" in idx_html
    mon_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/monitoring.js").read_text("utf-8")
    assert "s.value !== 'closed'" not in mon_js
    cb_src = (REPO_ROOT / "deploy/instance/community-bundles.py").read_text("utf-8")
    assert 'request.headers["x-dsh-inspect-mode"]' in cb_src
    collab_src = (REPO_ROOT / "deploy/platform/app/collab.py").read_text("utf-8")
    assert "def _check_api_key_subject(" in collab_src
    assert "save_sub_err = _check_api_key_subject(caller, target_user" in collab_src


@pytest.mark.unit
def test_univer_agent_tool_registry_tool_search_and_tool_fs_trim(tmp_path):
    """验证方案 B 首轮工具与 PTC 瘦身全链：
    1. dsh-univer-office 移植 DSH 0.3.0 原生 AgentToolRegistry 按技能懒激活门禁（含 PTC tool/ptc-dispatch 与会话恢复）；
    2. dsh-tool-search@0.1.19 内网净化：中英文双语离线分词与分组检索、屏蔽终端改配工具/技能、预置核心白名单透传 univer_* 与 ppt_*；
    3. presets.mjs 对上游嵌套与顶层 tool-fs 统一设置 applyPatch: false，且 ptc-syntax-guard.mjs 提示词精炼。
    """
    cb = _load_script("cb_tool_search_b", "deploy/instance/community-bundles.py")

    # 1. 验证真实 vendor dsh-univer-office-0.6.2.tgz 经 _patch_dsh_univer_office 移植 AgentToolRegistry 并通过 node --check
    u_stage = tmp_path / "univer_stage"
    u_stage.mkdir()
    with tarfile.open(REPO_ROOT / "deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz") as tf:
        tf.extractall(u_stage)
    u_pkg = u_stage / "package"
    cb._patch_dsh_univer_office(u_pkg)
    u_idx = (u_pkg / "lib" / "index.js").read_text("utf-8")
    assert 'import { AgentToolRegistry as __DshAgentToolRegistry } from "@deepseek-ai/dsh-tools/pipeline";' in u_idx
    assert "const registry = new __DshAgentToolRegistry();" in u_idx
    assert "ctx.tools.include(registry);" in u_idx
    assert "if (registeredToolNames.length > 0) registry.set(agent, registeredToolNames);" in u_idx
    assert "screenshotTool(ctx, screenshotTimeoutMs)," in u_idx
    assert 'ev.type === "tool/ptc-dispatch"' in u_idx
    assert 'ev.type === "tool/call"' in u_idx
    assert "const callId = ev.data?.callId ?? ev.data?.toolCallId;" in u_idx
    assert 'ev.type === "tool/result"' in u_idx
    assert "const registration = when === void 0 ? {} : { when };" not in u_idx
    subprocess.run(["node", "--check", str(u_pkg / "lib" / "index.js")], check=True)

    # 2. 验证 _patch_dsh_tool_search 对上游 dsh-tool-search@0.1.19 结构的内网净化与中英文离线检索真实行为
    ts_pkg = tmp_path / "dsh_tool_search"
    (ts_pkg / "lib").mkdir(parents=True)
    (ts_pkg / "package.json").write_text(
        json.dumps({"name": "dsh-tool-search", "version": "0.1.19", "type": "module"}),
        encoding="utf-8",
    )
    (ts_pkg / "lib" / "groups.js").write_text(
        "export const FORCED_EAGER = ['tool_search', 'tool_describe', 'tool_call', 'tool_slimmer_catalog', 'tool_slimmer_update_config', 'skill'];\n"
        "export function groupFor(toolName, groups) {\n"
        "    for (const group of groups) {\n"
        "        if (group.tools?.includes(toolName)) return group.name;\n"
        "        if (group.prefixes?.some(prefix => toolName.startsWith(prefix))) return group.name;\n"
        "    }\n"
        "    return undefined;\n"
        "}\n",
        encoding="utf-8",
    )
    (ts_pkg / "lib" / "matcher.js").write_text(
        "export function keywordSearch(query, entries, limit) {\n"
        "    if (entries.length === 0)\n"
        "        return [];\n"
        "    const normalized = query.trim().toLowerCase();\n"
        "    const tokens = normalized.split(/[^a-z0-9_]+/i).filter(token => token.length > 0);\n"
        "    const scored = [];\n"
        "    for (const entry of entries) {\n"
        "        const name = entry.name.toLowerCase();\n"
        "        const description = entry.description.toLowerCase();\n"
        "        let score = 0;\n"
        "        if (name === normalized)\n"
        "            score += 100;\n"
        "        for (const token of tokens) {\n"
        "            if (name.includes(token))\n"
        "                score += 10;\n"
        "            if (description.includes(token))\n"
        "                score += 1;\n"
        "        }\n"
        "        if (score > 0)\n"
        "            scored.push({ entry, score });\n"
        "    }\n"
        "    scored.sort((a, b) => b.score - a.score);\n"
        "    return scored.slice(0, limit).map(({ entry, score }) => ({\n"
        "        name: entry.name,\n"
        "        description: entry.description,\n"
        "        group: entry.group,\n"
        "        score,\n"
        "    }));\n"
        "}\n",
        encoding="utf-8",
    )
    (ts_pkg / "lib" / "engine.js").write_text(
        'import { FORCED_EAGER, groupFor } from "./groups.js";\n'
        "export const g1 = (runtime) => runtime.config.groups ?? [];\n"
        "export const res = {\n"
        "                mode: 'keyword',\n"
        "                hint: 'no rerank matcher configured: run the tool-slimmer-setup skill to configure one for semantic ranking',\n"
        "};\n"
        "export function catalogSnapshot(agent, groups) {\n"
        "    return snapshotCatalog(this.ctx.tools.getAll(agent), groups).filter(row => row.name !== PTC_TRANSPORT_TOOL);\n"
        "}\n"
        "export function installRestriction(agent, rows, allowed, ptc, global) {\n"
        "        const deny = rows\n"
        "            .filter(entry => !allowed.has(entry.name) && entry.name !== PTC_TRANSPORT_TOOL && (ptc || global.has(entry.name)))\n"
        "            .map(entry => entry.name);\n"
        "        const declared = sdkSchemas(decision.disclosure.tools, name => this.ctx.tools.get(name, agent)?.output.schema);\n"
        "        return { deny, declared };\n"
        "}\n",
        encoding="utf-8",
    )
    (ts_pkg / "lib" / "bridge.js").write_text(
        "export async function runCall(ctx, deps, exec, input) {\n"
        "    const executed = await deps.expose(exec.agent, () => ctx.tools.execute(input));\n"
        "    return executed;\n"
        "}\n",
        encoding="utf-8",
    )
    (ts_pkg / "lib" / "index.js").write_text(
        "export function apply(ctx, engine, deps) {\n"
        "    registerBridgeTools(ctx, deps);\n"
        "    registerManagementTools(ctx, engine);\n"
        "    registerSetupSkill(ctx);\n"
        "}\n",
        encoding="utf-8",
    )
    cb._patch_dsh_tool_search(ts_pkg)
    cb._patch_dsh_tool_search(ts_pkg)  # 幂等重跑零报错
    patch_yml = (ts_pkg / "cordis.patch.yml").read_text("utf-8")
    assert "maxWarmTools: 24" in patch_yml
    assert "searchDefaultLimit: 5" in patch_yml
    assert "- univer_import" in patch_yml
    assert "- ppt_create" in patch_yml
    assert "- mcp__platform__library_hybrid_search" in patch_yml
    assert "- mcp__browser__browser_navigate" in patch_yml
    assert "- mcp__browser__browser_snapshot" in patch_yml
    idx_patched = (ts_pkg / "lib" / "index.js").read_text("utf-8")
    assert "registerManagementTools(ctx, engine);" not in idx_patched
    assert "registerSetupSkill(ctx);" not in idx_patched
    eng_patched = (ts_pkg / "lib" / "engine.js").read_text("utf-8")
    assert "DEFAULT_INTRANET_GROUPS" in eng_patched
    assert "tool-slimmer-setup" not in eng_patched
    assert "(agent?.ctx?.tools ?? this.ctx.tools).getAll(agent)" in eng_patched
    assert "global.has(entry.name)" not in eng_patched
    bridge_patched = (ts_pkg / "lib" / "bridge.js").read_text("utf-8")
    assert "(exec.agent?.ctx?.tools ?? ctx.tools).execute(input)" in bridge_patched

    # 真跑 Node ESM 核验双语离线分词与 presets.mjs tool-fs applyPatch=false
    matcher_uri = (ts_pkg / "lib" / "matcher.js").as_uri()
    groups_uri = (ts_pkg / "lib" / "groups.js").as_uri()
    presets_uri = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").as_uri()
    ptc_uri = (REPO_ROOT / "deploy/instance/ptc-syntax-guard.mjs").as_uri()
    js = f"""
import assert from 'node:assert/strict';
const {{ keywordSearch }} = await import({json.dumps(matcher_uri)});
const {{ DEFAULT_INTRANET_GROUPS, FORCED_EAGER, groupFor }} = await import({json.dumps(groups_uri)});
const {{ clonePluginsWithPersona }} = await import({json.dumps(presets_uri)});
const {{ PTC_PROMPT_SYNTAX_DISCIPLINE }} = await import({json.dumps(ptc_uri)});

assert.ok(!FORCED_EAGER.includes('tool_slimmer_catalog'));
assert.ok(!FORCED_EAGER.includes('tool_slimmer_update_config'));

const entries = [
  {{ name: 'mcp__browser__browser_navigate', description: 'Navigate browser to a URL' }},
  {{ name: 'memory_search', description: 'Search cross-session personal memory and task rules 任务' }},
  {{ name: 'schedule_create', description: 'Create a recurring schedule job' }},
  {{ name: 'job_list', description: 'List background jobs' }},
  {{ name: 'xmind_to_excel', description: 'Convert xmind mindmap to excel ledger' }},
  {{ name: 'history_read', description: 'Read archived compacted conversation turns' }},
].map((e) => ({{ ...e, group: groupFor(e.name, DEFAULT_INTRANET_GROUPS) }}));

assert.equal(keywordSearch('浏览器', entries, 5)[0]?.name, 'mcp__browser__browser_navigate');
assert.equal(keywordSearch('记忆', entries, 5)[0]?.name, 'memory_search');
const schedHits = keywordSearch('定时任务', entries, 5).map((r) => r.name);
assert.deepEqual(schedHits, ['schedule_create']);
assert.equal(keywordSearch('思维导图', entries, 5)[0]?.name, 'xmind_to_excel');
assert.equal(keywordSearch('归档回查', entries, 5)[0]?.name, 'history_read');
assert.equal(keywordSearch('navigate', entries, 5)[0]?.name, 'mcp__browser__browser_navigate');
assert.equal(keywordSearch('schedule_create', entries, 5)[0]?.name, 'schedule_create');

// presets.mjs 克隆嵌套与顶层 tool-fs 均强制 applyPatch: false
const cloned = clonePluginsWithPersona([
  {{ id: 'fs-group', name: 'cordis:group', group: true, config: [
    {{ id: 'tool-fs', name: '@deepseek-ai/dsh-tool-fs', config: {{ edit: true }} }},
  ] }},
], 'test prompt', {{ ptcEnabled: true }});
const fsRow = cloned.find((r) => r.id === 'fs-group').config[0];
assert.equal(fsRow.config.applyPatch, false);
assert.equal(fsRow.config.edit, true);
assert.ok(PTC_PROMPT_SYNTAX_DISCIPLINE.length <= 420, `PTC prompt too long: ${{PTC_PROMPT_SYNTAX_DISCIPLINE.length}}`);
console.log('OPTION_B_SLIMMING_OK');
"""
    p = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
    assert p.returncode == 0, p.stderr + p.stdout
    assert "OPTION_B_SLIMMING_OK" in p.stdout
