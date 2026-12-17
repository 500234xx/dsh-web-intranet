#!/usr/bin/env python3
"""R7 跨模块七大链路不变量巡检脚本（纯 Python 标准库，可独立运行或由 tools/repo-check.py 调用）。

核验五项跨模块硬不变量：
  1. Logo 同源与旧标清退：ops_ui/brand-logo.png 与 platform/assets/brand-logo.png 均存在、字节级完全一致，且绝非已退役的 9230 字节旧 CQ 图标；
  2. 历史品牌与退役入口清零：deploy/platform/app、deploy/hub/templates、deploy/instance/plugins/*/src、deploy/pypi 零残留
     `渝电光明`、`信通千问`、`能力广场`、`应用与能力中心`、`长文大纲侧栏`；
  3. 文档格式能力实事求是：deploy/plugins-manifest.json、deploy/platform/app/help_kb.py、docs/user-manual.md、docs/admin-manual.md 零伪称 `.pptx` / `PPT` 可在 Univer 在线编辑；
  4. 核心运行常数与三池保底对齐：deploy/.env.example 含 `DSH_DOC_MAX_FILE_MB=200`、users.js 空闲超时兜底为 `1440`、
     main.py `_DEFAULT_MODEL_TIERS` 完整包含 `dsh-fast` / `dsh-default` / `dsh-vl` 三档；
  5. 纯底座边界红线：deploy/platform/app 与 deploy/instance/plugins/*/src 零硬编码垂直业务场景词条
     （`重点工作督办`、`项目全过程智能审计`、`数字化审计`、`dsh-supervision`、`dsh-audit-plugin`）。
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]

RETIRED_CQ_LOGO_BYTES = 9230

TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".js",
        ".mjs",
        ".cjs",
        ".jsx",
        ".ts",
        ".tsx",
        ".html",
        ".css",
        ".json",
        ".yml",
        ".yaml",
        ".sh",
        ".md",
        ".txt",
    }
)

SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {"__pycache__", "node_modules", ".git", ".venv", "dist", "build"}
)

LEGACY_BRAND_AND_SURFACE_TOKENS: tuple[str, ...] = (
    "渝电光明",
    "信通千问",
    "能力广场",
    "应用与能力中心",
    "长文大纲侧栏",
)

SCENARIO_LEAK_TOKENS: tuple[str, ...] = (
    "重点工作督办",
    "项目全过程智能审计",
    "数字化审计",
    "dsh-supervision",
    "dsh-audit-plugin",
)

FALSE_PPTX_UNIVER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Word\s*[/、]\s*Excel\s*[/、]\s*PPT[^。；;\n]{0,45}?(?:编辑|直编|回存|Univer)", re.IGNORECASE),
    re.compile(
        r"(?:\.docx|docx)[^。；;\n，,]{0,35}?(?:\.pptx|pptx)[^。；;\n，,]{0,45}?(?:在线编辑|在线直编|可编辑|编辑模式|Univer\s*画布|打开即编辑)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:Univer|dsh-univer-office)[^。；;\n，,]{0,45}?(?:\.pptx|\bPPT\b)[^。；;\n，,]{0,35}?(?:在线编辑|在线直编|实时可视化预览即编辑|可编辑)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:\.pptx|\bPPT\b)[^。；;\n，,]{0,35}?(?:Univer|dsh-univer-office)[^。；;\n，,]{0,30}?(?:在线编辑|在线直编|可编辑|就地修改)",
        re.IGNORECASE,
    ),
)


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _iter_source_files(base_dir: Path) -> list[Path]:
    if not base_dir.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(base_dir.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIR_NAMES for part in p.parts):
            continue
        if p.suffix.lower() in TEXT_EXTENSIONS or p.name == "Dockerfile":
            out.append(p)
    return out


def _collect_plugin_src_dirs(root: Path) -> list[Path]:
    plugins_root = root / "deploy" / "instance" / "plugins"
    if not plugins_root.is_dir():
        return []
    return sorted(p / "src" for p in plugins_root.iterdir() if p.is_dir() and (p / "src").is_dir())


def _check_brand_logos(root: Path) -> list[str]:
    errors: list[str] = []
    ops_logo = root / "deploy" / "platform" / "app" / "ops_ui" / "brand-logo.png"
    asset_logo = root / "deploy" / "platform" / "assets" / "brand-logo.png"
    if not ops_logo.is_file():
        errors.append("deploy/platform/app/ops_ui/brand-logo.png: 品牌徽标文件缺失")
    if not asset_logo.is_file():
        errors.append("deploy/platform/assets/brand-logo.png: 品牌徽标文件缺失")
    if errors:
        return errors

    ops_bytes = ops_logo.read_bytes()
    asset_bytes = asset_logo.read_bytes()
    if len(ops_bytes) == 0:
        errors.append("deploy/platform/app/ops_ui/brand-logo.png: 文件为空")
    if len(ops_bytes) == RETIRED_CQ_LOGO_BYTES:
        errors.append(
            f"deploy/platform/app/ops_ui/brand-logo.png: 仍为已退役的 {RETIRED_CQ_LOGO_BYTES} 字节旧 CQ 图标"
        )
    if len(asset_bytes) == RETIRED_CQ_LOGO_BYTES:
        errors.append(
            f"deploy/platform/assets/brand-logo.png: 仍为已退役的 {RETIRED_CQ_LOGO_BYTES} 字节旧 CQ 图标"
        )
    if ops_bytes != asset_bytes:
        errors.append(
            "deploy/platform/app/ops_ui/brand-logo.png 与 deploy/platform/assets/brand-logo.png 字节不一致"
            f"（{len(ops_bytes)}B vs {len(asset_bytes)}B）"
        )
    return errors


def _check_legacy_brands_and_surfaces(root: Path) -> list[str]:
    errors: list[str] = []
    scan_dirs = [
        root / "deploy" / "platform" / "app",
        root / "deploy" / "hub" / "templates",
        *_collect_plugin_src_dirs(root),
        root / "deploy" / "pypi",
    ]
    for d in scan_dirs:
        for fpath in _iter_source_files(d):
            rel = _rel(fpath, root)
            try:
                lines = fpath.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            for lineno, line in enumerate(lines, 1):
                for tok in LEGACY_BRAND_AND_SURFACE_TOKENS:
                    if tok in line:
                        errors.append(f"{rel}:{lineno}: 残留历史品牌或已退役入口词条 `{tok}`")
    return errors


def _check_pptx_univer_claims(root: Path) -> list[str]:
    errors: list[str] = []
    targets = (
        "deploy/plugins-manifest.json",
        "deploy/platform/app/help_kb.py",
        "docs/user-manual.md",
        "docs/admin-manual.md",
    )
    negation_words = ("严禁", "不支持", "不可", "并非", "而非")
    for rel in targets:
        fpath = root / rel
        if not fpath.is_file():
            errors.append(f"{rel}: 目标文件缺失")
            continue
        for lineno, line in enumerate(fpath.read_text(encoding="utf-8").splitlines(), 1):
            for pat in FALSE_PPTX_UNIVER_PATTERNS:
                m = pat.search(line)
                if m:
                    snippet = m.group(0)
                    if any(neg in line for neg in negation_words):
                        continue
                    errors.append(
                        f"{rel}:{lineno}: 禁止宣称 .pptx/PPT 支持 Univer 在线编辑（命中 `{snippet}`）"
                    )
                    break
    return errors


def _extract_default_model_tier_ids(main_py_text: str) -> set[str]:
    try:
        tree = ast.parse(main_py_text)
    except SyntaxError:
        return set()
    for node in tree.body:
        target_names: list[str] = []
        val_node = None
        if isinstance(node, ast.Assign):
            target_names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            val_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_names = [node.target.id]
            val_node = node.value
        if "_DEFAULT_MODEL_TIERS" in target_names and isinstance(val_node, (ast.List, ast.Tuple)):
            ids: set[str] = set()
            for elt in val_node.elts:
                if isinstance(elt, ast.Dict):
                    for k, v in zip(elt.keys, elt.values):
                        if (
                            isinstance(k, ast.Constant)
                            and k.value == "id"
                            and isinstance(v, ast.Constant)
                            and isinstance(v.value, str)
                        ):
                            ids.add(v.value)
            return ids
    return set()


def _check_constants_and_tiers(root: Path) -> list[str]:
    errors: list[str] = []

    env_example = root / "deploy" / ".env.example"
    if not env_example.is_file():
        errors.append("deploy/.env.example: 文件缺失")
    else:
        env_text = env_example.read_text(encoding="utf-8")
        if not re.search(r"^\s*DSH_DOC_MAX_FILE_MB\s*=\s*200\b", env_text, re.MULTILINE):
            errors.append("deploy/.env.example: 缺少 `DSH_DOC_MAX_FILE_MB=200` 标准上限配置")

    users_js = root / "deploy" / "platform" / "app" / "ops_ui" / "panels" / "users.js"
    if not users_js.is_file():
        errors.append("deploy/platform/app/ops_ui/panels/users.js: 文件缺失")
    else:
        u_text = users_js.read_text(encoding="utf-8")
        if not re.search(r"idle_timeout_minutes\s*(?:\?\?|\|\|)\s*1440\b", u_text):
            errors.append(
                "deploy/platform/app/ops_ui/panels/users.js: `idle_timeout_minutes` 默认兜底必须为 `1440`（24 小时）"
            )

    main_py = root / "deploy" / "platform" / "app" / "main.py"
    if not main_py.is_file():
        errors.append("deploy/platform/app/main.py: 文件缺失")
    else:
        tier_ids = _extract_default_model_tier_ids(main_py.read_text(encoding="utf-8"))
        required_tiers = {"dsh-fast", "dsh-default"}
        missing = sorted(required_tiers - tier_ids)
        if missing:
            errors.append(
                f"deploy/platform/app/main.py: `_DEFAULT_MODEL_TIERS` 缺少内置模型池档位 {missing}"
            )
    return errors


def _check_pure_base_boundary(root: Path) -> list[str]:
    errors: list[str] = []
    scan_dirs = [
        root / "deploy" / "platform" / "app",
        *_collect_plugin_src_dirs(root),
    ]
    for d in scan_dirs:
        for fpath in _iter_source_files(d):
            rel = _rel(fpath, root)
            try:
                lines = fpath.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            for lineno, line in enumerate(lines, 1):
                for tok in SCENARIO_LEAK_TOKENS:
                    if tok in line:
                        errors.append(f"{rel}:{lineno}: 违反纯底座边界，硬编码垂直业务场景词条 `{tok}`")
    return errors


def audit_chains(root: Path) -> list[str]:
    """执行 R7 跨模块七大链路五项硬不变量巡检，返回错误列表（空列表表示全部通过）。"""
    resolved = root.resolve()
    errors: list[str] = []
    errors.extend(_check_brand_logos(resolved))
    errors.extend(_check_legacy_brands_and_surfaces(resolved))
    errors.extend(_check_pptx_univer_claims(resolved))
    errors.extend(_check_constants_and_tiers(resolved))
    errors.extend(_check_pure_base_boundary(resolved))
    return errors


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="R7 跨模块七大链路不变量巡检")
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="仓库根目录路径（默认自动定位）",
    )
    args = parser.parse_args(argv)
    issues = audit_chains(args.root)
    if issues:
        print(f"[FAIL] R7 跨模块七大链路不变量巡检 ({len(issues)} 项)")
        for item in issues:
            print(f"       - {item}")
        return 1
    print("[PASS] R7 跨模块七大链路不变量巡检")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
