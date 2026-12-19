#!/usr/bin/env node
/**
 * JS/JSX 静态语义与 Cordis 宿主挂载硬门禁（js-check.mjs）：
 * 1. Node 原生语法校验（node --check 扫描全部 .js / .mjs 源码与构建脚本）
 * 2. Oxlint AST 语义检查（拦截 no-undef 未定义变量/漏 import、TDZ 声明前调用 no-use-before-define、
 *    React Hooks 条件调用 rules-of-hooks、JSX 未定义组件、对象重复键、const 重赋值等运行时崩溃隐患）
 * 3. Cordis 4 严格 ctx Proxy 宿主真实挂载冒烟（在隔离临时目录真实 import 并调用全部 host.js 与 dsh-web-*.mjs
 *    的 apply(ctx)，凡未在 export const inject 声明即读取 ctx.<service> 一律当场报错拦截）
 *
 * 用法：
 *   node tools/js-check.mjs [--strict] [--probe-semantic <file>] [--probe-cordis <file>]
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const OXLINT_CONFIG = path.join(REPO_ROOT, '.oxlintrc.json');

const SCAN_ROOTS = [
  'deploy/instance',
  'deploy/platform/app/ops_ui',
  'deploy/univer-collab',
  'tools',
];

const SKIP_DIRS = new Set(['node_modules', '.git', '.venv', 'dist', 'lib', 'vendor', '__pycache__', 'public']);
const SKIP_FILES = new Set(['generatedStyles.js', 'collab-docs.js', 'collab-sheets.js']);

const CORDIS_CORE_KEYS = new Set([
  'then',
  'toJSON',
  'valueOf',
  'toString',
  Symbol.toStringTag,
  Symbol.iterator,
  'on',
  'once',
  'emit',
  'serial',
  'parallel',
  'bail',
  'effect',
  'plugin',
  'inject',
  'dispose',
  'scope',
  'root',
  'state',
  'events',
  'logger',
  'get',
  'set',
  'provide',
  'mixin',
  'intercept',
  'filter',
]);

function resolveOxlintBin() {
  const home = os.homedir();
  const candidates = [
    process.env.OXLINT_BIN,
    path.join(home, '.cache', 'dsh-oxlint', 'node_modules', '.bin', 'oxlint'),
    path.join(REPO_ROOT, 'node_modules', '.bin', 'oxlint'),
  ].filter(Boolean);
  for (const cand of candidates) {
    if (fs.existsSync(cand)) return cand;
  }
  const whichRes = spawnSync(process.platform === 'win32' ? 'where' : 'which', ['oxlint'], {
    encoding: 'utf8',
  });
  if (whichRes.status === 0 && whichRes.stdout.trim()) {
    return whichRes.stdout.trim().split(/\r?\n/)[0];
  }
  return null;
}

function runOxlintWithTsxTdzMirror(oxlintBin, roots, singleFile = null) {
  // oxlint 1.x 仅在 .ts/.tsx AST 模式下激活 no-use-before-define（同作用域同步 TDZ 检测）。
  // 通过毫秒级临时镜像将 .js/.mjs -> .ts、.jsx -> .tsx 后执行检查，100% 捕获 JS/JSX 同步 TDZ 崩溃。
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dsh-oxlint-tdz-'));
  try {
    fs.copyFileSync(OXLINT_CONFIG, path.join(tmpDir, '.oxlintrc.json'));
    if (singleFile) {
      const ext = path.extname(singleFile);
      const mappedExt = ext === '.jsx' || ext === '.tsx' ? '.tsx' : '.ts';
      const dest = path.join(tmpDir, path.basename(singleFile, ext) + mappedExt);
      fs.copyFileSync(singleFile, dest);
    } else {
      const mirrorDir = (relDir) => {
        const absDir = path.join(REPO_ROOT, relDir);
        if (!fs.existsSync(absDir)) return;
        for (const ent of fs.readdirSync(absDir, { withFileTypes: true })) {
          if (SKIP_DIRS.has(ent.name)) continue;
          const childRel = path.join(relDir, ent.name);
          if (ent.isDirectory()) {
            mirrorDir(childRel);
          } else if (ent.isFile() && !SKIP_FILES.has(ent.name)) {
            const ext = path.extname(ent.name);
            if (!['.js', '.jsx', '.mjs', '.ts', '.tsx'].includes(ext)) continue;
            const mappedExt = ext === '.jsx' || ext === '.tsx' ? '.tsx' : '.ts';
            const dest = path.join(tmpDir, childRel.slice(0, -ext.length) + mappedExt);
            fs.mkdirSync(path.dirname(dest), { recursive: true });
            fs.copyFileSync(path.join(REPO_ROOT, childRel), dest);
          }
        }
      };
      for (const rel of roots) mirrorDir(rel);
    }
    return spawnSync(oxlintBin, ['-c', '.oxlintrc.json', '.'], {
      cwd: tmpDir,
      encoding: 'utf8',
    });
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

function collectNodeSyntaxFiles(targetDir, out = []) {
  if (!fs.existsSync(targetDir)) return out;
  const st = fs.statSync(targetDir);
  if (st.isFile()) {
    const ext = path.extname(targetDir);
    if ((ext === '.js' || ext === '.mjs') && !SKIP_FILES.has(path.basename(targetDir))) {
      out.push(targetDir);
    }
    return out;
  }
  for (const ent of fs.readdirSync(targetDir, { withFileTypes: true })) {
    if (SKIP_DIRS.has(ent.name)) continue;
    collectNodeSyntaxFiles(path.join(targetDir, ent.name), out);
  }
  return out;
}

function collectCordisHostPlugins() {
  const list = [];
  const pluginsRoot = path.join(REPO_ROOT, 'deploy', 'instance', 'plugins');
  if (fs.existsSync(pluginsRoot)) {
    for (const ent of fs.readdirSync(pluginsRoot, { withFileTypes: true })) {
      if (!ent.isDirectory()) continue;
      const hostFile = path.join(pluginsRoot, ent.name, 'host.js');
      if (fs.existsSync(hostFile)) list.push(hostFile);
    }
  }
  const instRoot = path.join(REPO_ROOT, 'deploy', 'instance');
  if (fs.existsSync(instRoot)) {
    for (const ent of fs.readdirSync(instRoot, { withFileTypes: true })) {
      if (ent.isFile() && (/^dsh-web-.*\.mjs$/.test(ent.name) || ent.name === 'ptc-syntax-guard.mjs')) {
        list.push(path.join(instRoot, ent.name));
      }
    }
  }
  return list.sort();
}

function parseInjectedServices(mod) {
  const raw = mod.inject ?? mod.default?.inject;
  const out = new Set();
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (typeof item === 'string') out.add(item);
    }
  } else if (raw && typeof raw === 'object') {
    if (Array.isArray(raw.required)) {
      for (const k of raw.required) out.add(k);
    }
    if (Array.isArray(raw.optional)) {
      for (const k of raw.optional) out.add(k);
    }
    for (const k of Object.keys(raw)) {
      if (k !== 'required' && k !== 'optional') out.add(k);
    }
  }
  return out;
}

function makeServiceStub() {
  const noop = () => () => {};
  return new Proxy(noop, {
    get(_target, prop) {
      if (prop === 'then') return undefined;
      if (prop === Symbol.iterator) return function* () {};
      return makeServiceStub();
    },
    apply() {
      return makeServiceStub();
    },
  });
}

async function verifyCordisPluginFile(file) {
  const mod = await import(`${pathToFileURL(file).href}?t=${Date.now()}`);
  const applyFn =
    mod.apply || mod.default?.apply || (typeof mod.default === 'function' ? mod.default : null);
  if (typeof applyFn !== 'function') {
    throw new Error(`${path.relative(REPO_ROOT, file)}: Cordis 宿主插件缺少 apply(ctx) 导出`);
  }
  const allowed = parseInjectedServices(mod);
  const disposers = [];
  const registeredExactFetchPaths = new Set();

  function makeConnectionStub() {
    const base = makeServiceStub();
    const fetchObj = {
      register(opts) {
        const routePath = typeof opts?.path === 'string' ? opts.path.trim() : '';
        if (routePath && !opts?.prefix) {
          if (registeredExactFetchPaths.has(routePath)) {
            throw new Error(
              `${path.relative(REPO_ROOT, file)}: connection: exact Fetch route "${routePath}" is already registered（同一 path 的 GET/POST 须合并为单一 register({ path, methods: [...] })）`,
            );
          }
          registeredExactFetchPaths.add(routePath);
          return () => {
            registeredExactFetchPaths.delete(routePath);
          };
        }
        return () => {};
      },
    };
    return new Proxy(base, {
      get(target, prop) {
        if (prop === 'fetch') return fetchObj;
        return Reflect.get(target, prop);
      },
    });
  }

  const connectionStub = makeConnectionStub();
  const resolveServiceStub = (name) => (name === 'connection' ? connectionStub : makeServiceStub());

  const baseCtx = {
    on: () => () => {},
    once: () => () => {},
    emit: () => {},
    serial: async () => {},
    parallel: async () => {},
    bail: () => {},
    plugin: () => ({ dispose: () => {} }),
    dispose: () => {},
    scope: { dispose: () => {}, isActive: true },
    logger: () => ({ info() {}, warn() {}, error() {}, debug() {} }),
    get: (name) => (allowed.has(name) ? resolveServiceStub(name) : undefined),
    provide: () => {},
    mixin: () => {},
    effect(fn) {
      const cleanup = fn();
      if (typeof cleanup === 'function') disposers.push(cleanup);
      return () => {};
    },
    inject(deps, cb) {
      const childAllowed = new Set(allowed);
      if (Array.isArray(deps)) {
        for (const d of deps) childAllowed.add(d);
      } else if (deps && typeof deps === 'object') {
        for (const d of Object.keys(deps)) childAllowed.add(d);
      }
      cb(createStrictCtx(childAllowed));
      return { dispose: () => {} };
    },
  };

  function createStrictCtx(allowedSet) {
    return new Proxy(baseCtx, {
      get(target, prop, receiver) {
        if (typeof prop === 'symbol' || CORDIS_CORE_KEYS.has(prop) || prop in target) {
          return Reflect.get(target, prop, receiver);
        }
        const name = String(prop);
        if (!allowedSet.has(name)) {
          throw new Error(
            `${path.relative(REPO_ROOT, file)}: 访问了 ctx.${name} 但未在 export const inject 中声明 "${name}"`,
          );
        }
        return resolveServiceStub(name);
      },
    });
  }

  const origLog = console.log;
  const origWarn = console.warn;
  console.log = () => {};
  console.warn = () => {};
  try {
    await applyFn(createStrictCtx(allowed));
  } finally {
    console.log = origLog;
    console.warn = origWarn;
    for (const d of disposers) {
      try {
        d();
      } catch {}
    }
  }
}

async function runCordisHostSmoke(targets) {
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'dsh-cordis-check-'));
  const prevHome = process.env.DSH_HOME;
  const prevWs = process.env.DSH_WORKSPACE_ROOT;
  process.env.DSH_HOME = path.join(tmpRoot, '.dsh');
  process.env.DSH_WORKSPACE_ROOT = path.join(tmpRoot, 'workspace');
  fs.mkdirSync(process.env.DSH_HOME, { recursive: true });
  fs.mkdirSync(process.env.DSH_WORKSPACE_ROOT, { recursive: true });

  try {
    for (const file of targets) {
      await verifyCordisPluginFile(file);
    }
  } finally {
    if (prevHome === undefined) delete process.env.DSH_HOME;
    else process.env.DSH_HOME = prevHome;
    if (prevWs === undefined) delete process.env.DSH_WORKSPACE_ROOT;
    else process.env.DSH_WORKSPACE_ROOT = prevWs;
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
}

async function main() {
  const args = process.argv.slice(2);
  const strict = args.includes('--strict');
  const probeSemanticIdx = args.indexOf('--probe-semantic');
  const probeCordisIdx = args.indexOf('--probe-cordis');

  if (probeCordisIdx >= 0) {
    const target = path.resolve(args[probeCordisIdx + 1]);
    await runCordisHostSmoke([target]);
    console.log('[js-check] probe-cordis passed');
    return;
  }

  const oxlintBin = resolveOxlintBin();
  if (probeSemanticIdx >= 0) {
    if (!oxlintBin) {
      console.error('[js-check] oxlint binary not found for --probe-semantic');
      process.exit(2);
    }
    const target = path.resolve(args[probeSemanticIdx + 1]);
    const res = runOxlintWithTsxTdzMirror(oxlintBin, [], target);
    if (res.status !== 0) {
      console.error(res.stdout || res.stderr);
      process.exit(1);
    }
    console.log('[js-check] probe-semantic passed');
    return;
  }

  // 1. Node --check syntax scan
  const syntaxFiles = [];
  for (const rel of SCAN_ROOTS) {
    collectNodeSyntaxFiles(path.join(REPO_ROOT, rel), syntaxFiles);
  }
  for (const file of syntaxFiles) {
    const chk = spawnSync(process.execPath, ['--check', file], { encoding: 'utf8' });
    if (chk.status !== 0) {
      console.error(`[js-check] Node 语法错误 (${path.relative(REPO_ROOT, file)}):\n${chk.stderr}`);
      process.exit(1);
    }
  }

  // 2. Oxlint semantic AST check (no-undef / TDZ / React Hooks / dupe-keys)
  let oxlintSummary = 'oxlint skipped (non-strict)';
  if (!oxlintBin) {
    if (strict) {
      console.error(
        '[js-check] 未找到 oxlint（请执行: mkdir -p ~/.cache/dsh-oxlint && npm install --prefix ~/.cache/dsh-oxlint --no-save oxlint@1.51.0）',
      );
      process.exit(1);
    }
  } else {
    const oxRes = runOxlintWithTsxTdzMirror(oxlintBin, SCAN_ROOTS);
    if (oxRes.status !== 0) {
      console.error(`[js-check] JS/JSX 语义门禁未通过:\n${oxRes.stdout}\n${oxRes.stderr}`);
      process.exit(1);
    }
    oxlintSummary = 'oxlint AST+TDZ clean';
  }

  // 3. Cordis 4 strict ctx Proxy host mount smoke
  const hostPlugins = collectCordisHostPlugins();
  await runCordisHostSmoke(hostPlugins);

  console.log(
    `[js-check] PASSED (${syntaxFiles.length} syntax files, ${oxlintSummary}, ${hostPlugins.length} Cordis host plugins verified)`,
  );
}

main().catch((err) => {
  console.error(`[js-check] FAILED: ${err?.stack || err?.message || err}`);
  process.exit(1);
});
