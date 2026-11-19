import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "instance" / "patch-sidebar-browser.py"
spec = importlib.util.spec_from_file_location("patch_sidebar_browser", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_sidebar_iframe_opens_instance_browser_for_http_pages():
    source = "before;element.src=current.target.url;after;"
    updated = module.patch_text(source)
    assert "element.src=current.target.url;" not in updated
    assert "browser/view.html?url=" in updated
    assert updated.startswith("before;")
    assert updated.endswith("after;")


def test_sidebar_patch_is_idempotent():
    once = module.patch_text("element.src=current.target.url;")
    assert module.patch_text(once) == once
