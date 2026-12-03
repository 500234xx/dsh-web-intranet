#!/usr/bin/env node
// 构建期离线浏览器兼容包生成器：
// 1. 使用官方 core-js-builder 按 targets: { chrome: "88" } 编译 core-js/actual + Symbol.dispose，
//    获得经 Test262 验证的 ES2022–ES2026、URL.canParse 与 structuredClone 标准垫片；
// 2. 拼接 dsh-web-compat-dom.js（AbortSignal.any/timeout/abort/throwIfAborted/reason、
//    纯 HTTP crypto.randomUUID 与 Blob Module Worker 透传）；
// 3. 在严格模式 Node VM 沙箱内抹除全部 Chrome 88+ 新增 API 并实测验证产物完整可用。
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outPath = process.argv[2] || '/opt/dsh-web/dsh-web-compat-bundle.js';
const domShimPath = path.join(__dirname, 'dsh-web-compat-dom.js');

function loadCoreJsBuilder() {
  const candidates = [];
  if (process.env.CORE_JS_BUILDER_DIR) {
    candidates.push(path.join(process.env.CORE_JS_BUILDER_DIR, 'package.json'));
  }
  candidates.push('/tmp/dsh-compat-build/package.json');
  candidates.push(path.join(__dirname, 'package.json'));
  for (const pkgJson of candidates) {
    try {
      const req = createRequire(pkgJson);
      return req('core-js-builder');
    } catch {
      // try next candidate
    }
  }
  const req = createRequire(import.meta.url);
  return req('core-js-builder');
}

function selfVerifyBundle(bundleCode) {
  const sandbox = vm.createContext({
    console,
    setTimeout,
    clearTimeout,
    URL,
    URLSearchParams,
    DOMException,
    AbortController,
    AbortSignal,
    TextEncoder,
    TextDecoder,
    crypto: {
      getRandomValues: (arr) => globalThis.crypto.getRandomValues(arr),
    },
  });
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;

  // 模拟老内核 Chromium（抹除 Chrome 88+ 新增的 ES 与 AbortSignal API）
  vm.runInContext(
    `
    delete Promise.withResolvers;
    delete Promise.try;
    delete Object.hasOwn;
    delete Object.groupBy;
    delete Map.groupBy;
    delete globalThis.Iterator;
    delete globalThis.structuredClone;
    delete URL.canParse;
    delete Array.prototype.at;
    delete Array.prototype.findLast;
    delete Array.prototype.findLastIndex;
    delete Array.prototype.toSorted;
    delete Array.prototype.toReversed;
    delete Array.prototype.toSpliced;
    delete Array.prototype.with;
    delete Uint8Array.prototype.toHex;
    delete Map.prototype.getOrInsertComputed;
    delete Math.sumPrecise;
    delete RegExp.escape;
    delete Error.isError;
    delete AbortSignal.any;
    delete AbortSignal.timeout;
    delete AbortSignal.abort;
    delete AbortSignal.prototype.throwIfAborted;
    `,
    sandbox,
  );

  // 以严格模式 + this === undefined 执行（对齐 Blob Module Worker `import` 语义）
  vm.runInContext(`"use strict";\n(function(){\n${bundleCode}\n}).call(undefined);`, sandbox);

  const ok = vm.runInContext(
    `
    (function () {
      var checks = {
        withResolvers: typeof Promise.withResolvers === 'function',
        promiseTry: typeof Promise.try === 'function',
        hasOwn: typeof Object.hasOwn === 'function',
        groupBy: typeof Object.groupBy === 'function',
        iterator: typeof Iterator === 'function' && Iterator.prototype === Object.getPrototypeOf(Object.getPrototypeOf([][Symbol.iterator]())),
        structuredClone: typeof structuredClone === 'function' && structuredClone({ a: [1, 2] }).a[1] === 2,
        canParse: typeof URL.canParse === 'function' && URL.canParse('http://10.0.0.1:8000/') && !URL.canParse(':::'),
        arrAt: typeof Array.prototype.at === 'function' && [10, 20].at(-1) === 20,
        findLast: typeof Array.prototype.findLast === 'function' && [1, 2, 3].findLast(function (x) { return x < 3; }) === 2,
        toSorted: typeof Array.prototype.toSorted === 'function' && [3, 1, 2].toSorted().join(',') === '1,2,3',
        toHex: typeof Uint8Array.prototype.toHex === 'function' && new Uint8Array([0xde, 0xad]).toHex() === 'dead',
        getOrInsertComputed: typeof Map.prototype.getOrInsertComputed === 'function' && new Map().getOrInsertComputed('k', function () { return 7; }) === 7,
        sumPrecise: typeof Math.sumPrecise === 'function',
        regexpEscape: typeof RegExp.escape === 'function',
        isError: typeof Error.isError === 'function' && Error.isError(new Error('x')),
        setUnion: typeof Set.prototype.union === 'function',
        symbolDispose: typeof Symbol.dispose === 'symbol',
        abortAny: typeof AbortSignal.any === 'function',
        abortTimeout: typeof AbortSignal.timeout === 'function',
        abortStatic: typeof AbortSignal.abort === 'function',
        throwIfAborted: typeof AbortSignal.prototype.throwIfAborted === 'function',
        randomUUID: typeof crypto.randomUUID === 'function' && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(crypto.randomUUID()),
      };
      // 验证 AbortSignal.any 正常透传 reason
      var c1 = new AbortController();
      var c2 = new AbortController();
      var combined = AbortSignal.any([c1.signal, c2.signal]);
      var sentinel = new Error('boom');
      c2.abort(sentinel);
      checks.abortAnyReason = combined.aborted === true && combined.reason === sentinel;
      return checks;
    })()
    `,
    sandbox,
  );

  const failed = Object.entries(ok)
    .filter(([, pass]) => !pass)
    .map(([k]) => k);
  if (failed.length > 0) {
    throw new Error(`[dsh-web-compat] 自检失败，未通过项: ${failed.join(', ')}`);
  }
}

async function main() {
  const builder = loadCoreJsBuilder();
  const coreJsCode = await builder({
    modules: ['core-js/actual', 'esnext.symbol.dispose', 'esnext.symbol.async-dispose'],
    targets: { chrome: '88' },
    format: 'bundle',
  });
  const domShimCode = fs.readFileSync(domShimPath, 'utf8');
  const combined = `/* dsh-web-compat offline bundle: core-js/actual (chrome>=88) + WHATWG AbortSignal & HTTP UUID */\n${coreJsCode}\n;\n${domShimCode}\n`;

  selfVerifyBundle(combined);

  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  const tmpPath = `${outPath}.tmp`;
  fs.writeFileSync(tmpPath, combined, 'utf8');
  fs.renameSync(tmpPath, outPath);
  console.log(
    `[dsh-web-compat] 构建并自检通过: ${outPath} (${(Buffer.byteLength(combined) / 1024).toFixed(1)} KB)`,
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
