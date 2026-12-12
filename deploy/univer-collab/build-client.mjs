import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import * as esbuild from 'esbuild'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const outDir = path.join(__dirname, 'public')
fs.mkdirSync(outDir, { recursive: true })

await esbuild.build({
  entryPoints: [path.join(__dirname, 'client', 'src', 'app.mjs')],
  bundle: true,
  format: 'iife',
  target: ['chrome88', 'es2019'],
  minify: true,
  outfile: path.join(outDir, 'collab-client.js'),
  define: {
    'process.env.NODE_ENV': '"production"',
  },
})

console.log('[univer-collab] built public/collab-client.js (target=chrome88)')
