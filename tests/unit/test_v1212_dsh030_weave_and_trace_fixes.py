"""专项单测：DSH 0.3.0-rc.4 + Node 24 底座升级、dsh-compaction-weave@0.8.24 分层压缩、
按窗口比例动态 spill-policy、L0 首轮瘦身（dsh-genui 按需技能 + Univer 5 技能裁剪）以及 3 项真机轨迹缺陷修复
（PTC lossless JSON、Playwright MCP 0.0.86 ref->target 归一、trace-export.mjs 事件去重）。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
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

    # 确认 build_catalog_showcase.py 完整覆盖全部 30 项内置能力（含 3 款新插件）
    showcase_mod = _load_script("showcase_check", "tools/build_catalog_showcase.py")
    from app.catalog import BUILTIN_DIGITAL_EMPLOYEES, BUILTIN_GENERAL_MCPS, BUILTIN_GENERAL_SKILLS, BUILTIN_WORKBENCH_PLUGINS
    all_builtin_ids = {
        *(x["item"] for x in BUILTIN_DIGITAL_EMPLOYEES),
        *(x["item"] for x in BUILTIN_GENERAL_SKILLS),
        *(x["item"] for x in BUILTIN_GENERAL_MCPS),
        *(x["item"] for x in BUILTIN_WORKBENCH_PLUGINS),
    }
    assert len(all_builtin_ids) == 30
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
