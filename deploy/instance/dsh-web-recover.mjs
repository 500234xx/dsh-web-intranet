// dsh-web-recover: 往 DSH 页面注入"实例恢复看门狗"。
// 实例被回收/删除后页面不刷新也能回到 DSH（详见 docs/deployment.md）。
export const name = 'dsh-web-recover'

const WATCHDOG = `(function () {
  var m = location.pathname.match(/^\\/user\\/[^/]+\\//);
  if (!m) return;
  var POLL_URL = '/hub/user' + m[0].slice(5);
  var overlay = null;
  function show() {
    if (overlay || !document.body) return;
    overlay = document.createElement('div');
    overlay.id = 'dsh-recover-overlay';
    overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.55);' +
      'color:#fff;display:flex;align-items:center;justify-content:center;' +
      'z-index:2147483647;font:15px/1.6 system-ui,sans-serif;';
    overlay.textContent = '实例已停止，正在重新启动…';
    document.body.appendChild(overlay);
  }
  function hide() {
    if (!overlay) return;
    overlay.remove();
    overlay = null;
  }
  async function poll() {
    // AbortController+setTimeout：比 AbortSignal.timeout 兼容更老的浏览器
    var ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 8000) : null;
    try {
      // HEAD 探活就够，不用每 4s 拉完整首页
      var r = await fetch(POLL_URL, {
        method: 'HEAD',
        credentials: 'same-origin',
        signal: ctrl ? ctrl.signal : undefined,
      });
      if (new URL(r.url).pathname.indexOf('/hub/') === 0) {
        // 请求已落到 hub（not_running / spawn-pending / login），交给 hub 页面接管
        show();
        location.href = r.url;
        return;
      }
      if (r.ok) hide(); else show();
    } catch (e) {
      show();
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  // 一次结束再约下一次，故障时不会有并发请求堆积
  function loop() {
    poll().finally(function () { setTimeout(loop, 4000); });
  }
  loop();
})();`

export function apply(ctx) {
  ctx.on('webserver/index-inject', (table) => {
    table.push({ kind: 'script', placement: 'body', text: WATCHDOG })
  })
}
