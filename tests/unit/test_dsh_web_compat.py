"""旧内核浏览器（国网安全浏览器 / 奇安信 / 麒麟 Chromium）零侵入兼容层单测。

覆盖：
1. dsh-web-compat-dom.js：AbortSignal.any/timeout/abort/throwIfAborted/reason、
   Promise.withResolvers、纯 HTTP crypto.randomUUID、Blob Module Worker 透传、现代浏览器零侵入幂等；
2. dsh-web-compat.mjs：webServer.register(/dsh-compat/polyfill.js) 静态路由（200/gzip/ETag/304/HEAD/405/immutable）
   及 webserver/index-inject <head> 首位能力探测脚本（现代 Chrome 零请求、旧内核命中缺失同步阻塞加载）；
3. community-bundles.py：Univer Viewer iframe HTML 首位注入同源兼容探测脚本。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
COMPAT_DOM_JS = ROOT / "deploy" / "instance" / "dsh-web-compat-dom.js"
COMPAT_PLUGIN_MJS = ROOT / "deploy" / "instance" / "dsh-web-compat.mjs"
BUILD_COMPAT_MJS = ROOT / "deploy" / "instance" / "build-compat-bundle.mjs"
COMMUNITY_BUNDLES_PY = ROOT / "deploy" / "instance" / "community-bundles.py"


def _run_node(script: str, *, env: dict[str, str] | None = None) -> dict:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    return json.loads(lines[-1])


def test_compat_dom_shim_legacy_chromium_and_worker_forwarding():
    """模拟 Chromium < 98 / < 116 缺失 API，验证全部 DOM 垫片与 Worker 透传符合规范且无监听泄漏。"""
    dom_code = COMPAT_DOM_JS.read_text(encoding="utf-8")
    assert "</script" not in dom_code.lower()

    result = _run_node(
        f"""
import fs from 'node:fs';
import vm from 'node:vm';

const domCode = fs.readFileSync({json.dumps(str(COMPAT_DOM_JS))}, 'utf8');

// 1. 构造模拟 Chromium < 98 的最小 AbortController/AbortSignal（无 reason/throwIfAborted/any/timeout/abort）
class LegacySignal {{
  constructor() {{
    this.aborted = false;
    this._listeners = [];
  }}
  addEventListener(type, fn, opts) {{
    if (type !== 'abort') return;
    this._listeners.push({{ fn, once: Boolean(opts && opts.once) }});
  }}
  removeEventListener(type, fn) {{
    if (type !== 'abort') return;
    this._listeners = this._listeners.filter((x) => x.fn !== fn);
  }}
  _fire() {{
    const snapshot = this._listeners.slice();
    this._listeners = this._listeners.filter((x) => !x.once);
    for (const item of snapshot) item.fn({{ type: 'abort' }});
  }}
}}
class LegacyController {{
  constructor() {{
    this.signal = new LegacySignal();
  }}
  abort() {{
    if (this.signal.aborted) return;
    this.signal.aborted = true;
    this.signal._fire();
  }}
}}

const createdBlobs = [];
const revokedUrls = [];
const spawnedWorkers = [];
class FakeBlob {{
  constructor(parts, opts) {{
    this.parts = parts;
    this.type = opts && opts.type;
  }}
}}
class FakeWorker {{
  constructor(url, opts) {{
    this.url = url;
    this.opts = opts;
    this.terminated = false;
    spawnedWorkers.push(this);
  }}
  terminate() {{
    this.terminated = true;
  }}
}}

const sandbox = vm.createContext({{
  console,
  setTimeout,
  clearTimeout,
  DOMException,
  AbortController: LegacyController,
  AbortSignal: LegacySignal,
  Blob: FakeBlob,
  Worker: FakeWorker,
  URL: {{
    createObjectURL(blob) {{
      const u = 'blob:http://10.0.0.1:8000/wrap-' + createdBlobs.length;
      createdBlobs.push({{ url: u, blob }});
      return u;
    }},
    revokeObjectURL(u) {{
      revokedUrls.push(u);
    }},
  }},
  crypto: {{
    getRandomValues: (arr) => globalThis.crypto.getRandomValues(arr),
  }},
  __DSH_COMPAT_URL__: 'http://10.0.0.1:8000/user/chenz103x/dsh-compat/polyfill.js?v=abc123',
}});
vm.runInContext('window = globalThis; self = globalThis; delete Promise.withResolvers;', sandbox);
vm.runInContext('"use strict";\\n(function(){{\\n' + domCode + '\\n}}).call(undefined);', sandbox);

const out = await vm.runInContext(`(async () => {{
  // Promise.withResolvers
  const d = Promise.withResolvers();
  d.resolve('ok');
  const wrVal = await d.promise;

  // Chromium < 98 reason + throwIfAborted
  const c0 = new AbortController();
  c0.signal.throwIfAborted();
  const reason0 = new Error('custom-abort');
  c0.abort(reason0);
  let thrown = null;
  try {{ c0.signal.throwIfAborted(); }} catch (e) {{ thrown = e; }}

  // AbortSignal.abort
  const pre = AbortSignal.abort('stopped');

  // AbortSignal.any: already aborted preserves reason and attaches 0 listeners
  const live = new AbortController();
  const anyPre = AbortSignal.any([live.signal, pre]);
  const liveListenersAfterPre = live.signal._listeners.length;

  // AbortSignal.any: dynamic abort propagates reason and removes ALL listeners
  const a1 = new AbortController();
  const a2 = new AbortController();
  const anyDyn = AbortSignal.any([a1.signal, a2.signal, a1.signal]);
  const dynReason = new Error('lost-ws');
  a2.abort(dynReason);
  const a1ListenersAfterAbort = a1.signal._listeners.length;
  const a2ListenersAfterAbort = a2.signal._listeners.length;

  // AbortSignal.any: empty iterable returns non-aborted signal
  const anyEmpty = AbortSignal.any([]);

  // AbortSignal.any: invalid inputs throw TypeError
  let badIterThrew = false;
  try {{ AbortSignal.any(123); }} catch (e) {{ badIterThrew = e instanceof TypeError; }}
  let badElemThrew = false;
  try {{ AbortSignal.any([{{}}]); }} catch (e) {{ badElemThrew = e instanceof TypeError; }}

  // AbortSignal.timeout
  const ts = AbortSignal.timeout(15);
  await new Promise((r) => setTimeout(r, 40));

  // Plain-HTTP crypto.randomUUID
  const uuid = crypto.randomUUID();

  // Blob Module Worker forwarding
  const pdfWorker = new Worker('blob:http://10.0.0.1:8000/pdf-origin', {{ type: 'module', name: 'dsh-pdf' }});
  const isInstance = pdfWorker instanceof Worker;
  pdfWorker.terminate();
  // Classic non-blob worker untouched
  const normalWorker = new Worker('/static/other.js');

  return {{
    wrVal,
    reasonPropagated: c0.signal.reason === reason0 && thrown === reason0,
    preAborted: pre.aborted && pre.reason === 'stopped',
    anyPreOk: anyPre.aborted && anyPre.reason === 'stopped' && liveListenersAfterPre === 0,
    anyDynOk: anyDyn.aborted && anyDyn.reason === dynReason && a1ListenersAfterAbort === 0 && a2ListenersAfterAbort === 0,
    anyEmptyOk: anyEmpty.aborted === false,
    badIterThrew,
    badElemThrew,
    timeoutOk: ts.aborted === true && ts.reason && ts.reason.name === 'TimeoutError',
    uuidOk: /^[0-9a-f]{{8}}-[0-9a-f]{{4}}-4[0-9a-f]{{3}}-[89ab][0-9a-f]{{3}}-[0-9a-f]{{12}}$/.test(uuid),
    isInstance,
  }};
}})()`, sandbox);

console.log(JSON.stringify({{
  ...out,
  wrappedBlobText: createdBlobs[0] && createdBlobs[0].blob.parts.join(''),
  revokedCount: revokedUrls.length,
  normalWorkerUrl: spawnedWorkers[1] && spawnedWorkers[1].url,
}}));
"""
    )

    assert result["wrVal"] == "ok"
    assert result["reasonPropagated"] is True
    assert result["preAborted"] is True
    assert result["anyPreOk"] is True
    assert result["anyDynOk"] is True
    assert result["anyEmptyOk"] is True
    assert result["badIterThrew"] is True
    assert result["badElemThrew"] is True
    assert result["timeoutOk"] is True
    assert result["uuidOk"] is True
    assert result["isInstance"] is True
    assert 'import "http://10.0.0.1:8000/user/chenz103x/dsh-compat/polyfill.js?v=abc123";' in result["wrappedBlobText"]
    assert 'import "blob:http://10.0.0.1:8000/pdf-origin";' in result["wrappedBlobText"]
    assert result["revokedCount"] == 1
    assert result["normalWorkerUrl"] == "/static/other.js"


def test_compat_dom_shim_is_noop_on_modern_browser():
    """现代浏览器全部原生 API 已存在时，垫片绝不覆盖原生函数引用。"""
    result = _run_node(
        f"""
import fs from 'node:fs';
import vm from 'node:vm';

const domCode = fs.readFileSync({json.dumps(str(COMPAT_DOM_JS))}, 'utf8');
const sandbox = vm.createContext({{
  console,
  setTimeout,
  clearTimeout,
  DOMException,
  AbortController,
  AbortSignal,
  crypto: globalThis.crypto,
}});
sandbox.globalThis = sandbox;
sandbox.self = sandbox;

const before = vm.runInContext('({{ wr: Promise.withResolvers, any: AbortSignal.any, to: AbortSignal.timeout, ab: AbortSignal.abort, tia: AbortSignal.prototype.throwIfAborted, uuid: crypto.randomUUID }})', sandbox);
vm.runInContext(domCode, sandbox);
const after = vm.runInContext('({{ wr: Promise.withResolvers, any: AbortSignal.any, to: AbortSignal.timeout, ab: AbortSignal.abort, tia: AbortSignal.prototype.throwIfAborted, uuid: crypto.randomUUID }})', sandbox);

console.log(JSON.stringify({{
  wrSame: before.wr === after.wr,
  anySame: before.any === after.any,
  toSame: before.to === after.to,
  abSame: before.ab === after.ab,
  tiaSame: before.tia === after.tia,
  uuidSame: before.uuid === after.uuid,
}}));
"""
    )
    assert all(result.values()), result


def test_compat_host_plugin_route_and_conditional_head_loader():
    """验证 dsh-web-compat.mjs 路由缓存/gzip/304/405 与 <head> 首位探测脚本行为。"""
    plugin_url = COMPAT_PLUGIN_MJS.as_uri()
    result = _run_node(
        f"""
import vm from 'node:vm';
import zlib from 'node:zlib';
import * as plugin from {json.dumps(plugin_url)};

const routes = [];
let injectListener = null;
const ctx = {{
  webServer: {{
    register(route) {{
      routes.push(route);
      return () => {{}};
    }},
  }},
  effect(fn) {{
    fn();
    return () => {{}};
  }},
  on(event, fn) {{
    if (event === 'webserver/index-inject') injectListener = fn;
  }},
}};

plugin.apply(ctx);
const table = [{{ kind: 'script', placement: 'head', text: '/* existing */' }}];
injectListener(table);

function invokeRoute(method, url, headers = {{}}) {{
  const res = {{ status: 0, headers: {{}}, body: null, writeHead(s, h) {{ this.status = s; this.headers = h || {{}}; }}, end(b) {{ this.body = b ?? null; }} }};
  routes[0].handler({{ method, url, headers }}, res);
  return res;
}}

const headScript = table[0];
const mHash = headScript.text.match(/\\?v=([a-f0-9]{{16}})/);
const hash = mHash ? mHash[1] : '';

const resPlain = invokeRoute('GET', '/dsh-compat/polyfill.js');
const resGzip = invokeRoute('GET', '/dsh-compat/polyfill.js?v=' + hash, {{ 'accept-encoding': 'gzip, deflate' }});
const res304 = invokeRoute('GET', '/dsh-compat/polyfill.js?v=' + hash, {{ 'if-none-match': resPlain.headers.ETag }});
const resHead = invokeRoute('HEAD', '/dsh-compat/polyfill.js?v=' + hash);
const res405 = invokeRoute('POST', '/dsh-compat/polyfill.js');

// 场景 A：旧内核（缺少 AbortSignal.any + Promise.withResolvers），应同步 document.write 加载子路径兼容包
const oldWrites = [];
const oldBox = vm.createContext({{
  location: {{ pathname: '/user/chenz103x/', href: 'http://10.185.4.240:8000/user/chenz103x/' }},
  URL,
  document: {{ write: (html) => oldWrites.push(html) }},
  AbortSignal: {{ prototype: {{}} }},
  crypto: {{ getRandomValues: (a) => globalThis.crypto.getRandomValues(a) }},
}});
oldBox.globalThis = oldBox;
oldBox.window = oldBox;
vm.runInContext('delete Promise.withResolvers;' + headScript.text, oldBox);

// 场景 B：现代内核（全能力齐全 + 纯 HTTP 缺 randomUUID），应内联补 randomUUID 且零 document.write 请求
const modernWrites = [];
const FakeAbortSignal = function () {{}};
FakeAbortSignal.any = () => {{}};
FakeAbortSignal.timeout = () => {{}};
FakeAbortSignal.prototype = {{ reason: undefined, throwIfAborted() {{}} }};
const FakeIterator = function () {{}};
FakeIterator.prototype = {{}};
const modernBox = vm.createContext({{
  location: {{ pathname: '/user/chenz103x/', href: 'http://10.185.4.240:8000/user/chenz103x/' }},
  URL: Object.assign(function (u, b) {{ return new URL(u, b); }}, {{ canParse: () => true }}),
  structuredClone: (v) => v,
  Iterator: FakeIterator,
  AbortSignal: FakeAbortSignal,
  document: {{ write: (html) => modernWrites.push(html) }},
  crypto: {{ getRandomValues: (a) => globalThis.crypto.getRandomValues(a) }},
}});
modernBox.globalThis = modernBox;
modernBox.window = modernBox;
vm.runInContext(`
  if (typeof Promise.withResolvers !== 'function') Promise.withResolvers = () => ({{}});
  if (typeof Promise.try !== 'function') Promise.try = (fn) => Promise.resolve().then(fn);
  if (typeof Object.hasOwn !== 'function') Object.hasOwn = () => true;
  if (typeof Array.prototype.at !== 'function') Array.prototype.at = () => undefined;
  if (typeof Array.prototype.findLast !== 'function') Array.prototype.findLast = () => undefined;
  if (typeof Array.prototype.toSorted !== 'function') Array.prototype.toSorted = () => [];
  if (!('dispose' in Symbol)) Object.defineProperty(Symbol, 'dispose', {{ value: Symbol.for('Symbol.dispose') }});
  if (typeof Uint8Array.prototype.toHex !== 'function') Uint8Array.prototype.toHex = () => '';
  if (typeof Map.prototype.getOrInsertComputed !== 'function') Map.prototype.getOrInsertComputed = () => undefined;
` + headScript.text, modernBox);

console.log(JSON.stringify({{
  routeCount: routes.length,
  routePath: routes[0] && routes[0].path,
  routeKind: routes[0] && routes[0].kind,
  injectedFirst: table[0].placement === 'head' && table[1].text === '/* existing */',
  hasCloseScriptTag: /<\\/script/i.test(headScript.text),
  hashLen: hash.length,
  plain200: resPlain.status === 200 && resPlain.headers['Cache-Control'] === 'public, max-age=3600',
  gzip200: resGzip.status === 200 && resGzip.headers['Content-Encoding'] === 'gzip' && resGzip.headers['Cache-Control'].includes('immutable') && zlib.gunzipSync(resGzip.body).equals(resPlain.body),
  notModified304: res304.status === 304,
  headEmpty: resHead.status === 200 && resHead.body === null,
  method405: res405.status === 405,
  oldWrites,
  oldCompatUrl: oldBox.__DSH_COMPAT_URL__,
  oldActive: Boolean(oldBox.__DSH_COMPAT_ACTIVE__),
  modernWrites,
  modernActive: Boolean(modernBox.__DSH_COMPAT_ACTIVE__),
  modernUuidReady: typeof modernBox.crypto.randomUUID === 'function',
}}));
"""
    )

    assert result["routeCount"] == 1
    assert result["routePath"] == "/dsh-compat/polyfill.js"
    assert result["routeKind"] == "exact"
    assert result["injectedFirst"] is True
    assert result["hasCloseScriptTag"] is False
    assert result["hashLen"] == 16
    assert result["plain200"] is True
    assert result["gzip200"] is True
    assert result["notModified304"] is True
    assert result["headEmpty"] is True
    assert result["method405"] is True
    assert len(result["oldWrites"]) == 1
    assert "/user/chenz103x/dsh-compat/polyfill.js?v=" in result["oldWrites"][0]
    assert result["oldCompatUrl"].startswith("http://10.185.4.240:8000/user/chenz103x/dsh-compat/polyfill.js?v=")
    assert result["oldActive"] is True
    assert result["modernWrites"] == []
    assert result["modernActive"] is False
    assert result["modernUuidReady"] is True


def test_univer_viewer_html_gets_compat_probe_and_reuses_parent_url(tmp_path):
    """验证 community-bundles.py 为 Univer Viewer HTML 注入同源按需兼容探测且优先复用父页版本化 URL。"""
    spec = importlib.util.spec_from_file_location("community_bundles", COMMUNITY_BUNDLES_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    pkg_dir = tmp_path / "dsh-univer-office"
    viewer_html = pkg_dir / "artifacts" / "viewer" / "index.html"
    viewer_html.parent.mkdir(parents=True)
    viewer_html.write_text(
        '<!doctype html><html><head><title>Univer</title>'
        '<script type="module" src="/univer-viewer/assets/index.js"></script>'
        '</head><body><div id="app"></div></body></html>',
        encoding="utf-8",
    )

    mod._patch_dsh_univer_office(pkg_dir)
    patched = viewer_html.read_text(encoding="utf-8")
    assert '"./assets/index.js"' in patched
    assert "/dsh-compat/polyfill.js" in patched
    assert patched.index("__DSH_COMPAT_URL__") < patched.index('src="./assets/index.js"')
    # 幂等检查：重复执行不双插
    mod._patch_dsh_univer_office(pkg_dir)
    assert viewer_html.read_text(encoding="utf-8").count("/dsh-compat/polyfill.js") == patched.count("/dsh-compat/polyfill.js")


def test_build_compat_bundle_script_exists_and_valid_js():
    """验证构建期脚本语法合法且引用了官方 core-js-builder 与 dsh-web-compat-dom.js。"""
    proc = subprocess.run(
        ["node", "--check", str(BUILD_COMPAT_MJS)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    src = BUILD_COMPAT_MJS.read_text(encoding="utf-8")
    assert "core-js-builder" in src
    assert "dsh-web-compat-dom.js" in src
    assert "core-js/actual" in src
