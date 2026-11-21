"""官方目录裁剪接线：影子包接管 plugin-manager 的官方可选清单，无补丁脚本。

镜像里可选官方 bundle 的目录被删后，上游 `readBundles` 仍从
`OFFICIAL_ON_DEMAND_CATALOG`（catalog 死卡）与 `OPTIONAL_BUNDLES`
（shipped 但目录缺失 → error 死卡）枚举出死卡。影子包按 node
就近解析只遮 plugin-manager 的 import，把两者裁剪到「真实存在」。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTANCE = ROOT / "deploy" / "instance"
SHIM = INSTANCE / "dsh-official-bundles-shim" / "index.js"
DOCKERFILE = INSTANCE / "Dockerfile"

# 影子包必须原样转发的上游导出（不含被改写的两个）。
PASSTHROUGH = [
    "DEFAULT_PROFILE_BUNDLES",
    "EXPERIMENTAL_BUNDLES",
    "EXTENSION_BUNDLES",
    "HIDDEN_BUNDLES",
    "INSTALLATION_OWNED_PROFILE_TUPLES",
    "MORE_BUNDLES",
    "ON_DEMAND_BUNDLES",
    "PROFILE_TEMPLATES",
    "PROTECTED_PLUGINS",
    "RETIRED_BUNDLES",
]


def test_shim_empties_on_demand_catalog():
    src = SHIM.read_text()
    assert "OFFICIAL_ON_DEMAND_CATALOG = []" in src


def test_shim_filters_optional_by_dir_existence():
    src = SHIM.read_text()
    assert "UPSTREAM_OPTIONAL_BUNDLES.filter" in src
    assert "existsSync" in src


def test_shim_passthrough_covers_upstream_exports():
    src = SHIM.read_text()
    for name in PASSTHROUGH:
        assert name in src, f"影子包漏转发上游导出 {name}"


def test_shim_shadows_only_plugin_manager_resolution():
    src = DOCKERFILE.read_text()
    assert (
        "dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles"
        in src
    )


def test_no_upstream_file_patch_scripts_remain():
    patches = list(INSTANCE.glob("patch-*.py"))
    assert patches == [], f"残留补丁脚本: {patches}"
    src = DOCKERFILE.read_text()
    assert "patch-plugin-catalog" not in src
