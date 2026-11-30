// dsh-web-library 宿主侧：自动监听并同步归集实例内三类个人文件至平台「资料库 → 我的空间」：
// 1. 对话框底部 `＋` 上传附件（/home/dsh/.dsh/attachments/v1/files/<hash>/<filename>，source='chat_upload'）；
// 2. 工作空间（/home/dsh/工作空间）递归生成的交付物（保留真实项目子目录 README.md，仅排除工作区顶层引导与示例项目）；
// 3. 容器默认工作根目录（/home/dsh）顶层直接生成的办公/图片/数据/脚本文件（非递归，排除隐藏文件与系统配置）。
import crypto from 'node:crypto'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'

export const name = 'dsh-web-library'
export const inject = {
  connection: { required: false },
}

const { readHostHubToken } = await import(
  fs.existsSync('/opt/dsh-web/host-token.mjs')
    ? '/opt/dsh-web/host-token.mjs'
    : new URL('../../host-token.mjs', import.meta.url).href
)

const PLATFORM = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/$/, '')
const TOKEN = readHostHubToken()
const DSH_HOME = path.resolve(process.env.DSH_HOME || '/home/dsh/.dsh')
const WS_ROOT = path.resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const USER_HOME = path.resolve(
  process.env.DSH_USER_HOME ||
    (process.env.DSH_WORKSPACE_ROOT ? path.dirname(WS_ROOT) : '/home/dsh'),
)
const ATTACHMENTS_FILES_DIR = path.resolve(
  process.env.DSH_ATTACHMENTS_DIR || path.join(DSH_HOME, 'attachments', 'v1', 'files'),
)
const SYNC_STATE_FILE = path.join(DSH_HOME, '.library-artifact-sync.json')

export const ARTIFACT_EXTS = new Set([
  '.docx',
  '.xlsx',
  '.pptx',
  '.pdf',
  '.md',
  '.csv',
  '.drawio',
  '.mm',
  '.png',
  '.jpg',
  '.jpeg',
  '.webp',
  '.svg',
  '.html',
  '.htm',
  '.txt',
  '.json',
  '.py',
])

const IGNORED_DIRS = new Set([
  '资料库引用',
  'node_modules',
  '__pycache__',
  '.git',
  '.venv',
  '.dsh',
  '.local',
  '.config',
  '.cache',
  '.npm',
  '.pnpm-store',
])

const HOME_TOP_IGNORED_FILENAMES = new Set([
  'package.json',
  'package-lock.json',
  'pnpm-lock.yaml',
  'pnpm-workspace.yaml',
  'yarn.lock',
  'tsconfig.json',
  'jsconfig.json',
  'pyproject.toml',
  'pipfile',
  'pipfile.lock',
  'poetry.lock',
  'uv.lock',
  'agents.md',
  'claude.md',
])

const MAX_BYTES = 20 * 1024 * 1024

function loadState(stateFile = SYNC_STATE_FILE) {
  try {
    if (fs.existsSync(stateFile)) {
      const parsed = JSON.parse(fs.readFileSync(stateFile, 'utf8'))
      if (parsed && typeof parsed === 'object') return parsed
    }
  } catch {}
  return {}
}

function saveState(st, stateFile = SYNC_STATE_FILE) {
  try {
    fs.mkdirSync(path.dirname(stateFile), { recursive: true })
    const tmp = `${stateFile}.tmp`
    fs.writeFileSync(tmp, JSON.stringify(st, null, 2), 'utf8')
    fs.renameSync(tmp, stateFile)
  } catch {}
}

function isTempOrHiddenName(name) {
  return (
    !name ||
    name.startsWith('.') ||
    name.startsWith('~$') ||
    name.endsWith('.tmp') ||
    name.endsWith('.part')
  )
}

export function shouldIgnoreWorkspaceFile(_fullPath, relPath, sizeBytes) {
  if (sizeBytes <= 0) return true
  const normRel = String(relPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
  if (!normRel) return true
  const lowerRel = normRel.toLowerCase()
  const lowerBase = path.posix.basename(lowerRel)

  // 忽略协作指令文件（AGENTS.md / CLAUDE.md）
  if (lowerBase === 'agents.md' || lowerBase === 'claude.md') return true

  // 仅忽略工作区顶层与知识收件箱的引导 README.md，保留真实业务项目目录下的 README.md
  if (lowerRel === 'readme.md' || lowerRel === '知识收件箱/readme.md') return true

  // 跳过从资料库拉取的只读参考原件工作副本目录（资料库引用/），避免未修改原件被重复当作新产物回传
  if (normRel === '资料库引用' || normRel.startsWith('资料库引用/')) return true

  // 忽略默认「示例项目」目录（含顶层 示例项目/* 与 YYYY-MM/示例项目/*）下的初始样板文件
  if (/(^|\/)示例项目(\/|$)/.test(normRel)) return true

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
    if (isTempOrHiddenName(ent.name) || IGNORED_DIRS.has(ent.name)) {
      continue
    }
    const full = path.join(dir, ent.name)
    if (ent.isDirectory()) {
      walkWorkspace(full, out, depth + 1)
    } else if (ent.isFile()) {
      const lowerName = ent.name.toLowerCase()
      if (lowerName === 'agents.md' || lowerName === 'claude.md') continue
      const ext = path.extname(lowerName)
      if (ARTIFACT_EXTS.has(ext)) out.push(full)
    }
  }
}

export function collectSyncCandidates({
  wsRoot = WS_ROOT,
  userHome = USER_HOME,
  attachmentsDir = ATTACHMENTS_FILES_DIR,
} = {}) {
  const candidates = []

  // 1. 对话框底部 `＋` 上传附件：兼容 /home/dsh/.dsh/attachments/v1/files/<hash>/<filename>
  //    与 DSH 0.2.2+ 两级哈希分片目录 /home/dsh/.dsh/attachments/v1/files/<shard2>/<hash>/<filename>
  const resolvedAtt = attachmentsDir ? path.resolve(attachmentsDir) : ''
  if (resolvedAtt && fs.existsSync(resolvedAtt)) {
    const walkAttachments = (curDir, depth) => {
      if (depth > 4) return
      let entries = []
      try {
        entries = fs.readdirSync(curDir, { withFileTypes: true })
      } catch {
        return
      }
      for (const ent of entries) {
        if (ent.name.startsWith('.')) continue
        const fullPath = path.join(curDir, ent.name)
        if (ent.isDirectory()) {
          walkAttachments(fullPath, depth + 1)
        } else if (ent.isFile() && depth >= 1) {
          if (isTempOrHiddenName(ent.name)) continue
          if (ent.name.toLowerCase() === 'meta.json') continue
          const relSub = path.relative(resolvedAtt, fullPath).replace(/\\/g, '/')
          candidates.push({
            fullPath,
            artifactPath: `.chat_attachments/${relSub}`,
            title: ent.name,
            source: 'chat_upload',
            stateKey: `chat_upload:${relSub}`,
          })
        }
      }
    }
    walkAttachments(resolvedAtt, 0)
  }

  // 2. 工作空间递归产物：/home/dsh/工作空间/**
  const resolvedWs = wsRoot ? path.resolve(wsRoot) : ''
  if (resolvedWs && fs.existsSync(resolvedWs)) {
    const wsFiles = []
    walkWorkspace(resolvedWs, wsFiles, 0)
    for (const fullPath of wsFiles) {
      const rel = path.relative(resolvedWs, fullPath).replace(/\\/g, '/')
      let st
      try {
        st = fs.statSync(fullPath)
      } catch {
        continue
      }
      if (shouldIgnoreWorkspaceFile(fullPath, rel, st.size)) continue
      candidates.push({
        fullPath,
        artifactPath: rel,
        title: path.basename(fullPath),
        source: 'ai_artifact',
        stateKey: rel,
      })
    }
  }

  // 3. 容器默认工作根目录顶层生成物（非递归）：/home/dsh/<file>
  const resolvedHome = userHome ? path.resolve(userHome) : ''
  if (resolvedHome && resolvedHome !== resolvedWs && fs.existsSync(resolvedHome)) {
    let homeEntries = []
    try {
      homeEntries = fs.readdirSync(resolvedHome, { withFileTypes: true })
    } catch {}
    for (const ent of homeEntries) {
      if (!ent.isFile()) continue
      if (isTempOrHiddenName(ent.name)) continue
      const lowerName = ent.name.toLowerCase()
      if (HOME_TOP_IGNORED_FILENAMES.has(lowerName)) continue
      const ext = path.extname(lowerName)
      if (!ARTIFACT_EXTS.has(ext)) continue
      candidates.push({
        fullPath: path.join(resolvedHome, ent.name),
        artifactPath: `.home_root/${ent.name}`,
        title: ent.name,
        source: 'ai_artifact',
        stateKey: `home_root:${ent.name}`,
      })
    }
  }

  return candidates
}

export function createArtifactScanner({
  platformUrl = PLATFORM,
  token = TOKEN,
  wsRoot = WS_ROOT,
  userHome = USER_HOME,
  attachmentsDir = ATTACHMENTS_FILES_DIR,
  stateFile = SYNC_STATE_FILE,
  fetchImpl = globalThis.fetch,
} = {}) {
  let syncing = false
  const cleanPlatform = String(platformUrl || '').replace(/\/$/, '')

  return async function scanAndSync() {
    if (syncing || !token) return { synced: 0 }
    syncing = true
    let syncedCount = 0
    try {
      const state = loadState(stateFile)
      const candidates = collectSyncCandidates({ wsRoot, userHome, attachmentsDir })
      let dirty = false
      for (const item of candidates) {
        let st
        try {
          st = fs.statSync(item.fullPath)
        } catch {
          continue
        }
        if (st.size <= 0 || st.size > MAX_BYTES) continue
        const sig = `${Math.floor(st.mtimeMs)}:${st.size}`
        if (state[item.stateKey] === sig) continue

        let buf
        try {
          buf = fs.readFileSync(item.fullPath)
        } catch {
          continue
        }
        const sha = crypto.createHash('sha256').update(buf).digest('hex').slice(0, 24)
        const hashKey = `sha256:${item.stateKey}`
        if (state[hashKey] === sha) {
          state[item.stateKey] = sig
          dirty = true
          continue
        }

        try {
          const resp = await fetchImpl(`${cleanPlatform}/api/instance/library/sync-artifact`, {
            method: 'POST',
            headers: {
              Authorization: `token ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({
              artifact_path: item.artifactPath,
              title: item.title,
              source: item.source,
              blob_b64: buf.toString('base64'),
            }),
            signal: AbortSignal.timeout(15_000),
          })
          if (resp.ok) {
            state[item.stateKey] = sig
            state[hashKey] = sha
            dirty = true
            syncedCount += 1
          }
        } catch {}
      }
      if (dirty) saveState(state, stateFile)
    } finally {
      syncing = false
    }
    return { synced: syncedCount }
  }
}

export async function apply(ctx) {
  const scanAndSync = createArtifactScanner()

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
