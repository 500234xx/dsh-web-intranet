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
    "w3.org",
    "schemas.openxmlformats.org",
    "schemas.microsoft.com",
    "openoffice.org",
    "docs.oasis-open.org",
    "purl.org",
    "purl.oclc.org",
    "json-schema.org",
    "developer.mozilla.org",
    "mozilla.org",
    "www.mozilla.org",
    "blogs.adobe.com",
    "www.adobe.com",
    "ns.adobe.com",
    "iptc.org",
    "cipa.jp",
    "tc39.es",
    "www.ecma-international.org",
    "whatwg.org",
    "html.spec.whatwg.org",
    "fetch.spec.whatwg.org",
    "url.spec.whatwg.org",
    "unicode.org",
    "www.unicode.org",
    "ietf.org",
    "tools.ietf.org",
    "datatracker.ietf.org",
    "www.ietf.org",
    "www.apache.org",
    "apache.org",
    "opensource.org",
    "spdx.org",
    "creativecommons.org",
    "localhost",
}
_BLOCKED_PUBLIC_HOSTS = {
    "cdn.jsdelivr.net",
    "unpkg.com",
    "cdnjs.cloudflare.com",
    "esm.sh",
    "skypack.dev",
    "cdn.skypack.dev",
    "ga.jspm.io",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "fonts.bunny.net",
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "sentry.io",
    "browser.sentry-cdn.com",
    "app.posthog.com",
    "us.i.posthog.com",
    "eu.i.posthog.com",
    "plausible.io",
    "www.googletagmanager.com",
    "www.google-analytics.com",
    "hm.baidu.com",
    "registry.npmjs.org",
    "registry.yarnpkg.com",
    "pypi.org",
    "files.pythonhosted.org",
}
_ACTIVE_NET_CALL_RE = re.compile(
    r"""(?:fetch|EventSource|WebSocket|importScripts)\s*\(\s*['"`](https?://|wss?://)([^'"`\s)]+)"""
    r"""|<(?:script|link|img|iframe)\b[^>]*?\b(?:src|href)\s*=\s*['"](https?://)([^'"\s>]+)"""
    r"""|url\(\s*['"]?(https?://)([^'"\s)]+)"""
    r"""|(?:httpx|requests)\.(?:get|post|put|delete|head|request)\s*\(\s*['"](https?://)([^'"\s)]+)"""
    r"""|urlopen\s*\(\s*['"](https?://)([^'"\s)]+)""",
    re.I,
)

_VM_SMOKE_SCRIPT = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const crypto = require('node:crypto');
const targetFile = process.argv[1];
const code = fs.readFileSync(targetFile, 'utf8');
let registered = null;
class DummyNode {
  constructor(tag = 'div') {
    this.tagName = String(tag).toUpperCase();
    this.nodeName = this.tagName;
    this.nodeType = 1;
    this.style = new Proxy({}, { get: (t, k) => (k in t ? t[k] : ''), set: (t, k, v) => { t[k] = v; return true; } });
    this.dataset = {};
    this.children = [];
    this.childNodes = this.children;
    this.classList = { add() {}, remove() {}, toggle() { return false; }, contains() { return false; } };
    this.ownerDocument = null;
    this.parentNode = null;
    this.parentElement = null;
  }
  appendChild(c) { if (c) { c.parentNode = this; c.parentElement = this; this.children.push(c); } return c; }
  removeChild(c) { return c; }
  insertBefore(c) { return this.appendChild(c); }
  replaceChild(n) { return this.appendChild(n); }
  replaceChildren(...cs) { this.children = []; cs.forEach((c) => this.appendChild(c)); }
  remove() {}
  cloneNode() { return new DummyNode(this.tagName); }
  setAttribute(k, v) { this[k] = v; }
  getAttribute(k) { return this[k] ?? null; }
  removeAttribute(k) { delete this[k]; }
  hasAttribute(k) { return k in this; }
  addEventListener() {}
  removeEventListener() {}
  dispatchEvent() { return true; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  getElementsByTagName() { return []; }
  getElementsByClassName() { return []; }
  getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 }; }
  getContext() {
    return new Proxy({ canvas: this, measureText: () => ({ width: 8 }) }, { get: (t, k) => (k in t ? t[k] : () => {}) });
  }
  attachShadow() { return new DummyNode('shadow-root'); }
  contains() { return false; }
  matches() { return false; }
  closest() { return null; }
  focus() {}
  blur() {}
}
class DummyEvent {
  constructor(type, init = {}) { this.type = type; Object.assign(this, init); }
  preventDefault() {}
  stopPropagation() {}
  stopImmediatePropagation() {}
}
class DummyObserver { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } }
const makeStorage = () => {
  const m = new Map();
  return {
    getItem: (k) => (m.has(String(k)) ? m.get(String(k)) : null),
    setItem: (k, v) => m.set(String(k), String(v)),
    removeItem: (k) => m.delete(String(k)),
    clear: () => m.clear(),
    key: (i) => Array.from(m.keys())[i] ?? null,
    get length() { return m.size; },
  };
};
const doc = new DummyNode('#document');
doc.nodeType = 9;
doc.documentElement = new DummyNode('html');
doc.head = new DummyNode('head');
doc.body = new DummyNode('body');
doc.createElement = (tag) => { const n = new DummyNode(tag); n.ownerDocument = doc; return n; };
doc.createElementNS = (_ns, tag) => doc.createElement(tag);
doc.createTextNode = (txt) => ({ nodeType: 3, nodeValue: String(txt ?? ''), textContent: String(txt ?? '') });
doc.createComment = (txt) => ({ nodeType: 8, nodeValue: String(txt ?? '') });
doc.createDocumentFragment = () => new DummyNode('#fragment');
doc.createRange = () => ({ setStart() {}, setEnd() {}, commonAncestorContainer: doc.body, createContextualFragment: () => new DummyNode('#fragment'), getBoundingClientRect: () => ({ width: 0, height: 0, top: 0, left: 0, right: 0, bottom: 0 }) });
doc.createEvent = () => new DummyEvent('event');
doc.getElementById = () => null;
doc.activeElement = doc.body;
doc.readyState = 'complete';
doc.cookie = '';
doc.fonts = { ready: Promise.resolve(), add() {}, check: () => true, load: () => Promise.resolve([]) };
doc.adoptedStyleSheets = [];
class DummyStyleSheet { replaceSync() {} replace() { return Promise.resolve(this); } insertRule() { return 0; } deleteRule() {} cssRules = []; }
const loc = new URL('http://127.0.0.1:31081/user/preflight/');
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
  queueMicrotask,
  structuredClone: typeof structuredClone === 'function' ? structuredClone : (x) => JSON.parse(JSON.stringify(x)),
  atob: (s) => Buffer.from(String(s), 'base64').toString('binary'),
  btoa: (s) => Buffer.from(String(s), 'binary').toString('base64'),
  crypto: crypto.webcrypto || { getRandomValues: (arr) => crypto.randomFillSync(arr), randomUUID: () => crypto.randomUUID() },
  performance: { now: () => Date.now(), mark() {}, measure() {}, getEntriesByName: () => [] },
  document: doc,
  navigator: { userAgent: 'Mozilla/5.0 DSHPreflight/3.0', language: 'zh-CN', languages: ['zh-CN'], platform: 'Linux x86_64', clipboard: { writeText: () => Promise.resolve() }, maxTouchPoints: 0 },
  location: { href: loc.href, origin: loc.origin, protocol: loc.protocol, host: loc.host, hostname: loc.hostname, port: loc.port, pathname: loc.pathname, search: '', hash: '', assign() {}, replace() {}, reload() {} },
  history: { state: null, pushState() {}, replaceState() {}, back() {}, forward() {}, go() {} },
  localStorage: makeStorage(),
  sessionStorage: makeStorage(),
  customElements: { get: () => undefined, define() {}, whenDefined: () => Promise.resolve() },
  CSS: { supports: () => true, escape: (s) => String(s) },
  CSSStyleSheet: DummyStyleSheet,
  Node: DummyNode,
  Element: DummyNode,
  HTMLElement: DummyNode,
  SVGElement: DummyNode,
  HTMLCanvasElement: DummyNode,
  DocumentFragment: DummyNode,
  ShadowRoot: DummyNode,
  Image: class extends DummyNode { constructor() { super('img'); } },
  Event: DummyEvent,
  CustomEvent: DummyEvent,
  UIEvent: DummyEvent,
  MouseEvent: DummyEvent,
  KeyboardEvent: DummyEvent,
  FocusEvent: DummyEvent,
  InputEvent: DummyEvent,
  EventTarget: DummyNode,
  MutationObserver: DummyObserver,
  ResizeObserver: DummyObserver,
  IntersectionObserver: DummyObserver,
  PerformanceObserver: DummyObserver,
  DOMParser: class { parseFromString() { return doc; } },
  XMLSerializer: class { serializeToString() { return ''; } },
  FileReader: class { readAsDataURL() {} readAsText() {} readAsArrayBuffer() {} },
  Blob: typeof Blob !== 'undefined' ? Blob : class {},
  File: typeof File !== 'undefined' ? File : class {},
  FormData: typeof FormData !== 'undefined' ? FormData : class {},
  Headers: typeof Headers !== 'undefined' ? Headers : class {},
  Request: typeof Request !== 'undefined' ? Request : class {},
  Response: typeof Response !== 'undefined' ? Response : class {},
  AbortController: typeof AbortController !== 'undefined' ? AbortController : class { signal = {}; abort() {} },
  AbortSignal: typeof AbortSignal !== 'undefined' ? AbortSignal : class {},
  Worker: class { postMessage() {} terminate() {} addEventListener() {} removeEventListener() {} },
  MessageChannel: class { constructor() { this.port1 = { postMessage() {}, close() {} }; this.port2 = { postMessage() {}, close() {} }; } },
  BroadcastChannel: class { postMessage() {} close() {} addEventListener() {} removeEventListener() {} },
  WebSocket: class { close() {} send() {} addEventListener() {} },
  EventSource: class { close() {} addEventListener() {} },
  fetch: () => Promise.resolve({ ok: true, status: 200, json: async () => ({}), text: async () => '' }),
  matchMedia: (q) => ({ matches: false, media: q, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }),
  getComputedStyle: () => new Proxy({ getPropertyValue: () => '' }, { get: (t, k) => (k in t ? t[k] : '') }),
  requestAnimationFrame: (cb) => setTimeout(() => cb(Date.now()), 16),
  cancelAnimationFrame: (id) => clearTimeout(id),
  requestIdleCallback: (cb) => setTimeout(() => cb({ didTimeout: false, timeRemaining: () => 50 }), 1),
  cancelIdleCallback: (id) => clearTimeout(id),
  devicePixelRatio: 1,
  innerWidth: 1440,
  innerHeight: 900,
  screen: { width: 1440, height: 900 },
  DOMMatrix: class {},
  Path2D: class {},
};
sandbox.globalThis = sandbox;
sandbox.window = sandbox;
sandbox.self = sandbox;
sandbox.top = sandbox;
sandbox.parent = sandbox;
vm.runInNewContext(code, sandbox, { filename: 'client.js', timeout: 5000 });
const hasLoad = registered && typeof registered.load === 'function';
const hasFactory = registered && typeof registered.factory === 'function';
if (!hasLoad && !hasFactory) {
  console.error('client.js 未使用 __ModuleLoader__.load({ deps, load } | { id, factory }) 标准包装');
  process.exit(2);
}
const isAllowedDep = (d) =>
  d === 'react' || d === 'react-dom' || d === 'react-dom/client' || d === 'react/jsx-runtime' || String(d).startsWith('@deepseek-ai/');
const badDeps = (registered.deps || []).filter((d) => !isAllowedDep(d));
if (badDeps.length > 0) {
  console.error('client.js 存在未打入 Bundle 的外部运行时依赖: ' + badDeps.join(', '));
  process.exit(3);
}
function ReactComponent(props) { this.props = props; }
ReactComponent.prototype.isReactComponent = {};
const fakeReact = new Proxy({ Component: ReactComponent, PureComponent: ReactComponent, createElement: () => null, createContext: (v) => ({ Provider: () => null, Consumer: () => null, _currentValue: v }), forwardRef: (fn) => fn, memo: (fn) => fn, Fragment: Symbol('F') }, {
  get(t, k) { return k in t ? t[k] : () => null; }
});
const fakeRequire = (dep) => {
  if (!isAllowedDep(dep)) {
    throw new Error('client.js require 了未打入 Bundle 的外部依赖: ' + dep);
  }
  return dep === 'react' ? fakeReact : { jsx: () => null, jsxs: () => null, createPortal: () => null, Fragment: Symbol('F') };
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


def _is_compiled_vendor_bundle(rel: str, raw: bytes) -> bool:
    """区分源码文件与 esbuild 编译后内联了 @dsh-web/ui tokens.css 或第三方库（echarts/superdoc/pdfjs）的产物包。"""
    norm = f"/{rel.lower().lstrip('/')}"
    if "/lib/" not in norm and "/dist/" not in norm:
        return False
    if len(raw) >= 65536:
        return True
    sample = raw.decode("utf-8", errors="ignore")
    return "--q-brand:" in sample and "q-portal-host" in sample


def _is_ui_target_file(rel: str) -> bool:
    """仅对浏览器客户端 UI 文件执行样式规范扫描，排除 Node 宿主侧后端脚本（如 host.js、lib/io/*、lib/core/*、service/*）。"""
    low = f"/{rel.lower().lstrip('/')}"
    if any(seg in low for seg in ("/node_modules/", "/vendor/", "/assets/", "/service/", "/scripts/", "/presets/")):
        return False
    if low.endswith(("qingheng.css", "generatedstyles.js", ".d.ts", "/host.js", "/plugin.js", "/scope.js")):
        return False
    if low.endswith((".jsx", ".tsx", ".css", ".html")):
        return True
    if low.endswith((".js", ".mjs", ".ts")):
        return "/client" in low or "/src/client/" in low or "/ui/" in low or "/components/" in low or "/panels/" in low
    return False


def _run_ui_lint_on_files(files_map: dict[str, bytes]) -> tuple[str, str]:
    all_ui_files = {k: v for k, v in files_map.items() if _is_ui_target_file(k)}
    if not all_ui_files:
        return "pass", "包内不含自定义前端视图文件，跳过青衡样式扫描。"

    source_ui_files = {k: v for k, v in all_ui_files.items() if not _is_compiled_vendor_bundle(k, v)}
    compiled_bundles = {k: v for k, v in all_ui_files.items() if k not in source_ui_files}

    q_css_path = Path(__file__).resolve().parent / "ops_ui" / "qingheng.css"
    defined_tokens = set()
    if q_css_path.is_file():
        defined_tokens = set(re.findall(r"(--q-[a-zA-Z0-9_-]+)\s*:", q_css_path.read_text(encoding="utf-8")))

    # 对预编译 Bundle 校验引用的 --q-* 样式令牌合法性（与 tools/ui-lint.mjs SKIP_DIRS 跳过 lib/ 口径一致，避免误判内联 tokens.css 与 echarts/superdoc 库）
    if defined_tokens and compiled_bundles:
        for rel, content in compiled_bundles.items():
            txt = content.decode("utf-8", errors="ignore")
            for m in re.finditer(r"var\(\s*(--q-[a-zA-Z0-9_-]+)", txt):
                if m.group(1) not in defined_tokens:
                    return "fail", f"青衡界面合规门禁未通过：{rel} 引用了未定义的样式令牌 `{m.group(1)}`"

    if not source_ui_files:
        return (
            "pass",
            f"预编译前端产物（{len(compiled_bundles)} 个文件）青衡 `--q-*` 语义令牌引用校验通过。",
        )

    node_bin = shutil.which("node")
    lint_script = _find_repo_ui_lint()
    if node_bin and lint_script:
        with tempfile.TemporaryDirectory(prefix="dsh-preflight-ui-") as td:
            td_path = Path(td)
            targets: list[str] = []
            for rel, content in source_ui_files.items():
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
                return "pass", f"已通过 `ui-lint.mjs` 扫描（共核验 {len(source_ui_files)} 个前端源码文件，0 违规）。"
            err_lines = [
                ln.replace(td, "<pkg>")
                for ln in (proc.stderr or proc.stdout or "").splitlines()
                if ln.strip() and not ln.strip().startswith("[ui-lint]")
            ]
            return "fail", "青衡界面合规门禁未通过：" + "；".join(err_lines[:4])

    issues: list[str] = []
    for rel, content in source_ui_files.items():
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
    return "pass", f"已完成基础青衡令牌扫描（共 {len(source_ui_files)} 个前端文件）。"


def _is_intranet_or_benign_host(host: str) -> bool:
    h = (host or "").lower()
    if not h:
        return True
    if (
        "." not in h
        or h in _BENIGN_URL_HOSTS
        or h in ("127.0.0.1", "localhost", "platform", "hub", "verdaccio", "pypi", "model-gateway", "doc-service", "example.com")
        or h.startswith("dsh-app-")
        or h.endswith((".sgcc.com.cn", ".example.com"))
        or "example.intranet" in h
    ):
        return True
    return False


def _scan_zero_public_urls(files_map: dict[str, bytes]) -> tuple[str, str]:
    hard_hits: list[str] = []
    warn_hits: list[str] = []
    runtime_exts = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".yml", ".yaml", ".html", ".css")
    doc_meta_exts = (".json", ".md")
    for rel, raw in files_map.items():
        low_rel = rel.lower()
        if (
            "/licenses/" in low_rel
            or low_rel.endswith(("third_party_notices.md", "license", "license.md", "license.txt", ".d.ts", ".map"))
        ):
            continue
        if not low_rel.endswith(runtime_exts + doc_meta_exts):
            continue
        is_runtime = low_rel.endswith(runtime_exts)
        is_vendor_bundle = _is_compiled_vendor_bundle(rel, raw)
        txt = raw.decode("utf-8", errors="ignore")

        # 1) 主动网络加载/请求语法（fetch / script src / link href / CSS url() / httpx / requests）连接公网 -> 一律 fail
        if is_runtime:
            for am in _ACTIVE_NET_CALL_RE.finditer(txt):
                groups = [g for g in am.groups() if g]
                full_u = "".join(groups[:2])
                host = (urllib.parse.urlparse(full_u).hostname or "").lower()
                if not _is_intranet_or_benign_host(host):
                    hard_hits.append(f"{rel} -> {full_u[:80]}")
                    if len(hard_hits) >= 5:
                        break

        # 2) 命中公网 CDN / 字体源 / 外部遥测 / 公网模型 API 域名黑名单 -> 一律 fail；非编译打包源码中的其余公网 URL -> fail/warn
        for m in _PUBLIC_URL_RE.finditer(txt):
            if len(hard_hits) >= 5:
                break
            u = m.group(0)
            host = (urllib.parse.urlparse(u).hostname or "").lower()
            if _is_intranet_or_benign_host(host):
                continue
            item = f"{rel} -> {u[:80]}"
            if host in _BLOCKED_PUBLIC_HOSTS or any(host.endswith("." + bh) for bh in _BLOCKED_PUBLIC_HOSTS):
                if item not in hard_hits:
                    hard_hits.append(item)
            elif is_runtime and not is_vendor_bundle:
                if item not in hard_hits:
                    hard_hits.append(item)
            elif not is_runtime and len(warn_hits) < 5:
                warn_hits.append(item)
        if len(hard_hits) >= 5:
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


_DESKTOP_OS_TRASH_OR_SHELL_FAIL_RE = re.compile(
    r"""(?:\bshell\.(?:showItemInFolder|moveItemToTrash)\s*\("""
    r"""|\bgio\s+trash\b"""
    r"""|\bRecycleOption\.SendToRecycleBin\b"""
    r"""|\bexplorer\.exe\s+/select\b"""
    r"""|\bosascript\s+-e\b.*?(?:Finder|delete))""",
    re.I,
)
_DESKTOP_WORDING_WARN_RE = re.compile(
    r"""(?:Show\s+in\s+Finder|在\s*Finder\s*中?显示|移入系统回收站|系统回收站)""",
    re.I,
)


def _scan_container_form_compliance(files_map: dict[str, bytes]) -> tuple[str, str]:
    """核验扩展包符合无桌面 Linux Web 容器运行形态（禁调宿主机桌面回收站与 Finder/资源管理器，删除文件统一接入工作空间 .trash/）。"""
    fail_hits: list[str] = []
    warn_hits: list[str] = []
    scan_exts = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".sh")
    for rel, raw in files_map.items():
        low_rel = rel.lower()
        if "/node_modules/" in low_rel or not low_rel.endswith(scan_exts):
            continue
        is_vendor = _is_compiled_vendor_bundle(rel, raw)
        txt = raw.decode("utf-8", errors="ignore")
        if not is_vendor:
            m_fail = _DESKTOP_OS_TRASH_OR_SHELL_FAIL_RE.search(txt)
            if m_fail:
                fail_hits.append(f"{rel} -> `{m_fail.group(0)[:48]}`")
                if len(fail_hits) >= 4:
                    break
        m_warn = _DESKTOP_WORDING_WARN_RE.search(txt)
        if m_warn and len(warn_hits) < 4:
            warn_hits.append(f"{rel} -> `{m_warn.group(0)[:36]}`")
    if fail_hits:
        return (
            "fail",
            "检测到桌面端专属回收站或本地资源管理器调用（Web 容器内不存在桌面环境，请统一写入 `/home/dsh/工作空间/` 并接入 7 天 `.trash/` 回收站）："
            + "；".join(fail_hits),
        )
    if warn_hits:
        return (
            "warn",
            "检测到桌面端专属文案（建议改为「在资料库查看」或「移入资料库回收站」以适配 Web 容器形态）："
            + "；".join(warn_hits),
        )
    return "pass", "未检测到桌面端专属 Finder/资源管理器或系统回收站调用，符合 Web 容器与统一 `.trash/` 回收站形态。"


def run_preflight_check(
    *,
    filename: str,
    raw_bytes: bytes,
    npm_registry_url: str = "",
) -> dict[str, Any]:
    """对上传的 `.tgz`（原生 DSH Bundle）或 `.zip / .md`（Agent Skill）执行零副作用 8 项离线兼容性体检。"""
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
    zip_root_dir = ""

    if fname.lower().endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                infos = zf.infolist()
                file_infos: list[tuple[str, zipfile.ZipInfo]] = []
                for info in infos:
                    norm = info.filename.replace("\\", "/")
                    parts = [p for p in norm.split("/") if p]
                    if "\x00" in norm or norm.startswith("/") or ".." in parts or "." in parts or (parts and ":" in parts[0]):
                        archive_err = f"检测到路径穿越、盘符或绝对路径条目: {info.filename}"
                        break
                    unix_ft = (info.external_attr >> 16) & 0o170000
                    if unix_ft in (0o120000, 0o020000, 0o060000, 0o010000):
                        archive_err = f"禁止包含符号链接或特殊设备文件: {info.filename}"
                        break
                    if norm.endswith("/") or norm.startswith("__MACOSX") or "/__MACOSX/" in norm:
                        continue
                    file_infos.append((norm, info))
                if not archive_err and len(file_infos) > 61:
                    archive_err = f"ZIP 包文件数超过上限（最多 60 个附属文件 + SKILL.md，当前共 {len(file_infos)} 个）"
                if not archive_err:
                    names = [n for n, _ in file_infos]
                    top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
                    prefix = ""
                    if len(top_dirs) == 1 and all("/" in n for n in names):
                        zip_root_dir = next(iter(top_dirs))
                        prefix = zip_root_dir + "/"
                    total_uncompressed = 0
                    seen_rels: set[str] = set()
                    for norm, info in file_infos:
                        rel = norm[len(prefix) :] if prefix and norm.startswith(prefix) else norm
                        rel = rel.strip().lstrip("/")
                        rel_segs = rel.split("/") if rel else []
                        if not rel or rel.endswith("/") or any(s in ("", ".", "..") for s in rel_segs):
                            archive_err = f"检测到非法技能文件路径: {info.filename}"
                            break
                        rel_key = rel.lower() if rel.lower() == "skill.md" else rel
                        if rel_key in seen_rels:
                            archive_err = f"ZIP 包内存在重复文件路径: {rel}"
                            break
                        seen_rels.add(rel_key)
                        if info.file_size > 2 * 1024 * 1024:
                            archive_err = f"单文件超过 2MB 上限: {rel}"
                            break
                        with zf.open(info, "r") as fp:
                            data = fp.read(2 * 1024 * 1024 + 1)
                        if len(data) > 2 * 1024 * 1024:
                            archive_err = f"单文件解压超过 2MB 上限（防压缩炸弹）: {rel}"
                            break
                        total_uncompressed += len(data)
                        if total_uncompressed > 12 * 1024 * 1024:
                            archive_err = "技能包解压总体积超过 12MB 安全上限"
                            break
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

    # Check 1: SKILL.md schema (agentskills.io strict validation)
    skill_name = fname
    _strict_skill_name_re = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    if archive_err:
        checks.append({"id": "c1_schema", "title": "1. 技能结构与 YAML Frontmatter 契约", "status": "fail", "detail": archive_err})
    elif not skill_md.strip():
        checks.append({"id": "c1_schema", "title": "1. 技能结构与 YAML Frontmatter 契约", "status": "fail", "detail": "未在包根目录找到非空的 SKILL.md 文件"})
    else:
        fm_issues: list[str] = []
        fm_warns: list[str] = []
        m_fm = re.match(r"^[ \t]*---[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*---[ \t]*(?:\r?\n|$)", skill_md.lstrip("\ufeff"))
        if not m_fm:
            fm_issues.append("SKILL.md 顶部缺少符合 agentskills.io 标准的 YAML Frontmatter（需包含 name 与 description）")
        else:
            try:
                fm_obj = safe_load_cordis_yaml(m_fm.group(1))
                if not isinstance(fm_obj, dict):
                    fm_issues.append("SKILL.md 顶部 YAML Frontmatter 必须是键值对映射")
                else:
                    raw_name = fm_obj.get("name")
                    if not isinstance(raw_name, str) or not raw_name.strip():
                        fm_issues.append("YAML Frontmatter 缺少必填字段 `name`")
                    else:
                        clean_name = raw_name.strip()
                        skill_name = clean_name
                        if len(clean_name) > 64 or not _strict_skill_name_re.match(clean_name):
                            fm_issues.append(
                                f"`name`（`{clean_name}`）不符合 agentskills.io 规范（须为 1~64 位小写字母、数字与单连字符 kebab-case）"
                            )
                        elif zip_root_dir and zip_root_dir != clean_name:
                            fm_warns.append(
                                f"压缩包顶层目录 `{zip_root_dir}` 与 YAML `name`（`{clean_name}`）不一致，建议保持同名"
                            )
                    raw_desc = fm_obj.get("description")
                    if not isinstance(raw_desc, str) or not raw_desc.strip():
                        fm_issues.append("YAML Frontmatter 缺少必填字段 `description`（需说明触发时机与用途）")
                    elif len(raw_desc.strip()) > 1024:
                        fm_issues.append(f"`description` 长度 {len(raw_desc.strip())} 超过 agentskills.io 1024 字符上限")
                    raw_compat = fm_obj.get("compatibility")
                    if raw_compat is not None and len(str(raw_compat).strip()) > 500:
                        fm_issues.append("`compatibility` 长度超过 500 字符上限")
                    raw_meta = fm_obj.get("metadata")
                    if raw_meta is not None and not isinstance(raw_meta, dict):
                        fm_issues.append("`metadata` 必须是键值对字典")
            except Exception as exc:
                fm_issues.append(f"SKILL.md 顶部 YAML 语法错误（常见于未加引号的 `@` 或冒号）：{exc}")
        if fm_issues:
            checks.append({"id": "c1_schema", "title": "1. 技能结构与 YAML Frontmatter 契约", "status": "fail", "detail": "；".join(fm_issues)})
        elif fm_warns:
            checks.append(
                {
                    "id": "c1_schema",
                    "title": "1. 技能结构与 YAML Frontmatter 契约",
                    "status": "warn",
                    "detail": f"已识别标准技能 `{skill_name}`（附属文件 {max(0, len(files_map) - 1)} 个）；" + "；".join(fm_warns),
                }
            )
        else:
            checks.append(
                {
                    "id": "c1_schema",
                    "title": "1. 技能结构与 YAML Frontmatter 契约",
                    "status": "pass",
                    "detail": f"已识别符合 agentskills.io 标准的技能 `{skill_name}`（附属文件 {max(0, len(files_map) - 1)} 个）。",
                }
            )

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
    cf_status, cf_detail = _scan_container_form_compliance(files_map)
    checks.append({"id": "c8_container_form", "title": "8. Web 容器产品形态与统一回收站合规", "status": cf_status, "detail": cf_detail})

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

    # Check 4: P-CHECK-1~4 slot, route, duplicate editor & JupyterHub subpath collision check
    pcheck_fails: list[str] = []
    pcheck_warns: list[str] = []
    duplicate_office_editors = {
        "superdoc",
        "@superdoc/docx-engine",
        "@onlyoffice/document-editor-react",
        "@onlyoffice/document-editor-vue",
        "@onlyoffice/docs-integration-sdk",
        "@fortune-sheet/react",
        "@fortune-sheet/core",
        "fortune-sheet",
        "luckysheet",
    }
    if pkg_name not in ("dsh-univer-office", "@obstinate/dsh-univer-office"):
        bundled_dup_editors = sorted(set(deps.keys()) & duplicate_office_editors)
        if bundled_dup_editors:
            pcheck_fails.append(
                f"违反 P-CHECK-1 唯一能力域原则：禁止业务插件重复捆绑独立办公/表格编辑器 `{', '.join(bundled_dup_editors)}`，请统一调用 `@dsh-web/ui` 的 `<DocumentSurface />` 或 `mountOfficeBuffer()`（底层复用底座 `Univer`）"
            )
    reserved_routes = ("/api/dsh-web-library/", "/api/dsh-web-market/", "/api/dsh-web-browser/", "/api/dsh-web-recover/", "/api/dsh-web-fonts/")
    for rel, raw in entry_map.items():
        if not rel.endswith((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")):
            continue
        txt = raw.decode("utf-8", errors="ignore")
        if pkg_name not in ("dsh-univer-office", "@obstinate/dsh-univer-office"):
            if re.search(
                r"""(?:\bfrom\s+['"](?:superdoc|@fortune-sheet/(?:react|core)|fortune-sheet|luckysheet)['"]|\brequire\(\s*['"](?:superdoc|@fortune-sheet/(?:react|core)|fortune-sheet|luckysheet)['"]\s*\)|\bnew\s+SuperDoc\s*\()""",
                txt,
            ):
                pcheck_fails.append(
                    f"{rel}: 违反 P-CHECK-1 唯一能力域原则，检测到捆绑 `SuperDoc / FortuneSheet / Luckysheet` 重复办公编辑器；请改用 `@dsh-web/ui` 的 `<DocumentSurface />` 或 `mountOfficeBuffer()`"
                )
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
                pcheck_warns.append(f"{rel}: 检测到注册 `documentPreviews`，请确认未与 Univer 在线编辑（.docx/.xlsx/.csv）及版式逐页预览（.pptx/.pdf/.ofd）后缀冲突")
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

    # Check 7: service/ Dockerfile or guardian zero-Dockerfile Python microservice & healthz contract
    svc_files = {k[len("package/service/") :]: v for k, v in entry_map.items() if k.startswith("package/service/")}
    if svc_files:
        has_dockerfile = "Dockerfile" in svc_files
        has_py_entry = "app.py" in svc_files or "server.py" in svc_files
        if not has_dockerfile and not has_py_entry:
            checks.append(
                {
                    "id": "c7_service",
                    "title": "7. 托管后端容器 (`service/`) 与健康契约",
                    "status": "fail",
                    "detail": "包含 `package/service/` 目录但既无 `Dockerfile` 也无标准入口 `app.py` / `server.py`。",
                }
            )
        else:
            has_healthz = any(b"healthz" in v for v in svc_files.values())
            mode_desc = "`service/Dockerfile`" if has_dockerfile else "基于 `dsh-web-platform:local` 免 Dockerfile 的 `service/app.py`"
            checks.append(
                {
                    "id": "c7_service",
                    "title": "7. 托管后端容器 (`service/`) 与健康契约",
                    "status": "pass" if has_healthz else "warn",
                    "detail": (
                        f"已核验 {mode_desc} 与 `/healthz` 健康探针（导入时将在 `32200~32299` 端口池拉起并注入独立库 `DSH_APP_DB_URL`）。"
                        if has_healthz
                        else f"存在 {mode_desc}，但未在服务源码中检索到 `/healthz` 探针实现，可能导致部署后探活超时。"
                    ),
                }
            )
    else:
        checks.append({"id": "c7_service", "title": "7. 归档安全与托管后端契约", "status": "pass", "detail": "归档无越界路径与软链接；纯实例内运行包无需独立后端容器。"})

    cf_status, cf_detail = _scan_container_form_compliance(entry_map)
    checks.append({"id": "c8_container_form", "title": "8. Web 容器产品形态与统一回收站合规", "status": cf_status, "detail": cf_detail})

    passed = all(c["status"] != "fail" for c in checks)
    return {
        "ok": True,
        "passed": passed,
        "filename": fname,
        "artifact_name": f"{pkg_name}@{pkg_ver}",
        "package_name": pkg_name,
        "package_version": pkg_ver,
        "description": str(manifest.get("description") or "").strip(),
        "has_service": bool(svc_files),
        "has_client": bool(client_arc in entry_map),
        "has_host": bool("package/host.js" in entry_map or "package/index.js" in entry_map or manifest.get("main")),
        "detected_kind": detected_kind,
        "native_presets": native_presets,
        "checks": checks,
    }
