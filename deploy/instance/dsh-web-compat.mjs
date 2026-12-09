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

const HTTP_MIC_DIAG_TIP =
  '当前为 HTTP 访问，浏览器限制网页直接调用麦克风。请改用 HTTPS 并安装平台根证书，或使用「会议纪要 → 上传音频文件」，临时调试也可在 Chrome/Edge 地址栏访问 chrome://flags/#unsafely-treat-insecure-origin-as-secure 添加本平台地址。';

function buildHttpMicShimSnippet() {
  const tipJson = JSON.stringify(HTTP_MIC_DIAG_TIP);
  return (
    `try{var lp=g.location&&g.location.protocol?String(g.location.protocol).toLowerCase():'';` +
    `var lh=g.location&&g.location.hostname?String(g.location.hostname).toLowerCase():'';` +
    `var il=lh==='localhost'||lh==='127.0.0.1'||lh==='::1'||lh==='[::1]';` +
    `if(!g.__DSH_HTTP_MIC_SHIM_INSTALLED__&&lp==='http:'&&!il&&typeof g.navigator==='object'&&g.navigator&&(!g.navigator.mediaDevices||typeof g.navigator.mediaDevices.getUserMedia!=='function')){` +
    `g.__DSH_HTTP_MIC_SHIM_INSTALLED__=true;` +
    `var mt=${tipJson};var mtTimer=0;` +
    `var showTip=function(){if(typeof document==='undefined'||!document.body)return;` +
    `var el=document.getElementById('dsh-http-mic-tip');` +
    `if(!el){el=document.createElement('div');el.id='dsh-http-mic-tip';el.setAttribute('role','alert');` +
    `el.style.cssText='position:fixed;bottom:24px;left:50%;transform:translateX(-50%);z-index:2147483000;max-width:560px;width:calc(100vw - 32px);display:flex;align-items:flex-start;gap:12px;padding:12px 16px;border-radius:var(--q-r-md,8px);background:var(--q-warning-subtle, #fef3c7);color:var(--q-warning, #b45309);border:1px solid var(--q-line-strong, #d97706);box-shadow:var(--q-shadow-pop, 0 8px 24px rgba(15,23,42,0.16));font:13px/1.6 var(--q-font, sans-serif);box-sizing:border-box;';` +
    `var tx=document.createElement('span');tx.style.cssText='flex:1;min-width:0;word-break:break-word;';tx.textContent=mt;` +
    `var cb=document.createElement('button');cb.type='button';cb.textContent='关闭';` +
    `cb.style.cssText='flex-shrink:0;height:26px;padding:0 10px;border:1px solid var(--q-line-strong, #cbd5e1);border-radius:var(--q-r-sm,6px);background:var(--q-surface-0, #ffffff);color:var(--q-text-1, #1e293b);font:12px/1 var(--q-font, sans-serif);cursor:pointer;';` +
    `cb.onclick=function(){if(el.parentNode)el.parentNode.removeChild(el);};` +
    `el.appendChild(tx);el.appendChild(cb);document.body.appendChild(el);}` +
    `if(mtTimer)clearTimeout(mtTimer);mtTimer=setTimeout(function(){if(el&&el.parentNode)el.parentNode.removeChild(el);},12000);};` +
    `g.__DSH_SHOW_HTTP_MIC_TIP__=showTip;` +
    `var gum=function getUserMedia(){showTip();var err;try{err=typeof g.DOMException==='function'?new g.DOMException(mt,'NotAllowedError'):new Error(mt);}catch(e){err=new Error(mt);}if(!err.name||err.name==='Error')err.name='NotAllowedError';return Promise.reject(err);};` +
    `var ed=function enumerateDevices(){return Promise.resolve([]);};var noop=function(){};` +
    `if(!g.navigator.mediaDevices){var md={getUserMedia:gum,enumerateDevices:ed,addEventListener:noop,removeEventListener:noop,__dshHttpMicShim:true};try{Object.defineProperty(g.navigator,'mediaDevices',{value:md,configurable:true,writable:true});}catch(e){try{if(typeof g.Navigator==='function'&&g.Navigator.prototype){Object.defineProperty(g.Navigator.prototype,'mediaDevices',{value:md,configurable:true,writable:true});}}catch(e2){}}}` +
    `else{try{Object.defineProperty(g.navigator.mediaDevices,'getUserMedia',{value:gum,configurable:true,writable:true});}catch(e){try{g.navigator.mediaDevices.getUserMedia=gum;}catch(e2){}}` +
    `if(typeof g.navigator.mediaDevices.enumerateDevices!=='function'){try{Object.defineProperty(g.navigator.mediaDevices,'enumerateDevices',{value:ed,configurable:true,writable:true});}catch(e){try{g.navigator.mediaDevices.enumerateDevices=ed;}catch(e2){}}}` +
    `if(typeof g.navigator.mediaDevices.addEventListener!=='function'){try{g.navigator.mediaDevices.addEventListener=noop;}catch(e){}}` +
    `if(typeof g.navigator.mediaDevices.removeEventListener!=='function'){try{g.navigator.mediaDevices.removeEventListener=noop;}catch(e){}}}` +
    `}}catch(e){}`
  );
}

function buildHttpClipboardShimSnippet() {
  return (
    `try{var clp=g.location&&g.location.protocol?String(g.location.protocol).toLowerCase():'';` +
    `if(!clp&&g.location&&g.location.href&&String(g.location.href).toLowerCase().indexOf('http://')===0)clp='http:';` +
    `if(!g.__DSH_HTTP_CLIPBOARD_SHIM_INSTALLED__&&typeof g.navigator==='object'&&g.navigator&&typeof document!=='undefined'&&(clp==='http:'||!g.navigator.clipboard||typeof g.navigator.clipboard.writeText!=='function'||g.isSecureContext===false)){` +
    `var origWt=g.navigator.clipboard&&typeof g.navigator.clipboard.writeText==='function'?g.navigator.clipboard.writeText.bind(g.navigator.clipboard):null;` +
    `if(!(clp==='http:'&&g.isSecureContext===true&&origWt)){` +
    `g.__DSH_HTTP_CLIPBOARD_SHIM_INSTALLED__=true;` +
    `var wt=function writeText(text){return new Promise(function(res,rej){try{var ta=document.createElement('textarea');ta.value=String(text==null?'':text);ta.setAttribute('readonly','');ta.style.cssText='position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;pointer-events:none;';var prev=document.activeElement;var host=(prev&&prev.closest&&prev.closest('[role="dialog"]'))||document.body||document.documentElement;host.appendChild(ta);try{ta.focus({preventScroll:true});}catch(e){ta.focus();}ta.select();try{ta.setSelectionRange(0,ta.value.length);}catch(e){}var ok=false;try{ok=document.execCommand('copy');}catch(e){ok=false;}if(ta.parentNode)ta.parentNode.removeChild(ta);try{if(prev&&typeof prev.focus==='function')prev.focus();}catch(e){}if(ok)res();else rej(new Error('Clipboard copy failed'));}catch(err){rej(err);}});};` +
    `if(!g.navigator.clipboard){var co={writeText:wt,__dshHttpClipboardShim:true};try{Object.defineProperty(g.navigator,'clipboard',{value:co,configurable:true,writable:true});}catch(e){try{if(typeof g.Navigator==='function'&&g.Navigator.prototype){Object.defineProperty(g.Navigator.prototype,'clipboard',{value:co,configurable:true,writable:true});}}catch(e2){}}}` +
    `else{try{Object.defineProperty(g.navigator.clipboard,'writeText',{value:wt,configurable:true,writable:true});}catch(e){try{g.navigator.clipboard.writeText=wt;}catch(e2){}}}` +
    `}}}catch(e){}`
  );
}

export function buildCompatLoaderScript(bundleHash) {
  const ver = String(bundleHash || 'dev').replace(/[^a-zA-Z0-9_-]/g, '');
  const httpMicShim = buildHttpMicShimSnippet();
  const httpClipboardShim = buildHttpClipboardShimSnippet();
  // 严禁出现 </script 字面量（dsh-host-webserver injections.ts 契约要求），纯 ES5 语法确保老内核无解析报错
  return `(function(){'use strict';var g=typeof globalThis!=='undefined'?globalThis:window;if(g.crypto&&typeof g.crypto.getRandomValues==='function'&&typeof g.crypto.randomUUID!=='function'){var u=function(){var b=new Uint8Array(16);g.crypto.getRandomValues(b);b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;var h='';for(var i=0;i<16;i++){h+=(b[i]<16?'0':'')+b[i].toString(16);}return h.slice(0,8)+'-'+h.slice(8,12)+'-'+h.slice(12,16)+'-'+h.slice(16,20)+'-'+h.slice(20);};try{Object.defineProperty(g.crypto,'randomUUID',{value:u,configurable:true,writable:true});}catch(e){}}${httpMicShim}${httpClipboardShim}var m=location.pathname.match(/^(\\/user\\/[^/]+)(?:\\/|$)/);var rel=(m?m[1]:'')+'${COMPAT_ROUTE}?v=${ver}';try{g.__DSH_COMPAT_URL__=new URL(rel,location.href).href;}catch(e){g.__DSH_COMPAT_URL__=rel;}var need=typeof Promise!=='function'||typeof Promise.withResolvers!=='function'||typeof Promise.try!=='function'||typeof AbortSignal!=='function'||typeof AbortSignal.any!=='function'||typeof AbortSignal.timeout!=='function'||!AbortSignal.prototype||typeof AbortSignal.prototype.throwIfAborted!=='function'||!('reason' in AbortSignal.prototype)||typeof Object.hasOwn!=='function'||typeof URL!=='function'||typeof URL.canParse!=='function'||typeof structuredClone!=='function'||typeof Iterator!=='function'||!Iterator.prototype||typeof Array.prototype.at!=='function'||typeof Array.prototype.findLast!=='function'||typeof Array.prototype.toSorted!=='function'||typeof Symbol!=='function'||!('dispose' in Symbol)||typeof Uint8Array!=='function'||!Uint8Array.prototype||typeof Uint8Array.prototype.toHex!=='function'||typeof Map!=='function'||!Map.prototype||typeof Map.prototype.getOrInsertComputed!=='function';if(need){g.__DSH_COMPAT_ACTIVE__=true;document.write('<script src="'+rel+'"><'+'/script>');}})();`;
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
