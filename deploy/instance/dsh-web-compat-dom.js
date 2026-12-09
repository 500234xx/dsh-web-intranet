// dsh-web-compat-dom.js: 补充 core-js 范围之外的 WHATWG DOM / 局域网 HTTP / Blob Worker 兼容垫片。
// 纯 ES5 + 严格模式安全（支持主线程 classic <script> 与 Blob Module Worker `import` 双环境），
// 全部能力按「缺失才补齐」幂等守卫，对现代浏览器零改动。
(function () {
  'use strict';

  var g =
    typeof globalThis !== 'undefined'
      ? globalThis
      : typeof self !== 'undefined'
        ? self
        : typeof window !== 'undefined'
          ? window
          : {};

  function createDomError(name, message) {
    try {
      if (typeof g.DOMException === 'function') {
        return new g.DOMException(message, name);
      }
    } catch (e) {}
    var err = new Error(message);
    err.name = name;
    return err;
  }

  function defaultAbortReason() {
    return createDomError('AbortError', 'The operation was aborted.');
  }

  function readSignalReason(sig) {
    if (sig && 'reason' in sig && sig.reason !== undefined) {
      return sig.reason;
    }
    return defaultAbortReason();
  }

  // 1. Promise.withResolvers（ES2024，Chromium < 119）：
  // 正常镜像中 core-js 已提供；此处保留幂等兜底，确保无 core-js 包时独立运行也可用。
  if (typeof g.Promise === 'function' && typeof g.Promise.withResolvers !== 'function') {
    g.Promise.withResolvers = function withResolvers() {
      var resolve;
      var reject;
      var promise = new this(function (res, rej) {
        resolve = res;
        reject = rej;
      });
      return { promise: promise, resolve: resolve, reject: reject };
    };
  }

  // 2. AbortSignal.prototype.reason 与 AbortController.prototype.abort(reason)（Chromium < 98）
  if (
    typeof g.AbortController === 'function' &&
    g.AbortController.prototype &&
    typeof g.AbortSignal === 'function' &&
    g.AbortSignal.prototype &&
    !('reason' in g.AbortSignal.prototype)
  ) {
    var reasonMap = typeof g.WeakMap === 'function' ? new g.WeakMap() : null;
    var origAbort = g.AbortController.prototype.abort;
    g.AbortController.prototype.abort = function abort(reason) {
      if (this && this.signal && !this.signal.aborted && reasonMap) {
        reasonMap.set(
          this.signal,
          arguments.length > 0 && reason !== undefined ? reason : defaultAbortReason(),
        );
      }
      return origAbort.apply(this, arguments);
    };
    try {
      Object.defineProperty(g.AbortSignal.prototype, 'reason', {
        configurable: true,
        enumerable: true,
        get: function () {
          if (!this || !this.aborted) return undefined;
          if (reasonMap && reasonMap.has(this)) return reasonMap.get(this);
          return defaultAbortReason();
        },
      });
    } catch (e) {}
  }

  // 3. AbortSignal.prototype.throwIfAborted（Chromium < 100）
  if (
    typeof g.AbortSignal === 'function' &&
    g.AbortSignal.prototype &&
    typeof g.AbortSignal.prototype.throwIfAborted !== 'function'
  ) {
    Object.defineProperty(g.AbortSignal.prototype, 'throwIfAborted', {
      configurable: true,
      writable: true,
      enumerable: false,
      value: function throwIfAborted() {
        if (this && this.aborted) {
          throw readSignalReason(this);
        }
      },
    });
  }

  // 4. AbortSignal.abort（Chromium < 93）
  if (
    typeof g.AbortSignal === 'function' &&
    typeof g.AbortController === 'function' &&
    typeof g.AbortSignal.abort !== 'function'
  ) {
    g.AbortSignal.abort = function abort(reason) {
      var ctrl = new g.AbortController();
      ctrl.abort(arguments.length > 0 && reason !== undefined ? reason : defaultAbortReason());
      return ctrl.signal;
    };
  }

  // 5. AbortSignal.timeout（Chromium < 103）
  if (
    typeof g.AbortSignal === 'function' &&
    typeof g.AbortController === 'function' &&
    typeof g.AbortSignal.timeout !== 'function'
  ) {
    g.AbortSignal.timeout = function timeout(ms) {
      var delay = Number(ms);
      if (isNaN(delay) || delay < 0 || !isFinite(delay)) {
        throw new TypeError("Failed to execute 'timeout' on 'AbortSignal': invalid timeout.");
      }
      var ctrl = new g.AbortController();
      setTimeout(function () {
        ctrl.abort(createDomError('TimeoutError', 'The operation timed out.'));
      }, delay);
      return ctrl.signal;
    };
  }

  // 6. AbortSignal.any（Chromium < 116，DSH 连接层 pumpEvents 与流控核心原语）：
  // 严格按 WebIDL 校验可迭代与成员类型、优先返回已中止信号并透传首个 reason、
  // 首次中止时立即清理全部源信号监听器防重连泄漏。
  if (
    typeof g.AbortSignal === 'function' &&
    typeof g.AbortController === 'function' &&
    typeof g.AbortSignal.any !== 'function'
  ) {
    g.AbortSignal.any = function any(signals) {
      if (
        signals == null ||
        typeof Symbol !== 'function' ||
        typeof signals[Symbol.iterator] !== 'function'
      ) {
        throw new TypeError("Failed to execute 'any' on 'AbortSignal': parameter 1 is not iterable.");
      }
      var list = Array.from(signals);
      var firstAborted = null;
      var seen = [];
      for (var i = 0; i < list.length; i++) {
        var sig = list[i];
        if (
          !sig ||
          typeof sig !== 'object' ||
          !('aborted' in sig) ||
          typeof sig.addEventListener !== 'function'
        ) {
          throw new TypeError(
            "Failed to execute 'any' on 'AbortSignal': member is not an AbortSignal.",
          );
        }
        if (sig.aborted && firstAborted === null) {
          firstAborted = sig;
        }
        if (seen.indexOf(sig) === -1) {
          seen.push(sig);
        }
      }
      var ctrl = new g.AbortController();
      if (firstAborted !== null) {
        ctrl.abort(readSignalReason(firstAborted));
        return ctrl.signal;
      }
      if (seen.length === 0) {
        return ctrl.signal;
      }
      var bindings = [];
      var cleanup = function () {
        for (var k = 0; k < bindings.length; k++) {
          try {
            bindings[k].s.removeEventListener('abort', bindings[k].fn);
          } catch (e) {}
        }
        bindings.length = 0;
      };
      for (var j = 0; j < seen.length; j++) {
        (function (src) {
          var onAbort = function () {
            cleanup();
            if (!ctrl.signal.aborted) {
              ctrl.abort(readSignalReason(src));
            }
          };
          bindings.push({ s: src, fn: onAbort });
          src.addEventListener('abort', onAbort, { once: true });
        })(seen[j]);
      }
      return ctrl.signal;
    };
  }

  // 7. 纯 HTTP 局域网 crypto.randomUUID（RFC 9562 v4，基于全来源可用的 crypto.getRandomValues）
  if (
    g.crypto &&
    typeof g.crypto.getRandomValues === 'function' &&
    typeof g.crypto.randomUUID !== 'function'
  ) {
    var uuidFallback = function randomUUID() {
      var bytes = new Uint8Array(16);
      g.crypto.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      var hex = '';
      for (var i = 0; i < 16; i++) {
        hex += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
      }
      return (
        hex.slice(0, 8) +
        '-' +
        hex.slice(8, 12) +
        '-' +
        hex.slice(12, 16) +
        '-' +
        hex.slice(16, 20) +
        '-' +
        hex.slice(20)
      );
    };
    try {
      Object.defineProperty(g.crypto, 'randomUUID', {
        value: uuidFallback,
        configurable: true,
        writable: true,
      });
    } catch (e) {
      try {
        if (typeof g.Crypto === 'function' && g.Crypto.prototype) {
          Object.defineProperty(g.Crypto.prototype, 'randomUUID', {
            value: uuidFallback,
            configurable: true,
            writable: true,
          });
        }
      } catch (e2) {}
    }
  }

  // 8. 主线程 Blob Module Worker 垫片透传（解决低内核下 pdf.js 内联 Worker 缺 toHex/getOrInsert/Promise.try）
  if (
    typeof g.window !== 'undefined' &&
    g.window === g &&
    typeof g.Worker === 'function' &&
    !g.Worker.__dshCompatWrapped &&
    typeof g.Blob === 'function' &&
    g.URL &&
    typeof g.URL.createObjectURL === 'function'
  ) {
    var compatUrl = typeof g.__DSH_COMPAT_URL__ === 'string' ? g.__DSH_COMPAT_URL__ : '';
    if (!compatUrl && typeof document !== 'undefined' && document.currentScript && document.currentScript.src) {
      compatUrl = document.currentScript.src;
    }
    if (compatUrl) {
      var OrigWorker = g.Worker;
      var WrappedWorker = function Worker(scriptURL, options) {
        var urlStr = typeof scriptURL === 'string' ? scriptURL : scriptURL && scriptURL.href ? String(scriptURL.href) : '';
        if (
          urlStr &&
          urlStr.indexOf('blob:') === 0 &&
          options &&
          options.type === 'module'
        ) {
          var bootstrap =
            'import ' + JSON.stringify(compatUrl) + ';\nimport ' + JSON.stringify(urlStr) + ';\n';
          var wrapperBlob = new g.Blob([bootstrap], { type: 'text/javascript' });
          var wrapperUrl = g.URL.createObjectURL(wrapperBlob);
          var instance = new OrigWorker(wrapperUrl, options);
          if (typeof instance.terminate === 'function') {
            var origTerminate = instance.terminate.bind(instance);
            instance.terminate = function () {
              try {
                if (typeof g.URL.revokeObjectURL === 'function') {
                  g.URL.revokeObjectURL(wrapperUrl);
                }
              } catch (e) {}
              return origTerminate();
            };
          }
          return instance;
        }
        return arguments.length >= 2 ? new OrigWorker(scriptURL, options) : new OrigWorker(scriptURL);
      };
      WrappedWorker.prototype = OrigWorker.prototype;
      try {
        Object.defineProperty(WrappedWorker, '__dshCompatWrapped', {
          value: true,
          configurable: false,
          enumerable: false,
          writable: false,
        });
      } catch (e) {
        WrappedWorker.__dshCompatWrapped = true;
      }
      try {
        g.Worker = WrappedWorker;
      } catch (e) {}
    }
  }

  // 9. 纯 HTTP（非 localhost）麦克风权限友好中文引导垫片：
  // 防止员工在纯 HTTP 内网点击对话框原生麦克风按钮时静默失败或弹出英文 TypeError。
  try {
    var loc = g.location;
    var proto = loc && loc.protocol ? String(loc.protocol).toLowerCase() : '';
    var host = loc && loc.hostname ? String(loc.hostname).toLowerCase() : '';
    var isLocal = host === 'localhost' || host === '127.0.0.1' || host === '::1' || host === '[::1]';
    if (
      !g.__DSH_HTTP_MIC_SHIM_INSTALLED__ &&
      proto === 'http:' &&
      !isLocal &&
      typeof g.navigator === 'object' &&
      g.navigator &&
      (!g.navigator.mediaDevices || typeof g.navigator.mediaDevices.getUserMedia !== 'function')
    ) {
      g.__DSH_HTTP_MIC_SHIM_INSTALLED__ = true;
      var httpMicTip =
        '当前为 HTTP 访问，浏览器限制网页直接调用麦克风。请改用 HTTPS 并安装平台根证书，或使用「会议纪要 → 上传音频文件」，临时调试也可在 Chrome/Edge 地址栏访问 chrome://flags/#unsafely-treat-insecure-origin-as-secure 添加本平台地址。';
      var micTipTimer = 0;
      var showHttpMicTip = function () {
        if (typeof document === 'undefined' || !document.body) return;
        var el = document.getElementById('dsh-http-mic-tip');
        if (!el) {
          el = document.createElement('div');
          el.id = 'dsh-http-mic-tip';
          el.setAttribute('role', 'alert');
          el.style.cssText =
            'position:fixed;bottom:24px;left:50%;transform:translateX(-50%);z-index:2147483000;max-width:560px;width:calc(100vw - 32px);display:flex;align-items:flex-start;gap:12px;padding:12px 16px;border-radius:var(--q-r-md,8px);background:var(--q-warning-subtle, #fef3c7);color:var(--q-warning, #b45309);border:1px solid var(--q-line-strong, #d97706);box-shadow:var(--q-shadow-pop, 0 8px 24px rgba(15,23,42,0.16));font:13px/1.6 var(--q-font, sans-serif);box-sizing:border-box;';
          var tx = document.createElement('span');
          tx.style.cssText = 'flex:1;min-width:0;word-break:break-word;';
          tx.textContent = httpMicTip;
          var cb = document.createElement('button');
          cb.type = 'button';
          cb.textContent = '关闭';
          cb.style.cssText =
            'flex-shrink:0;height:26px;padding:0 10px;border:1px solid var(--q-line-strong, #cbd5e1);border-radius:var(--q-r-sm,6px);background:var(--q-surface-0, #ffffff);color:var(--q-text-1, #1e293b);font:12px/1 var(--q-font, sans-serif);cursor:pointer;';
          cb.onclick = function () {
            if (el.parentNode) el.parentNode.removeChild(el);
          };
          el.appendChild(tx);
          el.appendChild(cb);
          document.body.appendChild(el);
        }
        if (micTipTimer) clearTimeout(micTipTimer);
        micTipTimer = setTimeout(function () {
          if (el && el.parentNode) el.parentNode.removeChild(el);
        }, 12000);
      };
      g.__DSH_SHOW_HTTP_MIC_TIP__ = showHttpMicTip;
      var getUserMediaShim = function getUserMedia() {
        showHttpMicTip();
        var err = createDomError('NotAllowedError', httpMicTip);
        return Promise.reject(err);
      };
      var enumerateDevicesShim = function enumerateDevices() {
        return Promise.resolve([]);
      };
      var noopListener = function () {};
      if (!g.navigator.mediaDevices) {
        var mdShim = {
          getUserMedia: getUserMediaShim,
          enumerateDevices: enumerateDevicesShim,
          addEventListener: noopListener,
          removeEventListener: noopListener,
          __dshHttpMicShim: true,
        };
        try {
          Object.defineProperty(g.navigator, 'mediaDevices', {
            value: mdShim,
            configurable: true,
            writable: true,
          });
        } catch (e) {
          try {
            if (typeof g.Navigator === 'function' && g.Navigator.prototype) {
              Object.defineProperty(g.Navigator.prototype, 'mediaDevices', {
                value: mdShim,
                configurable: true,
                writable: true,
              });
            }
          } catch (e2) {}
        }
      } else {
        try {
          Object.defineProperty(g.navigator.mediaDevices, 'getUserMedia', {
            value: getUserMediaShim,
            configurable: true,
            writable: true,
          });
        } catch (e) {
          try {
            g.navigator.mediaDevices.getUserMedia = getUserMediaShim;
          } catch (e2) {}
        }
        if (typeof g.navigator.mediaDevices.enumerateDevices !== 'function') {
          try {
            Object.defineProperty(g.navigator.mediaDevices, 'enumerateDevices', {
              value: enumerateDevicesShim,
              configurable: true,
              writable: true,
            });
          } catch (e) {
            try {
              g.navigator.mediaDevices.enumerateDevices = enumerateDevicesShim;
            } catch (e2) {}
          }
        }
        if (typeof g.navigator.mediaDevices.addEventListener !== 'function') {
          try {
            g.navigator.mediaDevices.addEventListener = noopListener;
          } catch (e) {}
        }
        if (typeof g.navigator.mediaDevices.removeEventListener !== 'function') {
          try {
            g.navigator.mediaDevices.removeEventListener = noopListener;
          } catch (e) {}
        }
      }
    }
  } catch (e) {}

  // 10. 纯 HTTP 局域网 navigator.clipboard.writeText 兜底（隐藏 textarea + execCommand('copy')）
  try {
    var clipLoc = g.location;
    var clipProto = clipLoc && clipLoc.protocol ? String(clipLoc.protocol).toLowerCase() : '';
    if (!clipProto && clipLoc && clipLoc.href && String(clipLoc.href).toLowerCase().indexOf('http://') === 0) {
      clipProto = 'http:';
    }
    if (
      !g.__DSH_HTTP_CLIPBOARD_SHIM_INSTALLED__ &&
      typeof g.navigator === 'object' &&
      g.navigator &&
      typeof document !== 'undefined' &&
      (clipProto === 'http:' ||
        !g.navigator.clipboard ||
        typeof g.navigator.clipboard.writeText !== 'function' ||
        g.isSecureContext === false)
    ) {
      var origWriteText =
        g.navigator.clipboard && typeof g.navigator.clipboard.writeText === 'function'
          ? g.navigator.clipboard.writeText.bind(g.navigator.clipboard)
          : null;
      if (!(clipProto === 'http:' && g.isSecureContext === true && origWriteText)) {
        g.__DSH_HTTP_CLIPBOARD_SHIM_INSTALLED__ = true;
        var writeTextFallback = function writeText(text) {
          return new Promise(function (resolve, reject) {
            try {
              var ta = document.createElement('textarea');
              ta.value = String(text == null ? '' : text);
              ta.setAttribute('readonly', '');
              ta.style.cssText =
                'position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;pointer-events:none;';
              var prev = document.activeElement;
              var host =
                (prev && prev.closest && prev.closest('[role="dialog"]')) ||
                document.body ||
                document.documentElement;
              host.appendChild(ta);
              try {
                ta.focus({ preventScroll: true });
              } catch (e) {
                ta.focus();
              }
              ta.select();
              try {
                ta.setSelectionRange(0, ta.value.length);
              } catch (e) {}
              var copied = false;
              try {
                copied = document.execCommand('copy');
              } catch (e) {
                copied = false;
              }
              if (ta.parentNode) ta.parentNode.removeChild(ta);
              try {
                if (prev && typeof prev.focus === 'function') prev.focus();
              } catch (e) {}
              if (copied) resolve();
              else reject(new Error('Clipboard copy failed'));
            } catch (err) {
              reject(err);
            }
          });
        };
        if (!g.navigator.clipboard) {
          var clipShim = { writeText: writeTextFallback, __dshHttpClipboardShim: true };
          try {
            Object.defineProperty(g.navigator, 'clipboard', {
              value: clipShim,
              configurable: true,
              writable: true,
            });
          } catch (e) {
            try {
              if (typeof g.Navigator === 'function' && g.Navigator.prototype) {
                Object.defineProperty(g.Navigator.prototype, 'clipboard', {
                  value: clipShim,
                  configurable: true,
                  writable: true,
                });
              }
            } catch (e2) {}
          }
        } else {
          try {
            Object.defineProperty(g.navigator.clipboard, 'writeText', {
              value: writeTextFallback,
              configurable: true,
              writable: true,
            });
          } catch (e) {
            try {
              g.navigator.clipboard.writeText = writeTextFallback;
            } catch (e2) {}
          }
        }
      }
    }
  } catch (e) {}
})();
