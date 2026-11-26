// dsh-web-library 宿主侧：自动监听并幂等归集实例工作空间（/home/dsh/工作空间）内智能体生成的
// .docx / .pptx / .xlsx / .html 办公交付物至平台「资料库 → 对话产物」，并提供手动即时扫描接口。
import fs from 'node:fs'
import path from 'node:path'

export const name = 'dsh-web-library'
export const inject = {
  connection: { required: false },
}

const PLATFORM = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/$/, '')
const TOKEN = process.env.JUPYTERHUB_API_TOKEN || ''
const DSH_HOME = process.env.DSH_HOME || '/home/dsh/.dsh'
const WS_ROOT = path.resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const SYNC_STATE_FILE = path.join(DSH_HOME, '.library-artifact-sync.json')
const ARTIFACT_EXTS = new Set(['.docx', '.pptx', '.xlsx', '.html'])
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

function walkWorkspace(dir, out, depth = 0) {
  if (depth > 5) return
  let entries = []
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true })
  } catch {
    return
  }
  for (const ent of entries) {
    if (ent.name.startsWith('.') || ent.name === 'node_modules') continue
    const full = path.join(dir, ent.name)
    if (ent.isDirectory()) {
      walkWorkspace(full, out, depth + 1)
    } else if (ent.isFile()) {
      const ext = path.extname(ent.name).toLowerCase()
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
    const first = setTimeout(() => void scanAndSync(), 3000)
    const timer = setInterval(() => void scanAndSync(), 12_000)
    return () => {
      clearTimeout(first)
      clearInterval(timer)
    }
  }, 'dsh-web-library: artifact watcher')
}
