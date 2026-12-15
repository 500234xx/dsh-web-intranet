// 在 Node 沙箱执行 dsh-web-recover 注入页面的防抖看门狗脚本与宿主心跳端点：
// 覆盖 ?redirects=1 自动剥离、宿主 /api/dsh-web-recover/ping 200 响应、
// 单次/两次网络抖动不误报、连续 3 次网络抖动展示顶部弱提示并在恢复后自隐、
// 连续 2 次回落 /hub/user/<name>/（或 424）唤醒重拉、连续 2 次回落 /hub/login（或 401/403）跳登录页及非用户页不轮询。
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const defaultRecoverPath = (() => {
  const inContainer = '/opt/dsh-web/dsh-web-recover.mjs';
  const here = path.dirname(fileURLToPath(import.meta.url));
  const localPath = path.resolve(here, '../../deploy/instance/dsh-web-recover.mjs');
  return process.env.DSH_RECOVER_MODULE || (fs.existsSync(localPath) ? localPath : inContainer);
})();

const mod = await import(pathToFileURL(defaultRecoverPath).href);
let injected;
let registeredRoute = null;
mod.apply({
  effect: (fn) => fn(),
  connection: {
    fetch: {
      register: (route) => {
        registeredRoute = route;
        return () => {};
      },
    },
  },
  on: (_ev, cb) => cb({ push: (o) => { injected = o.text; } }),
});

assert.ok(registeredRoute && registeredRoute.path === '/api/dsh-web-recover/ping', '宿主应注册 /api/dsh-web-recover/ping');
const pingResp = await registeredRoute.fetch(new Request('http://127.0.0.1/api/dsh-web-recover/ping'));
assert.equal(pingResp.status, 200);
assert.deepEqual(await pingResp.json(), { ok: true, alive: true });

assert.ok(injected?.includes('api/dsh-web-recover/ping'), '看门狗应探测同源实例心跳 api/dsh-web-recover/ping');
assert.ok(!injected.includes('/hub/api/user'), '严禁再探测缺 _xsrf 会报 403 的 /hub/api/user');
assert.ok(!injected.includes('setInterval'), '轮询不该用 setInterval（会重叠）');
assert.ok(!/AbortSignal\.timeout\s*\(/.test(injected), '应走 AbortController 兼容实现');

function makeWorld(pathname, search, respond) {
  const winListeners = new Map();
  const w = {
    fetchCalls: 0,
    bannerText: null,
    overlayText: null,
    navigatedTo: null,
    replacedUrl: null,
    timers: [],
    events: [],
    window: {
      __DSH_INTENTIONAL_RESTART: false,
      __DSH_RECOVER_DEGRADED: false,
      addEventListener(ev, fn) {
        if (!winListeners.has(ev)) winListeners.set(ev, []);
        winListeners.get(ev).push(fn);
      },
      dispatchEvent(evt) {
        if (evt && evt.type) {
          w.events.push(evt);
          for (const fn of winListeners.get(evt.type) || []) fn(evt);
        }
        return true;
      },
      dispatch(ev) {
        for (const fn of winListeners.get(ev) || []) fn({ type: ev });
      },
    },
  };
  w.location = { origin: 'https://dsh.500234.cn', pathname, search: search || '', hash: '' };
  Object.defineProperty(w.location, 'href', {
    set(v) { w.navigatedTo = v; },
    get() { return w.navigatedTo; },
  });
  w.history = {
    state: { keep: 1 },
    replaceState(_st, _title, url) {
      w.replacedUrl = url;
      const qIdx = url.indexOf('?');
      w.location.search = qIdx >= 0 ? url.slice(qIdx) : '';
    },
  };
  w.document = {
    visibilityState: 'visible',
    addEventListener() {},
    body: {
      appendChild(el) {
        if (el.id === 'dsh-recover-banner') w.bannerText = el.textContent;
        if (el.id === 'dsh-recover-overlay') w.overlayText = el.textContent;
      },
    },
    createElement: () => {
      const el = {
        id: '',
        style: {},
        textContent: '',
        innerHTML: '',
        setAttribute() {},
        remove() {
          if (el.id === 'dsh-recover-banner') w.bannerText = null;
          if (el.id === 'dsh-recover-overlay') w.overlayText = null;
        },
      };
      return el;
    },
  };
  w.fetch = (url, opts) => {
    w.fetchCalls++;
    w.lastFetchUrl = url;
    w.fetchOpts = opts;
    return respond(url, opts, w.fetchCalls);
  };
  w.setTimeout = (fn) => { w.timers.push(fn); return w.timers.length; };
  w.clearTimeout = () => {};
  w.AbortController = class {
    constructor() { this.signal = { aborted: false }; }
    abort() { this.signal.aborted = true; }
  };
  return w;
}

function run(w) {
  new Function(
    'window', 'location', 'history', 'document', 'fetch', 'setTimeout', 'clearTimeout',
    'AbortController', 'URLSearchParams', 'URL',
    injected,
  )(w.window, w.location, w.history, w.document, w.fetch, w.setTimeout, w.clearTimeout,
    w.AbortController, URLSearchParams, URL);
}

async function flushMicrotasks() {
  for (let i = 0; i < 6; i++) {
    await new Promise((r) => setImmediate(r));
  }
}

async function tick(w, n = 1) {
  for (let i = 0; i < n; i++) {
    const fns = w.timers.splice(0);
    for (const fn of fns) fn();
    await flushMicrotasks();
  }
}

// 场景 1：地址栏带 ?redirects=1&foo=bar，初始化立即剥离 redirects 且正常在线（redirect: follow 落回 /user/<name>/）零弹窗
{
  const w = makeWorld('/user/dengjunlin/', '?redirects=1&foo=bar', async () => ({
    status: 200,
    url: 'https://dsh.500234.cn/user/dengjunlin/api/dsh-web-recover/ping',
    json: async () => ({ ok: true, alive: true }),
  }));
  run(w);
  await flushMicrotasks();
  assert.equal(w.lastFetchUrl, '/user/dengjunlin/api/dsh-web-recover/ping');
  assert.equal(w.fetchOpts.redirect, 'follow');
  assert.equal(w.replacedUrl, '/user/dengjunlin/?foo=bar', '应自动无感剥离 redirects=1');
  assert.equal(w.bannerText, null);
  assert.equal(w.overlayText, null);
  assert.equal(w.navigatedTo, null);
}

// 场景 2：1~2 次瞬时网络抖动或 502 不误报，第 3 次连续失败通过 __DSH_RECOVER_DEGRADED / dsh:recover-network-state
// 同步至左栏统一连接状态条（绝不在顶部额外弹遮挡工具栏的重复黄条），第 4 次恢复自动清除且不强刷
{
  const w = makeWorld('/user/dengjunlin/', '', async (_u, _o, count) => {
    if (count === 1) throw new Error('network blip');
    if (count <= 3) return { status: 502, url: 'https://dsh.500234.cn/user/dengjunlin/api/dsh-web-recover/ping' };
    return {
      status: 200,
      url: 'https://dsh.500234.cn/user/dengjunlin/api/dsh-web-recover/ping',
      json: async () => ({ ok: true, alive: true }),
    };
  });
  run(w);
  await flushMicrotasks();
  assert.equal(w.bannerText, null, '严禁再渲染遮挡顶栏按钮的独立浮动黄条');
  assert.equal(w.window.__DSH_RECOVER_DEGRADED, false, '第 1 次失败严禁置为网络波动');
  assert.equal(w.overlayText, null, '网络抖动严禁弹全屏停止蒙层');
  await tick(w, 1);
  assert.equal(w.window.__DSH_RECOVER_DEGRADED, false, '第 2 次失败仍不误报');
  await tick(w, 1);
  assert.equal(w.bannerText, null, '连续 3 次失败也不得弹重复顶部黄条');
  assert.equal(w.window.__DSH_RECOVER_DEGRADED, true, '连续 3 次失败应置为网络波动并通知左栏状态条');
  assert.equal(
    w.events.filter((e) => e.type === 'dsh:recover-network-state').pop()?.detail?.degraded,
    true,
  );
  assert.equal(w.navigatedTo, null, '网络波动期间严禁强刷跳转');
  await tick(w, 1);
  assert.equal(w.window.__DSH_RECOVER_DEGRADED, false, '网络恢复后状态应自动清除');
  assert.equal(
    w.events.filter((e) => e.type === 'dsh:recover-network-state').pop()?.detail?.degraded,
    false,
  );
  assert.equal(w.navigatedTo, null, '恢复后绝不刷新页面');
}

// 场景 3：实例已停止（CHP 回落 Hub /hub/user/... 或返回 424）—— 连续 2 次确认后展示唤醒蒙层并跳 /hub/user/<name>/
{
  const w = makeWorld('/user/dengjunlin/', '', async (_u, _o, count) => ({
    status: count === 1 ? 424 : 200,
    url: 'https://dsh.500234.cn/hub/spawn/dengjunlin',
  }));
  run(w);
  await flushMicrotasks();
  assert.equal(w.navigatedTo, null, '第 1 次离线回落先做 2s 快速二次确认');
  await tick(w, 1);
  assert.equal(w.overlayText, '实例已离线，正在为您自动唤醒…');
  assert.equal(w.navigatedTo, '/hub/user/dengjunlin/');
}

// 场景 4：连续 2 次会话失效（跳 /hub/login 或 /isc_sso/ 或 401/403）—— 导航回 /hub/login?next=...（不携带残留 redirects）
{
  const w = makeWorld('/user/dengjunlin/', '?redirects=1', async (_u, _o, count) => ({
    status: count === 1 ? 200 : 403,
    url: count === 1 ? 'https://dsh.500234.cn/hub/login?next=%2Fuser%2Fdengjunlin%2F' : 'https://dsh.500234.cn/hub/api/oauth2/authorize',
  }));
  run(w);
  await flushMicrotasks();
  assert.equal(w.navigatedTo, null, '单次鉴权失效先做二次确认防瞬态误跳');
  await tick(w, 1);
  assert.equal(w.navigatedTo, '/hub/login?next=%2Fuser%2Fdengjunlin%2F');
}

// 场景 5：不在 /user/<name>/ 页面 —— 一次都不轮询
{
  const w = makeWorld('/hub/home', '', async () => {
    throw new Error('不该被调用');
  });
  run(w);
  await tick(w, 2);
  assert.equal(w.fetchCalls, 0);
}

// 场景 6：用户主动触发重启（dsh:intentional-restart / __DSH_INTENTIONAL_RESTART）——
// 即使在途心跳返回 424 也绝不弹「实例已离线」蒙层或抢跳 /hub/user/，取消后恢复正常看门狗
{
  let resolveFirstPing;
  const w = makeWorld('/user/dengjunlin/', '', (_u, _o, count) => {
    if (count === 1) {
      return new Promise((resolve) => { resolveFirstPing = resolve; });
    }
    return Promise.resolve({
      status: 424,
      url: 'https://dsh.500234.cn/hub/spawn/dengjunlin',
    });
  });
  run(w);
  assert.equal(w.fetchCalls, 1, '初始第 1 次心跳已在途');
  w.window.dispatch('dsh:intentional-restart');
  resolveFirstPing({
    status: 424,
    url: 'https://dsh.500234.cn/hub/spawn/dengjunlin',
  });
  await flushMicrotasks();
  await tick(w, 3);
  assert.equal(w.fetchCalls, 1, '主动重启抑制期间严禁继续发起新心跳');
  assert.equal(w.overlayText, null, '主动重启抑制期间严禁弹实例已离线蒙层');
  assert.equal(w.navigatedTo, null, '主动重启抑制期间严禁抢跳覆盖 spawn_url');

  // 取消抑制（如重启接口失败回滚）：恢复轮询，连续 2 次 424 正常唤醒
  w.window.dispatch('dsh:intentional-restart-cancel');
  await tick(w, 1);
  assert.equal(w.navigatedTo, null, '恢复后第 1 次 424 仍先做二次确认');
  await tick(w, 1);
  assert.equal(w.overlayText, '实例已离线，正在为您自动唤醒…');
  assert.equal(w.navigatedTo, '/hub/user/dengjunlin/');
}

// 场景 7：仅通过 globalThis.__DSH_INTENTIONAL_RESTART 标志也可抑制 424 抢跳
{
  globalThis.__DSH_INTENTIONAL_RESTART = true;
  try {
    const w = makeWorld('/user/dengjunlin/', '', async () => ({
      status: 424,
      url: 'https://dsh.500234.cn/hub/spawn/dengjunlin',
    }));
    run(w);
    await flushMicrotasks();
    await tick(w, 2);
    assert.equal(w.fetchCalls, 0);
    assert.equal(w.overlayText, null);
    assert.equal(w.navigatedTo, null);
  } finally {
    delete globalThis.__DSH_INTENTIONAL_RESTART;
  }
}

console.log('watchdog_cases: 7 个场景全部通过');
