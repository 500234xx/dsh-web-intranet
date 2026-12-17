import crypto from 'node:crypto'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import zlib from 'node:zlib'
import { JSONX } from '@univerjs/core'
import { WebSocketServer } from 'ws'
import * as Y from 'yjs'
import {
  SCHEMA_VERSION,
  defaultUniverDocData,
  exportCollabStatePayload,
  extractWorkbookFromYDoc,
  normalizeCollabStateToV2,
  populateYDocFromWorkbook,
} from './shared/doc-schema.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const PORT = Number(process.env.PORT || 8095)
const HOST = process.env.HOST || '0.0.0.0'
const INTERNAL_TOKEN = String(
  process.env.DSH_COLLAB_INTERNAL_TOKEN || process.env.DSH_PLATFORM_API_TOKEN || '',
).trim()
const PLATFORM_URL = String(process.env.DSH_PLATFORM_URL || 'http://platform:8000')
  .trim()
  .replace(/\/$/, '')
const DATA_DIR = path.resolve(
  process.env.UNIVER_COLLAB_DATA_DIR || path.join('/tmp', 'univer-collab-data'),
)
const PUBLIC_DIR = path.join(__dirname, 'public')
const MAX_OP_HISTORY = 300

fs.mkdirSync(DATA_DIR, { recursive: true })

const CURSOR_PALETTE = [
  '#00695c',
  '#1565c0',
  '#c62828',
  '#6a1b9a',
  '#ef6c00',
  '#2e7d32',
  '#00838f',
  '#ad1457',
  '#4527a0',
  '#558b2f',
]

function colorForUser(username) {
  let h = 0
  const s = String(username || '')
  for (let i = 0; i < s.length; i += 1) {
    h = (h * 31 + s.charCodeAt(i)) >>> 0
  }
  return CURSOR_PALETTE[h % CURSOR_PALETTE.length]
}

function timingSafeMatch(a, b) {
  const ba = Buffer.from(String(a || ''), 'utf8')
  const bb = Buffer.from(String(b || ''), 'utf8')
  if (!ba.length || ba.length !== bb.length) return false
  return crypto.timingSafeEqual(ba, bb)
}

function readJsonBody(req, maxBytes = 30 * 1024 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let total = 0
    req.on('data', (chunk) => {
      total += chunk.length
      if (total > maxBytes) {
        reject(new Error('payload too large'))
        req.destroy()
        return
      }
      chunks.push(chunk)
    })
    req.on('end', () => {
      const raw = Buffer.concat(chunks).toString('utf8').trim()
      if (!raw) return resolve({})
      try {
        resolve(JSON.parse(raw))
      } catch (err) {
        reject(err)
      }
    })
    req.on('error', reject)
  })
}

function sendJson(res, status, obj) {
  const payload = Buffer.from(JSON.stringify(obj), 'utf8')
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': payload.length,
    'cache-control': 'no-store',
  })
  res.end(payload)
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function safeDecodeUriComponent(str) {
  try {
    return decodeURIComponent(String(str || ''))
  } catch {
    return null
  }
}

// ---- Schema v2 <-> Y.Doc 持久化与双向同步 ----

export function populateYDocFromState(ydoc, state, docType, title, unitId = '') {
  const v2 = normalizeCollabStateToV2(state, docType, unitId || (docType === 'xlsx' ? 'wb-1' : 'doc-1'), title)
  if (v2.kind === 'xlsx') {
    populateYDocFromWorkbook(Y, ydoc, v2.univerWorkbook, v2.title)
    return v2
  }
  ydoc.transact(() => {
    const meta = ydoc.getMap('meta')
    meta.set('schemaVersion', SCHEMA_VERSION)
    meta.set('kind', 'docx')
    meta.set('title', v2.title)
    meta.set('unitId', String(v2.univerDoc.id || unitId || 'doc-1'))
    const snap = ydoc.getMap('snapshot')
    snap.set('univerDoc', JSON.stringify(v2.univerDoc))
  })
  return v2
}

export function extractStateFromYDoc(ydoc, fallbackType, fallbackTitle, fallbackUnitId = '') {
  const meta = ydoc.getMap('meta')
  const kind = String(meta.get('kind') || fallbackType || 'docx')
  const title = String(meta.get('title') || fallbackTitle || '未命名协同文档')
  const unitId = String(meta.get('unitId') || fallbackUnitId || (kind === 'xlsx' ? 'wb-1' : 'doc-1'))

  if (kind === 'xlsx') {
    const wb = extractWorkbookFromYDoc(ydoc, unitId, title)
    return exportCollabStatePayload({ schemaVersion: SCHEMA_VERSION, kind: 'xlsx', title, univerWorkbook: wb }, 'xlsx', title)
  }

  let univerDoc = null
  const snap = ydoc.getMap('snapshot')
  const rawDoc = snap.get('univerDoc')
  if (typeof rawDoc === 'string' && rawDoc) {
    try {
      univerDoc = JSON.parse(rawDoc)
    } catch {}
  }
  if (!univerDoc || !univerDoc.body) {
    univerDoc = defaultUniverDocData(unitId, title)
  }
  return exportCollabStatePayload({ schemaVersion: SCHEMA_VERSION, kind: 'docx', title, univerDoc }, 'docx', title)
}

/**
 * 对 Docs 并发编辑执行开源 @univerjs/core JSONX Operational Transformation。
 * 返回 `{ ok, transformedActions, wasTransformed, nextDoc, error }`。
 */
export function applyDocOperation(room, { baseRev, actions, clientId, segmentId = '' }) {
  if (!actions) {
    return { ok: false, error: 'missing_actions', needResync: false }
  }
  const base = Number(baseRev)
  if (!Number.isFinite(base) || base < 0) {
    return { ok: false, error: 'invalid_base_rev', needResync: true }
  }
  if (base > room.rev) {
    return { ok: false, error: 'rev_ahead', needResync: true }
  }
  let transformed = structuredClone(actions)
  let wasTransformed = false

  if (base < room.rev) {
    const oldest = room.opHistory.length > 0 ? room.opHistory[0].rev : room.rev + 1
    if (base < oldest - 1) {
      return { ok: false, error: 'history_gap', needResync: true }
    }
    for (const prev of room.opHistory) {
      if (prev.rev <= base) continue
      if (prev.segmentId !== segmentId) continue
      try {
        transformed = JSONX.transform(transformed, prev.actions, 'right')
        wasTransformed = true
      } catch (err) {
        return { ok: false, error: `ot_transform_failed: ${err.message}`, needResync: true }
      }
      if (!transformed || (typeof JSONX.isNoop === 'function' && JSONX.isNoop(transformed))) {
        return { ok: true, noop: true, transformedActions: null, wasTransformed: true, nextDoc: room.univerDoc }
      }
    }
  }

  // 在隔离副本上先验证 JSONX.apply，避免异常污染权威文档
  const candidate = structuredClone(room.univerDoc)
  try {
    JSONX.apply(candidate, transformed)
  } catch (err) {
    return { ok: false, error: `ot_apply_failed: ${err.message}`, needResync: true }
  }
  if (!candidate || !candidate.body || typeof candidate.body.dataStream !== 'string') {
    return { ok: false, error: 'invalid_doc_postimage', needResync: true }
  }

  room.univerDoc = candidate
  room.rev += 1
  room.opHistory.push({
    rev: room.rev,
    clientId,
    segmentId,
    actions: structuredClone(transformed),
  })
  if (room.opHistory.length > MAX_OP_HISTORY) {
    room.opHistory.splice(0, room.opHistory.length - MAX_OP_HISTORY)
  }
  room.ydoc.transact(() => {
    room.ydoc.getMap('snapshot').set('univerDoc', JSON.stringify(room.univerDoc))
  }, clientId || 'server')

  return {
    ok: true,
    noop: false,
    transformedActions: transformed,
    wasTransformed,
    nextDoc: room.univerDoc,
  }
}

// ---- 静态资源缓存（含动态 Gzip + ETag 304）----

const assetCache = new Map() // relPath -> { mtimeMs, raw, gzip, etag, mime }

function loadBuildManifest(publicDir) {
  try {
    const p = path.join(publicDir, 'build-manifest.json')
    if (fs.existsSync(p)) {
      return JSON.parse(fs.readFileSync(p, 'utf8'))
    }
  } catch {}
  return { files: {} }
}

function getAssetEntry(publicDir, rel) {
  const abs = path.resolve(publicDir, rel)
  if (!abs.startsWith(publicDir + path.sep) || !fs.existsSync(abs)) {
    return null
  }
  const st = fs.statSync(abs)
  if (!st.isFile()) return null
  const cached = assetCache.get(abs)
  if (cached && cached.mtimeMs === st.mtimeMs && cached.raw.length === st.size) {
    return cached
  }
  const raw = fs.readFileSync(abs)
  const ext = path.extname(abs).toLowerCase()
  const mimeMap = {
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.woff2': 'font/woff2',
    '.woff': 'font/woff',
    '.png': 'image/png',
    '.json': 'application/json; charset=utf-8',
  }
  const mime = mimeMap[ext] || 'application/octet-stream'
  const etag = `"${crypto.createHash('sha256').update(raw).digest('hex').slice(0, 16)}"`
  const compressible = ext === '.js' || ext === '.css' || ext === '.svg' || ext === '.json'
  const gzip = compressible && raw.length > 1024 ? zlib.gzipSync(raw, { level: 6 }) : null
  const entry = { mtimeMs: st.mtimeMs, raw, gzip, etag, mime }
  assetCache.set(abs, entry)
  return entry
}

// ---- 工厂函数（支持单测独立实例化端口与数据目录）----

export function createCollabRuntime({
  dataDir = DATA_DIR,
  publicDir = PUBLIC_DIR,
  internalToken = INTERNAL_TOKEN,
  platformUrl = PLATFORM_URL,
} = {}) {
  fs.mkdirSync(dataDir, { recursive: true })
  const rooms = new Map()

  function isAuthorized(req) {
    if (!internalToken) return true
    const got = String(req.headers['x-dsh-internal-token'] || '').trim()
    return timingSafeMatch(got, internalToken)
  }

  function roomDiskPath(collabId) {
    const safe = String(collabId || '').replace(/[^a-zA-Z0-9._-]/g, '_')
    return path.join(dataDir, `${safe}.json`)
  }

  function extractRoomState(room) {
    if (room.doc_type === 'docx') {
      return exportCollabStatePayload(
        {
          schemaVersion: SCHEMA_VERSION,
          kind: 'docx',
          title: room.title,
          univerDoc: room.univerDoc,
        },
        'docx',
        room.title,
      )
    }
    return extractStateFromYDoc(room.ydoc, 'xlsx', room.title, room.unit_id)
  }

  function saveRoomDisk(room) {
    const state = extractRoomState(room)
    const payload = {
      schema_version: SCHEMA_VERSION,
      collab_id: room.collab_id,
      unit_id: room.unit_id,
      doc_type: room.doc_type,
      title: room.title,
      rev: room.rev,
      locked: room.locked,
      state,
      updated_at: new Date().toISOString(),
    }
    const dest = roomDiskPath(room.collab_id)
    const tmp = `${dest}.tmp.${crypto.randomBytes(4).toString('hex')}`
    fs.writeFileSync(tmp, JSON.stringify(payload), 'utf8')
    fs.renameSync(tmp, dest)
    return payload
  }

  async function flushRoomToPlatform(room, actor = 'univer-collab') {
    const snap = saveRoomDisk(room)
    if (!platformUrl || !internalToken) return
    try {
      await fetch(
        `${platformUrl}/api/internal/collab/docs/${encodeURIComponent(room.collab_id)}/commit`,
        {
          method: 'POST',
          headers: {
            'content-type': 'application/json',
            'x-dsh-internal-token': internalToken,
          },
          body: JSON.stringify({
            rev: room.rev,
            actor,
            state: snap.state,
          }),
        },
      )
    } catch (err) {
      console.warn(`[univer-collab] commit callback failed for ${room.collab_id}: ${err.message}`)
    }
  }

  function scheduleRoomCommit(room, actor) {
    room.lastActor = actor || room.lastActor || 'univer-collab'
    if (room.commitTimer) clearTimeout(room.commitTimer)
    room.commitTimer = setTimeout(() => {
      room.commitTimer = null
      flushRoomToPlatform(room, room.lastActor)
    }, 500)
  }

  function onlineUsersOf(room) {
    const list = []
    for (const c of room.clients.values()) {
      list.push({
        clientId: c.clientId,
        username: c.username,
        realName: c.realName,
        color: c.color,
        role: room.locked ? 'viewer' : c.role,
        cursor: c.cursor || null,
      })
    }
    return list
  }

  function broadcastJson(room, obj, exceptClientId = '') {
    const payload = JSON.stringify(obj)
    for (const c of room.clients.values()) {
      if (exceptClientId && c.clientId === exceptClientId) continue
      if (c.ws.readyState === 1) {
        c.ws.send(payload)
      }
    }
  }

  function getOrCreateRoom(initData) {
    const cid = String(initData.collab_id || '').trim()
    let room = rooms.get(cid)
    if (room) {
      if (typeof initData.locked === 'boolean') room.locked = initData.locked
      if (Array.isArray(initData.acl)) {
        room.acl = new Map(initData.acl.map((a) => [String(a.username), String(a.role || 'viewer')]))
      }
      return room
    }

    let diskState = null
    try {
      const dp = roomDiskPath(cid)
      if (fs.existsSync(dp)) {
        diskState = JSON.parse(fs.readFileSync(dp, 'utf8'))
      }
    } catch {}

    const diskRev = diskState ? Number(diskState.rev || 0) : 0
    const initRev = Number(initData.rev || 0)
    const diskIsV2 = Boolean(diskState && diskState.state && Number(diskState.state.schemaVersion || 0) >= 2)
    const initHasState = Boolean(
      initData.state && typeof initData.state === 'object' && Object.keys(initData.state).length > 0,
    )
    const initIsV2 = Boolean(initHasState && Number(initData.state.schemaVersion || 0) >= 2)
    // 若入参未带 state 则优先恢复磁盘；若磁盘 rev 严格更高则优先磁盘；若 rev 相同且入参已升级为更高保真 v2 而磁盘仍为旧 v1 则取入参 v2
    const useDisk = Boolean(
      diskState &&
        (!initHasState || diskRev > initRev || (diskRev === initRev && diskIsV2 && !initIsV2)),
    )

    const docType = String(initData.doc_type || (diskState && diskState.doc_type) || 'docx') === 'xlsx' ? 'xlsx' : 'docx'
    const title = String(initData.title || (diskState && diskState.title) || '未命名协同文档')
    const unitId = String(initData.unit_id || (diskState && diskState.unit_id) || `${docType}_${cid}`)
    const rawState = useDisk ? diskState.state : initData.state || {}
    const rev = useDisk ? diskRev : Math.max(1, initRev)

    const ydoc = new Y.Doc()
    const v2 = populateYDocFromState(ydoc, rawState, docType, title, unitId)

    room = {
      collab_id: cid,
      unit_id: unitId,
      doc_type: docType,
      title,
      rev,
      locked: Boolean(initData.locked),
      acl: new Map(
        (Array.isArray(initData.acl) ? initData.acl : []).map((a) => [
          String(a.username),
          String(a.role || 'viewer'),
        ]),
      ),
      univerDoc: docType === 'docx' ? v2.univerDoc : null,
      opHistory: [],
      ydoc,
      clients: new Map(),
      commitTimer: null,
      lastActor: 'univer-collab',
    }
    rooms.set(cid, room)
    saveRoomDisk(room)
    return room
  }

  function renderViewerHtml({ collabId, unitId, title, docType, username, realName, role, locked, publicBase, embedded }) {
    const basePrefix = String(publicBase || '').replace(/\/$/, '')
    const assetBase = `${basePrefix}/collab/assets`
    const wsPath = `${basePrefix}/collab/ws/${encodeURIComponent(collabId)}`
    const manifest = loadBuildManifest(publicDir)
    const verOf = (name) => {
      const h = manifest?.files?.[name]?.hash
      return h ? `?v=${h}` : ''
    }
    const isSheet = docType === 'xlsx'
    const bundleCss = isSheet ? 'collab-sheets.css' : 'collab-docs.css'
    const bundleJs = isSheet ? 'collab-sheets.js' : 'collab-docs.js'
    const boot = JSON.stringify({
      schemaVersion: SCHEMA_VERSION,
      collabId,
      unitId,
      title,
      docType,
      username,
      realName,
      role,
      locked: Boolean(locked),
      embedded: Boolean(embedded),
      wsPath,
    }).replace(/</g, '\\u003c')

  const safeAssetBase = escapeHtml(assetBase)
    return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>${escapeHtml(title)} - 多人实时协同</title>
  <link rel="stylesheet" href="${safeAssetBase}/${bundleCss}${verOf(bundleCss)}" />
  <link rel="stylesheet" href="${safeAssetBase}/collab-shell.css${verOf('collab-shell.css')}" />
</head>
<body class="${embedded ? 'is-embedded' : ''}">
  <div id="app" class="collab-shell"></div>
  <script>window.__DSH_COLLAB_BOOT__ = ${boot};</script>
  <script src="${safeAssetBase}/${bundleJs}${verOf(bundleJs)}"></script>
</body>
</html>`
  }

  const server = http.createServer(async (req, res) => {
    const parsed = new URL(req.url || '/', `http://${req.headers.host || '127.0.0.1'}`)
    const pathname = parsed.pathname

    if (pathname === '/healthz') {
      return sendJson(res, 200, {
        ok: true,
        service: 'univer-collab',
        mode: 'plan-b1-univer-oss-yjs',
        schema_version: SCHEMA_VERSION,
        univer_version: '1.6.3',
        rooms: rooms.size,
      })
    }

    if (!isAuthorized(req)) {
      return sendJson(res, 403, { error: 'internal token required' })
    }

    // GET /internal/assets/:file（支持 Gzip + ETag 304 强缓存）
    if (req.method === 'GET' && pathname.startsWith('/internal/assets/')) {
      const rel = pathname.slice('/internal/assets/'.length)
      if (!rel || rel.includes('..') || rel.includes('\\')) {
        return sendJson(res, 400, { error: 'invalid asset path' })
      }
      const entry = getAssetEntry(publicDir, rel)
      if (!entry) {
        return sendJson(res, 404, { error: 'asset not found' })
      }
      const inm = String(req.headers['if-none-match'] || '').trim()
      if (inm && inm === entry.etag) {
        res.writeHead(304, {
          etag: entry.etag,
          'cache-control': 'public, max-age=86400',
        })
        res.end()
        return
      }
      const acceptEnc = String(req.headers['accept-encoding'] || '')
      const useGzip = Boolean(entry.gzip && /\bgzip\b/i.test(acceptEnc))
      const body = useGzip ? entry.gzip : entry.raw
      const headers = {
        'content-type': entry.mime,
        'content-length': body.length,
        etag: entry.etag,
        vary: 'Accept-Encoding',
        'cache-control': 'public, max-age=86400',
      }
      if (useGzip) headers['content-encoding'] = 'gzip'
      res.writeHead(200, headers)
      res.end(body)
      return
    }

    // GET /internal/view/:collabId
    if (req.method === 'GET' && pathname.startsWith('/internal/view/')) {
      const cid = safeDecodeUriComponent(pathname.slice('/internal/view/'.length))
      if (cid === null || !cid) {
        return sendJson(res, 400, { error: 'invalid collab id' })
      }
      const room = rooms.get(cid)
      if (!room) {
        return sendJson(res, 404, { error: 'collab room not initialized' })
      }
      const username = String(req.headers['x-dsh-user'] || '').trim()
      let realName = username
      try {
        realName = decodeURIComponent(String(req.headers['x-dsh-real-name'] || '')) || username
      } catch {}
      const role = String(req.headers['x-dsh-collab-role'] || 'viewer').trim()
      const locked = String(req.headers['x-dsh-collab-locked'] || '0') === '1' || room.locked
      const publicBase = String(req.headers['x-dsh-public-base'] || '').trim()
      const embeddedHdr = String(req.headers['x-dsh-embedded'] || '').trim()
      const embeddedQ = String(parsed.searchParams.get('embedded') || '').trim()
      const embedded = embeddedHdr === '1' || embeddedQ === '1' || embeddedQ === 'true'
      const html = renderViewerHtml({
        collabId: cid,
        unitId: room.unit_id,
        title: room.title,
        docType: room.doc_type,
        username,
        realName,
        role,
        locked,
        publicBase,
        embedded,
      })
      const buf = Buffer.from(html, 'utf8')
      res.writeHead(200, {
        'content-type': 'text/html; charset=utf-8',
        'content-length': buf.length,
        'cache-control': 'no-store',
      })
      res.end(buf)
      return
    }

    // /internal/rooms/:collabId/(init|state|control|reset)
    const roomMatch = pathname.match(/^\/internal\/rooms\/([^/]+)\/(init|state|control|reset)$/)
    if (roomMatch) {
      const cid = safeDecodeUriComponent(roomMatch[1])
      if (cid === null || !cid) {
        return sendJson(res, 400, { error: 'invalid collab id' })
      }
      const action = roomMatch[2]

      if (action === 'init' && req.method === 'POST') {
        try {
          const body = await readJsonBody(req)
          const room = getOrCreateRoom({ ...body, collab_id: cid })
          return sendJson(res, 200, {
            ok: true,
            collab_id: room.collab_id,
            rev: room.rev,
            locked: room.locked,
            online_users: onlineUsersOf(room),
          })
        } catch (err) {
          return sendJson(res, 400, { error: err.message })
        }
      }

      const room = rooms.get(cid)
      if (!room) {
        return sendJson(res, 404, { error: 'room not found' })
      }

      if (action === 'state' && req.method === 'GET') {
        const state = extractRoomState(room)
        return sendJson(res, 200, {
          ok: true,
          collab_id: room.collab_id,
          rev: room.rev,
          locked: room.locked,
          online_users: onlineUsersOf(room),
          state,
        })
      }

      if (action === 'control' && req.method === 'POST') {
        try {
          const body = await readJsonBody(req)
          if (typeof body.locked === 'boolean') room.locked = body.locked
          if (Array.isArray(body.acl)) {
            room.acl = new Map(body.acl.map((a) => [String(a.username), String(a.role || 'viewer')]))
          }
          const removedSet = new Set(Array.isArray(body.removed_users) ? body.removed_users.map(String) : [])

          for (const c of Array.from(room.clients.values())) {
            if (removedSet.has(c.username) || (room.acl.size > 0 && !room.acl.has(c.username))) {
              try {
                c.ws.send(JSON.stringify({ type: 'acl_revoked', message: '您的协同访问权限已被收回' }))
                c.ws.close(4403, 'acl_revoked')
              } catch {}
              room.clients.delete(c.clientId)
              continue
            }
            const updatedRole = room.acl.get(c.username) || c.role
            c.role = updatedRole
            if (c.ws.readyState === 1) {
              c.ws.send(
                JSON.stringify({
                  type: 'room_control',
                  locked: room.locked,
                  role: room.locked ? 'viewer' : c.role,
                }),
              )
            }
          }
          broadcastJson(room, { type: 'presence', online_users: onlineUsersOf(room) })
          saveRoomDisk(room)
          return sendJson(res, 200, { ok: true, locked: room.locked, online_users: onlineUsersOf(room) })
        } catch (err) {
          return sendJson(res, 400, { error: err.message })
        }
      }

      if (action === 'reset' && req.method === 'POST') {
        try {
          const body = await readJsonBody(req)
          const nextRev = Number(body.rev || room.rev + 1)
          const nextYDoc = new Y.Doc()
          const v2 = populateYDocFromState(nextYDoc, body.state || {}, room.doc_type, room.title, room.unit_id)
          room.ydoc = nextYDoc
          room.univerDoc = room.doc_type === 'docx' ? v2.univerDoc : null
          room.opHistory = []
          room.rev = nextRev
          const encoded =
            room.doc_type === 'xlsx'
              ? Buffer.from(Y.encodeStateAsUpdate(room.ydoc)).toString('base64')
              : null
          broadcastJson(room, {
            type: 'room_reset',
            rev: room.rev,
            doc_snapshot: room.doc_type === 'docx' ? room.univerDoc : null,
            yjs_state_b64: encoded,
          })
          saveRoomDisk(room)
          return sendJson(res, 200, { ok: true, rev: room.rev })
        } catch (err) {
          return sendJson(res, 400, { error: err.message })
        }
      }
    }

    sendJson(res, 404, { error: 'not found' })
  })

  const wss = new WebSocketServer({ noServer: true, maxPayload: 24 * 1024 * 1024 })

  server.on('upgrade', (req, socket, head) => {
    if (!isAuthorized(req)) {
      socket.write('HTTP/1.1 403 Forbidden\r\n\r\n')
      socket.destroy()
      return
    }
    const parsed = new URL(req.url || '/', `http://${req.headers.host || '127.0.0.1'}`)
    const m = parsed.pathname.match(/^\/internal\/ws\/([^/]+)$/)
    if (!m) {
      socket.write('HTTP/1.1 404 Not Found\r\n\r\n')
      socket.destroy()
      return
    }
    const cid = safeDecodeUriComponent(m[1])
    if (cid === null || !cid) {
      socket.write('HTTP/1.1 400 Bad Request\r\n\r\n')
      socket.destroy()
      return
    }
    const room = rooms.get(cid)
    if (!room) {
      socket.write('HTTP/1.1 404 Not Found\r\n\r\n')
      socket.destroy()
      return
    }
    wss.handleUpgrade(req, socket, head, (ws) => {
      wss.emit('connection', ws, req, room)
    })
  })

  wss.on('connection', (ws, req, room) => {
    const clientId = crypto.randomBytes(6).toString('hex')
    const username = String(req.headers['x-dsh-user'] || 'anonymous').trim()
    let realName = username
    try {
      realName = decodeURIComponent(String(req.headers['x-dsh-real-name'] || '')) || username
    } catch {}
    const role = String(req.headers['x-dsh-collab-role'] || 'viewer').trim()
    const color = colorForUser(username)

    const client = {
      clientId,
      ws,
      username,
      realName,
      color,
      role,
      cursor: null,
    }
    room.clients.set(clientId, client)

    const initUpdateB64 =
      room.doc_type === 'xlsx'
        ? Buffer.from(Y.encodeStateAsUpdate(room.ydoc)).toString('base64')
        : null
    ws.send(
      JSON.stringify({
        type: 'init',
        schema_version: SCHEMA_VERSION,
        collab_id: room.collab_id,
        unit_id: room.unit_id,
        doc_type: room.doc_type,
        title: room.title,
        rev: room.rev,
        locked: room.locked,
        role: room.locked ? 'viewer' : client.role,
        self: { clientId, username, realName, color },
        doc_snapshot: room.doc_type === 'docx' ? room.univerDoc : null,
        yjs_state_b64: initUpdateB64,
        online_users: onlineUsersOf(room),
      }),
    )
    broadcastJson(room, { type: 'presence', online_users: onlineUsersOf(room) }, clientId)

    const checkWritable = () => {
      if (room.locked) {
        ws.send(
          JSON.stringify({
            type: 'error',
            code: 'room_locked',
            message: '当前协同文档已锁定为只读，修改未保存',
          }),
        )
        return false
      }
      if (client.role !== 'editor') {
        ws.send(
          JSON.stringify({
            type: 'error',
            code: 'read_only',
            message: '您当前为只读查看权限，无法编辑文档',
          }),
        )
        return false
      }
      return true
    }

    ws.on('message', (rawMsg) => {
      let msg
      try {
        msg = JSON.parse(rawMsg.toString('utf8'))
      } catch {
        return
      }
      if (!msg || typeof msg !== 'object') return

      if (msg.type === 'cursor') {
        const cur = msg.cursor
        if (cur !== null && cur !== undefined) {
          if (typeof cur !== 'object' || Array.isArray(cur)) return
          try {
            if (JSON.stringify(cur).length > 512) return
          } catch {
            return
          }
          client.cursor = cur
        } else {
          client.cursor = null
        }
        broadcastJson(room, { type: 'presence', online_users: onlineUsersOf(room) }, clientId)
        return
      }

      if (msg.type === 'doc_resync_request') {
        if (room.doc_type === 'docx') {
          ws.send(
            JSON.stringify({
              type: 'doc_resync',
              rev: room.rev,
              doc_snapshot: room.univerDoc,
              reason: 'client_request',
            }),
          )
        }
        return
      }

      // Word (Univer Docs) 字符级 OT 原子操作
      if (msg.type === 'doc_op') {
        if (!checkWritable()) return
        if (room.doc_type !== 'docx') return
        const res = applyDocOperation(room, {
          baseRev: msg.base_rev,
          actions: msg.actions,
          clientId,
          segmentId: String(msg.segment_id || ''),
        })
        if (!res.ok) {
          if (res.needResync) {
            ws.send(
              JSON.stringify({
                type: 'doc_resync',
                rev: room.rev,
                doc_snapshot: room.univerDoc,
                reason: res.error,
              }),
            )
          } else {
            ws.send(JSON.stringify({ type: 'error', code: 'bad_doc_op', message: res.error || '文档操作非法' }))
          }
          return
        }
        if (res.noop) {
          ws.send(JSON.stringify({ type: 'ack', rev: room.rev, op_id: msg.op_id || '' }))
          return
        }
        broadcastJson(
          room,
          {
            type: 'doc_op',
            rev: room.rev,
            from: clientId,
            op_id: msg.op_id || '',
            segment_id: String(msg.segment_id || ''),
            actions: res.transformedActions,
          },
          clientId,
        )
        ws.send(JSON.stringify({ type: 'ack', rev: room.rev, op_id: msg.op_id || '' }))
        scheduleRoomCommit(room, username)
        return
      }

      // Word (Univer Docs) 结构全量快照同步兜底（如复杂页面设置/样式表更新）
      if (msg.type === 'doc_snapshot_sync') {
        if (!checkWritable()) return
        if (room.doc_type !== 'docx') return
        if (typeof msg.base_rev === 'number' && Number.isFinite(msg.base_rev) && msg.base_rev < room.rev) {
          ws.send(
            JSON.stringify({
              type: 'doc_resync',
              rev: room.rev,
              doc_snapshot: room.univerDoc,
              reason: 'stale_snapshot',
            }),
          )
          return
        }
        const snap = msg.doc_snapshot
        if (!snap || typeof snap !== 'object' || !snap.body || typeof snap.body.dataStream !== 'string') {
          ws.send(JSON.stringify({ type: 'error', code: 'bad_snapshot', message: '文档快照结构无效' }))
          return
        }
        room.univerDoc = { ...structuredClone(snap), id: room.unit_id }
        room.rev += 1
        room.opHistory = []
        room.ydoc.transact(() => {
          room.ydoc.getMap('snapshot').set('univerDoc', JSON.stringify(room.univerDoc))
        }, clientId)
        broadcastJson(
          room,
          {
            type: 'doc_resync',
            rev: room.rev,
            from: clientId,
            doc_snapshot: room.univerDoc,
          },
          clientId,
        )
        ws.send(JSON.stringify({ type: 'ack', rev: room.rev, op_id: msg.op_id || '' }))
        scheduleRoomCommit(room, username)
        return
      }

      // Excel (Univer Sheets) Yjs CRDT 增量同步
      if (msg.type === 'yjs_update') {
        if (!checkWritable()) return
        const b64 = String(msg.update_b64 || '')
        if (!b64) return
        try {
          const updateBuf = new Uint8Array(Buffer.from(b64, 'base64'))
          Y.applyUpdate(room.ydoc, updateBuf, clientId)
          room.rev += 1
          broadcastJson(
            room,
            { type: 'yjs_update', update_b64: b64, rev: room.rev, from: clientId },
            clientId,
          )
          ws.send(JSON.stringify({ type: 'ack', rev: room.rev }))
          scheduleRoomCommit(room, username)
        } catch (err) {
          ws.send(JSON.stringify({ type: 'error', code: 'bad_update', message: err.message }))
        }
      }
    })

    ws.on('close', () => {
      room.clients.delete(clientId)
      broadcastJson(room, { type: 'presence', online_users: onlineUsersOf(room) })
      if (room.clients.size === 0 && room.commitTimer) {
        clearTimeout(room.commitTimer)
        room.commitTimer = null
        flushRoomToPlatform(room, room.lastActor)
      }
    })
  })

  server.on('close', () => {
    for (const room of rooms.values()) {
      if (room.commitTimer) {
        clearTimeout(room.commitTimer)
        room.commitTimer = null
      }
    }
  })

  return { server, wss, rooms, getOrCreateRoom, extractRoomState, saveRoomDisk }
}

const isMainEntry =
  Boolean(process.argv[1]) && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)

if (isMainEntry) {
  if (!INTERNAL_TOKEN && process.env.DSH_COLLAB_ALLOW_ANON !== '1') {
    console.error(
      '[univer-collab] FATAL: DSH_COLLAB_INTERNAL_TOKEN (or DSH_PLATFORM_API_TOKEN) must be configured (set DSH_COLLAB_ALLOW_ANON=1 only for isolated local dev).',
    )
    process.exit(1)
  }
  const runtime = createCollabRuntime()
  runtime.server.listen(PORT, HOST, () => {
    console.log(
      `[univer-collab] Plan B1 open-source Univer 1.6.3 + Yjs/JSONX sync engine listening on http://${HOST}:${PORT}`,
    )
  })
}
