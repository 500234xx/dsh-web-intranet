#!/usr/bin/env node
// 构建 @dsh-web/ui：拼接生成 dist/qingheng.css、src/generatedStyles.js、dist/index.js，并同步 ops_ui/qingheng.css
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(__dirname, 'src');
const distDir = path.join(__dirname, 'dist');
fs.mkdirSync(distDir, { recursive: true });

const cssParts = ['tokens.css', 'base.css', 'components.css'].map((f) =>
  fs.readFileSync(path.join(srcDir, f), 'utf8'),
);
const fullCss = cssParts.join('\n');

fs.writeFileSync(path.join(distDir, 'qingheng.css'), fullCss, 'utf8');
fs.writeFileSync(
  path.join(srcDir, 'generatedStyles.js'),
  `// 自动生成，请勿手改（由 deploy/instance/ui-kit/build.mjs 产出）\nexport const QINGHENG_CSS = ${JSON.stringify(fullCss)};\n`,
  'utf8',
);

const opsUiDir = path.resolve(__dirname, '../../platform/app/ops_ui');
fs.mkdirSync(opsUiDir, { recursive: true });
fs.writeFileSync(path.join(opsUiDir, 'qingheng.css'), fullCss, 'utf8');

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
    `--outfile=${path.join(distDir, 'index.js')}`,
  ],
  { encoding: 'utf8' },
);
if (bundleRes.status !== 0) {
  throw new Error(`esbuild failed for @dsh-web/ui:\n${bundleRes.stderr || bundleRes.stdout}`);
}

console.log(`[ui-kit] Built dist/qingheng.css (${Buffer.byteLength(fullCss)} bytes), dist/index.js & synced ops_ui/qingheng.css`);
