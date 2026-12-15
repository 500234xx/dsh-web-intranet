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
    """回归验证：纯百分比零硬编码 compaction-basic（headroomTokens=0 + thresholdRatio=0.72 + retainRatio=0.12）、无环多跳窗口推导与默认关闭 PTC。"""
    from app.model_orchestrator import load_dynamic_tier_defs, validate_and_prepare_tier_defs

    headless_compaction_entries = [
        item for item in _patch(tmp_path)[1] if item.get("id") == "compaction-basic"
    ]
    assert len(headless_compaction_entries) == 1
    c_cfg = headless_compaction_entries[0]["config"]
    assert c_cfg == {
        "thresholdRatio": 0.72,
        "headroomTokens": 0,
        "retainRatio": 0.12,
        "maxTokens": 8192,
    }
    # 纯比例零硬编码余量：对 8K / 32K / 128K / 256K / 1M 任意窗口均严格按 floor(min(W * 0.72, W - O)) 计算
    for win in (8192, 32768, 128000, 131072, 262144, 1048576):
        assert min(int(win * c_cfg["thresholdRatio"]), win - c_cfg["headroomTokens"]) == int(win * 0.72)

    check_js = """
import assert from 'node:assert/strict';
import {
  clonePluginsWithPersona,
  patchPresetPluginsCompactionInPlace,
  resolvePercentageCompactionConfig,
} from './deploy/instance/plugins/dsh-web-market/presets.mjs';

assert.deepEqual(resolvePercentageCompactionConfig(), {
  thresholdRatio: 0.72,
  headroomTokens: 0,
  retainRatio: 0.12,
  maxTokens: 8192,
});

const cloned = clonePluginsWithPersona(undefined, '你是助手', { ptcEnabled: false });
const compGroup = cloned.find((r) => r.id === 'compaction');
const compBasic = compGroup.config.find((r) => r.id === 'compaction-basic');
assert.deepEqual(compBasic.config, {
  thresholdRatio: 0.72,
  headroomTokens: 0,
  retainRatio: 0.12,
  maxTokens: 8192,
});

const nativeTree = [
  { id: 'compaction', group: true, config: [{ id: 'compaction-basic', name: '@deepseek-ai/dsh-compaction-basic' }] }
];
const nativeNorm = patchPresetPluginsCompactionInPlace(nativeTree);
assert.equal(nativeNorm, nativeTree);
assert.deepEqual(nativeNorm[0].config[0].config, {
  thresholdRatio: 0.72,
  headroomTokens: 0,
  retainRatio: 0.12,
  maxTokens: 8192,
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
    assert by_id["dsh-fast"]["ptc_enabled"] is False
    assert by_id["dsh-default"]["ptc_enabled"] is False
    validated = validate_and_prepare_tier_defs(tiers, prod_name="渝电小信", pool_map=pool_map)
    assert all(t["contextWindow"] == 131072 for t in validated)

