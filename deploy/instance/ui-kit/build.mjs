#!/usr/bin/env node
// 构建 @dsh-web/ui：拼接生成 dist/qingheng.css、src/generatedStyles.js、dist/index.js，并同步 ops_ui/qingheng.css
// 支持 --check 零写入新鲜度门禁校验
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../../..');
const srcDir = path.join(__dirname, 'src');
const distDir = path.join(__dirname, 'dist');
const opsUiDir = path.resolve(__dirname, '../../platform/app/ops_ui');
const checkOnly = process.argv.includes('--check');

const cssParts = ['tokens.css', 'base.css', 'components.css'].map((f) =>
  fs.readFileSync(path.join(srcDir, f), 'utf8'),
);
const fullCss = cssParts.join('\n');
const generatedStylesJs = `// 自动生成，请勿手改（由 deploy/instance/ui-kit/build.mjs 产出）\nexport const QINGHENG_CSS = ${JSON.stringify(fullCss)};\n`;

const generatedStylesPath = path.join(srcDir, 'generatedStyles.js');
const distCssPath = path.join(distDir, 'qingheng.css');
const opsCssPath = path.join(opsUiDir, 'qingheng.css');
const distIndexPath = path.join(distDir, 'index.js');

if (!checkOnly) {
  fs.mkdirSync(distDir, { recursive: true });
  fs.mkdirSync(opsUiDir, { recursive: true });
  fs.writeFileSync(generatedStylesPath, generatedStylesJs, 'utf8');
}

const esbuildCandidates = [
  process.env.ESBUILD_BIN,
  path.resolve(__dirname, '../../../node_modules/.bin/esbuild'),
].filter(Boolean);
const localEsbuild = esbuildCandidates.find((p) => fs.existsSync(p));
const esbuildCmd = localEsbuild || 'npx';
const esbuildPrefix = localEsbuild ? [] : ['--yes', 'esbuild'];

const bundleRes = spawnSync(
  esbuildCmd,
  [
    ...esbuildPrefix,
    path.join(srcDir, 'index.js'),
    '--bundle',
    '--format=esm',
    '--platform=browser',
    '--target=es2020',
    '--jsx=automatic',
    '--charset=utf8',
    '--external:react',
    '--external:react-dom',
    '--external:react/jsx-runtime',
  ],
  {
    cwd: REPO_ROOT,
    encoding: 'utf8',
    maxBuffer: 32 * 1024 * 1024,
  },
);
if (bundleRes.status !== 0) {
  throw new Error(`esbuild failed for @dsh-web/ui:\n${bundleRes.stderr || bundleRes.stdout}`);
}
const indexJs = bundleRes.stdout;

if (checkOnly) {
  const expectedFiles = [
    [generatedStylesPath, generatedStylesJs],
    [distCssPath, fullCss],
    [opsCssPath, fullCss],
    [distIndexPath, indexJs],
  ];
  const stale = [];
  for (const [targetPath, expectedContent] of expectedFiles) {
    const rel = path.relative(REPO_ROOT, targetPath).split(path.sep).join('/');
    if (!fs.existsSync(targetPath)) {
      stale.push(`${rel} (missing)`);
      continue;
    }
    const diskBuf = fs.readFileSync(targetPath);
    const expectedBuf = Buffer.from(expectedContent, 'utf8');
    if (!diskBuf.equals(expectedBuf)) {
      stale.push(rel);
    }
  }
  if (stale.length > 0) {
    console.error(
      `[ui-kit] Stale UI kit build artifact(s) detected:\n${stale.map((f) => `  - ${f}`).join('\n')}\nRun 'make build-ui' to rebuild.`,
    );
    process.exit(1);
  }
  console.log('[ui-kit] Freshness check passed (4 artifacts byte-for-byte identical).');
} else {
  fs.writeFileSync(distCssPath, fullCss, 'utf8');
  fs.writeFileSync(opsCssPath, fullCss, 'utf8');
  fs.writeFileSync(distIndexPath, indexJs, 'utf8');
  console.log(
    `[ui-kit] Built dist/qingheng.css (${Buffer.byteLength(fullCss)} bytes), dist/index.js & synced ops_ui/qingheng.css`,
  );
}
