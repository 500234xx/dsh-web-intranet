#!/usr/bin/env python3
"""仓内文档防漂移与一致性巡检门禁（纯 Python 标准库，跨平台）。

检查规则：
  R1  无个人本机绝对路径残留（/Users/、~/.codex/、C:\\Users\\、D:\\）
  R2  Markdown 仓内相对链接与图片目标存在（忽略代码块、外链、file://、mailto:、纯锚点）
  R3  活文档禁用已退役/漂移旧口径（/hub/api/user、/api/me/vault、redirect: 'manual'）
  R4  docs/adr/00*.md 具备合法 YAML frontmatter（含 status、date），且 0005 标记 Superseded
  R5  deploy/plugins-manifest.json 合法性、local_tarball 存在性及与 customization.md 第五节同步
  R6  手册 .md 与配套 .docx 的 git 提交时间比对（默认 Warning，--strict 升级为 Error）
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parents[1]

PERSONAL_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("/Users/", re.compile(r"/Users/")),
    ("~/.codex/", re.compile(r"~/\.codex/")),
    (r"C:\Users\\", re.compile(r"(?<![A-Za-z0-9_])[Cc]:[\\/]Users[\\/]")),
    (r"D:\\", re.compile(r"(?<![A-Za-z0-9_])[Dd]:[\\/]")),
)

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"(`+)(?:(?!\1).)*?\1")
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")

LIVE_DOCS: tuple[str, ...] = (
    "docs/specs/platform.md",
    "docs/architecture.md",
    "docs/deployment.md",
    "docs/agents/customization.md",
)

RETIRED_TOKENS: tuple[str, ...] = (
    "/hub/api/user",
    "/api/me/vault",
    "redirect: 'manual'",
    'redirect: "manual"',
)

RETIREMENT_EXEMPT_WORDS: tuple[str, ...] = (
    "下线",
    "清零",
    "废止",
    "退役",
    "消除",
    "移除",
)

ALLOWED_ADR_STATUSES: frozenset[str] = frozenset(
    {"Accepted", "Amended", "Superseded", "Proposed", "Deprecated"}
)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
YAML_KV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$")

DOCX_PAIRS: tuple[tuple[str, str, str], ...] = (
    (
        "docs/manual.md",
        "docs/DSH平台操作手册.docx",
        "python tools/build_platform_manual.py",
    ),
    (
        "docs/DSH平台快速上手与常见问答.md",
        "docs/DSH平台快速上手与常见问答.docx",
        "python tools/build_platform_quickstart.py",
    ),
    (
        "docs/scenario-onboarding.md",
        "docs/DSH平台场景接入手册.docx",
        "python tools/build_scenario_onboarding.py",
    ),
)


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def iter_markdown_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for name in ("AGENTS.md", "README.md"):
        candidate = root / name
        if candidate.is_file():
            files.append(candidate)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        files.extend(sorted(p for p in docs_dir.rglob("*.md") if p.is_file()))
    return files


def check_r1_personal_paths(root: Path) -> list[str]:
    errors: list[str] = []
    for md_path in iter_markdown_files(root):
        rel = _rel(md_path, root)
        lines = md_path.read_text(encoding="utf-8").splitlines()
        for lineno, line in enumerate(lines, 1):
            for label, pattern in PERSONAL_PATH_PATTERNS:
                if pattern.search(line):
                    errors.append(f"{rel}:{lineno}: 禁止包含个人本机路径（命中 {label}）")
    return errors


def _extract_link_target(raw_inside: str) -> str:
    text = raw_inside.strip()
    if not text:
        return ""
    if text.startswith("<"):
        end = text.find(">")
        if end != -1:
            return text[1:end].strip()
    return text.split()[0]


def check_r2_relative_links(root: Path) -> list[str]:
    errors: list[str] = []
    skip_prefixes = (
        "http://",
        "https://",
        "file://",
        "mailto:",
        "#",
        "data:",
        "javascript:",
    )

    for md_path in iter_markdown_files(root):
        rel = _rel(md_path, root)
        fence_char = ""
        fence_len = 0
        lines = md_path.read_text(encoding="utf-8").splitlines()

        for lineno, line in enumerate(lines, 1):
            fence_match = FENCE_RE.match(line)
            if fence_match:
                marker = fence_match.group(1)
                if not fence_char:
                    fence_char = marker[0]
                    fence_len = len(marker)
                elif marker[0] == fence_char and len(marker) >= fence_len:
                    trailing = line[fence_match.end() :].strip()
                    if not trailing:
                        fence_char = ""
                        fence_len = 0
                continue
            if fence_char:
                continue

            cleaned = INLINE_CODE_RE.sub("CODE", line)
            for match in MD_LINK_RE.finditer(cleaned):
                raw_target = _extract_link_target(match.group(1))
                if not raw_target or raw_target.startswith(skip_prefixes):
                    continue
                target_no_anchor = raw_target.split("#", 1)[0].split("?", 1)[0]
                target_no_anchor = unquote(target_no_anchor).strip()
                if not target_no_anchor:
                    continue
                resolved = (md_path.parent / target_no_anchor).resolve()
                if not resolved.exists():
                    errors.append(f"{rel}:{lineno}: 相对链接目标不存在 -> {raw_target}")
    return errors


def _line_clause_is_retirement_statement(line: str, token: str) -> bool:
    for cell in line.split("|"):
        if token not in cell:
            continue
        for clause in re.split(r"[。；;！？]", cell):
            if token in clause:
                if not any(word in clause for word in RETIREMENT_EXEMPT_WORDS):
                    return False
    return True


def check_r3_retired_tokens(root: Path) -> list[str]:
    errors: list[str] = []
    for rel in LIVE_DOCS:
        doc_path = root / rel
        if not doc_path.is_file():
            errors.append(f"{rel}: 活文档缺失")
            continue

        skip_revision_section = False
        lines = doc_path.read_text(encoding="utf-8").splitlines()
        for lineno, line in enumerate(lines, 1):
            if rel == "docs/specs/platform.md":
                if re.match(r"^##\s+修订记录\b", line):
                    skip_revision_section = True
                    continue
                if skip_revision_section and re.match(r"^##\s+", line):
                    skip_revision_section = False
            if skip_revision_section:
                continue

            for token in RETIRED_TOKENS:
                if token in line and not _line_clause_is_retirement_statement(
                    line, token
                ):
                    errors.append(f"{rel}:{lineno}: 活文档残留已退役/漂移旧口径 `{token}`")
    return errors


def _parse_yaml_frontmatter(
    lines: list[str],
) -> tuple[dict[str, str | None] | None, str | None]:
    if not lines or lines[0].strip() != "---":
        return None, "文件未以 YAML frontmatter `---` 开头"
    end_idx = -1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx == -1:
        return None, "YAML frontmatter 缺少结束分隔线 `---`"

    data: dict[str, str | None] = {}
    for offset, raw in enumerate(lines[1:end_idx], 2):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = YAML_KV_RE.match(stripped)
        if not match:
            return None, f"YAML frontmatter 第 {offset} 行语法非法: {stripped}"
        key, val = match.group(1), match.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if val in ("", "null", "Null", "NULL", "~"):
            data[key] = None
        else:
            data[key] = val
    return data, None


def check_r4_adr_frontmatter(root: Path) -> list[str]:
    errors: list[str] = []
    adr_dir = root / "docs" / "adr"
    adr_files = sorted(adr_dir.glob("00*.md")) if adr_dir.is_dir() else []
    if not adr_files:
        return ["docs/adr/: 未找到任何 00*.md ADR 文件"]

    found_0005 = False
    for adr_path in adr_files:
        rel = _rel(adr_path, root)
        is_0005 = adr_path.name.startswith("0005-")
        if is_0005:
            found_0005 = True
        lines = adr_path.read_text(encoding="utf-8").splitlines()
        meta, err = _parse_yaml_frontmatter(lines)
        if err or meta is None:
            errors.append(f"{rel}: {err}")
            continue

        status = meta.get("status")
        date_val = meta.get("date")
        if not status:
            errors.append(f"{rel}: frontmatter 缺少 `status`")
        elif status not in ALLOWED_ADR_STATUSES:
            allowed = sorted(ALLOWED_ADR_STATUSES)
            errors.append(f"{rel}: frontmatter `status={status}` 不在允许枚举 {allowed}")
        if not date_val or not DATE_RE.match(date_val):
            errors.append(f"{rel}: frontmatter 缺少合法 `date`（需 YYYY-MM-DD）")

        if is_0005:
            if status != "Superseded":
                errors.append(
                    f"{rel}: ADR 0005 必须标记 `status: Superseded`（当前 `{status}`）"
                )
            if meta.get("superseded_by") != "0006":
                errors.append(
                    f'{rel}: ADR 0005 必须标记 `superseded_by: "0006"`'
                    f"（当前 `{meta.get('superseded_by')}`）"
                )

    if not found_0005:
        errors.append("docs/adr/: 未找到 ADR 0005 文件")
    return errors


def _strip_cn_parens(text: str) -> str:
    prev = ""
    cur = text
    while cur != prev:
        prev = cur
        cur = re.sub(r"（[^（）]*）", "", cur)
    return cur


def _split_pkg_version(token: str) -> tuple[str, str | None]:
    at_idx = token.rfind("@")
    if at_idx > 0:
        suffix = token[at_idx + 1 :]
        if suffix and suffix[0].isdigit():
            return token[:at_idx], suffix
    return token, None


def _parse_customization_section_five(
    doc_path: Path,
) -> tuple[str, dict[str, str | None], dict[str, str | None], str, str] | None:
    lines = doc_path.read_text(encoding="utf-8").splitlines()
    start_idx = -1
    for idx, line in enumerate(lines):
        if re.match(r"^##\s+五[、.\s]", line):
            start_idx = idx
            break
    if start_idx == -1:
        return None

    section_lines = [lines[start_idx]]
    for line in lines[start_idx + 1 :]:
        if re.match(r"^##\s+", line):
            break
        section_lines.append(line)

    heading = section_lines[0]
    enabled_line = ""
    disabled_line = ""
    for line in section_lines[1:]:
        stripped = line.strip()
        if not stripped.startswith("- "):
            continue
        if "默认开启" in stripped and not enabled_line:
            enabled_line = stripped
        elif "按需开启" in stripped and not disabled_line:
            disabled_line = stripped

    def _extract_map(bullet: str) -> dict[str, str | None]:
        result: dict[str, str | None] = {}
        for tok in re.findall(r"`([^`]+)`", _strip_cn_parens(bullet)):
            pkg_id, ver = _split_pkg_version(tok.strip())
            result[pkg_id] = ver
        return result

    return (
        heading,
        _extract_map(enabled_line),
        _extract_map(disabled_line),
        enabled_line,
        disabled_line,
    )


def check_r5_plugins_manifest_sync(root: Path) -> list[str]:
    errors: list[str] = []
    manifest_path = root / "deploy" / "plugins-manifest.json"
    if not manifest_path.is_file():
        return ["deploy/plugins-manifest.json: 文件缺失"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"deploy/plugins-manifest.json: JSON 解析失败: {exc}"]

    plugins = manifest.get("plugins")
    if not isinstance(plugins, list):
        return ["deploy/plugins-manifest.json: `plugins` 字段缺失或非数组"]

    if len(plugins) != 11:
        errors.append(f"deploy/plugins-manifest.json: 插件数量应为 11，当前 {len(plugins)}")

    enabled_ids: set[str] = set()
    disabled_ids: set[str] = set()
    versions: dict[str, str] = {}
    instance_dir = root / "deploy" / "instance"

    for idx, entry in enumerate(plugins):
        if not isinstance(entry, dict):
            errors.append(f"deploy/plugins-manifest.json: plugins[{idx}] 非对象")
            continue
        pid = entry.get("id")
        default_enabled = entry.get("default_enabled")
        version = entry.get("version")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"deploy/plugins-manifest.json: plugins[{idx}] 缺少有效 id")
            continue
        if not isinstance(default_enabled, bool):
            errors.append(
                f"deploy/plugins-manifest.json: `{pid}` 缺少布尔值 default_enabled"
            )
            continue
        if isinstance(version, str) and version.strip():
            versions[pid] = version.strip()

        if default_enabled:
            enabled_ids.add(pid)
        else:
            disabled_ids.add(pid)

        local_tarball = entry.get("local_tarball")
        if local_tarball is not None:
            tar_path = instance_dir / str(local_tarball)
            if not tar_path.is_file():
                errors.append(
                    f"deploy/plugins-manifest.json: `{pid}` local_tarball 不存在"
                    f" -> deploy/instance/{local_tarball}"
                )

    if len(enabled_ids) != 9 or len(disabled_ids) != 2:
        errors.append(
            "deploy/plugins-manifest.json: default_enabled 分布应为 9 true / 2 false，"
            f"当前 {len(enabled_ids)} true / {len(disabled_ids)} false"
        )

    custom_path = root / "docs" / "agents" / "customization.md"
    if not custom_path.is_file():
        errors.append("docs/agents/customization.md: 文件缺失")
        return errors

    parsed = _parse_customization_section_five(custom_path)
    if parsed is None:
        errors.append("docs/agents/customization.md: 未找到 `## 五` 插件清单章节")
        return errors

    heading, doc_enabled, doc_disabled, enabled_line, disabled_line = parsed
    if f"{len(plugins)} 款" not in heading:
        errors.append(
            f"docs/agents/customization.md: 第五节标题未声明 `{len(plugins)} 款`（{heading}）"
        )
    if f"{len(enabled_ids)} 项" not in enabled_line:
        errors.append(
            f"docs/agents/customization.md: 第五节默认开启行未声明 `{len(enabled_ids)} 项`"
        )
    if f"{len(disabled_ids)} 项" not in disabled_line:
        errors.append(
            f"docs/agents/customization.md: 第五节按需开启行未声明 `{len(disabled_ids)} 项`"
        )

    if set(doc_enabled) != enabled_ids:
        missing = sorted(enabled_ids - set(doc_enabled))
        extra = sorted(set(doc_enabled) - enabled_ids)
        errors.append(
            "docs/agents/customization.md: 第五节默认开启插件与 manifest 不一致"
            f"（缺={missing}, 多={extra}）"
        )
    if set(doc_disabled) != disabled_ids:
        missing = sorted(disabled_ids - set(doc_disabled))
        extra = sorted(set(doc_disabled) - disabled_ids)
        errors.append(
            "docs/agents/customization.md: 第五节按需开启插件与 manifest 不一致"
            f"（缺={missing}, 多={extra}）"
        )

    for pid, doc_ver in {**doc_enabled, **doc_disabled}.items():
        manifest_ver = versions.get(pid)
        if doc_ver and manifest_ver and doc_ver != manifest_ver:
            errors.append(
                f"docs/agents/customization.md: 插件 `{pid}` 版本漂移"
                f"（文档={doc_ver}, manifest={manifest_ver}）"
            )
    return errors


def _git_last_commit_ts(root: Path, rel_path: str) -> int | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%ct", "--", rel_path],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.strip()
    return int(raw) if raw.isdigit() else None


def check_r6_docx_freshness(root: Path) -> list[str]:
    warnings: list[str] = []
    for md_rel, docx_rel, rebuild_cmd in DOCX_PAIRS:
        md_path = root / md_rel
        docx_path = root / docx_rel
        if not md_path.is_file():
            warnings.append(f"{md_rel}: 源 Markdown 文件缺失")
            continue
        if not docx_path.is_file():
            warnings.append(f"{docx_rel}: 配套 .docx 缺失，请运行 `{rebuild_cmd}` 生成")
            continue

        md_ts = _git_last_commit_ts(root, md_rel)
        docx_ts = _git_last_commit_ts(root, docx_rel)
        if md_ts is not None and docx_ts is not None and md_ts > docx_ts:
            warnings.append(
                f"{md_rel} 最新提交时间晚于 {docx_rel}（{md_ts} > {docx_ts}），"
                f"请运行 `{rebuild_cmd}` 同步重建"
            )
    return warnings


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="dsh-web-intranet 文档与配置一致性巡检门禁")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="严格模式：将 R6 (.docx 同步提示) 也视为错误返回非零退出码",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="仓库根目录路径（默认自动定位）",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    hard_checks = (
        ("R1", "无个人绝对路径残留", check_r1_personal_paths),
        ("R2", "Markdown 相对链接有效", check_r2_relative_links),
        ("R3", "活文档零退役/漂移旧口径", check_r3_retired_tokens),
        ("R4", "ADR Frontmatter 完备", check_r4_adr_frontmatter),
        ("R5", "plugins-manifest.json 跨文件同步", check_r5_plugins_manifest_sync),
    )

    total_errors = 0
    for code, title, fn in hard_checks:
        issues = fn(root)
        if issues:
            total_errors += len(issues)
            print(f"[FAIL] {code} {title} ({len(issues)} 项)")
            for item in issues:
                print(f"       - {item}")
        else:
            print(f"[PASS] {code} {title}")

    r6_warnings = check_r6_docx_freshness(root)
    if r6_warnings:
        level = "FAIL" if args.strict else "WARN"
        print(f"[{level}] R6 .docx 手册同步提示 ({len(r6_warnings)} 项)")
        for item in r6_warnings:
            print(f"       - {item}")
        if args.strict:
            total_errors += len(r6_warnings)
    else:
        print("[PASS] R6 .docx 手册同步提示")

    warn_count = 0 if args.strict else len(r6_warnings)
    print(f"\nSummary: {total_errors} error(s), {warn_count} warning(s)")
    return 1 if total_errors > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
