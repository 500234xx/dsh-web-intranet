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
})();
