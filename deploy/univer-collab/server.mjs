import crypto from 'node:crypto'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { WebSocketServer } from 'ws'
import * as Y from 'yjs'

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

function isAuthorized(req) {
  if (!INTERNAL_TOKEN) return true
  const got = String(req.headers['x-dsh-internal-token'] || '').trim()
  return timingSafeMatch(got, INTERNAL_TOKEN)
}

function readJsonBody(req, maxBytes = 25 * 1024 * 1024) {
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

// ---- Y.Doc <-> 平台结构化文档状态双向映射（Plan B1）----

export function populateYDocFromState(ydoc, state, docType, title) {
  ydoc.transact(() => {
    const meta = ydoc.getMap('meta')
    meta.set('kind', docType === 'xlsx' ? 'xlsx' : 'docx')
    meta.set('title', String((state && state.title) || title || '未命名协同文档'))

    if (docType === 'xlsx') {
      const sheetOrder = ydoc.getArray('sheetOrder')
      if (sheetOrder.length > 0) sheetOrder.delete(0, sheetOrder.length)
      const sheetsMap = ydoc.getMap('sheets')
      for (const k of Array.from(sheetsMap.keys())) sheetsMap.delete(k)

      const rawSheets =
        state && Array.isArray(state.sheets) && state.sheets.length > 0
          ? state.sheets
          : [{ id: 'sheet-1', name: 'Sheet1', rows: [['', '', '', '']], merges: [], colWidths: {} }]

      for (let i = 0; i < rawSheets.length; i += 1) {
        const sh = rawSheets[i] || {}
        const sid = String(sh.id || `sheet-${i + 1}`)
        sheetOrder.push([sid])
        const sm = new Y.Map()
        const rows = Array.isArray(sh.rows) ? sh.rows : []
        const rowCount = Math.max(rows.length, 20)
        const colCount = Math.max(
          rows.reduce((m, r) => Math.max(m, Array.isArray(r) ? r.length : 0), 0),
          8,
        )
        sm.set('name', String(sh.name || `Sheet${i + 1}`))
        sm.set('rowCount', rowCount)
        sm.set('colCount', colCount)
        sm.set('merges', JSON.stringify(Array.isArray(sh.merges) ? sh.merges : []))
        sm.set('colWidths', JSON.stringify(sh.colWidths && typeof sh.colWidths === 'object' ? sh.colWidths : {}))
        const cells = new Y.Map()
        for (let r = 0; r < rows.length; r += 1) {
          const rowVals = Array.isArray(rows[r]) ? rows[r] : []
          for (let c = 0; c < rowVals.length; c += 1) {
            const v = rowVals[c]
            if (v !== '' && v !== null && v !== undefined) {
              cells.set(`${r}:${c}`, v)
            }
          }
        }
        sm.set('cells', cells)
        sheetsMap.set(sid, sm)
      }
      return
    }

    // docx
    const blockOrder = ydoc.getArray('blockOrder')
    if (blockOrder.length > 0) blockOrder.delete(0, blockOrder.length)
    const blocksMap = ydoc.getMap('blocks')
    for (const k of Array.from(blocksMap.keys())) blocksMap.delete(k)

    const rawBlocks =
      state && Array.isArray(state.blocks) && state.blocks.length > 0
        ? state.blocks
        : [{ id: 'b1', type: 'paragraph', text: '' }]

    for (let i = 0; i < rawBlocks.length; i += 1) {
      const blk = rawBlocks[i] || {}
      const bid = String(blk.id || `b${i + 1}`)
      blockOrder.push([bid])
      const bm = new Y.Map()
      const btype = String(blk.type || 'paragraph')
      bm.set('type', btype)
      if (btype === 'heading') {
        bm.set('level', Number(blk.level || 1))
        const yt = new Y.Text()
        yt.insert(0, String(blk.text || ''))
        bm.set('text', yt)
      } else if (btype === 'table') {
        const yRows = new Y.Array()
        const rawRows = Array.isArray(blk.rows) && blk.rows.length > 0 ? blk.rows : [['', '']]
        for (const r of rawRows) {
          const yRow = new Y.Array()
          const arr = Array.isArray(r) ? r : ['']
          for (const cellVal of arr) {
            const yCell = new Y.Text()
            yCell.insert(0, String(cellVal ?? ''))
            yRow.push([yCell])
          }
          yRows.push([yRow])
        }
        bm.set('rows', yRows)
      } else {
        const yt = new Y.Text()
        yt.insert(0, String(blk.text || ''))
        bm.set('text', yt)
      }
      blocksMap.set(bid, bm)
    }
  })
}

export function extractStateFromYDoc(ydoc, fallbackType, fallbackTitle) {
  const meta = ydoc.getMap('meta')
  const kind = String(meta.get('kind') || fallbackType || 'docx')
  const title = String(meta.get('title') || fallbackTitle || '未命名协同文档')

  if (kind === 'xlsx') {
    const sheetOrder = ydoc.getArray('sheetOrder').toArray()
    const sheetsMap = ydoc.getMap('sheets')
    const sheets = []
    for (const sid of sheetOrder) {
      const sm = sheetsMap.get(sid)
      if (!sm) continue
      const rowCount = Math.max(1, Number(sm.get('rowCount') || 20))
      const colCount = Math.max(1, Number(sm.get('colCount') || 8))
      const cells = sm.get('cells')
      let maxUsedR = 0
      let maxUsedC = 0
      if (cells && typeof cells.forEach === 'function') {
        cells.forEach((v, k) => {
          if (v === '' || v === null || v === undefined) return
          const parts = String(k).split(':')
          const rr = Number(parts[0])
          const cc = Number(parts[1])
          if (Number.isFinite(rr) && Number.isFinite(cc)) {
            if (rr + 1 > maxUsedR) maxUsedR = rr + 1
            if (cc + 1 > maxUsedC) maxUsedC = cc + 1
          }
        })
      }
      const effRows = Math.max(maxUsedR || 1, Math.min(rowCount, Math.max(maxUsedR, 1)))
      const effCols = Math.max(maxUsedC || 1, Math.min(colCount, Math.max(maxUsedC, 1)))
      const rows = []
      for (let r = 0; r < effRows; r += 1) {
        const rowVals = []
        for (let c = 0; c < effCols; c += 1) {
          const val = cells ? cells.get(`${r}:${c}`) : ''
          rowVals.push(val === undefined || val === null ? '' : val)
        }
        rows.push(rowVals)
      }
      let merges = []
      let colWidths = {}
      try {
        merges = JSON.parse(String(sm.get('merges') || '[]'))
      } catch {}
      try {
        colWidths = JSON.parse(String(sm.get('colWidths') || '{}'))
      } catch {}
      sheets.push({
        id: String(sid),
        name: String(sm.get('name') || 'Sheet1'),
        rows,
        merges: Array.isArray(merges) ? merges : [],
        colWidths: colWidths && typeof colWidths === 'object' ? colWidths : {},
      })
    }
    return { kind: 'xlsx', title, sheets }
  }

  const blockOrder = ydoc.getArray('blockOrder').toArray()
  const blocksMap = ydoc.getMap('blocks')
  const blocks = []
  for (const bid of blockOrder) {
    const bm = blocksMap.get(bid)
    if (!bm) continue
    const btype = String(bm.get('type') || 'paragraph')
    if (btype === 'heading') {
      const yt = bm.get('text')
      blocks.push({
        id: String(bid),
        type: 'heading',
        level: Number(bm.get('level') || 1),
        text: yt ? yt.toString() : '',
      })
    } else if (btype === 'table') {
      const yRows = bm.get('rows')
      const rows = []
      if (yRows) {
        for (let r = 0; r < yRows.length; r += 1) {
          const yRow = yRows.get(r)
          const rowVals = []
          if (yRow) {
            for (let c = 0; c < yRow.length; c += 1) {
              const yCell = yRow.get(c)
              rowVals.push(yCell ? yCell.toString() : '')
            }
          }
          rows.push(rowVals)
        }
      }
      blocks.push({ id: String(bid), type: 'table', rows })
    } else {
      const yt = bm.get('text')
      blocks.push({
        id: String(bid),
        type: 'paragraph',
        text: yt ? yt.toString() : '',
      })
    }
  }
  return { kind: 'docx', title, blocks }
}

// ---- 内存房间管理与异步落盘/平台回写 ----

const rooms = new Map()

function roomDiskPath(collabId) {
  const safe = String(collabId || '').replace(/[^a-zA-Z0-9._-]/g, '_')
  return path.join(DATA_DIR, `${safe}.json`)
}

function saveRoomDisk(room) {
  const payload = {
    collab_id: room.collab_id,
    unit_id: room.unit_id,
    doc_type: room.doc_type,
    title: room.title,
    rev: room.rev,
    locked: room.locked,
    state: extractStateFromYDoc(room.ydoc, room.doc_type, room.title),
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
  if (!PLATFORM_URL || !INTERNAL_TOKEN) return
  try {
    await fetch(
      `${PLATFORM_URL}/api/internal/collab/docs/${encodeURIComponent(room.collab_id)}/commit`,
      {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          'x-dsh-internal-token': INTERNAL_TOKEN,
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

  // 若本地磁盘已有更高版本，优先恢复
  let diskState = null
  try {
    const dp = roomDiskPath(cid)
    if (fs.existsSync(dp)) {
      diskState = JSON.parse(fs.readFileSync(dp, 'utf8'))
    }
  } catch {}

  const useDisk = diskState && Number(diskState.rev || 0) > Number(initData.rev || 0)
  const docType = String(initData.doc_type || (diskState && diskState.doc_type) || 'docx')
  const title = String(initData.title || (diskState && diskState.title) || '未命名协同文档')
  const state = useDisk ? diskState.state : initData.state || {}
  const rev = useDisk ? Number(diskState.rev) : Number(initData.rev || 1)

  const ydoc = new Y.Doc()
  populateYDocFromState(ydoc, state, docType, title)

  room = {
    collab_id: cid,
    unit_id: String(initData.unit_id || ''),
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
    ydoc,
    clients: new Map(),
    commitTimer: null,
    lastActor: 'univer-collab',
  }
  rooms.set(cid, room)
  saveRoomDisk(room)
  return room
}

function renderViewerHtml({ collabId, title, docType, username, realName, role, locked, publicBase }) {
  const basePrefix = String(publicBase || '').replace(/\/$/, '')
  const assetBase = `${basePrefix}/collab/assets`
  const wsPath = `${basePrefix}/collab/ws/${encodeURIComponent(collabId)}`
  const boot = JSON.stringify({
    collabId,
    title,
    docType,
    username,
    realName,
    role,
    locked: Boolean(locked),
    wsPath,
  }).replace(/</g, '\\u003c')

  return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>${escapeHtml(title)} - 实时协同编辑</title>
  <link rel="stylesheet" href="${assetBase}/collab-client.css" />
</head>
<body>
  <div id="app" class="collab-shell"></div>
  <script>window.__DSH_COLLAB_BOOT__ = ${boot};</script>
  <script src="${assetBase}/collab-client.js"></script>
</body>
</html>`
}

// ---- HTTP + WebSocket Server ----

const server = http.createServer(async (req, res) => {
  const parsed = new URL(req.url || '/', `http://${req.headers.host || '127.0.0.1'}`)
  const pathname = parsed.pathname

  if (pathname === '/healthz') {
    return sendJson(res, 200, {
      ok: true,
      service: 'univer-collab',
      mode: 'plan-b1-oss-yjs',
      rooms: rooms.size,
    })
  }

  if (!isAuthorized(req)) {
    return sendJson(res, 403, { error: 'internal token required' })
  }

  // GET /internal/assets/:file
  if (req.method === 'GET' && pathname.startsWith('/internal/assets/')) {
    const rel = pathname.slice('/internal/assets/'.length)
    if (!rel || rel.includes('..') || rel.includes('\\')) {
      return sendJson(res, 400, { error: 'invalid asset path' })
    }
    const abs = path.resolve(PUBLIC_DIR, rel)
    if (!abs.startsWith(PUBLIC_DIR + path.sep) || !fs.existsSync(abs)) {
      return sendJson(res, 404, { error: 'asset not found' })
    }
    const ext = path.extname(abs).toLowerCase()
    const mime =
      ext === '.js'
        ? 'application/javascript; charset=utf-8'
        : ext === '.css'
          ? 'text/css; charset=utf-8'
          : 'application/octet-stream'
    const buf = fs.readFileSync(abs)
    res.writeHead(200, { 'content-type': mime, 'content-length': buf.length })
    res.end(buf)
    return
  }

  // GET /internal/view/:collabId
  if (req.method === 'GET' && pathname.startsWith('/internal/view/')) {
    const cid = decodeURIComponent(pathname.slice('/internal/view/'.length))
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
    const html = renderViewerHtml({
      collabId: cid,
      title: room.title,
      docType: room.doc_type,
      username,
      realName,
      role,
      locked,
      publicBase,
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
    const cid = decodeURIComponent(roomMatch[1])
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
      const state = extractStateFromYDoc(room.ydoc, room.doc_type, room.title)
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
        populateYDocFromState(nextYDoc, body.state || {}, room.doc_type, room.title)
        room.ydoc = nextYDoc
        room.rev = nextRev
        const encoded = Buffer.from(Y.encodeStateAsUpdate(room.ydoc)).toString('base64')
        broadcastJson(room, { type: 'room_reset', rev: room.rev, yjs_state_b64: encoded })
        saveRoomDisk(room)
        return sendJson(res, 200, { ok: true, rev: room.rev })
      } catch (err) {
        return sendJson(res, 400, { error: err.message })
      }
    }
  }

  sendJson(res, 404, { error: 'not found' })
})

const wss = new WebSocketServer({ noServer: true, maxPayload: 16 * 1024 * 1024 })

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
  const cid = decodeURIComponent(m[1])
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

  const initUpdateB64 = Buffer.from(Y.encodeStateAsUpdate(room.ydoc)).toString('base64')
  ws.send(
    JSON.stringify({
      type: 'init',
      collab_id: room.collab_id,
      unit_id: room.unit_id,
      doc_type: room.doc_type,
      title: room.title,
      rev: room.rev,
      locked: room.locked,
      role: room.locked ? 'viewer' : client.role,
      self: { clientId, username, realName, color },
      yjs_state_b64: initUpdateB64,
      online_users: onlineUsersOf(room),
    }),
  )
  broadcastJson(room, { type: 'presence', online_users: onlineUsersOf(room) }, clientId)

  ws.on('message', (rawMsg) => {
    let msg
    try {
      msg = JSON.parse(rawMsg.toString('utf8'))
    } catch {
      return
    }
    if (!msg || typeof msg !== 'object') return

    if (msg.type === 'cursor') {
      client.cursor = msg.cursor || null
      broadcastJson(room, { type: 'presence', online_users: onlineUsersOf(room) })
      return
    }

    if (msg.type === 'yjs_update') {
      if (room.locked) {
        ws.send(
          JSON.stringify({
            type: 'error',
            code: 'room_locked',
            message: '当前协同文档已锁定为只读，修改未保存',
          }),
        )
        return
      }
      if (client.role !== 'editor') {
        ws.send(
          JSON.stringify({
            type: 'error',
            code: 'read_only',
            message: '您当前为只读查看权限，无法编辑文档',
          }),
        )
        return
      }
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

server.listen(PORT, HOST, () => {
  console.log(`[univer-collab] Plan B1 open-source Yjs sync engine listening on http://${HOST}:${PORT}`)
})
