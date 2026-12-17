"""验证全仓 SemVer 唯一版本源、CHANGELOG 契约与一键发版归档工具 `tools/release.py`。"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tarfile

import pytest

REPO = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO / "deploy" / "platform"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from app.foundation import PLATFORM_VERSION, get_platform_version  # noqa: E402


def _load_release_mod():
    spec = importlib.util.spec_from_file_location("dsh_release_tool", REPO / "tools" / "release.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_single_source_version_and_changelog_aligned():
    """验证 pyproject.toml、foundation.py 与 CHANGELOG.md 在当前仓库完全一致。"""
    mod = _load_release_mod()
    info = mod.check_repo_release_state(REPO)
    norm_ver, is_pre = mod.parse_semver(info["version"])
    assert info["version"] == norm_ver == PLATFORM_VERSION == get_platform_version()
    assert info["prerelease"] == ("true" if is_pre else "false")
    assert int(info["notes_chars"]) > 200


def test_parse_semver_variants():
    """验证正式版、预发行版与非法 SemVer 判定。"""
    mod = _load_release_mod()
    assert mod.parse_semver("1.0.0") == ("1.0.0", False)
    assert mod.parse_semver("v1.2.3-rc.1") == ("1.2.3-rc.1", True)
    assert mod.parse_semver("2.0.0-beta.4") == ("2.0.0-beta.4", True)
    for bad in ("1.0", "01.0.0", "1.0.0-unknown", ""):
        with pytest.raises(ValueError):
            mod.parse_semver(bad)


def test_extract_changelog_notes_boundary():
    """验证按版本号精确截取发行说明并在缺失时报错。"""
    mod = _load_release_mod()
    sample = (
        "# CHANGELOG\n\n"
        "## [1.1.0] - 2026-12-10\n\n### 新增\n- 特性 B\n\n"
        "## [1.0.0] - 2026-12-08\n\n### 新增\n- 特性 A\n"
    )
    notes_110 = mod.extract_changelog_notes(sample, "1.1.0")
    assert "特性 B" in notes_110 and "特性 A" not in notes_110
    notes_100 = mod.extract_changelog_notes(sample, "1.0.0")
    assert "特性 A" in notes_100 and "特性 B" not in notes_100
    with pytest.raises(ValueError):
        mod.extract_changelog_notes(sample, "9.9.9")


def test_build_deploy_manifests_bundle_excludes_secrets(tmp_path: Path):
    """验证跨节点编排包完整打包五子栈清单并排除 .env 与证书私钥。"""
    mod = _load_release_mod()
    archive = mod.build_deploy_manifests_bundle(REPO, "1.0.0", tmp_path)
    assert archive.is_file()
    with tarfile.open(archive, "r:gz") as tf:
        names = tf.getnames()
    prefix = "dsh-web-deploy-manifests-1.0.0"
    assert f"{prefix}/CHANGELOG.md" in names
    assert f"{prefix}/docs/deployment.md" in names
    assert f"{prefix}/deploy/dshctl.sh" in names
    assert f"{prefix}/deploy/preload-tool.py" in names
    assert f"{prefix}/deploy/stacks/04-core/compose.yml" in names
    for name in names:
        assert not name.endswith("/.env")
        assert not name.endswith((".key", ".crt", ".pem", ".log"))
        assert ".." not in name.split("/")
