#!/usr/bin/env python3
"""「渝电小信」（dsh-web-intranet）语义化版本校验、交付件打包与一键发版脚本。

典型用法：
  # 1. 仅校验仓内唯一版本源与 CHANGELOG.md 一致性
  python tools/release.py --check

  # 2. 跑严格门禁、重编手册与脚手架、打包跨节点编排包并生成 SHA256SUMS.txt（不推送不发 Release）
  python tools/release.py 1.0.0 --prepare-only

  # 3. 完整自动化发版：门禁 + 打包 + 校验干净工作区 + 打 Tag 推远端 + 发布 GitHub Release（含 6 项交付附件）
  python tools/release.py 1.0.0 --publish
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time

REPO = Path(__file__).resolve().parents[1]

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:alpha|beta|rc)\.\d+))?$"
)
PYPROJECT_VER_RE = re.compile(r'^(version\s*=\s*")([^"]+)(")', re.MULTILINE)
FOUNDATION_VER_RE = re.compile(r'^(PLATFORM_VERSION\s*=\s*")([^"]+)(")', re.MULTILINE)

RELEASE_DOC_DELIVERABLES: tuple[tuple[str, str, str], ...] = (
    ("docs/渝电小信-普通员工办公使用手册.docx", "dsh-user-manual-v{ver}.docx", "渝电小信-普通员工办公使用手册.docx"),
    ("docs/渝电小信-运营管理员治理手册.docx", "dsh-admin-manual-v{ver}.docx", "渝电小信-运营管理员治理手册.docx"),
    ("docs/渝电小信-业务场景开发与迁入手册.docx", "dsh-scenario-onboarding-v{ver}.docx", "渝电小信-业务场景开发与迁入手册.docx"),
    ("docs/渝电小信-部署升级与跨节点运维手册.docx", "dsh-deployment-manual-v{ver}.docx", "渝电小信-部署升级与跨节点运维手册.docx"),
    (
        "docs/渝电小信底座扩展开发手册与脚手架包.zip",
        "dsh-extension-starter-kit-v{ver}.zip",
        "渝电小信底座扩展开发手册与脚手架包.zip",
    ),
)

MANIFEST_BUNDLE_FIXED_FILES: tuple[str, ...] = (
    "README.md",
    "CHANGELOG.md",
    "docs/deployment.md",
    "deploy/.env.example",
    "deploy/docker-compose.yml",
    "deploy/dshctl.sh",
    "deploy/migration-tool.py",
    "deploy/snapshot-tool.py",
    "deploy/preload-tool.py",
    "deploy/offline-export.sh",
    "deploy/plugins-manifest.json",
    "deploy/verdaccio/config.yaml",
    "deploy/tls/gen-intranet-cert.sh",
    "deploy/offline/install.sh",
    "deploy/offline/install-doc.sh",
    "deploy/offline/install-worker.sh",
    "deploy/offline/doc-compose.yml",
    "deploy/offline/doc.env.example",
    "deploy/offline/部署说明.md",
)

_FORBIDDEN_DEPLOY_NAMES: frozenset[str] = frozenset({".env", ".DS_Store"})
_FORBIDDEN_DEPLOY_SUFFIXES: tuple[str, ...] = (".key", ".crt", ".pem", ".pyc", ".log")


def parse_semver(raw: str) -> tuple[str, bool]:
    """校验严格 SemVer 2.0.0（支持 -alpha.N / -beta.N / -rc.N），返回 (标准化版本, 是否先行版)。"""
    clean = str(raw or "").strip().lstrip("vV")
    m = SEMVER_RE.fullmatch(clean)
    if not m:
        raise ValueError(
            f"非法语义化版本号: {raw!r}（期望格式 X.Y.Z 或 X.Y.Z-rc.N / -beta.N / -alpha.N）"
        )
    return clean, bool(m.group(4))


def read_repo_versions(repo_root: Path = REPO) -> dict[str, str]:
    """读取仓库唯一版本源（pyproject.toml 与 foundation.py）。"""
    pyproj = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    m_py = PYPROJECT_VER_RE.search(pyproj)
    if not m_py:
        raise ValueError("pyproject.toml 中未找到 [project] version 字段")

    foundation = (repo_root / "deploy" / "platform" / "app" / "foundation.py").read_text(
        encoding="utf-8"
    )
    m_fn = FOUNDATION_VER_RE.search(foundation)
    if not m_fn:
        raise ValueError("deploy/platform/app/foundation.py 中未找到 PLATFORM_VERSION 常量")

    return {
        "pyproject": m_py.group(2).strip(),
        "foundation": m_fn.group(2).strip(),
    }


def sync_repo_version(repo_root: Path, target_version: str) -> list[Path]:
    """将 pyproject.toml 与 foundation.py 中的版本号同步更新为 target_version。"""
    norm_ver, _ = parse_semver(target_version)
    changed: list[Path] = []

    pyproj_path = repo_root / "pyproject.toml"
    pyproj_old = pyproj_path.read_text(encoding="utf-8")
    pyproj_new, n_py = PYPROJECT_VER_RE.subn(rf"\g<1>{norm_ver}\g<3>", pyproj_old, count=1)
    if n_py != 1:
        raise ValueError("未能替换 pyproject.toml version")
    if pyproj_new != pyproj_old:
        pyproj_path.write_text(pyproj_new, encoding="utf-8")
        changed.append(pyproj_path)

    fn_path = repo_root / "deploy" / "platform" / "app" / "foundation.py"
    fn_old = fn_path.read_text(encoding="utf-8")
    fn_new, n_fn = FOUNDATION_VER_RE.subn(rf"\g<1>{norm_ver}\g<3>", fn_old, count=1)
    if n_fn != 1:
        raise ValueError("未能替换 deploy/platform/app/foundation.py PLATFORM_VERSION")
    if fn_new != fn_old:
        fn_path.write_text(fn_new, encoding="utf-8")
        changed.append(fn_path)

    return changed


def extract_changelog_notes(changelog_text: str, version: str) -> str:
    """从 CHANGELOG.md 提取指定版本号对应的发行说明正文。"""
    norm_ver, _ = parse_semver(version)
    lines = changelog_text.splitlines()
    heading_re = re.compile(rf"^##\s+\[?v?{re.escape(norm_ver)}\]?(?:\s+-\s+.*)?\s*$")
    next_heading_re = re.compile(r"^##\s+\[")

    capturing = False
    collected: list[str] = []
    for line in lines:
        if not capturing:
            if heading_re.match(line.strip()):
                capturing = True
            continue
        if next_heading_re.match(line.strip()):
            break
        collected.append(line)

    body = "\n".join(collected).strip()
    if not capturing or not body:
        raise ValueError(f"CHANGELOG.md 中缺少版本 [{norm_ver}] 的有效更新说明章节")
    return body + "\n"


def _is_safe_bundle_member(rel: Path) -> bool:
    if rel.name in _FORBIDDEN_DEPLOY_NAMES:
        return False
    if rel.name.endswith(_FORBIDDEN_DEPLOY_SUFFIXES):
        return False
    if "__pycache__" in rel.parts or "backups" in rel.parts or "offline-dist" in rel.parts:
        return False
    return True


def build_deploy_manifests_bundle(repo_root: Path, version: str, out_dir: Path) -> Path:
    """打出自包含的跨节点部署编排与运维工具归档包（零私钥/零 .env）。"""
    norm_ver, _ = parse_semver(version)
    out_dir.mkdir(parents=True, exist_ok=True)
    root_name = f"dsh-web-deploy-manifests-{norm_ver}"
    archive_path = out_dir / f"{root_name}.tar.gz"

    rel_files: list[Path] = []
    for rel_str in MANIFEST_BUNDLE_FIXED_FILES:
        rel_p = Path(rel_str)
        src = repo_root / rel_p
        if not src.is_file():
            raise FileNotFoundError(f"缺少部署编排必须文件: {rel_str}")
        rel_files.append(rel_p)

    stacks_dir = repo_root / "deploy" / "stacks"
    if not stacks_dir.is_dir():
        raise FileNotFoundError("缺少 deploy/stacks 目录")
    for src in sorted(stacks_dir.rglob("*.yml")):
        rel_p = src.relative_to(repo_root)
        if _is_safe_bundle_member(rel_p):
            rel_files.append(rel_p)

    seen: set[str] = set()
    with tarfile.open(archive_path, "w:gz", format=tarfile.PAX_FORMAT) as tf:
        for rel_p in sorted(rel_files, key=lambda p: p.as_posix()):
            posix = rel_p.as_posix()
            if posix in seen or ".." in rel_p.parts:
                continue
            if not _is_safe_bundle_member(rel_p):
                continue
            seen.add(posix)
            src = repo_root / rel_p
            if src.is_symlink():
                raise ValueError(f"部署归档严禁包含符号链接: {posix}")
            raw = src.read_bytes()
            ti = tarfile.TarInfo(f"{root_name}/{posix}")
            ti.size = len(raw)
            ti.mtime = 0
            ti.mode = 0o755 if posix.endswith(".sh") else 0o644
            tf.addfile(ti, fileobj=__import__("io").BytesIO(raw))

    return archive_path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def check_repo_release_state(repo_root: Path = REPO) -> dict[str, str]:
    """校验仓库当前版本号跨文件一致性及 CHANGELOG.md 对齐状态。"""
    vers = read_repo_versions(repo_root)
    if vers["pyproject"] != vers["foundation"]:
        raise ValueError(
            f"版本不一致: pyproject.toml={vers['pyproject']} != foundation.py={vers['foundation']}"
        )
    norm_ver, is_pre = parse_semver(vers["pyproject"])
    changelog_path = repo_root / "CHANGELOG.md"
    if not changelog_path.is_file():
        raise FileNotFoundError("根目录缺少 CHANGELOG.md")
    notes = extract_changelog_notes(changelog_path.read_text(encoding="utf-8"), norm_ver)
    return {
        "version": norm_ver,
        "prerelease": str(is_pre).lower(),
        "notes_chars": str(len(notes)),
    }


def _run(cmd: list[str], *, cwd: Path = REPO, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), text=True, check=check)


def stage_release_assets(
    repo_root: Path,
    version: str,
    out_dir: Path,
    *,
    rebuild_docs: bool = True,
) -> dict:
    """准备全套 6 项 GitHub Release 交付件与 RELEASE_NOTES.md。"""
    norm_ver, is_pre = parse_semver(version)
    py_exe = sys.executable

    if rebuild_docs:
        for script_cmd in (
            [py_exe, str(repo_root / "tools/build_user_manual.py")],
            [py_exe, str(repo_root / "tools/build_admin_manual.py")],
            [py_exe, str(repo_root / "tools/build_scenario_onboarding.py")],
            [py_exe, str(repo_root / "tools/build_deployment_manual.py"), "--docx-only"],
        ):
            _run(script_cmd, cwd=repo_root)

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    assets: list[Path] = []
    upload_specs: list[str] = []
    for rel, ascii_tpl, label in RELEASE_DOC_DELIVERABLES:
        src = repo_root / rel
        if not src.is_file():
            raise FileNotFoundError(f"缺少交付物: {rel}")
        dst = out_dir / ascii_tpl.format(ver=norm_ver)
        shutil.copy2(src, dst)
        assets.append(dst)
        upload_specs.append(f"{dst}#{label}")

    manifests_tgz = build_deploy_manifests_bundle(repo_root, norm_ver, out_dir)
    assets.append(manifests_tgz)
    upload_specs.append(f"{manifests_tgz}#{manifests_tgz.name}")

    notes_text = extract_changelog_notes(
        (repo_root / "CHANGELOG.md").read_text(encoding="utf-8"),
        norm_ver,
    )
    notes_path = out_dir / "RELEASE_NOTES.md"
    notes_path.write_text(notes_text, encoding="utf-8")

    sha_lines = [f"{_sha256_file(p)}  {p.name}" for p in sorted(assets, key=lambda item: item.name)]
    sha_path = out_dir / "SHA256SUMS.txt"
    sha_path.write_text("\n".join(sha_lines) + "\n", encoding="utf-8")
    assets.append(sha_path)
    upload_specs.append(f"{sha_path}#{sha_path.name}")

    return {
        "version": norm_ver,
        "tag": f"v{norm_ver}",
        "is_prerelease": is_pre,
        "out_dir": str(out_dir),
        "notes_file": str(notes_path),
        "assets": [str(p) for p in assets],
        "upload_specs": upload_specs,
    }


def publish_github_release(repo_root: Path, staged: dict) -> None:
    """要求工作区干净并打 Tag、推分支、发布（或幂等刷新）GitHub Release。"""
    dirty = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    if dirty:
        raise RuntimeError(f"发布正式 Release 前工作区必须干净，当前存在未提交变更:\n{dirty}")

    tag = staged["tag"]
    existing_tag = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if existing_tag.returncode != 0:
        _run(["git", "tag", "-a", tag, "-m", f"Release {tag}"], cwd=repo_root)

    _run(["git", "push", "origin", "main"], cwd=repo_root)
    _run(["git", "push", "origin", tag], cwd=repo_root)

    upload_specs = staged["upload_specs"]
    view = subprocess.run(
        ["gh", "release", "view", tag],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    flag_latest = "--prerelease" if staged["is_prerelease"] else "--latest"
    title = f"渝电小信（dsh-web-intranet）{tag}"
    if view.returncode == 0:
        _run(
            [
                "gh",
                "release",
                "edit",
                tag,
                "--title",
                title,
                "--notes-file",
                staged["notes_file"],
                flag_latest,
            ],
            cwd=repo_root,
        )
    else:
        _run(
            [
                "gh",
                "release",
                "create",
                tag,
                "--title",
                title,
                "--notes-file",
                staged["notes_file"],
                flag_latest,
            ],
            cwd=repo_root,
        )
        time.sleep(2.0)

    for spec in upload_specs:
        try:
            _run(["gh", "release", "upload", tag, "--clobber", spec], cwd=repo_root)
        except subprocess.CalledProcessError:
            time.sleep(2.0)
            _run(["gh", "release", "upload", tag, "--clobber", spec], cwd=repo_root)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="渝电小信底座版本校验与一键发版工具")
    parser.add_argument("version", nargs="?", help="目标发行版本号，例如 1.0.0 或 1.1.0-rc.1")
    parser.add_argument("--check", action="store_true", help="仅校验版本号与 CHANGELOG.md 一致性")
    parser.add_argument("--prepare-only", action="store_true", help="跑门禁并准备 6 项发布附件（不推远端）")
    parser.add_argument("--publish", action="store_true", help="打 Git Tag、推主干并创建 GitHub Release")
    parser.add_argument("--skip-verify", action="store_true", help="跳过 tools/verify.py fast --strict")
    parser.add_argument("--skip-rebuild-docs", action="store_true", help="跳过重编 .docx 与脚手架包")
    parser.add_argument("--out-dir", default="", help="发行附件暂存目录（默认 deploy/offline-dist/release-v<ver>）")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check:
        info = check_repo_release_state(REPO)
        print(
            f"[release] OK version={info['version']} prerelease={info['prerelease']} changelog_chars={info['notes_chars']}"
        )
        return 0

    if not args.version:
        parser.error("请提供目标版本号（或传 --check 仅执行校验）")

    norm_ver, _ = parse_semver(args.version)
    changed = sync_repo_version(REPO, norm_ver)
    if changed:
        print("[release] Synced version in:", ", ".join(str(p.relative_to(REPO)) for p in changed))

    check_repo_release_state(REPO)

    if not args.skip_verify:
        _run([sys.executable, str(REPO / "tools" / "verify.py"), "fast", "--strict"], cwd=REPO)

    out_dir = (
        Path(os.path.abspath(args.out_dir))
        if args.out_dir.strip()
        else REPO / "deploy" / "offline-dist" / f"release-v{norm_ver}"
    )
    staged = stage_release_assets(
        REPO,
        norm_ver,
        out_dir,
        rebuild_docs=not args.skip_rebuild_docs,
    )
    print(f"[release] Staged {len(staged['assets'])} assets in {staged['out_dir']}")
    for a in staged["assets"]:
        print(f"  - {Path(a).name}")

    if args.publish and not args.prepare_only:
        publish_github_release(REPO, staged)
        print(f"[release] Published GitHub Release {staged['tag']}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
