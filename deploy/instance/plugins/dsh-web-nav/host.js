// dsh-web-nav 宿主侧：提供账号级跨会话个人长期记忆（直接读写 meow-memory SQLite WAL 数据库）的 CRUD 与时间线接口。
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'

export const name = 'dsh-web-nav'
export const inject = {
  connection: { required: false },
}

const { isCrossSiteWrite } = await import(
  fs.existsSync('/opt/dsh-web/host-csrf.mjs')
    ? '/opt/dsh-web/host-csrf.mjs'
    : new URL('../../host-csrf.mjs', import.meta.url).href
)
const { buildRedactedTraceExport } = await import(
  fs.existsSync('/opt/dsh-web/trace-export.mjs')
    ? '/opt/dsh-web/trace-export.mjs'
    : new URL('../../trace-export.mjs', import.meta.url).href
)

export { isCrossSiteWrite, buildRedactedTraceExport }

export const MEMORY_CATEGORIES = [
  { key: 'user', label: '个人画像', desc: '关于我的身份、岗位与长期背景', hasProject: false, hasGoal: false },
  { key: 'soul', label: '沟通风格', desc: '期望的回复语气、结构与互动习惯', hasProject: false, hasGoal: false },
  { key: 'rules', label: '规则偏好', desc: '格式规范、写作标准与必须遵循的准则', hasProject: true, hasGoal: false },
  { key: 'fact', label: '常用事实', desc: '长期有效的业务事实、指标口径与环境知识', hasProject: true, hasGoal: false },
  { key: 'project', label: '专项背景', desc: '特定专项或数字员工场景下的上下文', hasProject: true, projectRequired: true, hasGoal: false },
  { key: 'lesson', label: '经验教训', desc: '避坑记录、排查心得与最佳实践', hasProject: true, hasGoal: false },
  { key: 'topic', label: '持续话题', desc: '正在跟进的周期事项与长期目标', hasProject: true, hasGoal: true },
]

const CATEGORY_MAP = new Map(MEMORY_CATEGORIES.map((c) => [c.key, c]))

const COMMON_COLS_DDL = `
  id TEXT PRIMARY KEY,
  title TEXT,
  content TEXT NOT NULL,
  importance INTEGER NOT NULL DEFAULT 1,
  keywords TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active',
  source_session TEXT,
  hit_count INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  last_accessed_at INTEGER,
  editHistory_infoFrom TEXT
`

const SCHEMA_DDL = [
  `CREATE TABLE IF NOT EXISTS user (${COMMON_COLS_DDL})`,
  `CREATE TABLE IF NOT EXISTS soul (${COMMON_COLS_DDL})`,
  `CREATE TABLE IF NOT EXISTS rules (${COMMON_COLS_DDL}, project TEXT)`,
  `CREATE TABLE IF NOT EXISTS fact (${COMMON_COLS_DDL}, project TEXT)`,
  `CREATE TABLE IF NOT EXISTS project (${COMMON_COLS_DDL}, project TEXT NOT NULL, subcategory TEXT)`,
  `CREATE TABLE IF NOT EXISTS lesson (${COMMON_COLS_DDL}, corrected INTEGER NOT NULL DEFAULT 0, project TEXT)`,
  `CREATE TABLE IF NOT EXISTS topic (${COMMON_COLS_DDL}, goal TEXT, project TEXT)`,
  `CREATE TABLE IF NOT EXISTS dream_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at INTEGER NOT NULL,
    summary TEXT,
    changes TEXT,
    note TEXT
  )`,
]

export function resolveMemoryDbPath(overridePath) {
  if (overridePath) return path.resolve(String(overridePath))
  if (process.env.DSH_MEMORY_DB_PATH) return path.resolve(process.env.DSH_MEMORY_DB_PATH)
  const wsRoot = path.resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
  return path.join(wsRoot, '.dsh-meow', 'memory.db')
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store',
    },
  })
}

function parseKeywords(raw) {
  if (Array.isArray(raw)) {
    return raw.map((x) => String(x || '').trim()).filter(Boolean).slice(0, 24)
  }
  if (typeof raw === 'string') {
    const trimmed = raw.trim()
    if (!trimmed) return []
    try {
      const parsed = JSON.parse(trimmed)
      if (Array.isArray(parsed)) {
        return parsed.map((x) => String(x || '').trim()).filter(Boolean).slice(0, 24)
      }
    } catch {
      return trimmed
        .split(/[,，、\n]+/)
        .map((s) => s.trim())
        .filter(Boolean)
        .slice(0, 24)
    }
  }
  return []
}

function normalizeImportance(val, fallback = 2) {
  const n = Number(val)
  if (!Number.isFinite(n)) return fallback
  return Math.max(1, Math.min(3, Math.round(n)))
}

function normalizeProjectValue(catMeta, rawProject) {
  if (!catMeta.hasProject) return null
  const val = String(rawProject || '').trim()
  if (!val || val === 'global' || val === '全局') {
    return catMeta.projectRequired ? '全局' : null
  }
  return val.slice(0, 80)
}

function todayStamp(ts = Date.now()) {
  const d = new Date(ts)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`
}

function parseSourceLabel(editHistory, isCreate = false) {
  const text = String(editHistory || '').trim()
  if (!text) return isCreate ? '会话沉淀' : '记忆更新'
  const parts = text.split(';').map((s) => s.trim()).filter(Boolean)
  const last = parts[parts.length - 1] || text
  if (/^user-create/i.test(last)) return '手动新增'
  if (/^user-edit/i.test(last)) return '手动编辑'
  if (/^jot-/i.test(last)) return '对话即时记住'
  if (/^reflect-/i.test(last)) return '对话复盘沉淀'
  if (/^dream-/i.test(last)) return '自动整理归并'
  return isCreate ? '自动沉淀' : '自动更新'
}

function openDb(dbPath, { createIfMissing = false } = {}) {
  const resolved = resolveMemoryDbPath(dbPath)
  const exists = fs.existsSync(resolved)
  if (!exists && !createIfMissing) {
    return { db: null, dbPath: resolved, exists: false }
  }
  if (!exists) {
    fs.mkdirSync(path.dirname(resolved), { recursive: true })
  }
  const db = new DatabaseSync(resolved)
  db.exec('PRAGMA busy_timeout = 5000;')
  if (createIfMissing) {
    db.exec('PRAGMA journal_mode = WAL;')
    for (const ddl of SCHEMA_DDL) {
      db.exec(ddl)
    }
  }
  return { db, dbPath: resolved, exists: true }
}

function listExistingTables(db) {
  const rows = db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all()
  return new Set(rows.map((r) => String(r.name || '')))
}

function mapRow(catMeta, row) {
  const rawProj = catMeta.hasProject ? String(row.project || '').trim() : ''
  const project = rawProj && rawProj !== '全局' ? rawProj : ''
  return {
    id: String(row.id || ''),
    category: catMeta.key,
    category_label: catMeta.label,
    title: row.title ? String(row.title) : '',
    content: String(row.content || ''),
    importance: normalizeImportance(row.importance, 1),
    keywords: parseKeywords(row.keywords),
    status: String(row.status || 'active'),
    project,
    goal: catMeta.hasGoal && row.goal ? String(row.goal) : '',
    source_session: row.source_session ? String(row.source_session) : '',
    hit_count: Number(row.hit_count || 0),
    created_at: Number(row.created_at || 0),
    updated_at: Number(row.updated_at || row.created_at || 0),
    edit_history: row.editHistory_infoFrom ? String(row.editHistory_infoFrom) : '',
    source_label: parseSourceLabel(row.editHistory_infoFrom, Number(row.created_at) === Number(row.updated_at)),
  }
}

export function listMemories(opts = {}) {
  const {
    dbPath,
    category = 'all',
    project = 'all',
    q = '',
    status = 'active',
  } = opts
  const { db, exists } = openDb(dbPath, { createIfMissing: false })
  const emptyCounts = Object.fromEntries(MEMORY_CATEGORIES.map((c) => [c.key, 0]))
  if (!db || !exists) {
    return {
      ok: true,
      db_exists: false,
      total: 0,
      counts: emptyCounts,
      projects: [],
      categories: MEMORY_CATEGORIES,
      items: [],
    }
  }
  try {
    const tables = listExistingTables(db)
    const allItems = []
    const counts = { ...emptyCounts }
    const projectSet = new Set()

    for (const catMeta of MEMORY_CATEGORIES) {
      if (!tables.has(catMeta.key)) continue
      const sql = status === 'all'
        ? `SELECT * FROM "${catMeta.key}" ORDER BY updated_at DESC`
        : `SELECT * FROM "${catMeta.key}" WHERE status = ? ORDER BY updated_at DESC`
      const rows = status === 'all' ? db.prepare(sql).all() : db.prepare(sql).all(status)
      counts[catMeta.key] = rows.length
      for (const row of rows) {
        const mapped = mapRow(catMeta, row)
        if (mapped.project) projectSet.add(mapped.project)
        allItems.push(mapped)
      }
    }

    const total = allItems.length
    const qLower = String(q || '').trim().toLowerCase()
    const filtered = allItems.filter((item) => {
      if (category && category !== 'all' && item.category !== category) return false
      if (project && project !== 'all') {
        if (project === 'global') {
          if (item.project) return false
        } else if (item.project !== project) {
          return false
        }
      }
      if (qLower) {
        const hay = `${item.title} ${item.content} ${item.project} ${item.goal} ${item.keywords.join(' ')}`.toLowerCase()
        if (!hay.includes(qLower)) return false
      }
      return true
    })

    filtered.sort((a, b) => (b.updated_at - a.updated_at) || (b.created_at - a.created_at))

    return {
      ok: true,
      db_exists: true,
      total,
      counts,
      projects: Array.from(projectSet).sort((a, b) => a.localeCompare(b, 'zh-CN')),
      categories: MEMORY_CATEGORIES,
      items: filtered,
    }
  } finally {
    db.close()
  }
}

export function createMemory(payload = {}, opts = {}) {
  const catKey = String(payload.category || '').trim()
  const catMeta = CATEGORY_MAP.get(catKey)
  if (!catMeta) {
    const err = new Error('请选择有效的记忆分类')
    err.status = 400
    throw err
  }
  const content = String(payload.content || '').trim()
  if (!content) {
    const err = new Error('记忆内容不能为空')
    err.status = 400
    throw err
  }
  const title = String(payload.title || '').trim() || null
  const importance = normalizeImportance(payload.importance, 2)
  const keywords = parseKeywords(payload.keywords)
  const project = normalizeProjectValue(catMeta, payload.project)
  const goal = catMeta.hasGoal ? (String(payload.goal || '').trim() || null) : null
  const now = Date.now()
  const id = `manual-${now.toString(36)}-${crypto.randomBytes(6).toString('hex')}`
  const editHistory = `user-create-${todayStamp(now)}`

  const { db } = openDb(opts.dbPath, { createIfMissing: true })
  try {
    const cols = ['id', 'title', 'content', 'importance', 'keywords', 'status', 'hit_count', 'created_at', 'updated_at', 'editHistory_infoFrom']
    const vals = [id, title, content, importance, JSON.stringify(keywords), 'active', 0, now, now, editHistory]
    if (catMeta.hasProject) {
      cols.push('project')
      vals.push(project)
    }
    if (catMeta.hasGoal) {
      cols.push('goal')
      vals.push(goal)
    }
    const placeholders = cols.map(() => '?').join(', ')
    db.prepare(`INSERT INTO "${catMeta.key}" (${cols.join(', ')}) VALUES (${placeholders})`).run(...vals)
    const row = db.prepare(`SELECT * FROM "${catMeta.key}" WHERE id = ?`).get(id)
    return { ok: true, item: mapRow(catMeta, row) }
  } finally {
    db.close()
  }
}

export function updateMemory(payload = {}, opts = {}) {
  const id = String(payload.id || '').trim()
  const catKey = String(payload.category || '').trim()
  const catMeta = CATEGORY_MAP.get(catKey)
  if (!id || !catMeta) {
    const err = new Error('缺少有效的记忆标识或分类')
    err.status = 400
    throw err
  }
  const nextCatKey = String(payload.next_category || catKey).trim()
  const nextCatMeta = CATEGORY_MAP.get(nextCatKey)
  if (!nextCatMeta) {
    const err = new Error('目标记忆分类无效')
    err.status = 400
    throw err
  }

  const { db, exists } = openDb(opts.dbPath, { createIfMissing: false })
  if (!db || !exists) {
    const err = new Error('记忆记录不存在')
    err.status = 404
    throw err
  }
  try {
    const tables = listExistingTables(db)
    if (!tables.has(catMeta.key)) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const existing = db.prepare(`SELECT * FROM "${catMeta.key}" WHERE id = ?`).get(id)
    if (!existing) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }

    const content = payload.content !== undefined ? String(payload.content || '').trim() : String(existing.content || '').trim()
    if (!content) {
      const err = new Error('记忆内容不能为空')
      err.status = 400
      throw err
    }
    const title = payload.title !== undefined
      ? (String(payload.title || '').trim() || null)
      : (existing.title ?? null)
    const importance = payload.importance !== undefined
      ? normalizeImportance(payload.importance, normalizeImportance(existing.importance, 2))
      : normalizeImportance(existing.importance, 2)
    const keywords = payload.keywords !== undefined
      ? JSON.stringify(parseKeywords(payload.keywords))
      : (existing.keywords || '[]')
    const rawProject = payload.project !== undefined
      ? payload.project
      : (catMeta.hasProject ? existing.project : null)
    const project = normalizeProjectValue(nextCatMeta, rawProject)
    const goal = nextCatMeta.hasGoal
      ? (payload.goal !== undefined ? (String(payload.goal || '').trim() || null) : (existing.goal ?? null))
      : null
    const now = Date.now()
    const prevHist = String(existing.editHistory_infoFrom || '').trim()
    const nextHist = prevHist ? `${prevHist}; user-edit-${todayStamp(now)}` : `user-edit-${todayStamp(now)}`

    if (nextCatMeta.key === catMeta.key) {
      const sets = ['title = ?', 'content = ?', 'importance = ?', 'keywords = ?', 'updated_at = ?', 'editHistory_infoFrom = ?']
      const vals = [title, content, importance, keywords, now, nextHist]
      if (catMeta.hasProject) {
        sets.push('project = ?')
        vals.push(project)
      }
      if (catMeta.hasGoal) {
        sets.push('goal = ?')
        vals.push(goal)
      }
      vals.push(id)
      db.prepare(`UPDATE "${catMeta.key}" SET ${sets.join(', ')} WHERE id = ?`).run(...vals)
    } else {
      for (const ddl of SCHEMA_DDL) {
        db.exec(ddl)
      }
      const cols = ['id', 'title', 'content', 'importance', 'keywords', 'status', 'source_session', 'hit_count', 'created_at', 'updated_at', 'last_accessed_at', 'editHistory_infoFrom']
      const vals = [
        id,
        title,
        content,
        importance,
        keywords,
        String(existing.status || 'active'),
        existing.source_session ?? null,
        Number(existing.hit_count || 0),
        Number(existing.created_at || now),
        now,
        existing.last_accessed_at ?? null,
        nextHist,
      ]
      if (nextCatMeta.hasProject) {
        cols.push('project')
        vals.push(project)
      }
      if (nextCatMeta.hasGoal) {
        cols.push('goal')
        vals.push(goal)
      }
      const placeholders = cols.map(() => '?').join(', ')
      db.exec('BEGIN')
      try {
        db.prepare(`INSERT INTO "${nextCatMeta.key}" (${cols.join(', ')}) VALUES (${placeholders})`).run(...vals)
        db.prepare(`DELETE FROM "${catMeta.key}" WHERE id = ?`).run(id)
        db.exec('COMMIT')
      } catch (txErr) {
        try { db.exec('ROLLBACK') } catch {}
        throw txErr
      }
    }

    const updated = db.prepare(`SELECT * FROM "${nextCatMeta.key}" WHERE id = ?`).get(id)
    return { ok: true, item: mapRow(nextCatMeta, updated) }
  } finally {
    db.close()
  }
}

export function deleteMemory(payload = {}, opts = {}) {
  const id = String(payload.id || '').trim()
  const catKey = String(payload.category || '').trim()
  const catMeta = CATEGORY_MAP.get(catKey)
  if (!id || !catMeta) {
    const err = new Error('缺少有效的记忆标识或分类')
    err.status = 400
    throw err
  }
  const { db, exists } = openDb(opts.dbPath, { createIfMissing: false })
  if (!db || !exists) {
    const err = new Error('记忆记录不存在')
    err.status = 404
    throw err
  }
  try {
    const tables = listExistingTables(db)
    if (!tables.has(catMeta.key)) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const res = db.prepare(`DELETE FROM "${catMeta.key}" WHERE id = ?`).run(id)
    if (!res || Number(res.changes || 0) === 0) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    return { ok: true, deleted: true, id, category: catMeta.key }
  } finally {
    db.close()
  }
}

function formatDreamSummary(row) {
  let groups = null
  let stamped = null
  try {
    const parsed = JSON.parse(String(row.changes || '{}'))
    if (typeof parsed.groups === 'number') groups = parsed.groups
    if (typeof parsed.stamped === 'number') stamped = parsed.stamped
  } catch {}
  if (groups !== null && stamped !== null) {
    return stamped > 0
      ? `自动整理 ${groups} 组对话记忆，沉淀/更新 ${stamped} 条长期记忆`
      : `自动巡检 ${groups} 组对话记录，现有记忆保持最新`
  }
  const rawSummary = String(row.summary || '').trim()
  const m = rawSummary.match(/groups=(\d+)\s+stamped=(\d+)/)
  if (m) {
    const g = Number(m[1])
    const s = Number(m[2])
    return s > 0
      ? `自动整理 ${g} 组对话记忆，沉淀/更新 ${s} 条长期记忆`
      : `自动巡检 ${g} 组对话记录，现有记忆保持最新`
  }
  return rawSummary || '完成一次跨会话记忆自动整理'
}

export function listMemoryTimeline(opts = {}) {
  const limit = Math.max(10, Math.min(200, Number(opts.limit || 120)))
  const { db, exists } = openDb(opts.dbPath, { createIfMissing: false })
  if (!db || !exists) {
    return { ok: true, db_exists: false, events: [] }
  }
  try {
    const tables = listExistingTables(db)
    const events = []

    for (const catMeta of MEMORY_CATEGORIES) {
      if (!tables.has(catMeta.key)) continue
      const rows = db
        .prepare(`SELECT * FROM "${catMeta.key}" WHERE status = 'active' ORDER BY updated_at DESC LIMIT ?`)
        .all(limit)
      for (const row of rows) {
        const item = mapRow(catMeta, row)
        const isCreate = item.created_at > 0 && Math.abs(item.updated_at - item.created_at) < 2000
        events.push({
          id: `entry:${item.category}:${item.id}:${item.updated_at}`,
          kind: isCreate ? 'create' : 'update',
          at: item.updated_at || item.created_at,
          category: item.category,
          category_label: item.category_label,
          project: item.project,
          entry_id: item.id,
          title: item.title || `${item.category_label}记录`,
          summary: item.content,
          source_label: item.source_label,
        })
      }
    }

    if (tables.has('dream_log')) {
      const dreamRows = db
        .prepare('SELECT id, run_at, summary, changes, note FROM dream_log ORDER BY run_at DESC LIMIT ?')
        .all(60)
      for (const row of dreamRows) {
        events.push({
          id: `dream:${row.id}`,
          kind: 'dream',
          at: Number(row.run_at || 0),
          category: 'dream',
          category_label: '自动整理',
          project: '',
          entry_id: '',
          title: '跨会话记忆整理',
          summary: formatDreamSummary(row),
          note: row.note ? String(row.note) : '',
          source_label: '系统后台整理',
        })
      }
    }

    events.sort((a, b) => (b.at || 0) - (a.at || 0))
    return { ok: true, db_exists: true, events: events.slice(0, limit) }
  } finally {
    db.close()
  }
}

async function readJsonBody(req) {
  try {
    const text = await req.text()
    if (!text || !text.trim()) return {}
    const parsed = JSON.parse(text)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

export function apply(ctx) {
  if (!ctx || !ctx.connection || !ctx.connection.fetch || typeof ctx.connection.fetch.register !== 'function') {
    return
  }

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-nav/memory',
        methods: ['GET', 'POST', 'PATCH', 'DELETE'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const method = String(req.method || 'GET').toUpperCase()
          try {
            if (method === 'GET') {
              const u = new URL(req.url || '/', 'http://127.0.0.1')
              return jsonResp(
                listMemories({
                  category: u.searchParams.get('category') || 'all',
                  project: u.searchParams.get('project') || 'all',
                  q: u.searchParams.get('q') || '',
                  status: u.searchParams.get('status') || 'active',
                }),
              )
            }
            if (isCrossSiteWrite(req)) {
              return jsonResp({ ok: false, error: '跨站写操作已拒绝' }, 403)
            }
            if (method === 'POST') {
              const body = await readJsonBody(req)
              return jsonResp(createMemory(body), 201)
            }
            if (method === 'PATCH') {
              const body = await readJsonBody(req)
              return jsonResp(updateMemory(body), 200)
            }
            if (method === 'DELETE') {
              const u = new URL(req.url || '/', 'http://127.0.0.1')
              const body = await readJsonBody(req)
              const id = u.searchParams.get('id') || body.id || ''
              const category = u.searchParams.get('category') || body.category || ''
              return jsonResp(deleteMemory({ id, category }), 200)
            }
            return jsonResp({ ok: false, error: '不支持的请求方法' }, 405)
          } catch (err) {
            const status = Number(err?.status) || 500
            return jsonResp(
              { ok: false, error: String(err?.message || '个人记忆操作失败') },
              status,
            )
          }
        },
      }),
    'dsh-web-nav: GET/POST/PATCH/DELETE /api/dsh-web-nav/memory',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-nav/memory/timeline',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          try {
            const u = new URL(req.url || '/', 'http://127.0.0.1')
            const limit = Number(u.searchParams.get('limit') || 120)
            return jsonResp(listMemoryTimeline({ limit }))
          } catch (err) {
            return jsonResp(
              { ok: false, error: String(err?.message || '加载记忆时间线失败') },
              500,
            )
          }
        },
      }),
    'dsh-web-nav: GET /api/dsh-web-nav/memory/timeline',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-nav/session-trace/export',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          try {
            const u = new URL(req.url || '/', 'http://127.0.0.1')
            const sid = String(u.searchParams.get('session_id') || '').trim()
            const fmt = String(u.searchParams.get('format') || 'md').trim().toLowerCase()
            if (!sid) {
              return jsonResp({ ok: false, error: '缺少 session_id 参数' }, 400)
            }
            const res = buildRedactedTraceExport({ sessionId: sid, format: fmt })
            if (!res.ok) {
              return jsonResp({ ok: false, error: res.error || '导出轨迹失败' }, res.status || 404)
            }
            return new Response(res.body, {
              status: 200,
              headers: {
                'content-type': res.contentType,
                'content-disposition': `attachment; filename="${res.filename}"`,
                'cache-control': 'no-store',
                'x-dsh-trace-redacted-secrets': String(res.summary?.redaction?.secrets_redacted || 0),
                'x-dsh-trace-stripped-binaries': String(res.summary?.redaction?.binaries_stripped || 0),
              },
            })
          } catch (err) {
            return jsonResp(
              { ok: false, error: String(err?.message || '导出诊断轨迹失败') },
              500,
            )
          }
        },
      }),
    'dsh-web-nav: GET /api/dsh-web-nav/session-trace/export',
  )
}
