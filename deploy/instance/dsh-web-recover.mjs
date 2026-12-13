// dsh-web-recover: 往 DSH 页面注入防抖无感「实例恢复看门狗」并暴露同源轻量心跳口。
// 1. 初始化时自动通过 history.replaceState 无感剥离地址栏 ?redirects=1 等跳转参数；
// 2. 宿主侧经 ctx.connection.fetch.register 暴露本实例 1ms JSON 心跳口 GET /api/dsh-web-recover/ping；
// 3. 客户端在前台活跃期间每 15s 以 redirect: 'follow' 请求同源 /user/<name>/api/dsh-web-recover/ping（彻底消除 /hub/api/user 缺 _xsrf 的 403，并顺带无感续期 standaloneproxy OAuth 会话）；
//    当标签页处于后台隐藏（document.hidden === true / visibilityState === 'hidden'）或超过 5 分钟无任何鼠键/聚焦交互时自动暂停轮询，避免无操作页签无限刷新 JupyterHub last_activity 阻碍空闲回收；用户回到页签或再次交互时自动恢复探测与唤醒；
// 4. 网络波动或 502/503/504 网关抖动须连续 >= 3 次才展示顶部非阻塞轻量提示条，恢复后立即自动隐藏，严禁强刷页面；
// 5. 仅当连续 2 次（2s 快速二次确认）确认回落至 /hub/user/、/hub/spawn 或 HTTP 424（实例已停止），
//    或连续 2 次确认落入 /hub/login、/isc_sso/ 或 401/403（会话真正失效/撤权）时，才展示恢复提示并跳转。
export const name = 'dsh-web-recover'
export const inject = {
  connection: { required: false },
  webServer: { required: false },
}

export const DEFAULT_IDLE_PAUSE_MS = 300000

export function buildWatchdogScript(options = {}) {
  const rawIdle = Number(options && options.idlePauseMs)
  const idlePauseMs = Number.isFinite(rawIdle) && rawIdle > 0 ? Math.floor(rawIdle) : DEFAULT_IDLE_PAUSE_MS
  return `(function () {
  var m = location.pathname.match(/^\\/user\\/([^/]+)\\//);
  if (!m) return;

  function stripRedirectsParam(searchStr) {
    if (!searchStr || searchStr.indexOf('redirects=') === -1) return searchStr || '';
    if (typeof URLSearchParams !== 'undefined') {
      try {
        var sp = new URLSearchParams(searchStr);
        if (sp.has('redirects')) {
          sp.delete('redirects');
          var qs = sp.toString();
          return qs ? '?' + qs : '';
        }
      } catch (e) {}
    }
    var cleaned = searchStr.replace(/([?&])redirects=[^&#]*(&|$)/g, function (_all, p1, p2) {
      if (p1 === '?' && p2 === '&') return '?';
      if (p1 === '&' && p2 === '&') return '&';
      return '';
    });
    return cleaned === '?' ? '' : cleaned;
  }

  function cleanCurrentPath() {
    var rawSearch = typeof location.search === 'string' ? location.search : '';
    var cleanSearch = stripRedirectsParam(rawSearch);
    var hash = typeof location.hash === 'string' ? location.hash : '';
    return location.pathname + cleanSearch + hash;
  }

  try {
    var initSearch = typeof location.search === 'string' ? location.search : '';
    var nextSearch = stripRedirectsParam(initSearch);
    if (
      nextSearch !== initSearch &&
      typeof history !== 'undefined' &&
      history &&
      typeof history.replaceState === 'function'
    ) {
      var hashStr = typeof location.hash === 'string' ? location.hash : '';
      history.replaceState(history.state || null, '', location.pathname + nextSearch + hashStr);
    }
  } catch (e) {}

  var USER_PREFIX = '/user/' + m[1] + '/';
  var PROBE_URL = USER_PREFIX + 'api/dsh-web-recover/ping';
  var RECOVER_URL = '/hub/user/' + m[1] + '/';
  var POLL_INTERVAL_MS = 15000;
  var CONFIRM_RETRY_MS = 2000;
  var TIMEOUT_MS = 10000;
  var VISIBILITY_RESUME_MS = 1500;
  var IDLE_PAUSE_MS = ${idlePauseMs};
  if (
    typeof globalThis !== 'undefined' &&
    globalThis &&
    typeof globalThis.__DSH_RECOVER_IDLE_MS === 'number' &&
    globalThis.__DSH_RECOVER_IDLE_MS > 0
  ) {
    IDLE_PAUSE_MS = globalThis.__DSH_RECOVER_IDLE_MS;
  }

  function nowMs() {
    if (
      typeof globalThis !== 'undefined' &&
      globalThis &&
      typeof globalThis.__DSH_RECOVER_NOW === 'function'
    ) {
      return globalThis.__DSH_RECOVER_NOW();
    }
    return Date.now();
  }

  function isTabHidden() {
    return (
      typeof document !== 'undefined' &&
      document !== null &&
      (document.hidden === true || document.visibilityState === 'hidden')
    );
  }

  var banner = null;
  var overlay = null;
  var stopped = false;
  var suppressedForRestart = false;
  var inflight = false;
  var loopTimer = null;
  var visTimer = null;
  var nextDelayMs = POLL_INTERVAL_MS;
  var consecutiveErrors = 0;
  var consecutiveOffline = 0;
  var consecutiveAuthFailures = 0;
  var lastInteractionAt = nowMs();
  var pausedForIdle = false;

  function isRestartSuppressed() {
    if (suppressedForRestart) return true;
    if (typeof globalThis !== 'undefined' && globalThis && globalThis.__DSH_INTENTIONAL_RESTART === true) {
      return true;
    }
    if (typeof window !== 'undefined' && window && window.__DSH_INTENTIONAL_RESTART === true) {
      return true;
    }
    return false;
  }

  function isUserIdle() {
    return (nowMs() - lastInteractionAt) > IDLE_PAUSE_MS;
  }

  function clearTimers() {
    if (loopTimer !== null) {
      clearTimeout(loopTimer);
      loopTimer = null;
    }
    if (visTimer !== null) {
      clearTimeout(visTimer);
      visTimer = null;
    }
  }

  function showBanner() {
    if (stopped || banner || !document || !document.body) return;
    banner = document.createElement('div');
    banner.id = 'dsh-recover-banner';
    banner.setAttribute('role', 'status');
    banner.setAttribute('aria-live', 'polite');
    banner.style.cssText =
      'position:fixed;top:10px;left:50%;transform:translateX(-50%);pointer-events:none;' +
      'z-index:2147483646;padding:6px 14px;border-radius:999px;' +
      'background:var(--q-warning-subtle,#FDF6EA);color:var(--q-warning,#A8650A);' +
      'border:1px solid var(--q-line-strong,rgba(168,101,10,.22));' +
      'box-shadow:var(--q-shadow-pop,0 4px 12px rgba(20,26,25,.08));' +
      'display:inline-flex;align-items:center;gap:8px;' +
      'font:500 12.5px/18px var(--q-font,-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif);';
    banner.textContent = '网络连接波动，正在自动重连…';
    banner.innerHTML =
      '<span style="width:6px;height:6px;border-radius:50%;background:var(--q-dot-warn,#C98A1A);display:inline-block;flex-shrink:0"></span>' +
      '<span>网络连接波动，正在自动重连…</span>';
    document.body.appendChild(banner);
  }

  function hideBanner() {
    if (!banner) return;
    banner.remove();
    banner = null;
  }

  function showOverlay() {
    if (overlay || !document || !document.body) return;
    overlay = document.createElement('div');
    overlay.id = 'dsh-recover-overlay';
    overlay.style.cssText =
      'position:fixed;inset:0;background:var(--q-scrim,rgba(20,26,25,.32));backdrop-filter:blur(2px);' +
      'color:var(--q-text-1,#141A19);display:flex;align-items:center;justify-content:center;' +
      'z-index:2147483647;font:13.5px/1.6 var(--q-font,-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif);';
    overlay.textContent = '实例已离线，正在为您自动唤醒…';
    overlay.innerHTML =
      '<div style="background:var(--q-overlay,#FFFFFF);border:1px solid var(--q-line,#E6EAEA);border-radius:10px;padding:18px 26px;box-shadow:var(--q-shadow-modal,0 8px 24px rgba(20,26,25,.12));display:flex;align-items:center;gap:10px;font-weight:500">' +
      '<span style="width:8px;height:8px;border-radius:50%;background:var(--q-brand,#006B5B);display:inline-block;flex-shrink:0"></span>' +
      '<span>实例已离线，正在为您自动唤醒…</span></div>';
    document.body.appendChild(overlay);
  }

  function hideOverlay() {
    if (!overlay) return;
    overlay.remove();
    overlay = null;
  }

  function recordNetworkError() {
    consecutiveAuthFailures = 0;
    consecutiveOffline = 0;
    consecutiveErrors += 1;
    if (consecutiveErrors >= 3) {
      showBanner();
    }
  }

  function extractResponsePath(rawUrl) {
    if (!rawUrl || typeof rawUrl !== 'string') return '';
    try {
      var base = typeof location.origin === 'string' && location.origin ? location.origin : 'http://127.0.0.1';
      return new URL(rawUrl, base).pathname || '';
    } catch (e) {
      var qIdx = rawUrl.indexOf('?');
      return qIdx >= 0 ? rawUrl.slice(0, qIdx) : rawUrl;
    }
  }

  function triggerRecover(targetHref) {
    if (isRestartSuppressed()) return;
    stopped = true;
    clearTimers();
    hideBanner();
    showOverlay();
    location.href = targetHref;
  }

  async function poll() {
    if (stopped || inflight || isRestartSuppressed()) return;
    if (isTabHidden()) return;
    if (isUserIdle()) {
      pausedForIdle = true;
      clearTimers();
      return;
    }
    inflight = true;
    nextDelayMs = POLL_INTERVAL_MS;
    var ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = null;
    var opts = {
      headers: { Accept: 'application/json' },
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'follow',
    };
    if (ctrl) opts.signal = ctrl.signal;
    var req;
    if (ctrl) {
      timer = setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS);
      req = fetch(PROBE_URL, opts);
    } else {
      req = Promise.race([
        fetch(PROBE_URL, opts),
        new Promise(function (_resolve, reject) {
          timer = setTimeout(function () { reject(new Error('timeout')); }, TIMEOUT_MS);
        }),
      ]);
    }

    try {
      var r = await req;
      if (stopped || isRestartSuppressed()) return;
      var st = r && typeof r.status === 'number' ? r.status : 0;
      var rUrl = r && typeof r.url === 'string' ? r.url : '';
      var rPath = extractResponsePath(rUrl);

      var landedAuthGate =
        rPath.indexOf('/hub/login') === 0 ||
        rPath.indexOf('/hub/oauth_login') === 0 ||
        rPath.indexOf('/isc_sso/') === 0 ||
        rUrl.indexOf('/isc_sso/') !== -1 ||
        ((st === 401 || st === 403) && (rPath === '' || rPath.indexOf('/hub/') === 0 || rPath.indexOf(USER_PREFIX) === 0));

      if (landedAuthGate) {
        consecutiveAuthFailures += 1;
        consecutiveOffline = 0;
        if (consecutiveAuthFailures >= 2) {
          triggerRecover('/hub/login?next=' + encodeURIComponent(cleanCurrentPath()));
        } else {
          nextDelayMs = CONFIRM_RETRY_MS;
        }
        return;
      }

      var landedOfflineHub =
        st === 424 ||
        (st > 0 &&
          st < 500 &&
          (rPath.indexOf('/hub/user/') === 0 ||
            rPath === '/hub/spawn' ||
            rPath.indexOf('/hub/spawn/') === 0));

      if (landedOfflineHub) {
        consecutiveOffline += 1;
        consecutiveAuthFailures = 0;
        if (consecutiveOffline >= 2) {
          triggerRecover(RECOVER_URL);
        } else {
          nextDelayMs = CONFIRM_RETRY_MS;
        }
        return;
      }

      if (st === 200 && (rPath === '' || rPath.indexOf(USER_PREFIX) === 0)) {
        var data = typeof r.json === 'function' ? await r.json() : null;
        if (data && typeof data === 'object' && data.alive === true) {
          consecutiveErrors = 0;
          consecutiveOffline = 0;
          consecutiveAuthFailures = 0;
          hideBanner();
          hideOverlay();
          return;
        }
      }

      recordNetworkError();
    } catch (e) {
      if (!stopped && !isRestartSuppressed()) {
        recordNetworkError();
      }
    } finally {
      if (timer !== null) clearTimeout(timer);
      inflight = false;
    }
  }

  function scheduleNext() {
    if (stopped || isRestartSuppressed()) return;
    if (isTabHidden()) return;
    if (isUserIdle()) {
      pausedForIdle = true;
      return;
    }
    if (loopTimer !== null) clearTimeout(loopTimer);
    loopTimer = setTimeout(loop, nextDelayMs);
  }

  function loop() {
    loopTimer = null;
    if (stopped || isRestartSuppressed()) return;
    if (isTabHidden()) return;
    if (isUserIdle()) {
      pausedForIdle = true;
      return;
    }
    poll().finally(scheduleNext);
  }

  function onUserActivity() {
    if (stopped || isRestartSuppressed()) return;
    lastInteractionAt = nowMs();
    if (pausedForIdle && !isTabHidden()) {
      pausedForIdle = false;
      if (!inflight && loopTimer === null && visTimer === null) {
        visTimer = setTimeout(function () {
          visTimer = null;
          if (!stopped && !isTabHidden() && !isUserIdle()) {
            loop();
          }
        }, VISIBILITY_RESUME_MS);
      }
    }
  }

  function safeListen(target, ev, fn, passive) {
    if (!target || typeof target.addEventListener !== 'function') return;
    try {
      target.addEventListener(ev, fn, passive ? { passive: true } : false);
    } catch (e) {
      try {
        target.addEventListener(ev, fn);
      } catch (_e2) {}
    }
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    var actEvents = ['pointerdown', 'mousedown', 'mousemove', 'keydown', 'touchstart', 'wheel', 'click'];
    for (var i = 0; i < actEvents.length; i++) {
      safeListen(document, actEvents[i], onUserActivity, true);
    }
    safeListen(document, 'visibilitychange', function () {
      if (stopped) return;
      if (isTabHidden()) {
        clearTimers();
        return;
      }
      lastInteractionAt = nowMs();
      pausedForIdle = false;
      clearTimers();
      visTimer = setTimeout(function () {
        visTimer = null;
        loop();
      }, VISIBILITY_RESUME_MS);
    }, false);
  }

  if (typeof window !== 'undefined' && window && typeof window.addEventListener === 'function') {
    safeListen(window, 'focus', onUserActivity, false);
    safeListen(window, 'dsh:intentional-restart', function () {
      suppressedForRestart = true;
      consecutiveErrors = 0;
      consecutiveOffline = 0;
      consecutiveAuthFailures = 0;
      clearTimers();
      hideBanner();
      hideOverlay();
    }, false);
    safeListen(window, 'dsh:intentional-restart-cancel', function () {
      suppressedForRestart = false;
      consecutiveErrors = 0;
      consecutiveOffline = 0;
      consecutiveAuthFailures = 0;
      if (!stopped && !isTabHidden()) {
        scheduleNext();
      }
    }, false);
  }

  if (!isTabHidden()) {
    if (isUserIdle()) {
      pausedForIdle = true;
    } else {
      loop();
    }
  }
})();`
}

const WATCHDOG = buildWatchdogScript()

export function apply(ctx) {
  const registerPing = (scope) =>
    scope.effect(
      () =>
        scope.connection.fetch.register({
          path: '/api/dsh-web-recover/ping',
          methods: ['GET'],
          requestBody: 'buffered',
          fetch: () =>
            new Response(JSON.stringify({ ok: true, alive: true }), {
              status: 200,
              headers: {
                'content-type': 'application/json; charset=utf-8',
                'cache-control': 'no-store',
              },
            }),
        }),
      'dsh-web-recover: GET /api/dsh-web-recover/ping',
    )

  if (ctx.connection?.fetch?.register) {
    registerPing(ctx)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['connection'], (scope) => {
      if (scope.connection?.fetch?.register) {
        registerPing(scope)
      }
    })
  }

  if (typeof ctx.on === 'function') {
    ctx.on('webserver/index-inject', (table) => {
      table.push({ kind: 'script', placement: 'body', text: WATCHDOG })
    })
  }
}
