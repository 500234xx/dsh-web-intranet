import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import * as esbuild from 'esbuild'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const outDir = path.join(__dirname, 'public')
fs.mkdirSync(outDir, { recursive: true })

// 剥离 @univerjs/design CSS 中携带的占位示例外链 url("https://example.com/a-b.svg")，确保纯离线 0 公网请求
const stripDummyExternalCssUrlPlugin = {
  name: 'strip-dummy-external-css-url',
  setup(build) {
    build.onLoad({ filter: /\.css$/ }, async (args) => {
      let css = await fs.promises.readFile(args.path, 'utf8')
      css = css.replace(/url\(["']?https?:\/\/example\.com[^)]*\)/g, 'none')
      return { contents: css, loader: 'css' }
    })
  },
}

const commonOptions = {
  bundle: true,
  format: 'iife',
  target: ['chrome88', 'es2019'],
  minify: true,
  plugins: [stripDummyExternalCssUrlPlugin],
  define: {
    'process.env.NODE_ENV': '"production"',
  },
}

const t0 = Date.now()
await Promise.all([
  esbuild.build({
    ...commonOptions,
    entryPoints: [path.join(__dirname, 'client', 'src', 'docs-app.mjs')],
    outfile: path.join(outDir, 'collab-docs.js'),
  }),
  esbuild.build({
    ...commonOptions,
    entryPoints: [path.join(__dirname, 'client', 'src', 'sheets-app.mjs')],
    outfile: path.join(outDir, 'collab-sheets.js'),
  }),
])

const manifest = { builtAt: new Date().toISOString(), files: {} }
for (const name of [
  'collab-docs.js',
  'collab-docs.css',
  'collab-sheets.js',
  'collab-sheets.css',
  'collab-shell.css',
]) {
  const full = path.join(outDir, name)
  if (!fs.existsSync(full)) continue
  const buf = fs.readFileSync(full)
  const hash = crypto.createHash('sha256').update(buf).digest('hex').slice(0, 12)
  manifest.files[name] = { size: buf.length, hash }
}
fs.writeFileSync(path.join(outDir, 'build-manifest.json'), JSON.stringify(manifest, null, 2) + '\n', 'utf8')

const elapsed = Date.now() - t0
console.log(
  `[univer-collab] built open-source Univer 1.6.3 split bundles (target=chrome88) in ${elapsed}ms:`,
  Object.fromEntries(Object.entries(manifest.files).map(([k, v]) => [k, `${(v.size / 1024).toFixed(1)}KB`])),
)
