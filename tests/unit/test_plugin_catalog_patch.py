import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "instance" / "patch-plugin-catalog.py"
spec = importlib.util.spec_from_file_location("patch_plugin_catalog", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

SOURCE = (
    "const HIDDEN_BUNDLES=new Set([`@deepseek-ai/dsh-base`]);"
    "const EXTENSION_BUNDLES=[`@deepseek-ai/dsh-experimental-forge-bundle`];"
    "const MORE_BUNDLES=[`@deepseek-ai/dsh-subagent-codex`];"
)
NAMES = {
    "@deepseek-ai/dsh-experimental-forge-bundle",
    "@deepseek-ai/dsh-subagent-codex",
}


def test_all_official_catalog_bundles_are_hidden_from_the_plugin_page():
    updated = module.patch_text(SOURCE, NAMES)
    hidden = updated.split("const EXTENSION_BUNDLES")[0]
    assert "@deepseek-ai/dsh-experimental-forge-bundle" in hidden
    assert "@deepseek-ai/dsh-subagent-codex" in hidden
    # 已装的核心包仍在隐藏名单里，目录数组本身不动
    assert "@deepseek-ai/dsh-base`" in hidden
    assert updated.count("dsh-subagent-codex") == 2


def test_plugin_catalog_patch_is_idempotent():
    once = module.patch_text(SOURCE, NAMES)
    assert module.patch_text(once, NAMES) == once


def test_plugin_catalog_patch_no_names_is_noop():
    assert module.patch_text(SOURCE, set()) == SOURCE
