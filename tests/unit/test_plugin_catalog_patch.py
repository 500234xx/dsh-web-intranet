import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "instance" / "patch-plugin-catalog.py"
spec = importlib.util.spec_from_file_location("patch_plugin_catalog", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

SOURCE = (
    "const HIDDEN_BUNDLES=new Set([`@deepseek-ai/dsh-experimental-tool-worktree`]);"
    "const EXTENSION_BUNDLES=[`@deepseek-ai/dsh-experimental-forge-bundle`];"
)


def test_github_forge_bundle_is_hidden_from_the_plugin_page():
    updated = module.patch_text(SOURCE)
    hidden, _, _rest = updated.partition("const EXTENSION_BUNDLES")
    assert "@deepseek-ai/dsh-experimental-forge-bundle" in hidden
    assert updated.count("@deepseek-ai/dsh-experimental-forge-bundle") == 2


def test_plugin_catalog_patch_is_idempotent():
    once = module.patch_text(SOURCE)
    assert module.patch_text(once) == once
