// dsh-web-library 宿主侧：自动监听并同步归集实例工作空间内智能体生成的
// .docx / .xlsx / .pptx / .pdf / .md / .csv / .png / .html 办公交付物至平台「资料库 → 我的空间」，并提供手动即时扫描接口。
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'

export const name = 'dsh-web-library'
export const inject = {
  connection: { required: false },
}

const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken')
function readHostHubToken() {
  if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
    return globalThis[HOST_TOK_SYM]
  }
  let tok = ''
  const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok'
  try {
    if (fs.existsSync(tokFile)) {
      tok = fs.readFileSync(tokFile, 'utf8').trim()
      try { fs.unlinkSync(tokFile) } catch {}
    }
  } catch {}
  if (!tok && process.env.JUPYTERHUB_API_TOKEN) {
    tok = String(process.env.JUPYTERHUB_API_TOKEN).trim()
    delete process.env.JUPYTERHUB_API_TOKEN
  }
  if (tok) {
    Object.defineProperty(globalThis, HOST_TOK_SYM, {
      value: tok,
      writable: false,
      enumerable: false,
      configurable: false,
    })
  }
  return tok
}

const PLATFORM = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/$/, '')
const TOKEN = readHostHubToken()
const DSH_HOME = process.env.DSH_HOME || '/home/dsh/.dsh'
const WS_ROOT = path.resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const SYNC_STATE_FILE = path.join(DSH_HOME, '.library-artifact-sync.json')
const ARTIFACT_EXTS = new Set([
  '.docx',
  '.xlsx',
  '.pptx',
  '.pdf',
  '.md',
  '.csv',
  '.png',
  '.html',
])
const IGNORED_FILENAMES = new Set(['readme.md', 'agents.md'])
const IGNORED_DIRS = new Set(['node_modules', '__pycache__', '.git', '.venv', '.dsh'])
const MAX_BYTES = 20 * 1024 * 1024

function loadState() {
  try {
    if (fs.existsSync(SYNC_STATE_FILE)) {
      const parsed = JSON.parse(fs.readFileSync(SYNC_STATE_FILE, 'utf8'))
      if (parsed && typeof parsed === 'object') return parsed
    }
  } catch {}
  return {}
}

function saveState(st) {
  try {
    fs.mkdirSync(path.dirname(SYNC_STATE_FILE), { recursive: true })
    const tmp = `${SYNC_STATE_FILE}.tmp`
    fs.writeFileSync(tmp, JSON.stringify(st, null, 2), 'utf8')
    fs.renameSync(tmp, SYNC_STATE_FILE)
  } catch {}
}

function isBoilerplateSampleMarkdown(fullPath, relPath, sizeBytes) {
  const lowerBase = path.basename(fullPath).toLowerCase()
  if (IGNORED_FILENAMES.has(lowerBase)) return true
  if (sizeBytes <= 0) return true
  const normRel = relPath.replace(/\\/g, '/')
  if (normRel.includes('/示例项目/') && lowerBase.endsWith('.md') && sizeBytes < 600) {
    try {
      const txt = fs.readFileSync(fullPath, 'utf8').trim()
      if (txt.startsWith('# 示例项目')) return true
    } catch {}
  }
  return false
}

function walkWorkspace(dir, out, depth = 0) {
  if (depth > 8) return
  let entries = []
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true })
  } catch {
    return
  }
  for (const ent of entries) {
    if (
      ent.name.startsWith('.') ||
      ent.name.startsWith('~$') ||
      ent.name.endsWith('.tmp') ||
      ent.name.endsWith('.part') ||
      IGNORED_DIRS.has(ent.name)
    ) {
      continue
    }
    const full = path.join(dir, ent.name)
    if (ent.isDirectory()) {
      walkWorkspace(full, out, depth + 1)
    } else if (ent.isFile()) {
      const lowerName = ent.name.toLowerCase()
      if (IGNORED_FILENAMES.has(lowerName)) continue
      const ext = path.extname(lowerName)
      if (ARTIFACT_EXTS.has(ext)) out.push(full)
    }
  }
}

export async function apply(ctx) {
  let syncing = false

  const scanAndSync = async () => {
    if (syncing || !TOKEN || !fs.existsSync(WS_ROOT)) return { synced: 0 }
    syncing = true
    let syncedCount = 0
    try {
      const state = loadState()
      const files = []
      walkWorkspace(WS_ROOT, files, 0)
      let dirty = false
      for (const full of files) {
        let st
        try {
          st = fs.statSync(full)
        } catch {
          continue
        }
        if (st.size <= 0 || st.size > MAX_BYTES) continue
        const rel = path.relative(WS_ROOT, full).replace(/\\/g, '/')
        if (isBoilerplateSampleMarkdown(full, rel, st.size)) continue
        const sig = `${Math.floor(st.mtimeMs)}:${st.size}`
        if (state[rel] === sig) continue
        const buf = fs.readFileSync(full)
        try {
          const resp = await fetch(`${PLATFORM}/api/instance/library/sync-artifact`, {
            method: 'POST',
            headers: {
              Authorization: `token ${TOKEN}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({
              artifact_path: rel,
              title: path.basename(full),
              blob_b64: buf.toString('base64'),
            }),
            signal: AbortSignal.timeout(15_000),
          })
          if (resp.ok) {
            state[rel] = sig
            dirty = true
            syncedCount += 1
          }
        } catch {}
      }
      if (dirty) saveState(state)
    } finally {
      syncing = false
    }
    return { synced: syncedCount }
  }

  if (ctx.connection) {
    ctx.effect(
      () =>
        ctx.connection.fetch.register({
          path: '/api/dsh-web-library/scan-artifacts',
          methods: ['POST'],
          requestBody: 'buffered',
          fetch: async () => {
            const res = await scanAndSync()
            return new Response(JSON.stringify({ ok: true, ...res }), {
              status: 200,
              headers: { 'content-type': 'application/json; charset=utf-8' },
            })
          },
        }),
      'dsh-web-library: POST /api/dsh-web-library/scan-artifacts',
    )
  }

  ctx.effect(() => {
    let rawServer = null
    if (TOKEN) {
      rawServer = http.createServer(async (req, res) => {
        const u = new URL(req.url || '/', 'http://127.0.0.1:18932')
        const m = u.pathname.match(/^\/library-raw\/([^/]+)$/)
        if (req.method !== 'GET' || !m) {
          res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' })
          res.end('not found')
          return
        }
        try {
          const upstream = await fetch(
            `${PLATFORM}/api/instance/library/docs/${encodeURIComponent(decodeURIComponent(m[1]))}/raw`,
            {
              headers: { Authorization: `token ${TOKEN}` },
              signal: AbortSignal.timeout(20_000),
            },
          )
          const buf = Buffer.from(await upstream.arrayBuffer())
          res.writeHead(upstream.status, {
            'content-type': upstream.headers.get('content-type') || 'application/octet-stream',
          })
          res.end(buf)
        } catch (err) {
          res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8' })
          res.end(String(err?.message || err))
        }
      })
      rawServer.on('error', () => {})
      rawServer.listen(18932, '127.0.0.1')
    }
    const first = setTimeout(() => void scanAndSync(), 3000)
    const timer = setInterval(() => void scanAndSync(), 12_000)
    return () => {
      clearTimeout(first)
      clearInterval(timer)
      try {
        rawServer?.close()
      } catch {}
    }
  }, 'dsh-web-library: artifact watcher & local raw proxy')
}
