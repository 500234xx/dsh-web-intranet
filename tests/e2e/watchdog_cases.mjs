// 在实例镜像里用 Node 执行 dsh-web-recover 注入页面的看门狗脚本：
// 从插件文件取真实注入文本，套上 fake DOM/fetch/location 跑五个场景。
// 用法：docker run --rm --entrypoint node -v <repo>/tests/e2e:/t:ro \
//        dsh-web-instance:<tag> /t/watchdog_cases.mjs
import assert from 'node:assert/strict';

const mod = await import('file:///opt/dsh-web/dsh-web-recover.mjs');
let injected;
mod.apply({ on: (_ev, cb) => cb({ push: (o) => { injected = o.text; } }) });
assert.ok(injected?.includes('poll'), '没取到注入脚本');
assert.ok(!injected.includes('setInterval'), '轮询不该用 setInterval（会重叠）');
assert.ok(!/AbortSignal\.timeout\s*\(/.test(injected),
          'AbortSignal.timeout 老浏览器没有，应走 AbortController 兜底');
assert.ok(!/method:\s*['\"]HEAD/.test(injected),
          'hub /hub/user/<name>/ 只实现 GET，HEAD 会 405，轮询必须走 GET');

function makeWorld(pathname, respond) {
  const w = {
    fetchCalls: 0, overlayText: null, navigatedTo: null, timers: [],
  };
  const el = {
    id: '', style: {}, textContent: '',
    remove() { w.overlayText = null; },
  };
  w.location = { pathname };
  Object.defineProperty(w.location, 'href', {
    set(v) { w.navigatedTo = v; }, get() { return w.navigatedTo; },
  });
  w.document = {
    body: { appendChild(x) { w.overlayText = x.textContent; } },
    createElement: () => el,
  };
  w.fetch = (url, opts) => { w.fetchCalls++; w.fetchOpts = opts; return respond(url, opts); };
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
    'location', 'document', 'fetch', 'setTimeout', 'clearTimeout',
    'AbortController', 'AbortSignal', 'URL',
    injected,
  )(w.location, w.document, w.fetch, w.setTimeout, w.clearTimeout,
    w.AbortController, undefined, URL);
}

async function tick(w, n = 1) {
  for (let i = 0; i < n; i++) {
    const fns = w.timers.splice(0);
    for (const fn of fns) fn();
    // 让 async poll 的 promise 链走完
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
  }
}

// 场景 1：实例活着——轮询发了，不显示蒙层、不导航、约下一次
{
  const w = makeWorld('/user/admin/', async () => ({
    ok: true, url: 'http://x/user/admin/',
  }));
  run(w);
  await tick(w);
  assert.ok(w.fetchCalls >= 1, '启动后该轮询');
  assert.equal(w.overlayText, null, '活着不该显示蒙层');
  assert.equal(w.navigatedTo, null, '活着不该导航');
  assert.ok(w.timers.length > 0, '该继续约下一次轮询');
}

// 场景 2：请求落到 hub（424 not_running）——显示蒙层并导航到落点
{
  const w = makeWorld('/user/admin/', async () => ({
    ok: false, status: 424, url: 'http://x/hub/user/admin/',
  }));
  run(w);
  await tick(w);
  assert.equal(w.overlayText, '实例已停止，正在重新启动…');
  assert.equal(w.navigatedTo, 'http://x/hub/user/admin/');
}

// 场景 3：请求卡住超时（fetch reject）——显示蒙层但继续轮询不导航
{
  const w = makeWorld('/user/admin/', async () => {
    throw new Error('aborted');
  });
  run(w);
  await tick(w);
  assert.equal(w.overlayText, '实例已停止，正在重新启动…');
  assert.equal(w.navigatedTo, null, '超时还在轮询期，不该导航');
  assert.ok(w.timers.length > 0, '超时该继续约下一次轮询');
}

// 场景 4：没有 AbortController 且请求悬挂——计时器兜底，蒙层+继续轮询
{
  const w = makeWorld('/user/admin/', () => new Promise(() => {}));
  w.AbortController = undefined;
  run(w);
  // tick 跑 fire 掉 poll 内的 8s 兜底计时器
  for (let i = 0; i < 3; i++) {
    const fns = w.timers.splice(0);
    for (const fn of fns) fn();
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
  }
  assert.equal(w.overlayText, '实例已停止，正在重新启动…');
  assert.ok(w.timers.length > 0, '悬挂请求后该继续约下一次轮询');
}

// 场景 5：不在 /user/<name>/ 页面——脚本直接退出，一次都不轮询
{
  const w = makeWorld('/hub/home', async () => {
    throw new Error('不该被调用');
  });
  run(w);
  await tick(w, 2);
  assert.equal(w.fetchCalls, 0, '非用户页不该轮询');
}

console.log('watchdog_cases: 5 个场景全部通过');
