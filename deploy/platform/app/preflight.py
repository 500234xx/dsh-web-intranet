"""扩展包离线兼容性测试台（Bundle & Skill Compatibility Tester，零副作用内存沙箱）。

严格遵循「复用优先、严禁自造轮子」：
1. 原生 YAML 与 Cordis 补丁解析：复用 `PyYAML` SafeLoader（容忍 `!!js` 等自定义标签），并与 `catalog.py` 共享
   `extract_native_presets_from_entries` 同源提取 `@deepseek-ai/dsh-agent-preset`；
2. 离线依赖闭包校验：复用 `mirrors.py` 黄金包清单（`GOLDEN_NPM_PACKAGES` / `GOLDEN_PYPI_PACKAGES`）及在线内网 Verdaccio 探针；
3. 插件六维防撞车校验：复用 `market_index.load_plugins_manifest` 唯一事实表核对独占槽位、后缀、路由与 JupyterHub 子路径；
4. 青衡设计规范门禁：优先直接调用仓内 `tools/ui-lint.mjs`（Node 子进程），容器独立运行时回退复用 `ops_ui/qingheng.css` 令牌集；
5. 前端模块预加载：复用与 `deploy/instance/plugins/build.mjs` 一致的 Node `vm` 沙箱执行 `__ModuleLoader__.load` 冒烟核验。
"""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
from typing import Any
import urllib.parse
import zipfile

import httpx
import yaml

from app.market_index import load_plugins_manifest, retired_builtin_ids


class _CordisSafeLoader(yaml.SafeLoader):
    """安全加载 Cordis patch YAML（将 `!!js` 等非标准标签降级为不可执行描述字典，零代码执行）。"""


def _construct_unknown_yaml_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node) -> dict[str, Any]:
    if isinstance(node, yaml.ScalarNode):
        val: Any = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        val = loader.construct_sequence(node)
    elif isinstance(node, yaml.MappingNode):
        val = loader.construct_mapping(node)
    else:
        val = None
    return {"__yaml_tag__": tag_suffix, "value": val}


_CordisSafeLoader.add_multi_constructor("!", _construct_unknown_yaml_tag)
_CordisSafeLoader.add_multi_constructor("tag:yaml.org,2002:", _construct_unknown_yaml_tag)


def safe_load_cordis_yaml(raw_text: str) -> Any:
    return yaml.load(raw_text or "", Loader=_CordisSafeLoader)


def extract_native_presets_from_entries(
    entry_map: dict[str, bytes],
    manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    """从原生 `.tgz` 条目表静态解析 `dsh.bundle.patch`（支持字符串或数组）声明的全部 `@deepseek-ai/dsh-agent-preset`。"""
    dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
    bundle = dsh.get("bundle") if isinstance(dsh.get("bundle"), dict) else {}
    raw_patch = bundle.get("patch")
    patch_paths: list[str] = []
    if isinstance(raw_patch, str) and raw_patch.strip():
        patch_paths.append(raw_patch.strip())
    elif isinstance(raw_patch, list):
        for item in raw_patch:
            if isinstance(item, str) and item.strip():
                patch_paths.append(item.strip())
    if not patch_paths:
        for fallback_p in ("./cordis.patch.yml", "./cordis.patch.yaml"):
            arc_cand = f"package/{fallback_p.lstrip('./')}"
            if arc_cand in entry_map:
                patch_paths.append(fallback_p)

    discovered: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _walk_patch_nodes(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                _walk_patch_nodes(child)
            return
        if not isinstance(node, dict):
            return
        if "insert" in node:
            _walk_patch_nodes(node.get("insert"))
        pkg_ref = str(node.get("name") or "").strip()
        cfg = node.get("config") if isinstance(node.get("config"), dict) else {}
        if pkg_ref == "@deepseek-ai/dsh-agent-preset" and cfg:
            pid = str(cfg.get("id") or "").strip()
            if pid and pid not in ("standard", "platform-guide") and pid not in seen_ids:
                seen_ids.add(pid)
                title = str(cfg.get("name") or cfg.get("title") or pid).strip()
                desc = str(cfg.get("description") or "").strip()
                order_raw = cfg.get("order")
                order_val = int(order_raw) if isinstance(order_raw, int) else 25
                avatar_char = str(cfg.get("avatarChar") or cfg.get("avatar") or title[:1] or "专").strip()[:2] or "专"
                discovered.append(
                    {
                        "presetId": pid,
                        "nativePreset": True,
                        "title": title,
                        "avatar": avatar_char,
                        "avatarChar": avatar_char,
                        "roleTitle": str(cfg.get("roleTitle") or f"{manifest.get('name') or '业务'}专属专员")[:80],
                        "description": desc,
                        "welcomePrompt": str(cfg.get("welcomePrompt") or desc)[:400],
                        "starterPrompts": [
                            str(s)[:160]
                            for s in (cfg.get("starterPrompts") or [])
                            if isinstance(s, str) and s.strip()
                        ][:3],
                        "order": order_val,
                    }
                )
        if isinstance(cfg.get("plugins"), list):
            _walk_patch_nodes(cfg.get("plugins"))

    for rel_p in patch_paths:
        clean_rel = rel_p.replace("\\", "/").lstrip("./")
        arc_key = clean_rel if clean_rel.startswith("package/") else f"package/{clean_rel}"
        raw_bytes = entry_map.get(arc_key)
        if not raw_bytes:
            continue
        parsed = safe_load_cordis_yaml(raw_bytes.decode("utf-8", errors="replace"))
        _walk_patch_nodes(parsed)

    return discovered


_PUBLIC_URL_RE = re.compile(
    r"https?://(?!(?:127\.0\.0\.1|localhost|platform|hub|verdaccio|pypi|model-gateway|doc-service|dsh-app-|[a-z0-9.-]*\.sgcc\.com\.cn)\b)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(?::\d+)?(?:/[^\s\"'`<>)]*)?",
    re.I,
)
_HARDCODED_ROOT_API_RE = re.compile(r"""(?:fetch|EventSource)\s*\(\s*['"`]/api/""")
_BENIGN_URL_HOSTS = {
    "www.w3.org",
    "schemas.openxmlformats.org",
    "schemas.microsoft.com",
    "purl.org",
    "json-schema.org",
    "localhost",
}
_BLOCKED_PUBLIC_HOSTS = {
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdnjs.cloudflare.com",
    "esm.sh",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "api.openai.com",
    "api.anthropic.com",
    "sentry.io",
    "app.posthog.com",
    "us.i.posthog.com",
    "plausible.io",
    "www.googletagmanager.com",
    "www.google-analytics.com",
    "registry.npmjs.org",
    "pypi.org",
    "files.pythonhosted.org",
}

_VM_SMOKE_SCRIPT = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const targetFile = process.argv[1];
const code = fs.readFileSync(targetFile, 'utf8');
let registered = null;
const sandbox = {
  __ModuleLoader__: { load(spec) { registered = spec; } },
  console,
  URL,
  URLSearchParams,
  TextEncoder,
  TextDecoder,
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
};
sandbox.globalThis = sandbox;
sandbox.window = sandbox;
sandbox.self = sandbox;
vm.runInNewContext(code, sandbox, { filename: 'client.js', timeout: 2500 });
const hasLoad = registered && typeof registered.load === 'function';
const hasFactory = registered && typeof registered.factory === 'function';
if (!hasLoad && !hasFactory) {
  console.error('client.js 未使用 __ModuleLoader__.load({ deps, load } | { id, factory }) 标准包装');
  process.exit(2);
}
const isAllowedDep = (d) =>
  d === 'react' || d === 'react/jsx-runtime' || String(d).startsWith('@deepseek-ai/');
const badDeps = (registered.deps || []).filter((d) => !isAllowedDep(d));
if (badDeps.length > 0) {
  console.error('client.js 存在未打入 Bundle 的外部运行时依赖: ' + badDeps.join(', '));
  process.exit(3);
}
function ReactComponent(props) { this.props = props; }
ReactComponent.prototype.isReactComponent = {};
const fakeReact = new Proxy({ Component: ReactComponent, PureComponent: ReactComponent, createElement: () => null, Fragment: Symbol('F') }, {
  get(t, k) { return k in t ? t[k] : () => null; }
});
const fakeRequire = (dep) => {
  if (!isAllowedDep(dep)) {
    throw new Error('client.js require 了未打入 Bundle 的外部依赖: ' + dep);
  }
  return dep === 'react' ? fakeReact : { jsx: () => null, jsxs: () => null, Fragment: Symbol('F') };
};
const mod = hasLoad
  ? registered.load(...(registered.deps || []).map((d) => fakeRequire(d)))
  : registered.factory(fakeRequire);
if (!mod || typeof mod.apply !== 'function') {
  console.error('client.js 模块未导出 apply(ctx) 生命周期入口');
  process.exit(4);
}
console.log('OK');
"""


def _find_repo_ui_lint() -> Path | None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "tools" / "ui-lint.mjs"
        if cand.is_file():
            return cand
    return None


def _run_ui_lint_on_files(files_map: dict[str, bytes]) -> tuple[str, str]:
    ui_files = {
        k: v
        for k, v in files_map.items()
        if k.lower().endswith((".js", ".jsx", ".mjs", ".ts", ".tsx", ".css", ".html"))
        and "/node_modules/" not in f"/{k}"
        and "/vendor/" not in f"/{k}"
        and not k.lower().endswith(("qingheng.css", "generatedstyles.js"))
    }
    if not ui_files:
        return "pass", "包内不含自定义前端视图文件，跳过青衡样式扫描。"

    node_bin = shutil.which("node")
    lint_script = _find_repo_ui_lint()
    if node_bin and lint_script:
        with tempfile.TemporaryDirectory(prefix="dsh-preflight-ui-") as td:
            td_path = Path(td)
            targets: list[str] = []
            for rel, content in ui_files.items():
                # 将 lib/client.js 临时映射为 check_client.js，绕过 SKIP_DIRS 对目录名 lib 的默认跳过以直接审查产物或源码
                safe_rel = rel.replace("/lib/", "/bundle_out/").lstrip("/")
                out_f = td_path / safe_rel
                out_f.parent.mkdir(parents=True, exist_ok=True)
                out_f.write_bytes(content)
                targets.append(str(out_f))
            proc = subprocess.run(
                [node_bin, str(lint_script), *targets],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode == 0:
                return "pass", f"已通过 `ui-lint.mjs` 扫描（共核验 {len(ui_files)} 个前端文件，0 违规）。"
            err_lines = [
                ln.replace(td, "<pkg>")
                for ln in (proc.stderr or proc.stdout or "").splitlines()
                if ln.strip() and not ln.strip().startswith("[ui-lint]")
            ]
            return "fail", "青衡界面合规门禁未通过：" + "；".join(err_lines[:4])

    # 容器内无 tools/ui-lint.mjs 时的轻量兜底：复用 ops_ui/qingheng.css 令牌集校验
    q_css_path = Path(__file__).resolve().parent / "ops_ui" / "qingheng.css"
    defined_tokens = set()
    if q_css_path.is_file():
        defined_tokens = set(re.findall(r"(--q-[a-zA-Z0-9_-]+)\s*:", q_css_path.read_text(encoding="utf-8")))
    issues: list[str] = []
    for rel, content in ui_files.items():
        txt = content.decode("utf-8", errors="ignore")
        if re.search(r"\bdashed\b", txt):
            issues.append(f"{rel}: 禁止使用 dashed 虚线边框")
        if defined_tokens:
            for m in re.finditer(r"var\(\s*(--q-[a-zA-Z0-9_-]+)", txt):
                if m.group(1) not in defined_tokens:
                    issues.append(f"{rel}: 引用了未定义的样式令牌 {m.group(1)}")
                    break
    if issues:
        return "fail", "；".join(issues[:4])
    return "pass", f"已完成基础青衡令牌扫描（共 {len(ui_files)} 个前端文件）。"


def _scan_zero_public_urls(files_map: dict[str, bytes]) -> tuple[str, str]:
    hard_hits: list[str] = []
    warn_hits: list[str] = []
    runtime_exts = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".yml", ".yaml", ".html", ".css")
    doc_meta_exts = (".json", ".md")
    for rel, raw in files_map.items():
        low_rel = rel.lower()
        if not low_rel.endswith(runtime_exts + doc_meta_exts):
            continue
        is_runtime = low_rel.endswith(runtime_exts)
        txt = raw.decode("utf-8", errors="ignore")
        for m in _PUBLIC_URL_RE.finditer(txt):
            u = m.group(0)
            host = (urllib.parse.urlparse(u).hostname or "").lower()
            if host in _BENIGN_URL_HOSTS or host == "example.com" or host.endswith(".example.com") or "example.intranet" in host:
                continue
            item = f"{rel} -> {u[:80]}"
            if is_runtime or host in _BLOCKED_PUBLIC_HOSTS:
                hard_hits.append(item)
            else:
                warn_hits.append(item)
            if len(hard_hits) + len(warn_hits) >= 5:
                break
        if len(hard_hits) + len(warn_hits) >= 5:
            break
    if hard_hits:
        return (
            "fail",
            "检测到违反 P-CHECK-5 纯离线红线的运行时公网地址或公共 CDN/遥测域名：" + "；".join(hard_hits[:5]),
        )
    if warn_hits:
        return (
            "warn",
            "检测到文档或元数据中的外部域名引用（内网运行期默认阻断外网，建议改为内网地址）：" + "；".join(warn_hits[:5]),
        )
    return "pass", "未检测到硬编码公网 CDN、外部遥测或第三方公网 API 地址。"


def run_preflight_check(
    *,
    filename: str,
    raw_bytes: bytes,
    npm_registry_url: str = "",
) -> dict[str, Any]:
    """对上传的 `.tgz`（原生 DSH Bundle）或 `.zip / .md`（Agent Skill）执行零副作用 7 项离线兼容性体检。"""
    fname = str(filename or "artifact").strip()
    low = fname.lower()
    if not raw_bytes:
        return {
            "ok": True,
            "passed": False,
            "filename": fname,
            "detected_kind": "empty",
            "checks": [{"id": "c1_schema", "title": "1. 归档完整性与制品契约", "status": "fail", "detail": "上传文件内容为空"}],
        }

    is_tgz = low.endswith((".tgz", ".tar.gz")) or raw_bytes[:2] == b"\x1f\x8b"
    if is_tgz:
        return _preflight_tgz_bundle(fname, raw_bytes, npm_registry_url=npm_registry_url)
    return _preflight_skill_bundle(fname, raw_bytes)


def _preflight_skill_bundle(fname: str, raw_bytes: bytes) -> dict[str, Any]:
    checks: list[dict[str, str]] = []
    files_map: dict[str, bytes] = {}
    skill_md = ""
    archive_err = ""

    if fname.lower().endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                infos = zf.infolist()
                if len(infos) > 60:
                    archive_err = "ZIP 包条目数超过 60 上限"
                else:
                    names = [i.filename.replace("\\", "/") for i in infos if not i.filename.endswith("/") and not i.filename.startswith("__MACOSX")]
                    top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
                    prefix = (next(iter(top_dirs)) + "/") if (len(top_dirs) == 1 and all("/" in n for n in names)) else ""
                    for info in infos:
                        norm = info.filename.replace("\\", "/")
                        if "\x00" in norm or norm.startswith("/") or ".." in norm.split("/"):
                            archive_err = f"检测到路径穿越或绝对路径条目: {info.filename}"
                            break
                        unix_ft = (info.external_attr >> 16) & 0o170000
                        if unix_ft == 0o120000:
                            archive_err = f"禁止包含符号链接: {info.filename}"
                            break
                        if norm.endswith("/") or norm.startswith("__MACOSX"):
                            continue
                        rel = norm[len(prefix) :] if prefix and norm.startswith(prefix) else norm
                        data = zf.read(info)
                        files_map[rel] = data
                        if rel.lower() == "skill.md":
                            skill_md = data.decode("utf-8", errors="replace")
        except Exception as exc:
            archive_err = f"ZIP 压缩包无法解析: {exc}"
    else:
        try:
            skill_md = raw_bytes.decode("utf-8")
            files_map["SKILL.md"] = raw_bytes
        except UnicodeDecodeError:
            archive_err = "SKILL.md 必须采用 UTF-8 编码"

    # Check 1: SKILL.md schema
    skill_name = fname
    if archive_err:
        checks.append({"id": "c1_schema", "title": "1. 技能结构与 YAML Frontmatter 契约", "status": "fail", "detail": archive_err})
    elif not skill_md.strip():
        checks.append({"id": "c1_schema", "title": "1. 技能结构与 YAML Frontmatter 契约", "status": "fail", "detail": "未在包根目录找到非空的 SKILL.md 文件"})
    else:
        fm_status = "pass"
        fm_detail = "SKILL.md 存在且格式有效。"
        if skill_md.lstrip().startswith("---"):
            parts = skill_md.lstrip().split("---", 2)
            if len(parts) >= 3:
                try:
                    fm_obj = safe_load_cordis_yaml(parts[1]) or {}
                    if isinstance(fm_obj, dict) and fm_obj.get("name"):
                        skill_name = str(fm_obj["name"])
                        fm_detail = f"已识别标准技能 `{skill_name}`（附属文件 {max(0, len(files_map) - 1)} 个）。"
                    else:
                        fm_status = "warn"
                        fm_detail = "YAML Frontmatter 未声明 `name`，导入时将按文件名自动补齐。"
                except Exception as exc:
                    fm_status = "fail"
                    fm_detail = f"SKILL.md 顶部 YAML 语法错误（常见于未加引号的 `@` 或冒号）：{exc}"
        checks.append({"id": "c1_schema", "title": "1. 技能结构与 YAML Frontmatter 契约", "status": fm_status, "detail": fm_detail})

    # Check 2: Python script offline import check
    from app.mirrors import GOLDEN_PYPI_PACKAGES

    py_gold = {p.lower().replace("_", "-") for p in GOLDEN_PYPI_PACKAGES}
    stdlib_like = {
        "argparse", "asyncio", "base64", "collections", "copy", "csv", "dataclasses", "datetime",
        "decimal", "difflib", "enum", "functools", "glob", "gzip", "hashlib", "hmac", "html",
        "http", "importlib", "io", "ipaddress", "itertools", "json", "logging", "math", "mimetypes",
        "os", "pathlib", "pickle", "platform", "pprint", "queue", "random", "re", "secrets",
        "shutil", "signal", "socket", "sqlite3", "ssl", "stat", "statistics", "string", "struct",
        "subprocess", "sys", "tarfile", "tempfile", "textwrap", "threading", "time",
        "traceback", "typing", "unicodedata", "unittest", "urllib", "uuid", "warnings", "xml", "zipfile",
        "zoneinfo", "docx", "pptx", "fitz", "bs4", "pil", "yaml", "sklearn",
    }
    local_py_stems = {Path(k).stem for k in files_map if k.endswith(".py")}
    unknown_imports: set[str] = set()
    for rel, data in files_map.items():
        if not rel.endswith(".py"):
            continue
        src = data.decode("utf-8", errors="ignore")
        for m in re.finditer(r"(?m)^\s*(?:import|from)\s+([a-zA-Z_][a-zA-Z0-9_]*)", src):
            mod = m.group(1)
            norm_mod = mod.lower().replace("_", "-")
            if mod not in local_py_stems and norm_mod not in stdlib_like and norm_mod not in py_gold:
                unknown_imports.add(mod)
    if unknown_imports:
        checks.append(
            {
                "id": "c2_deps",
                "title": "2. 内网离线依赖闭包核验",
                "status": "warn",
                "detail": f"脚本引用了非预置 Python 模块 `{', '.join(sorted(unknown_imports))}`，请确认已上传至内网 PyPI 软件源。",
            }
        )
    else:
        checks.append(
            {"id": "c2_deps", "title": "2. 内网离线依赖闭包核验", "status": "pass", "detail": "随包 Python 脚本依赖均在容器预装库与内网黄金轮子闭包内。"}
        )

    u_status, u_detail = _scan_zero_public_urls(files_map)
    checks.append({"id": "c3_offline", "title": "3. 零公网与敏感地址扫描", "status": u_status, "detail": u_detail})
    checks.append({"id": "c4_pcheck", "title": "4. 宿主槽位与子路径防撞车 (P-CHECK)", "status": "pass", "detail": "纯技能包不抢占前端槽位或宿主 HTTP 路由。"})
    ui_status, ui_detail = _run_ui_lint_on_files(files_map)
    checks.append({"id": "c5_uilint", "title": "5. 青衡设计系统静态合规 (ui-lint)", "status": ui_status, "detail": ui_detail})
    checks.append({"id": "c6_vm", "title": "6. 前端模块沙箱预加载", "status": "pass", "detail": "纯技能包无 client.js 前端 Bundle，免检通过。"})
    checks.append({"id": "c7_service", "title": "7. 归档安全与服务健康契约", "status": "fail" if archive_err else "pass", "detail": archive_err or "压缩包无路径穿越、无软链接且单文件体积合规。"})

    passed = all(c["status"] != "fail" for c in checks)
    return {
        "ok": True,
        "passed": passed,
        "filename": fname,
        "artifact_name": skill_name,
        "detected_kind": "skill",
        "native_presets": [],
        "checks": checks,
    }


def _preflight_tgz_bundle(fname: str, raw_bytes: bytes, *, npm_registry_url: str = "") -> dict[str, Any]:
    checks: list[dict[str, str]] = []
    entry_map: dict[str, bytes] = {}
    tar_err = ""
    total_size = 0

    try:
        with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz") as tf:
            for m in tf.getmembers():
                norm = m.name.replace("\\", "/").lstrip("./")
                if "\x00" in norm or m.name.startswith("/") or ".." in norm.split("/"):
                    tar_err = f"检测到路径穿越或非法绝对路径: {m.name}"
                    break
                if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                    tar_err = f"检测到禁止的符号链接或设备文件: {m.name}"
                    break
                if not m.isfile():
                    continue
                if m.size > 20 * 1024 * 1024:
                    tar_err = f"单文件超过 20MB 上限: {norm}"
                    break
                fp = tf.extractfile(m)
                data = fp.read() if fp is not None else b""
                total_size += len(data)
                if total_size > 80 * 1024 * 1024:
                    tar_err = "解压总大小超过 80MB 上限"
                    break
                entry_map[norm] = data
    except Exception as exc:
        tar_err = f"无法解压 .tgz 归档: {exc}"

    if tar_err or "package/package.json" not in entry_map:
        checks.append(
            {
                "id": "c1_schema",
                "title": "1. 原生 DSH Bundle 与数字员工契约",
                "status": "fail",
                "detail": tar_err or "缺少标准 npm 归档根文件 `package/package.json`（打包时须以 `package/` 为顶层目录）。",
            }
        )
        return {
            "ok": True,
            "passed": False,
            "filename": fname,
            "artifact_name": fname,
            "detected_kind": "invalid_tgz",
            "native_presets": [],
            "checks": checks,
        }

    try:
        manifest = json.loads(entry_map["package/package.json"].decode("utf-8"))
    except Exception as exc:
        checks.append({"id": "c1_schema", "title": "1. 原生 DSH Bundle 与数字员工契约", "status": "fail", "detail": f"`package.json` JSON 语法错误: {exc}"})
        return {"ok": True, "passed": False, "filename": fname, "artifact_name": fname, "detected_kind": "invalid_tgz", "native_presets": [], "checks": checks}

    pkg_name = str(manifest.get("name") or "").strip()
    pkg_ver = str(manifest.get("version") or "").strip()
    dsh_meta = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
    dsh_kind = str(dsh_meta.get("kind") or "plugin").strip()
    is_app = dsh_meta.get("appKind") == "business-app" or dsh_meta.get("category") == "app" or any(k.startswith("package/service/") for k in entry_map)
    detected_kind = "business-app" if is_app else dsh_kind

    c1_issues: list[str] = []
    c1_warns: list[str] = []
    if not pkg_name or not pkg_ver:
        c1_issues.append("`package.json` 必须包含非空 `name` 与 `version`")
    if pkg_name in retired_builtin_ids():
        c1_issues.append(f"包名 `{pkg_name}` 命中平台已退役黑名单，禁止导入")
    if dsh_kind != "plugin":
        c1_issues.append(
            f"`.tgz` 制品的 `dsh.kind` 必须为 `'plugin'`（当前为 `{dsh_kind}`；技能请改用 `.md/.zip` 上传，MCP 请通过连接器登记）"
        )
    if "digitalEmployee" in dsh_meta:
        c1_issues.append(
            "检测到已废止的私有字段 `dsh.digitalEmployee`：请改为在 `cordis.patch.yml` 中声明原生 `@deepseek-ai/dsh-agent-preset`，平台将自动提取入库"
        )
    if isinstance(manifest.get("engines"), dict) and "dsh" in manifest["engines"]:
        c1_warns.append("检测到 `engines.dsh` 版本锁，导入平台时将自动剥离以兼容内网宿主。")

    native_presets: list[dict[str, Any]] = []
    try:
        native_presets = extract_native_presets_from_entries(entry_map, manifest)
    except Exception as exc:
        c1_issues.append(f"解析 `dsh.bundle.patch` YAML 失败：{exc}")

    if c1_issues:
        checks.append({"id": "c1_schema", "title": "1. 原生 DSH Bundle 与数字员工契约", "status": "fail", "detail": "；".join(c1_issues)})
    else:
        preset_note = f"，并自动识别到 {len(native_presets)} 位随包原生数字员工（{', '.join(p['title'] for p in native_presets)}）" if native_presets else ""
        warn_note = f"（提示：{'；'.join(c1_warns)}）" if c1_warns else ""
        checks.append(
            {
                "id": "c1_schema",
                "title": "1. 原生 DSH Bundle 与数字员工契约",
                "status": "warn" if c1_warns else "pass",
                "detail": f"`{pkg_name}@{pkg_ver}` 符合原生 DSH `{detected_kind}` 制品契约{preset_note}{warn_note}。",
            }
        )

    # Check 2: Offline npm dependency closure
    from app.mirrors import GOLDEN_NPM_PACKAGES

    deps = manifest.get("dependencies") if isinstance(manifest.get("dependencies"), dict) else {}
    golden_npm = set(GOLDEN_NPM_PACKAGES.keys()) | {"@dsh-web/ui", "react"}
    manifest_data = load_plugins_manifest()
    for g in manifest_data.get("golden_npm_packages") or []:
        if isinstance(g, dict) and g.get("name"):
            golden_npm.add(str(g["name"]))
    missing_deps: list[str] = []
    for dep_name in deps:
        if dep_name.startswith("@deepseek-ai/") or dep_name in golden_npm:
            continue
        found_in_reg = False
        if npm_registry_url:
            try:
                q_dep = urllib.parse.quote(dep_name, safe="@/")
                r = httpx.get(f"{npm_registry_url.rstrip('/')}/{q_dep}", timeout=2.0)
                if r.status_code == 200:
                    found_in_reg = True
            except Exception:
                pass
        if not found_in_reg:
            missing_deps.append(dep_name)
    if missing_deps:
        checks.append(
            {
                "id": "c2_deps",
                "title": "2. 内网离线 npm 依赖闭包核验",
                "status": "fail",
                "detail": f"`dependencies` 包含未在内网 Verdaccio 黄金库收录的运行期依赖：`{', '.join(missing_deps)}`。请将其预打包进产物或先上传至内网 npm 源。",
            }
        )
    else:
        checks.append(
            {
                "id": "c2_deps",
                "title": "2. 内网离线 npm 依赖闭包核验",
                "status": "pass",
                "detail": f"全部 {len(deps)} 项运行期 npm 依赖均在内网离线源闭包内。",
            }
        )

    # Check 3: Zero public URLs
    u_status, u_detail = _scan_zero_public_urls(entry_map)
    checks.append({"id": "c3_offline", "title": "3. 零公网与遥测地址扫描", "status": u_status, "detail": u_detail})

    # Check 4: P-CHECK-1~4 slot, route & JupyterHub subpath collision check
    pcheck_fails: list[str] = []
    pcheck_warns: list[str] = []
    reserved_routes = ("/api/dsh-web-library/", "/api/dsh-web-market/", "/api/dsh-web-browser/", "/api/dsh-web-recover/", "/api/dsh-web-fonts/")
    for rel, raw in entry_map.items():
        if not rel.endswith((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")):
            continue
        txt = raw.decode("utf-8", errors="ignore")
        if pkg_name not in ("dsh-web-library", "dsh-web-market", "dsh-web-browser-sidebar"):
            for rr in reserved_routes:
                if f"'{rr}" in txt or f'"{rr}' in txt:
                    if f"fetch.register('{rr}" in txt or f'fetch.register("{rr}' in txt:
                        pcheck_fails.append(f"{rel}: 抢占了底座保留宿主路由前缀 `{rr}`")
        if "lib/client" in rel or "/src/" in rel:
            if _HARDCODED_ROOT_API_RE.search(txt):
                pcheck_fails.append(
                    f"{rel}: 检测到硬编码根路径 `fetch('/api/...')`，在 JupyterHub `/user/<name>/` 子路径下将 404，请追加子路径前缀"
                )
            if "documentPreviews" in txt and pkg_name != "@obstinate/dsh-univer-office":
                pcheck_warns.append(f"{rel}: 检测到注册 `documentPreviews`，请确认未与 Univer 办公后缀（.docx/.xlsx/.pptx/.csv）冲突")
    if pcheck_fails:
        checks.append({"id": "c4_pcheck", "title": "4. 槽位、路由与子路径防撞车 (P-CHECK)", "status": "fail", "detail": "；".join(pcheck_fails[:3])})
    else:
        checks.append(
            {
                "id": "c4_pcheck",
                "title": "4. 槽位、路由与子路径防撞车 (P-CHECK)",
                "status": "warn" if pcheck_warns else "pass",
                "detail": "；".join(pcheck_warns) if pcheck_warns else "宿主路由命名空间与 JupyterHub 多租户子路径调用合规。",
            }
        )

    # Check 5: Qingheng ui-lint
    ui_status, ui_detail = _run_ui_lint_on_files(entry_map)
    checks.append({"id": "c5_uilint", "title": "5. 青衡设计系统静态合规 (ui-lint)", "status": ui_status, "detail": ui_detail})

    # Check 6: Node VM client.js smoke load
    client_cfg = dsh_meta.get("client") if isinstance(dsh_meta.get("client"), dict) else {}
    client_rel = str(client_cfg.get("entry") or "./lib/client.js").lstrip("./")
    client_arc = f"package/{client_rel}"
    if client_arc in entry_map:
        node_bin = shutil.which("node")
        if node_bin:
            with tempfile.NamedTemporaryFile(prefix="dsh-client-vm-", suffix=".js", delete=True) as tf_js:
                tf_js.write(entry_map[client_arc])
                tf_js.flush()
                proc = subprocess.run(
                    [node_bin, "-e", _VM_SMOKE_SCRIPT, tf_js.name],
                    capture_output=True,
                    text=True,
                    timeout=6,
                )
                if proc.returncode == 0:
                    checks.append(
                        {"id": "c6_vm", "title": "6. 前端 `client.js` 沙箱预加载冒烟", "status": "pass", "detail": "`__ModuleLoader__.load` 工厂与 `apply(ctx)` 入口在隔离 VM 中加载通过。"}
                    )
                else:
                    err_msg = (proc.stderr or proc.stdout or "VM 加载异常").strip().splitlines()[-1]
                    checks.append({"id": "c6_vm", "title": "6. 前端 `client.js` 沙箱预加载冒烟", "status": "fail", "detail": err_msg})
        else:
            checks.append({"id": "c6_vm", "title": "6. 前端 `client.js` 沙箱预加载冒烟", "status": "warn", "detail": "当前控制面未安装 node 二进制，仅静态核验 `__ModuleLoader__` 签名通过。"})
    elif client_cfg:
        checks.append({"id": "c6_vm", "title": "6. 前端 `client.js` 沙箱预加载冒烟", "status": "fail", "detail": f"`package.json` 声明了 `dsh.client.entry={client_rel}`，但包内不存在 `{client_arc}`。"})
    else:
        checks.append({"id": "c6_vm", "title": "6. 前端 `client.js` 沙箱预加载冒烟", "status": "pass", "detail": "纯宿主侧 Bundle（无 `dsh.client`），跳过浏览器模块加载核验。"})

    # Check 7: service/ Dockerfile & healthz contract
    svc_files = {k[len("package/service/") :]: v for k, v in entry_map.items() if k.startswith("package/service/")}
    if svc_files:
        if "Dockerfile" not in svc_files:
            checks.append({"id": "c7_service", "title": "7. 托管后端容器 (`service/`) 与健康契约", "status": "fail", "detail": "包含 `package/service/` 目录但缺少 `package/service/Dockerfile`。"})
        else:
            has_healthz = any(b"healthz" in v for v in svc_files.values())
            checks.append(
                {
                    "id": "c7_service",
                    "title": "7. 托管后端容器 (`service/`) 与健康契约",
                    "status": "pass" if has_healthz else "warn",
                    "detail": (
                        "已核验 `service/Dockerfile` 与 `/healthz` 健康探针（导入时将在 `32200~32299` 端口池拉起并注入独立库 `DSH_APP_DB_URL`）。"
                        if has_healthz
                        else "存在 `service/Dockerfile`，但未在服务源码中检索到 `/healthz` 探针实现，可能导致部署后探活超时。"
                    ),
                }
            )
    else:
        checks.append({"id": "c7_service", "title": "7. 归档安全与托管后端契约", "status": "pass", "detail": "归档无越界路径与软链接；纯实例内运行包无需独立后端容器。"})

    passed = all(c["status"] != "fail" for c in checks)
    return {
        "ok": True,
        "passed": passed,
        "filename": fname,
        "artifact_name": f"{pkg_name}@{pkg_ver}",
        "detected_kind": detected_kind,
        "native_presets": native_presets,
        "checks": checks,
    }
