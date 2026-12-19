#!/usr/bin/env python3
"""仓内文档防漂移与一致性巡检门禁（纯 Python 标准库，跨平台）。

检查规则：
  R1  无个人本机绝对路径残留（/Users/、~/.codex/、C:\\Users\\、D:\\）
  R2  Markdown 仓内相对链接与图片目标存在（忽略代码块、外链、file://、mailto:、纯锚点）
  R3  活文档禁用已退役/漂移旧口径（/hub/api/user、/api/me/vault、redirect: 'manual'）
  R4  docs/adr/00*.md 具备合法 YAML frontmatter（含 status、date），且 0005 标记 Superseded
  R5  deploy/plugins-manifest.json 六维防撞车规约（P-CHECK-1 ~ P-CHECK-6）及与 customization.md 第五/六节同步
  R6  手册 .md 与配套 .docx 的 git 提交时间比对（默认 Warning，--strict 升级为 Error）
  R7  跨模块七大链路不变量巡检（品牌徽标同源、退役词清零、文档能力边界、配额/三池常数与纯底座边界）
  R8  OpenSpec 活规格与配置结构校验（openspec/config.yaml、openspec/specs/*/spec.md 索引覆盖及 openspec validate --strict）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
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
ALLOWED_SUBPATH_MODES: frozenset[str] = frozenset(
    {"none", "jhub_patched", "rpc_relative", "native_subpath"}
)
CAPABILITY_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SELF_DISABLED_CONFLICTS: frozenset[str] = frozenset({"session-title-llm"})
SYSTEM_EXCLUSIVE_SLOTS: dict[str, str] = {
    "conversation.chat.node#dsh-turn-speaker": "dsh-web-market",
    "conversation.hero.agentPreset": "dsh-web-market",
    "sidebar.brand.name": "dsh-web-nav",
    "sidebar.settings": "dsh-web-nav",
    "settings.launcher": "dsh-web-nav",
}
SYSTEM_HTTP_ROUTE_PREFIXES: dict[str, str] = {
    "/dsh-compat/*": "dsh-web-compat",
    "/api/dsh-web-library/*": "dsh-web-library",
    "/api/dsh-web-market/*": "dsh-web-market",
    "/api/dsh-web-browser/*": "dsh-web-browser-sidebar",
    "/api/dsh-web-recover/*": "dsh-web-recover",
    "/api/dsh-web-workspace/*": "dsh-web-workspace",
    "/api/dsh-web-fonts/*": "dsh-web-branding",
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
YAML_KV_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$")

DOCX_PAIRS: tuple[tuple[str, str, str], ...] = (
    (
        "docs/user-manual.md",
        "docs/渝电小信-普通员工办公使用手册.docx",
        "python tools/build_user_manual.py",
    ),
    (
        "docs/admin-manual.md",
        "docs/渝电小信-运营管理员治理手册.docx",
        "python tools/build_admin_manual.py",
    ),
    (
        "docs/scenario-onboarding.md",
        "docs/渝电小信-业务场景开发与迁入手册.docx",
        "python tools/build_scenario_onboarding.py",
    ),
    (
        "docs/deployment.md",
        "docs/渝电小信-部署升级与跨节点运维手册.docx",
        "python tools/build_deployment_manual.py --docx-only",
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
    skills_dir = root / ".agents" / "skills"
    if skills_dir.is_dir():
        files.extend(sorted(p for p in skills_dir.rglob("*.md") if p.is_file()))
    openspec_dir = root / "openspec"
    if openspec_dir.is_dir():
        files.extend(sorted(p for p in openspec_dir.rglob("*.md") if p.is_file()))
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
    targets: list[str] = list(LIVE_DOCS)
    openspec_specs = root / "openspec" / "specs"
    if openspec_specs.is_dir():
        targets.extend(
            _rel(p, root) for p in sorted(openspec_specs.glob("*/spec.md")) if p.is_file()
        )

    for rel in targets:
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


def _routes_overlap(r1: str, r2: str) -> bool:
    if r1 == r2:
        return True
    if r1.endswith("/*"):
        base1 = r1[:-2]
        prefix1 = r1[:-1]
        if r2 == base1 or r2.startswith(prefix1):
            return True
    if r2.endswith("/*"):
        base2 = r2[:-2]
        prefix2 = r2[:-1]
        if r1 == base2 or r1.startswith(prefix2):
            return True
    return False


def _extract_subpath_patched_plugins(cb_path: Path) -> set[str] | None:
    if not cb_path.is_file():
        return None
    text = cb_path.read_text(encoding="utf-8")
    m = re.search(r"_SUBPATH_PATCHED_PLUGINS\s*=\s*frozenset\(\s*\{([^}]*)\}\s*\)", text, re.S)
    if not m:
        return set()
    return {tok.strip() for tok in re.findall(r'"([^"]+)"|\'([^\']+)\'', m.group(1)) for tok in tok if tok}


def _collect_resolved_conflict_universe(root: Path, manifest: dict) -> set[str] | None:
    admin_patch = root / "deploy" / "instance" / "admin-patch.mjs"
    presets_mjs = root / "deploy" / "instance" / "plugins" / "dsh-web-market" / "presets.mjs"
    if not admin_patch.is_file() or not presets_mjs.is_file():
        return None
    resolved = set(str(x).strip() for x in (manifest.get("retired_builtin_ids") or []) if str(x).strip())
    resolved |= set(SELF_DISABLED_CONFLICTS)
    for js_file in (admin_patch, presets_mjs):
        txt = js_file.read_text(encoding="utf-8")
        for m in re.finditer(r"""['"]([A-Za-z0-9_@./-]+)['"]""", txt):
            resolved.add(m.group(1))
    return resolved


def _extract_customization_section_six(doc_path: Path) -> str | None:
    lines = doc_path.read_text(encoding="utf-8").splitlines()
    start_idx = -1
    for idx, line in enumerate(lines):
        if re.match(r"^##\s+六[、.\s]", line):
            start_idx = idx
            break
    if start_idx == -1:
        return None
    sec_lines = [lines[start_idx]]
    for line in lines[start_idx + 1 :]:
        if re.match(r"^##\s+", line):
            break
        sec_lines.append(line)
    return "\n".join(sec_lines)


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

    if len(plugins) != 18:
        errors.append(f"deploy/plugins-manifest.json: 插件数量应为 18，当前 {len(plugins)}")

    enabled_ids: set[str] = set()
    disabled_ids: set[str] = set()
    versions: dict[str, str] = {}
    seen_domains: dict[str, str] = {}
    seen_exclusive_slots: dict[str, str] = dict(SYSTEM_EXCLUSIVE_SLOTS)
    seen_preview_exts: dict[str, str] = {}
    claimed_routes: list[tuple[str, str]] = [
        (route, owner) for route, owner in SYSTEM_HTTP_ROUTE_PREFIXES.items()
    ]
    seen_agent_tools: dict[str, str] = {}
    seen_commands: dict[str, str] = {}

    instance_dir = root / "deploy" / "instance"
    subpath_patched_set = _extract_subpath_patched_plugins(instance_dir / "community-bundles.py")
    resolved_universe = _collect_resolved_conflict_universe(root, manifest)

    for idx, entry in enumerate(plugins):
        if not isinstance(entry, dict):
            errors.append(f"deploy/plugins-manifest.json: plugins[{idx}] 非对象")
            continue
        pid = entry.get("id")
        npm_name = entry.get("npm_name")
        default_enabled = entry.get("default_enabled")
        version = entry.get("version")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"deploy/plugins-manifest.json: plugins[{idx}] 缺少有效 id")
            continue
        if not isinstance(npm_name, str) or not npm_name.strip():
            errors.append(f"deploy/plugins-manifest.json: `{pid}` 缺少有效 npm_name")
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

        # P-CHECK-1: capability_domain 全局唯一 + conflicts_resolved 均已实际禁用或退役
        cap_domain = entry.get("capability_domain")
        if not isinstance(cap_domain, str) or not CAPABILITY_DOMAIN_RE.match(cap_domain.strip()):
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-1] `{pid}` 缺少合法的唯一 capability_domain"
            )
        else:
            cap_domain = cap_domain.strip()
            if cap_domain in seen_domains:
                errors.append(
                    f"deploy/plugins-manifest.json: [P-CHECK-1] capability_domain `{cap_domain}` 撞车"
                    f"（`{seen_domains[cap_domain]}` vs `{pid}`）"
                )
            else:
                seen_domains[cap_domain] = pid

        conflicts_resolved = entry.get("conflicts_resolved")
        if not isinstance(conflicts_resolved, list) or any(
            not isinstance(c, str) or not c.strip() for c in conflicts_resolved
        ):
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-1] `{pid}` 缺少合法的 conflicts_resolved 字符串数组"
            )
        elif resolved_universe is not None:
            for c_tok in conflicts_resolved:
                if c_tok.strip() not in resolved_universe:
                    errors.append(
                        f"deploy/plugins-manifest.json: [P-CHECK-1] `{pid}` 声明的冲突项 `{c_tok}` "
                        "未在 retired_builtin_ids / admin-patch.mjs / presets.mjs 中实际关停"
                    )

        # P-CHECK-2 / P-CHECK-3 / P-CHECK-4 / P-CHECK-6: surfaces 结构与正交防撞车校验
        surfaces = entry.get("surfaces")
        if not isinstance(surfaces, dict):
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-6] `{pid}` 缺少 surfaces 声明对象"
            )
            continue

        ui_slots = surfaces.get("ui_slots")
        http_routes = surfaces.get("http_routes")
        subpath_mode = surfaces.get("subpath_mode")
        agent_tools = surfaces.get("agent_tools")
        commands = surfaces.get("commands")

        if not isinstance(ui_slots, list) or any(not isinstance(s, str) or not s.strip() for s in ui_slots):
            errors.append(f"deploy/plugins-manifest.json: [P-CHECK-2] `{pid}` surfaces.ui_slots 非合法字符串数组")
            ui_slots = []
        if not isinstance(http_routes, list) or any(
            not isinstance(r, str) or not r.strip().startswith("/") for r in http_routes
        ):
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-3] `{pid}` surfaces.http_routes 必须是以 `/` 开头的路径数组"
            )
            http_routes = []
        if subpath_mode not in ALLOWED_SUBPATH_MODES:
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-3] `{pid}` surfaces.subpath_mode `{subpath_mode}` "
                f"不在允许集合 {sorted(ALLOWED_SUBPATH_MODES)}"
            )
        if not isinstance(agent_tools, list) or any(not isinstance(t, str) or not t.strip() for t in agent_tools):
            errors.append(f"deploy/plugins-manifest.json: [P-CHECK-4] `{pid}` surfaces.agent_tools 非合法字符串数组")
            agent_tools = []
        if not isinstance(commands, list) or any(
            not isinstance(c, str) or not c.strip().startswith("/") for c in commands
        ):
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-4] `{pid}` surfaces.commands 必须是以 `/` 开头的斜杠命令数组"
            )
            commands = []

        # P-CHECK-2: 独占前端槽位与文件后缀接管零重叠
        for raw_slot in ui_slots:
            slot = raw_slot.strip()
            if not slot.startswith(("multi:", "dom-observer:")):
                slot_key = slot.split("-exts:", 1)[0]
                if slot_key in seen_exclusive_slots:
                    errors.append(
                        f"deploy/plugins-manifest.json: [P-CHECK-2] 独占前端槽位 `{slot_key}` 撞车"
                        f"（`{seen_exclusive_slots[slot_key]}` vs `{pid}`）"
                    )
                else:
                    seen_exclusive_slots[slot_key] = pid
            if "-exts:" in slot:
                _, ext_csv = slot.split("-exts:", 1)
                for raw_ext in ext_csv.split(","):
                    ext = raw_ext.strip().lower().lstrip(".")
                    if not ext:
                        continue
                    if ext in seen_preview_exts:
                        errors.append(
                            f"deploy/plugins-manifest.json: [P-CHECK-2] 文件预览/编辑后缀 `.{ext}` 撞车"
                            f"（`{seen_preview_exts[ext]}` vs `{pid}`）"
                        )
                    else:
                        seen_preview_exts[ext] = pid

        # P-CHECK-3: HTTP 路由前缀零重叠 + JupyterHub 子路径策略强制闭环
        for raw_route in http_routes:
            route = raw_route.strip()
            for existing_route, existing_owner in claimed_routes:
                if existing_owner != pid and _routes_overlap(existing_route, route):
                    errors.append(
                        f"deploy/plugins-manifest.json: [P-CHECK-3] HTTP 路由 `{route}` 与 `{existing_route}` 撞车"
                        f"（`{existing_owner}` vs `{pid}`）"
                    )
            claimed_routes.append((route, pid))

        if http_routes and subpath_mode == "none":
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-3] `{pid}` 声明了 http_routes 但 subpath_mode 为 `none`"
            )
        if not http_routes and subpath_mode != "none":
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-3] `{pid}` 无 http_routes 但 subpath_mode 为 `{subpath_mode}`"
            )
        if (
            subpath_mode == "jhub_patched"
            and subpath_patched_set is not None
            and npm_name.strip() not in subpath_patched_set
        ):
            errors.append(
                f"deploy/plugins-manifest.json: [P-CHECK-3] `{pid}` 声明 `subpath_mode=jhub_patched`，"
                "但未登记在 deploy/instance/community-bundles.py `_SUBPATH_PATCHED_PLUGINS`"
            )

        # P-CHECK-4: 智能体工具名与斜杠命令零撞车
        for raw_tool in agent_tools:
            tool_name = raw_tool.strip()
            if tool_name in seen_agent_tools:
                errors.append(
                    f"deploy/plugins-manifest.json: [P-CHECK-4] 智能体工具/技能 `{tool_name}` 撞车"
                    f"（`{seen_agent_tools[tool_name]}` vs `{pid}`）"
                )
            else:
                seen_agent_tools[tool_name] = pid

        for raw_cmd in commands:
            cmd_name = raw_cmd.strip()
            if cmd_name in seen_commands:
                errors.append(
                    f"deploy/plugins-manifest.json: [P-CHECK-4] 斜杠命令 `{cmd_name}` 撞车"
                    f"（`{seen_commands[cmd_name]}` vs `{pid}`）"
                )
            else:
                seen_commands[cmd_name] = pid

    if len(enabled_ids) != 14 or len(disabled_ids) != 4:
        errors.append(
            "deploy/plugins-manifest.json: default_enabled 分布应为 14 true / 4 false，"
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

    sec_six = _extract_customization_section_six(custom_path)
    if sec_six is None:
        errors.append("docs/agents/customization.md: 未找到 `## 六` 插件准入与防撞车规约章节")
    else:
        for rule_id in (f"P-CHECK-{i}" for i in range(1, 7)):
            if rule_id not in sec_six:
                errors.append(
                    f"docs/agents/customization.md: 第六节缺少防撞车规则条目 `{rule_id}`"
                )
        for cap_domain, owner_pid in seen_domains.items():
            if cap_domain not in sec_six:
                errors.append(
                    f"docs/agents/customization.md: 第六节正交关系表未登记 `{owner_pid}` 的 capability_domain `{cap_domain}`"
                )

    forbidden_plugin_drifts = (
        "17 款纯离线",
        "17 款正交纯离线",
        "17 款离线插件",
        "17 款工作台插件",
        "13默认+4按需",
        "13 默认 + 4 按需",
        "15 款纯离线插件",
        "15 款正交纯离线插件",
        "13默认+2按需",
        "11 款默认开启插件",
        "11默认插件预烘焙",
        "dsh-doc-outline",
        "dsh-selection-edit",
        "dsh-diagram-to-excel",
    )
    drift_scan_targets = (
        "README.md",
        "GLOSSARY.md",
        "docs/architecture.md",
        "docs/plugins.md",
        "docs/user-manual.md",
        "docs/admin-manual.md",
        "docs/scenario-onboarding.md",
        "deploy/offline/部署说明.md",
        "deploy/platform/app/help_kb.py",
    )
    for rel_target in drift_scan_targets:
        t_path = root / rel_target
        if not t_path.is_file():
            continue
        for lineno, line in enumerate(t_path.read_text(encoding="utf-8").splitlines(), 1):
            for bad_tok in forbidden_plugin_drifts:
                if bad_tok in line and not _line_clause_is_retirement_statement(line, bad_tok):
                    errors.append(
                        f"{rel_target}:{lineno}: [P-CHECK-6] 存在与 plugins-manifest.json 漂移的伪插件名或旧数量 `{bad_tok}`"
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


def _git_is_dirty(root: Path, rel_path: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--", rel_path],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return False
    return proc.returncode == 0 and bool(proc.stdout.strip())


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

        md_dirty = _git_is_dirty(root, md_rel)
        docx_dirty = _git_is_dirty(root, docx_rel)
        docx_newer_on_disk = docx_path.stat().st_mtime + 1.0 >= md_path.stat().st_mtime

        if md_dirty and not (docx_dirty and docx_newer_on_disk):
            warnings.append(
                f"{md_rel} 已在工作区修改但 {docx_rel} 尚未同步更新，请提交前运行 `{rebuild_cmd}`"
            )
            continue
        if docx_dirty and docx_newer_on_disk:
            continue

        md_ts = _git_last_commit_ts(root, md_rel)
        docx_ts = _git_last_commit_ts(root, docx_rel)
        if md_ts is not None and docx_ts is not None and md_ts > docx_ts:
            warnings.append(
                f"{md_rel} 最新提交时间晚于 {docx_rel}（{md_ts} > {docx_ts}），"
                f"请运行 `{rebuild_cmd}` 同步重建"
            )
    return warnings


def check_r7_chain_governance(root: Path) -> list[str]:
    import importlib.util

    script_path = root / ".agents" / "skills" / "dsh-chain-governance" / "scripts" / "audit_chains.py"
    if not script_path.is_file():
        return [".agents/skills/dsh-chain-governance/scripts/audit_chains.py: R7 链路治理巡检脚本缺失"]
    spec = importlib.util.spec_from_file_location("dsh_chain_governance_audit", script_path)
    if spec is None or spec.loader is None:
        return [".agents/skills/dsh-chain-governance/scripts/audit_chains.py: 无法加载 R7 巡检模块"]
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.audit_chains(root))


def _resolve_openspec_bin() -> str | None:
    env_bin = os.environ.get("OPENSPEC_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("openspec")


def check_r8_openspec_hygiene(root: Path) -> list[str]:
    errors: list[str] = []
    openspec_dir = root / "openspec"
    cfg_path = openspec_dir / "config.yaml"
    specs_dir = openspec_dir / "specs"
    if not cfg_path.is_file():
        return ["openspec/config.yaml: OpenSpec 配置文件缺失"]

    cfg_text = cfg_path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore[import-untyped]

        parsed_cfg = yaml.safe_load(cfg_text)
        if not isinstance(parsed_cfg, dict) or not str(parsed_cfg.get("schema") or "").strip():
            errors.append("openspec/config.yaml: 缺少合法顶层 `schema` 配置")
        rules = parsed_cfg.get("rules") if isinstance(parsed_cfg, dict) else None
        if isinstance(rules, dict):
            for artifact, items in rules.items():
                if not isinstance(items, list) or any(not isinstance(it, str) for it in items):
                    errors.append(
                        f"openspec/config.yaml: `rules.{artifact}` 必须全部为字符串数组（含冒号项须加引号）"
                    )
    except ImportError:
        if not re.search(r"^schema\s*:\s*\S+", cfg_text, re.M):
            errors.append("openspec/config.yaml: 缺少顶层 `schema:` 声明")
    except Exception as exc:
        errors.append(f"openspec/config.yaml: YAML 解析失败: {exc}")

    spec_files = sorted(specs_dir.glob("*/spec.md")) if specs_dir.is_dir() else []
    if not spec_files:
        errors.append("openspec/specs/: 未找到任何 `<domain>/spec.md` 活规格文件")
        return errors

    platform_index_path = root / "docs" / "specs" / "platform.md"
    platform_index_text = (
        platform_index_path.read_text(encoding="utf-8") if platform_index_path.is_file() else ""
    )

    for sp in spec_files:
        rel = _rel(sp, root)
        txt = sp.read_text(encoding="utf-8")
        if not re.search(r"^##\s+Purpose\b", txt, re.M):
            errors.append(f"{rel}: 缺少标准章节 `## Purpose`")
        if not re.search(r"^##\s+Requirements\b", txt, re.M):
            errors.append(f"{rel}: 缺少标准章节 `## Requirements`")
        if not re.search(r"^###\s+Requirement:\s+\S+", txt, re.M):
            errors.append(f"{rel}: 至少需要 1 条 `### Requirement: <name>` 条目")
        if not re.search(r"\b(?:SHALL|MUST)\b", txt):
            errors.append(f"{rel}: 需求正文缺少标准约束关键词 `SHALL` 或 `MUST`")
        if not re.search(r"^####\s+Scenario:\s+\S+", txt, re.M):
            errors.append(f"{rel}: 至少需要 1 条 `#### Scenario: <name>` 验收场景")
        if platform_index_text and rel not in platform_index_text:
            errors.append(f"docs/specs/platform.md: 活规格总览索引未收录 `{rel}`")

    openspec_bin = _resolve_openspec_bin()
    if openspec_bin:
        cmd_all = [openspec_bin, "validate", "--all", "--strict", "--no-interactive"]
        proc = subprocess.run(
            cmd_all,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stdout + "\n" + proc.stderr).strip()
            tail = " | ".join(ln.strip() for ln in detail.splitlines()[-6:] if ln.strip())
            errors.append(f"openspec validate --all --strict 失败: {tail or f'exit {proc.returncode}'}")

        archive_dir = openspec_dir / "changes" / "archive"
        has_archived = archive_dir.is_dir() and any(p.is_dir() for p in archive_dir.iterdir())
        if has_archived:
            cmd_arch = [openspec_bin, "validate", "--archived", "--strict", "--no-interactive"]
            proc_arch = subprocess.run(
                cmd_arch,
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            if proc_arch.returncode != 0:
                detail = (proc_arch.stdout + "\n" + proc_arch.stderr).strip()
                tail = " | ".join(ln.strip() for ln in detail.splitlines()[-6:] if ln.strip())
                errors.append(
                    f"openspec validate --archived --strict 失败: {tail or f'exit {proc_arch.returncode}'}"
                )

    return errors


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
        ("R7", "跨模块七大链路不变量巡检", check_r7_chain_governance),
        ("R8", "OpenSpec 活规格与配置强校验", check_r8_openspec_hygiene),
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
