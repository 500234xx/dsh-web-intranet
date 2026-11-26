#!/usr/bin/env node
// 构建 @dsh-web/ui：拼接生成 dist/qingheng.css 与 src/generatedStyles.js，并同步至督办离线引用目录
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

console.log(`[ui-kit] Built dist/qingheng.css (${Buffer.byteLength(fullCss)} bytes) & synced ops_ui/qingheng.css`);
