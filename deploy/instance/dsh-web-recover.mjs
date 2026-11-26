// dsh-web-recover: 往 DSH 页面注入"实例恢复看门狗"。
// 实例被回收/删除后页面不刷新也能回到 DSH（详见 docs/deployment.md）。
export const name = 'dsh-web-recover'

const WATCHDOG = `(function () {
  var m = location.pathname.match(/^\\/user\\/[^/]+\\//);
  if (!m) return;
  // 探活地址必须打实例自身 /user/<name>/（健康时直返 200）；
  // 不能用 redirect:'manual' 打 /hub/user/<name>/——hub 在实例健康时会 302 回 /user/<name>/，会引发死循环刷新！
  var PROBE_URL = m[0];
  var RECOVER_URL = '/hub/user' + m[0].slice(5);
  var overlay = null;
  function show() {
    if (overlay || !document.body) return;
    overlay = document.createElement('div');
    overlay.id = 'dsh-recover-overlay';
    overlay.style.cssText = 'position:fixed;inset:0;background:rgba(247,248,250,.82);backdrop-filter:blur(2px);' +
      'color:#182220;display:flex;align-items:center;justify-content:center;' +
      'z-index:2147483647;font:13.5px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;';
    overlay.textContent = '实例已停止，正在重新启动…';
    overlay.innerHTML = '<div style="background:#fff;border:1px solid #E5EBE9;border-radius:10px;padding:18px 26px;box-shadow:0 4px 18px rgba(17,27,25,.08);display:flex;align-items:center;gap:10px;font-weight:500">' +
      '<span style="width:8px;height:8px;border-radius:50%;background:#006B5B;display:inline-block"></span>' +
      '<span>实例已停止，正在重新启动…</span></div>';
    document.body.appendChild(overlay);
  }
  function hide() {
    if (!overlay) return;
    overlay.remove();
    overlay = null;
  }
  var stopped = false;
  async function poll() {
    if (stopped) return;
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
    var ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = null;
    var opts = { credentials: 'same-origin', redirect: 'manual' };
    if (ctrl) opts.signal = ctrl.signal;
    var req;
    if (ctrl) {
      timer = setTimeout(function () { ctrl.abort(); }, 8000);
      req = fetch(PROBE_URL, opts);
    } else {
      req = Promise.race([
        fetch(PROBE_URL, opts),
        new Promise(function (resolve, reject) {
          timer = setTimeout(function () { reject(new Error('timeout')); }, 8000);
        }),
      ]);
    }
    try {
      var r = await req;
      var toHub = r && r.url && r.url.indexOf('/hub/') !== -1;
      if (r.type === 'opaqueredirect' || (r.status >= 300 && r.status < 400) || toHub) {
        // 实例已停止或登录态失效（CHP 落回 hub），交由当前可见页签跳转接管
        stopped = true;
        show();
        location.href = toHub ? r.url : RECOVER_URL;
        return;
      }
      if (r.ok) hide(); else show();
    } catch (e) {
      show();
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  function loop() {
    if (stopped) return;
    poll().finally(function () { if (!stopped) setTimeout(loop, 4000); });
  }
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible' && !stopped) poll();
    });
  }
  loop();
})();`

export function apply(ctx) {
  ctx.on('webserver/index-inject', (table) => {
    table.push({ kind: 'script', placement: 'body', text: WATCHDOG })
  })
}
