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
        "preset-cordis",
        "ui-schedule",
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
    # 配置镜像服务 ui-settings 保持开启，供通用设置内外观/语言/字号/快捷键读写
    assert "ui-settings" not in disabled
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
