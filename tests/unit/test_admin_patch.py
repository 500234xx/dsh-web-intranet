"""F1：管理员补丁只关掉必须上网的能力，并恢复本地原生能力。"""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "instance" / "admin-patch.mjs"

MODELS = json.dumps(
    [{"id": "intranet-chat", "name": "内网对话模型", "contextWindow": 8192}]
)


def _patch(tmp_path):
    out = tmp_path / "admin.patch.yml"
    headless = tmp_path / "headless.patch.yml"
    env = os.environ.copy()
    env.update(
        {
            "DSH_MODEL_BASE_URL": "http://model-gateway:4000/v1",
            "DSH_MODEL_LIST": MODELS,
            "ADMIN_PATCH_PATH": str(out),
            "HEADLESS_PATCH_PATH": str(headless),
        }
    )
    result = subprocess.run(
        ["node", str(SCRIPT)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(out.read_text()), json.loads(headless.read_text())


def test_patch_keeps_local_capabilities_and_drops_branding(tmp_path):
    """用户能用的本地能力留在补丁里；产品名插件走配置中心下发。"""
    patch, _ = _patch(tmp_path)
    disabled = {item["id"] for item in patch if item.get("disabled") is True}
    for kept_off in (
        "deepseek-account",
        "web-search-deepseek",
        "tool-web",
        "ui-settings-web-search",
        "forge",
        "forge-github",
        "forge-session",
        "forge-panel",
        "webhook-github",
        "otel",
        "session-log-deepseek",
        "plugin-package-inventory-deepseek",
    ):
        assert kept_off in disabled
    for restored in (
        "schedule",
        "web-fetch-http",
        # remote.* 服务桥：禁了 web 客户端整条起不来，必须保留
        "api-remotes",
        "remote-access",
    ):
        assert restored not in disabled
    inserted = [
        row["id"]
        for item in patch
        if "insert" in item
        for row in item["insert"]
    ]
    # 一对一替换或去开发者化禁用：上游 UI/服务条目禁用，由 dsh-web-* 插件顶替
    for replaced in (
        "ui-plugin-manager",
        "ui-plugin-market",
        "ui-settings-general",
        "ui-settings-plugins",
        "ui-settings-plugin-inventory",
        "ui-agent-preset",
        "preset-ptc",
        "preset-minimal",
        "ui-model-selection",
        "ui-permission",
        "ui-settings-session-log",
        "ui-sidebar-browser",
        "entry-customization",
        "agent-default-model",
        "ui-settings-models",
        "ui-message-feedback",
        "message-feedback",
        "command-feedback",
        "ui-brand-official",
    ):
        assert replaced in disabled, replaced
    # 严禁在 admin-patch 中覆盖 preset-standard 的 config（否则会抹掉上游 id: "standard" 与完整 plugins 工具树）
    assert all(item.get("id") != "preset-standard" for item in patch)
    # 配置镜像服务 ui-settings 与原生定时任务面板 ui-schedule 保持开启
    assert "ui-settings" not in disabled
    assert "ui-schedule" not in disabled
    # 旧内核兼容层与产品名插件在 web 模式挂载，且 compat 排在 web 专属插件首位
    assert "dsh-web-compat" in inserted
    assert inserted.index("dsh-web-compat") < inserted.index("dsh-web-recover")
    assert "dsh-web-branding" in inserted
    assert "dsh-web-mcp" in inserted
    assert "plugin-market" in inserted
    assert "ui-plugin-market" not in inserted
    assert all(
        item.get("config", {}).get("servers") != {}
        for item in patch
        if item.get("id") == "mcp-manager"
    )


def test_plugin_index_is_prefilled_when_configured(tmp_path):
    """发现页使用部署给定的索引，不另写市场。"""
    out = tmp_path / "admin.patch.yml"
    headless = tmp_path / "headless.patch.yml"
    env = os.environ.copy()
    env.update(
        {
            "DSH_MODEL_BASE_URL": "http://model-gateway:4000/v1",
            "DSH_MODEL_LIST": MODELS,
            "ADMIN_PATCH_PATH": str(out),
            "HEADLESS_PATCH_PATH": str(headless),
            "DSH_PLUGIN_INDEX_URL": "http://verdaccio:4873/index.json",
        }
    )
    result = subprocess.run(
        ["node", str(SCRIPT)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    patch = json.loads(out.read_text())
    market = next(item for item in patch if item.get("id") == "plugin-market" and "config" in item)
    assert market["config"]["indexes"] == ["http://verdaccio:4873/index.json"]


def test_patch_still_points_at_intranet_model_and_replaces_general_settings(tmp_path):
    """默认模型指向内网网关，ui-settings-general 已交由 dsh-web-nav 接管禁用。"""
    patch, headless = _patch(tmp_path)
    provider = next(item for item in patch if item.get("id") == "llm-pi-ai")
    intranet = provider["config"]["providers"]["intranet"]
    assert intranet["baseURL"] == "http://model-gateway:4000/v1"
    assert intranet["apiKeyEnv"] == "DSH_MODEL_API_KEY"
    assert intranet["models"][0]["id"] == "intranet-chat"
    general = next(item for item in patch if item.get("id") == "ui-settings-general")
    assert general.get("disabled") is True
    inserted = [
        row["id"]
        for item in headless
        if "insert" in item
        for row in item["insert"]
    ]
    assert inserted.count("mcp-manager") == 1
    assert "dsh-web-compat" not in inserted


def test_adaptive_compaction_headroom_and_tier_window_propagation(tmp_path):
    """回归验证：单参数 contextWindow 全比例推导 maxTokens 与压缩摘要预算（零硬编码 8192）、无环多跳窗口推导与默认关闭 PTC。"""
    from app.model_orchestrator import derive_model_max_tokens, load_dynamic_tier_defs, validate_and_prepare_tier_defs

    patch, headless = _patch(tmp_path)
    # _patch 默认 MODELS 为 8192 上下文 -> llm-pi-ai 自动推导 maxTokens = floor(8192 * 0.125) = 1024，摘要预算 = max(512, floor(1024 * 0.5)) = 512
    provider = next(item for item in patch if item.get("id") == "llm-pi-ai")
    assert provider["config"]["providers"]["intranet"]["models"][0]["maxTokens"] == 1024

    headless_compaction_entries = [
        item for item in headless if item.get("id") == "compaction-basic"
    ]
    assert len(headless_compaction_entries) == 1
    c_cfg = headless_compaction_entries[0]["config"]
    assert c_cfg == {
        "thresholdRatio": 0.82,
        "headroomTokens": 0,
        "retainRatio": 0.08,
        "maxTokens": 512,
    }
    # Python 与 JS 比例推导公式完全同构（32K→4K、128K→16K、256K→32K）
    assert derive_model_max_tokens(32768) == 4096
    assert derive_model_max_tokens(128000) == 16000
    assert derive_model_max_tokens(131072) == 16384
    assert derive_model_max_tokens(262144) == 32768
    # 纯比例零硬编码余量：对 8K / 32K / 128K / 256K / 1M 任意窗口均严格按 floor(min(W * 0.82, W - O)) 计算
    for win in (8192, 32768, 128000, 131072, 262144, 1048576):
        assert min(int(win * c_cfg["thresholdRatio"]), win - c_cfg["headroomTokens"]) == int(win * 0.82)

    check_js = """
import assert from 'node:assert/strict';
import { deriveModelMaxTokens } from './deploy/instance/compaction-policy.mjs';
import {
  clonePluginsWithPersona,
  patchPresetPluginsCompactionInPlace,
  resolvePercentageCompactionConfig,
} from './deploy/instance/plugins/dsh-web-market/presets.mjs';

assert.equal(deriveModelMaxTokens(32768), 4096);
assert.equal(deriveModelMaxTokens(128000), 16000);
assert.equal(deriveModelMaxTokens(131072), 16384);
assert.equal(deriveModelMaxTokens(262144), 32768);

assert.deepEqual(resolvePercentageCompactionConfig(), {
  thresholdRatio: 0.82,
  headroomTokens: 0,
  retainRatio: 0.08,
  maxTokens: 8000,
});
assert.deepEqual(resolvePercentageCompactionConfig(131072), {
  thresholdRatio: 0.82,
  headroomTokens: 0,
  retainRatio: 0.08,
  maxTokens: 8192,
});
assert.deepEqual(resolvePercentageCompactionConfig(32768), {
  thresholdRatio: 0.82,
  headroomTokens: 0,
  retainRatio: 0.08,
  maxTokens: 2048,
});

const cloned = clonePluginsWithPersona(undefined, '你是助手', { ptcEnabled: false });
const compGroup = cloned.find((r) => r.id === 'compaction');
const compBasic = compGroup.config.find((r) => r.id === 'compaction-basic');
assert.deepEqual(compBasic.config, {
  thresholdRatio: 0.82,
  headroomTokens: 0,
  retainRatio: 0.08,
  maxTokens: 8000,
});

const nativeTree = [
  { id: 'compaction', group: true, config: [{ id: 'compaction-basic', name: '@deepseek-ai/dsh-compaction-basic' }] }
];
const nativeNorm = patchPresetPluginsCompactionInPlace(nativeTree);
assert.equal(nativeNorm, nativeTree);
assert.deepEqual(nativeNorm[0].config[0].config, {
  thresholdRatio: 0.82,
  headroomTokens: 0,
  retainRatio: 0.08,
  maxTokens: 8000,
});
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", check_js],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    # 验证逻辑档位自动从绑定节点、多跳 fallbackTier 及无环保护推导真实 contextWindow，且默认关闭 PTC
    import sqlalchemy as sa
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'pf.db'}")
    pool_map = {
        "qwen38-flash-next": {
            "id": "qwen38-flash-next",
            "name": "Qwen38 Flash",
            "upstream": "qwen38-flash-next",
            "contextWindow": 131072,
            "weight": 1,
        }
    }
    seeds = [
        {"id": "dsh-fast", "name": "极速", "fallbackTier": "dsh-mid", "contextWindow": 128000},
        {"id": "dsh-mid", "name": "中继", "fallbackTier": "dsh-default", "visible_in_chat": False, "contextWindow": 64000},
        {"id": "dsh-default", "name": "思考", "default": "qwen38-flash-next", "contextWindow": 200000},
        {"id": "dsh-cyc-a", "name": "环A", "fallbackTier": "dsh-cyc-b", "visible_in_chat": False, "contextWindow": 32000},
        {"id": "dsh-cyc-b", "name": "环B", "fallbackTier": "dsh-cyc-a", "visible_in_chat": False, "contextWindow": 32000},
    ]
    tiers = load_dynamic_tier_defs(
        eng,
        default_seed_tiers=seeds,
        env_tiers_json="[]",
        default_env_model="dsh-fast",
        pool_map=pool_map,
    )
    by_id = {t["id"]: t for t in tiers}
    assert by_id["dsh-default"]["contextWindow"] == 131072
    assert by_id["dsh-mid"]["contextWindow"] == 131072
    assert by_id["dsh-fast"]["contextWindow"] == 131072
    assert by_id["dsh-cyc-a"]["contextWindow"] == 131072
    assert by_id["dsh-cyc-b"]["contextWindow"] == 131072
    assert by_id["dsh-fast"]["ptc_enabled"] is True
    assert by_id["dsh-default"]["ptc_enabled"] is False
    validated = validate_and_prepare_tier_defs(tiers, prod_name="渝电小信", pool_map=pool_map)
    assert all(t["contextWindow"] == 131072 for t in validated)


def test_ptc_syntax_guard_self_healing_and_prompt_injection():
    """PTC 语法纪律仅注入 --ptc 预设，且 ptcRuntime 对 Expected ',', got ':' 等手滑自动追加中文修正指引。"""
    guard_mod = (ROOT / "deploy" / "instance" / "ptc-syntax-guard.mjs").as_uri()
    presets_mod = (ROOT / "deploy" / "instance" / "plugins" / "dsh-web-market" / "presets.mjs").as_uri()
    script = f"""
import assert from 'node:assert/strict';
import {{
  appendPtcPromptGuardrail,
  enrichPtcSyntaxErrorMessage,
  installPtcRuntimeSyntaxGuard,
  patchPtcProviderRun,
}} from {json.dumps(guard_mod)};
import {{ clonePluginsWithPersona }} from {json.dumps(presets_mod)};

// 1) 非 PTC 预设不注入 run_code 纪律，PTC 预设幂等注入一次
const nativeRows = clonePluginsWithPersona(null, '基础人设', {{ ptcEnabled: false }});
const nativePersona = nativeRows.find((r) => r.id === 'persona');
assert.equal(nativePersona.config.prefix, '基础人设');

const ptcRows = clonePluginsWithPersona(null, '基础人设', {{ ptcEnabled: true }});
const ptcPersona = ptcRows.find((r) => r.id === 'persona');
assert.ok(ptcPersona.config.prefix.includes('【代码编排（run_code）语法纪律】'));
assert.equal(appendPtcPromptGuardrail(ptcPersona.config.prefix), ptcPersona.config.prefix);

// 2) 精确匹配三类非 DeepSeek 模型常见 TS/Python 语法手滑且不污染普通业务报错
const e1 = enrichPtcSyntaxErrorMessage("Expected ',', got ':'");
assert.ok(e1.includes('[语法修正提示]') && e1.includes('单个对象花括号'));
assert.equal(enrichPtcSyntaxErrorMessage(e1), e1);

const e2 = enrichPtcSyntaxErrorMessage("Expected ']', got ':'");
assert.ok(e2.includes('.slice(a, b)'));

const e3 = enrichPtcSyntaxErrorMessage('ReferenceError: True is not defined');
assert.ok(e3.includes('true/false/null'));

assert.equal(enrichPtcSyntaxErrorMessage('ENOENT: no such file'), 'ENOENT: no such file');

// 3) Cordis 虚拟 get-trap Proxy 解包、#private 私有字段实例绑定与原型方法无残留恢复
const cordisOrigSym = Symbol.for('cordis.original');
class NodeLikePtcRuntime {{
  #secret = 'private-ok';
  constructor() {{
    this.language = 'typescript';
  }}
  async run(spec) {{
    if (this.#secret !== 'private-ok') throw new Error('broken receiver');
    if (spec.program.includes('bad')) {{
      return {{ logs: ['step1'], error: {{ kind: 'exception', message: "Expected ',', got ':'" }} }};
    }}
    return {{ logs: ['ok'], value: 42 }};
  }}
}}
const provider = new NodeLikePtcRuntime();
assert.equal(Object.prototype.hasOwnProperty.call(provider, 'run'), false);
const proxyRuntime = new Proxy({{}}, {{
  get(_t, prop) {{
    if (prop === cordisOrigSym) return provider;
    const v = provider[prop];
    return typeof v === 'function' ? v.bind(provider) : v;
  }},
}});
const cleanups = [];
installPtcRuntimeSyntaxGuard({{
  inject(_deps, cb) {{
    cb({{
      ptcRuntime: proxyRuntime,
      effect(fn) {{
        cleanups.push(fn());
      }},
    }});
  }},
}});
const noopRestore = patchPtcProviderRun(provider);
assert.equal(typeof noopRestore, 'function');

const badOut = await proxyRuntime.run({{ program: 'bad' }});
assert.ok(badOut.error.message.includes('单个对象花括号'));
const okOut = await proxyRuntime.run({{ program: 'good' }});
assert.equal(okOut.value, 42);

for (const fn of cleanups) fn();
assert.equal(Object.prototype.hasOwnProperty.call(provider, 'run'), false, '卸载后不得在实例上残留遮蔽自有属性');
const rawOut = await proxyRuntime.run({{ program: 'bad' }});
assert.equal(rawOut.error.message, "Expected ',', got ':'");
"""
    res = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"stdout={res.stdout}\\nstderr={res.stderr}"


def test_prefix_affinity_routing_and_fast_tier_no_thinking_injection():
    """多步会话默认按前缀粘滞至同一健康算力实例（故障自动漂移），且极速档自动注入关思考与流式 usage 并支持 400 无损剥离。"""
    import sys

    plat_dir = str(ROOT / "deploy" / "platform")
    if plat_dir not in sys.path:
        sys.path.insert(0, plat_dir)

    from app.model_orchestrator import apply_tier_request_overrides, strip_injected_request_overrides
    from app.open_gateway import ExactLlmEndpointRouter, compute_llm_session_affinity_key

    # 1) Qwen 系列模型在极速档 reasoning_effort=none -> 注入 chat_template_kwargs.enable_thinking=False 与流式 include_usage；
    #    非 Qwen 严格 Schema 模型（如 gpt-4o）不盲目塞入 vLLM 专有 chat_template_kwargs
    req, injected = apply_tier_request_overrides(
        {"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "你好"}]},
        {"id": "dsh-fast", "reasoning_effort": "none"},
        {"id": "qwen38", "upstream": "qwen38-flash-next", "protocol": "openai"},
    )
    assert req["reasoning_effort"] == "none"
    assert req["chat_template_kwargs"] == {"enable_thinking": False}
    assert req["stream_options"] == {"include_usage": True}
    assert injected == frozenset({"reasoning_effort", "chat_template_kwargs", "stream_options"})

    non_qwen_req, non_qwen_inj = apply_tier_request_overrides(
        {"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "你好"}]},
        {"id": "dsh-fast", "reasoning_effort": "none"},
        {"id": "gpt4o", "upstream": "gpt-4o-mini", "protocol": "openai"},
    )
    assert non_qwen_req["reasoning_effort"] == "none"
    assert "chat_template_kwargs" not in non_qwen_req
    assert non_qwen_inj == frozenset({"reasoning_effort", "stream_options"})

    # 上游 400 错误指明某单一字段不支持时，仅精准剥离该字段并保留其余加速/计量参数
    only_effort_stripped = strip_injected_request_overrides(
        req, injected, '{"error": "Unknown parameter: reasoning_effort"}'
    )
    assert "reasoning_effort" not in only_effort_stripped
    assert only_effort_stripped["chat_template_kwargs"] == {"enable_thinking": False}
    assert only_effort_stripped["stream_options"] == {"include_usage": True}

    stripped = strip_injected_request_overrides(req, injected)
    assert "reasoning_effort" not in stripped
    assert "chat_template_kwargs" not in stripped
    assert "stream_options" not in stripped

    # 调用方显式传入 chat_template_kwargs 时绝不误删
    explicit_req, explicit_inj = apply_tier_request_overrides(
        {
            "model": "dsh-fast",
            "chat_template_kwargs": {"enable_thinking": True},
            "messages": [{"role": "user", "content": "深思"}],
        },
        {"id": "dsh-fast", "reasoning_effort": "none"},
        {"id": "qwen38", "upstream": "qwen38-flash", "protocol": "openai"},
    )
    assert explicit_req["chat_template_kwargs"] == {"enable_thinking": True}
    assert "chat_template_kwargs" not in explicit_inj
    assert strip_injected_request_overrides(explicit_req, explicit_inj)["chat_template_kwargs"] == {
        "enable_thinking": True
    }

    # 1b) 网关超限 max_tokens / max_completion_tokens 自动按模型 contextWindow 比例裁剪；若 extra_body/default_body 显式覆盖则尊重显式配置
    clamped_req, _ = apply_tier_request_overrides(
        {"model": "dsh-fast", "max_tokens": 32768, "max_completion_tokens": 24000, "messages": [{"role": "user", "content": "hi"}]},
        {"id": "dsh-fast", "contextWindow": 131072},
        {"id": "small32k", "upstream": "qwen-32k", "protocol": "openai", "contextWindow": 32768},
    )
    assert clamped_req["max_tokens"] == 4096
    assert clamped_req["max_completion_tokens"] == 4096

    kept_override_req, _ = apply_tier_request_overrides(
        {"model": "dsh-fast", "max_tokens": 12000, "messages": [{"role": "user", "content": "hi"}]},
        {"id": "dsh-fast", "contextWindow": 32768, "extra_body": {"max_tokens": 12000}},
        {"id": "small32k", "upstream": "qwen-32k", "protocol": "openai", "contextWindow": 32768},
    )
    assert kept_override_req["max_tokens"] == 12000

    # 2) prefix-affinity 策略在同一实例池连续 6 步 100% 粘滞命中同一健康节点，故障后立即切备机；
    #    而显式选择 simple-shuffle / least-busy / latency-based-routing 时严格按所选策略执行
    router = ExactLlmEndpointRouter()
    cands = [
        {"key": "gpu-a", "weight": 3, "target_url": "http://10.0.0.1:8000/v1/chat/completions"},
        {"key": "gpu-b", "weight": 2, "target_url": "http://10.0.0.2:8000/v1/chat/completions"},
        {"key": "gpu-c", "weight": 2, "target_url": "http://10.0.0.3:8000/v1/chat/completions"},
    ]
    base_msgs = [
        {"role": "system", "content": "你是渝电小信通用助手"},
        {"role": "user", "content": "对比这两份迎峰度夏汇报 PPT 的全部章节差异"},
    ]
    picks = []
    for step in range(6):
        step_req = {
            "model": "dsh-fast",
            "messages": [*base_msgs, *([{"role": "assistant", "content": f"step-{i}"} for i in range(step)])],
        }
        aff = compute_llm_session_affinity_key(
            step_req, caller={"actor": "dengjunlin"}, strategy="prefix-affinity"
        )
        assert aff, "prefix-affinity 策略应生成稳定前缀粘滞键"
        ordered = router.order_candidates("dsh-fast", cands, strategy="prefix-affinity", affinity_key=aff)
        picks.append(ordered[0]["key"])
    assert len(set(picks)) == 1, f"同一会话多步调用必须粘滞至同一实例以命中 KV Cache，实际: {picks}"

    assert compute_llm_session_affinity_key(
        {"model": "dsh-fast", "messages": base_msgs},
        caller={"actor": "dengjunlin"},
        strategy="simple-shuffle",
    ) == ""

    sticky_primary = picks[0]
    router.record_failure(sticky_primary, allowed_fails=1, cooldown_sec=30.0)
    failover_order = router.order_candidates("dsh-fast", cands, strategy="prefix-affinity", affinity_key=aff)
    assert failover_order[0]["key"] != sticky_primary, "主粘滞实例熔断冷却期应毫秒级漂移至健康备机"
    assert failover_order[-1]["key"] == sticky_primary

    # least-busy 与 latency-based-routing 策略核验
    router.reset()
    router.acquire("gpu-a")
    router.acquire("gpu-b")
    assert router.order_candidates("dsh-fast", cands, strategy="least-busy")[0]["key"] == "gpu-c"
    router.release("gpu-a", latency_ms=220.0)
    router.release("gpu-b", latency_ms=45.0)
    router.acquire("gpu-c")
    router.release("gpu-c", latency_ms=130.0)
    assert router.order_candidates("dsh-fast", cands, strategy="latency-based-routing")[0]["key"] == "gpu-b"


