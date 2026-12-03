// dsh-web-compat: 企业内网旧内核 Chromium（如国网安全浏览器 / 奇安信浏览器 / 麒麟 Chromium）零侵入兼容宿主插件。
// 1. 经 webServer.register 暴露同源离线兼容包 GET /dsh-compat/polyfill.js（预压缩 gzip + ETag + 不可变强缓存）；
// 2. 经 webserver/index-inject 在 <head> 首位仅注入 ~600B 能力探测脚本：
//    - 现代浏览器（能力齐全）零额外请求直通；
//    - 纯 HTTP 局域网立即内联兜底 crypto.randomUUID，不触发完整兼容包下载；
//    - 旧内核命中任一缺失 API（如 AbortSignal.any / Promise.withResolvers / Iterator / toHex 等）时，
//      在 <script type="module"> 与 READY_MARKUP 执行前同步阻塞加载 /user/<name>/dsh-compat/polyfill.js?v=<hash>，
//      并暴露 window.__DSH_COMPAT_URL__ 供 Univer Viewer iframe 与 PDF Blob Worker 复用同一缓存包。
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import { fileURLToPath } from 'node:url';

export const name = 'dsh-web-compat';
// headless 没有 webServer/index-inject；可选注入使本插件仅在 web profile 生效
export const inject = { webServer: { required: false } };

export const COMPAT_ROUTE = '/dsh-compat/polyfill.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export function loadCompatBundleBytes() {
  const candidates = [
    process.env.DSH_COMPAT_BUNDLE_PATH || '',
    path.join(__dirname, 'dsh-web-compat-bundle.js'),
    '/opt/dsh-web/dsh-web-compat-bundle.js',
    path.join(__dirname, 'dsh-web-compat-dom.js'),
  ].filter(Boolean);
  for (const filePath of candidates) {
    try {
      const buf = fs.readFileSync(filePath);
      if (buf.length > 0) {
        return { buffer: buf, sourcePath: filePath };
      }
    } catch {
      // try next candidate
    }
  }
  throw new Error('[dsh-web-compat] 未找到兼容包 dsh-web-compat-bundle.js 或 dsh-web-compat-dom.js');
}

export function buildCompatLoaderScript(bundleHash) {
  const ver = String(bundleHash || 'dev').replace(/[^a-zA-Z0-9_-]/g, '');
  // 严禁出现 </script 字面量（dsh-host-webserver injections.ts 契约要求），纯 ES5 语法确保老内核无解析报错
  return `(function(){'use strict';var g=typeof globalThis!=='undefined'?globalThis:window;if(g.crypto&&typeof g.crypto.getRandomValues==='function'&&typeof g.crypto.randomUUID!=='function'){var u=function(){var b=new Uint8Array(16);g.crypto.getRandomValues(b);b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;var h='';for(var i=0;i<16;i++){h+=(b[i]<16?'0':'')+b[i].toString(16);}return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);};try{Object.defineProperty(g.crypto,'randomUUID',{value:u,configurable:true,writable:true});}catch(e){}}var m=location.pathname.match(/^(\\/user\\/[^/]+)(?:\\/|$)/);var rel=(m?m[1]:'')+'${COMPAT_ROUTE}?v=${ver}';try{g.__DSH_COMPAT_URL__=new URL(rel,location.href).href;}catch(e){g.__DSH_COMPAT_URL__=rel;}var need=typeof Promise!=='function'||typeof Promise.withResolvers!=='function'||typeof Promise.try!=='function'||typeof AbortSignal!=='function'||typeof AbortSignal.any!=='function'||typeof AbortSignal.timeout!=='function'||!AbortSignal.prototype||typeof AbortSignal.prototype.throwIfAborted!=='function'||!('reason' in AbortSignal.prototype)||typeof Object.hasOwn!=='function'||typeof URL!=='function'||typeof URL.canParse!=='function'||typeof structuredClone!=='function'||typeof Iterator!=='function'||!Iterator.prototype||typeof Array.prototype.at!=='function'||typeof Array.prototype.findLast!=='function'||typeof Array.prototype.toSorted!=='function'||typeof Symbol!=='function'||!('dispose' in Symbol)||typeof Uint8Array!=='function'||!Uint8Array.prototype||typeof Uint8Array.prototype.toHex!=='function'||typeof Map!=='function'||!Map.prototype||typeof Map.prototype.getOrInsertComputed!=='function';if(need){g.__DSH_COMPAT_ACTIVE__=true;document.write('<script src="'+rel+'"><'+'/script>');}})();`;
}

export function apply(ctx) {
  const { buffer: rawBuffer } = loadCompatBundleBytes();
  const bundleHash = crypto.createHash('sha256').update(rawBuffer).digest('hex').slice(0, 16);
  const etag = `"${bundleHash}"`;
  const gzipBuffer = zlib.gzipSync(rawBuffer, { level: 6 });
  const loaderScript = buildCompatLoaderScript(bundleHash);

  const registerRoute = (scope) => {
    const webServer = scope && scope.webServer;
    if (!webServer || typeof webServer.register !== 'function') return;
    scope.effect(
      () =>
        webServer.register({
          kind: 'exact',
          path: COMPAT_ROUTE,
          handler: (req, res) => {
            const method = (req.method || 'GET').toUpperCase();
            if (method !== 'GET' && method !== 'HEAD') {
              res.writeHead(405, { Allow: 'GET, HEAD' });
              res.end();
              return;
            }
            const url = new URL(req.url || COMPAT_ROUTE, 'http://127.0.0.1');
            const versioned = url.searchParams.get('v') === bundleHash;
            const cacheControl = versioned
              ? 'public, max-age=31536000, immutable'
              : 'public, max-age=3600';

            const inm = req.headers && req.headers['if-none-match'];
            if (typeof inm === 'string' && inm.indexOf(etag) !== -1) {
              res.writeHead(304, {
                ETag: etag,
                'Cache-Control': cacheControl,
                Vary: 'Accept-Encoding',
              });
              res.end();
              return;
            }

            const acceptEncoding = String((req.headers && req.headers['accept-encoding']) || '');
            const useGzip = /\bgzip\b/i.test(acceptEncoding);
            const payload = useGzip ? gzipBuffer : rawBuffer;
            const headers = {
              'Content-Type': 'application/javascript; charset=utf-8',
              'Content-Length': String(payload.length),
              ETag: etag,
              'Cache-Control': cacheControl,
              Vary: 'Accept-Encoding',
              'X-Content-Type-Options': 'nosniff',
            };
            if (useGzip) {
              headers['Content-Encoding'] = 'gzip';
            }
            res.writeHead(200, headers);
            res.end(method === 'HEAD' ? undefined : payload);
          },
        }),
      `dsh-web-compat: ${COMPAT_ROUTE} static bundle`,
    );
  };

  if (ctx.webServer) {
    registerRoute(ctx);
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['webServer'], (scope) => {
      registerRoute(scope);
    });
  }

  if (typeof ctx.on === 'function') {
    ctx.on('webserver/index-inject', (table) => {
      // unshift 确保能力探测与同步垫片加载位于 <head> 首位，早于所有其他脚本、ES Module 与 READY_MARKUP
      table.unshift({
        kind: 'script',
        placement: 'head',
        text: loaderScript,
      });
    });
  }
}
