// dsh-web-nav 宿主侧：提供账号级跨会话个人长期记忆（直接读写 dsh-prime-memory SQLite WAL `l1_records`/`l1_fts` + JSONL 双写，并幂等自动迁移旧版 `.dsh-meow/memory.db`）的 CRUD 与时间线接口，以及仅对平台管理员开放的会话诊断轨迹脱敏导出接口。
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

export const SUPERSEDE_METADATA_KEY = 'dsh_superseded'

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

// UI 分类与 dsh-prime-memory 原生 type / family 的双向映射（零硬编码孤岛，自动蒸馏条与手动条同屏可读可编）
const CATEGORY_TO_PRIME_TYPE = {
  user: { type: 'user_info', family: 'chat' },
  soul: { type: 'user_communication', family: 'chat' },
  rules: { type: 'instruction', family: 'work' },
  fact: { type: 'work_fact', family: 'work' },
  project: { type: 'project_introduction', family: 'work' },
  lesson: { type: 'common_pitfalls_experience', family: 'work' },
  topic: { type: 'work_task', family: 'work' },
}

const PRIME_L1_DDL = `
CREATE TABLE IF NOT EXISTS l1_records (
  record_id TEXT PRIMARY KEY,
  content TEXT NOT NULL,
  type TEXT DEFAULT '',
  priority INTEGER DEFAULT 50,
  scene_name TEXT DEFAULT '',
  session_id TEXT DEFAULT 'default',
  version INTEGER NOT NULL DEFAULT 0,
  timestamp_str TEXT DEFAULT '',
  timestamp_start TEXT DEFAULT '',
  timestamp_end TEXT DEFAULT '',
  created_time TEXT DEFAULT '',
  updated_time TEXT DEFAULT '',
  metadata_json TEXT DEFAULT '{}',
  family TEXT NOT NULL DEFAULT 'chat',
  scope TEXT NOT NULL DEFAULT 'global',
  workspace_id TEXT NOT NULL DEFAULT ''
)
`

const PRIME_L1_FTS_DDL = `
CREATE VIRTUAL TABLE IF NOT EXISTS l1_fts USING fts5(
  keywords,
  content,
  content_original UNINDEXED,
  record_id UNINDEXED,
  type UNINDEXED,
  priority UNINDEXED,
  scene_name UNINDEXED,
  session_id UNINDEXED,
  version UNINDEXED,
  timestamp_str UNINDEXED,
  timestamp_start UNINDEXED,
  timestamp_end UNINDEXED,
  metadata_json UNINDEXED,
  family UNINDEXED,
  scope UNINDEXED,
  workspace_id UNINDEXED
)
`

const CJK_RE = /[\u3400-\u9fff\uf900-\ufaff]/
const WORD_RE = /[a-zA-Z0-9][a-zA-Z0-9_-]{1,}/g

export function tokenizeForFts(text) {
  const lower = String(text || '').toLowerCase()
  const seen = new Set()
  const tokens = []
  const push = (tok) => {
    if (tok && !seen.has(tok)) {
      seen.add(tok)
      tokens.push(tok)
    }
  }
  for (const m of lower.matchAll(WORD_RE)) {
    push(m[0])
  }
  const cjk = lower.replace(/[^\u3400-\u9fff\uf900-\ufaff]/g, ' ')
  for (let i = 0; i < cjk.length; i += 1) {
    const ch = cjk[i]
    if (!CJK_RE.test(ch)) continue
    const next = cjk[i + 1]
    if (next && CJK_RE.test(next)) {
      push(ch + next)
    } else {
      push(ch)
    }
  }
  return tokens.join(' ')
}

export function resolveMemoryDbPath(overridePath) {
  if (overridePath) return path.resolve(String(overridePath))
  if (process.env.DSH_MEMORY_DB_PATH) return path.resolve(process.env.DSH_MEMORY_DB_PATH)
  const dshHome = path.resolve(process.env.DSH_HOME || '/home/dsh/.dsh')
  return path.join(dshHome, 'memory', 'memory.db')
}

export function resolveLegacyMeowDbPath(overridePath) {
  if (overridePath) return path.resolve(String(overridePath))
  if (process.env.DSH_LEGACY_MEOW_DB_PATH) return path.resolve(process.env.DSH_LEGACY_MEOW_DB_PATH)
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

export function isAdminTraceRequest(req) {
  if (process.env.DSH_TRACE_EXPORT_ALLOW_LOCAL === '1') return true
  const hdrs = req && req.headers
  if (!hdrs) return false
  const val = typeof hdrs.get === 'function'
    ? hdrs.get('x-dsh-visitor-admin')
    : (hdrs['x-dsh-visitor-admin'] ?? hdrs['X-Dsh-Visitor-Admin'])
  return String(val || '').trim() === '1'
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

function importanceToPriority(importance) {
  const imp = normalizeImportance(importance, 2)
  if (imp >= 3) return 90
  if (imp === 2) return 60
  return 35
}

function priorityToImportance(priority) {
  const p = Number(priority)
  if (!Number.isFinite(p)) return 2
  if (p >= 75) return 3
  if (p >= 45) return 2
  return 1
}

function normalizeProjectValue(catMeta, rawProject) {
  if (!catMeta.hasProject) return ''
  const val = String(rawProject || '').trim()
  if (!val || val === 'global' || val === 'default' || val === '全局') {
    return catMeta.projectRequired ? '全局' : ''
  }
  return val.slice(0, 80)
}

function dayKey(ts = Date.now()) {
  const d = new Date(ts)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function todayStamp(ts = Date.now()) {
  return dayKey(ts).replace(/-/g, '')
}

function parseTimestampMs(raw, fallback = 0) {
  if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) return raw
  const s = String(raw || '').trim()
  if (!s) return fallback
  if (/^\d{10,13}$/.test(s)) {
    const num = Number(s)
    return s.length === 10 ? num * 1000 : num
  }
  const parsed = Date.parse(s)
  return Number.isFinite(parsed) ? parsed : fallback
}

function parseMetadata(raw) {
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) return raw
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const obj = JSON.parse(raw)
      if (obj && typeof obj === 'object' && !Array.isArray(obj)) return obj
    } catch {}
  }
  return {}
}

function isRecordRetired(meta) {
  const marker = meta && meta[SUPERSEDE_METADATA_KEY]
  return Boolean(
    marker &&
      typeof marker === 'object' &&
      typeof marker.at === 'string' &&
      marker.at &&
      typeof marker.reason === 'string' &&
      marker.reason,
  )
}

function primeTypeToCategoryKey(rawType, meta = {}) {
  const uiCat = String(meta.ui_category || '').trim()
  if (uiCat && CATEGORY_MAP.has(uiCat)) return uiCat
  const t = String(rawType || '').trim().toLowerCase()
  if (!t) return 'fact'
  if (t === 'user_info' || t === 'user_hobby' || t === 'persona') return 'user'
  if (t === 'user_communication' || t === 'user_behavior') return 'soul'
  if (t === 'instruction' || t === 'project_rule' || t.startsWith('development_')) return 'rules'
  if (t.startsWith('project_')) return 'project'
  if (t === 'common_pitfalls_experience' || t === 'work_method' || t.endsWith('_experience')) return 'lesson'
  if (t === 'work_task' || t === 'episodic') return 'topic'
  return 'fact'
}

function parseSourceLabel(meta = {}, isCreate = false) {
  const hist = String(meta.edit_history || '').trim()
  if (hist) {
    const parts = hist.split(';').map((s) => s.trim()).filter(Boolean)
    const last = parts[parts.length - 1] || hist
    if (/^user-create/i.test(last)) return '手动新增'
    if (/^user-edit/i.test(last)) return '手动编辑'
    if (/^migrated-meow/i.test(last)) return '旧记忆自动迁移'
  }
  const src = String(meta.source || '').trim().toLowerCase()
  if (src === 'user-create' || src === 'manual') return '手动新增'
  if (src === 'user-edit') return '手动编辑'
  if (src === 'migrated-meow') return '旧记忆自动迁移'
  return isCreate ? '后台自动蒸馏' : '后台自动更新'
}

function appendJsonlRecord(dbPath, record) {
  try {
    const memDir = path.dirname(dbPath)
    const recordsDir = path.join(memDir, 'records')
    fs.mkdirSync(recordsDir, { recursive: true })
    const file = path.join(recordsDir, `${dayKey(record.createdAt || Date.now())}.jsonl`)
    fs.appendFileSync(file, `${JSON.stringify(record)}\n`, 'utf8')
  } catch (err) {
    console.warn(`[dsh-web-nav] appendJsonlRecord failed: ${err instanceof Error ? err.message : String(err)}`)
  }
}

function appendRetireJournalRecord(dbPath, entry) {
  try {
    const memDir = path.dirname(dbPath)
    fs.mkdirSync(memDir, { recursive: true })
    const file = path.join(memDir, 'retire-journal.jsonl')
    fs.appendFileSync(file, `${JSON.stringify(entry)}\n`, 'utf8')
  } catch (err) {
    console.warn(`[dsh-web-nav] appendRetireJournal failed: ${err instanceof Error ? err.message : String(err)}`)
  }
}

function listExistingTables(db) {
  const rows = db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all()
  return new Set(rows.map((r) => String(r.name || '')))
}

function ensurePrimeSchema(db) {
  db.exec('PRAGMA journal_mode = WAL;')
  db.exec(PRIME_L1_DDL)
  try {
    db.exec(PRIME_L1_FTS_DDL)
  } catch {
    // 极端环境无 FTS5 扩展时保留主表可用
  }
}

function upsertPrimeRecordInDb(db, record) {
  const tables = listExistingTables(db)
  const metaJson = JSON.stringify(record.metadata || {})
  const ts = record.timestamps || { str: '', start: '', end: '' }
  const createdIso = typeof record.createdAt === 'number' ? new Date(record.createdAt).toISOString() : String(record.createdAt || '')
  const updatedIso = typeof record.updatedAt === 'number' ? new Date(record.updatedAt).toISOString() : String(record.updatedAt || createdIso)
  const retiredNow = isRecordRetired(record.metadata || {})

  db.prepare(`
    INSERT INTO l1_records (
      record_id, content, type, priority, scene_name, session_id, version,
      timestamp_str, timestamp_start, timestamp_end, created_time, updated_time,
      metadata_json, family, scope, workspace_id
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(record_id) DO UPDATE SET
      content = excluded.content,
      type = excluded.type,
      priority = excluded.priority,
      scene_name = excluded.scene_name,
      session_id = excluded.session_id,
      version = excluded.version,
      timestamp_str = excluded.timestamp_str,
      timestamp_start = excluded.timestamp_start,
      timestamp_end = excluded.timestamp_end,
      updated_time = excluded.updated_time,
      metadata_json = excluded.metadata_json,
      family = excluded.family,
      scope = excluded.scope,
      workspace_id = excluded.workspace_id
  `).run(
    record.id,
    record.content,
    record.type || '',
    record.priority ?? 60,
    record.scene_name || '',
    record.sessionId || 'manual',
    record.version ?? 1,
    ts.str || '',
    ts.start || '',
    ts.end || '',
    createdIso,
    updatedIso,
    metaJson,
    record.family || 'work',
    record.scope || 'global',
    record.workspaceId || '',
  )

  if (tables.has('l1_fts')) {
    // FTS5 删除与插入同属主事务：失败时抛出触发整笔 ROLLBACK，绝不留下已删旧索引却无新索引的孤岛
    db.prepare('DELETE FROM l1_fts WHERE record_id = ?').run(record.id)
    if (!retiredNow) {
      const meta = record.metadata || {}
      const kwText = Array.isArray(meta.keywords) ? meta.keywords.join(' ') : ''
      const titleText = typeof meta.title === 'string' ? meta.title : ''
      const keywordsTok = tokenizeForFts(`${titleText} ${kwText} ${record.scene_name || ''}`)
      const contentTok = tokenizeForFts(`${titleText} ${record.content}`)
      db.prepare(`
        INSERT INTO l1_fts (
          keywords, content, content_original, record_id, type, priority, scene_name,
          session_id, version, timestamp_str, timestamp_start, timestamp_end, metadata_json,
          family, scope, workspace_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      `).run(
        keywordsTok,
        contentTok,
        record.content,
        record.id,
        record.type || '',
        record.priority ?? 60,
        record.scene_name || '',
        record.sessionId || 'manual',
        record.version ?? 1,
        ts.str || '',
        ts.start || '',
        ts.end || '',
        metaJson,
        record.family || 'work',
        record.scope || 'global',
        record.workspaceId || '',
      )
    }
  }
}

export function migrateLegacyMeowMemories(opts = {}) {
  // 当显式传入自定义 dbPath 且未指定 legacyDbPath 时跳过默认工作区自动迁移，保证测试隔离
  if (opts.dbPath && !opts.legacyDbPath) {
    return { migrated: false, count: 0, reason: 'custom_db_path' }
  }
  const targetDbPath = resolveMemoryDbPath(opts.dbPath)
  const legacyDbPath = resolveLegacyMeowDbPath(opts.legacyDbPath)
  const markerPath = path.join(path.dirname(targetDbPath), '.migrated-from-meow.json')
  if (fs.existsSync(markerPath)) {
    return { migrated: false, count: 0, reason: 'already_migrated' }
  }
  if (!fs.existsSync(legacyDbPath)) {
    return { migrated: false, count: 0, reason: 'no_legacy_db' }
  }

  let legacyDb = null
  let targetDb = null
  try {
    legacyDb = new DatabaseSync(legacyDbPath, { readOnly: true })
    const legacyTables = listExistingTables(legacyDb)
    const rowsToMigrate = []
    for (const catMeta of MEMORY_CATEGORIES) {
      if (!legacyTables.has(catMeta.key)) continue
      const rows = legacyDb.prepare(`SELECT * FROM "${catMeta.key}" WHERE status = 'active'`).all()
      for (const row of rows) {
        const content = String(row.content || '').trim()
        if (!content) continue
        rowsToMigrate.push({ catMeta, row })
      }
    }

    fs.mkdirSync(path.dirname(targetDbPath), { recursive: true })
    targetDb = new DatabaseSync(targetDbPath)
    targetDb.exec('PRAGMA busy_timeout = 5000;')
    ensurePrimeSchema(targetDb)

    const existsStmt = targetDb.prepare('SELECT 1 FROM l1_records WHERE record_id = ?')
    const migratedRecords = []
    const now = Date.now()

    targetDb.exec('BEGIN')
    try {
      for (const { catMeta, row } of rowsToMigrate) {
        const recordId = `meow-${catMeta.key}-${String(row.id || crypto.randomBytes(6).toString('hex'))}`
        if (existsStmt.get(recordId)) continue
        const primeMap = CATEGORY_TO_PRIME_TYPE[catMeta.key] || { type: 'work_fact', family: 'work' }
        const createdAt = parseTimestampMs(row.created_at, now)
        const updatedAt = parseTimestampMs(row.updated_at, createdAt)
        const project = normalizeProjectValue(catMeta, row.project)
        const keywords = parseKeywords(row.keywords)
        const rowContent = String(row.content || '').trim()
        const title = row.title ? String(row.title).trim() : ''
        const goal = catMeta.hasGoal && row.goal ? String(row.goal).trim() : ''
        // 与 createMemory 保持同源结构：正文仅存 rowContent，标题存 metadata.title，杜绝卡片双倍展示标题
        const record = {
          id: recordId,
          content: rowContent,
          type: primeMap.type,
          priority: importanceToPriority(row.importance),
          scene_name: project && project !== '全局' ? project : '',
          sessionId: row.source_session ? String(row.source_session) : 'migrated-meow',
          version: 1,
          timestamps: { str: '', start: '', end: '' },
          createdAt,
          updatedAt,
          family: primeMap.family,
          scope: 'global',
          workspaceId: '',
          metadata: {
            ui_category: catMeta.key,
            title,
            keywords,
            project: project && project !== '全局' ? project : '',
            goal,
            source: 'migrated-meow',
            edit_history: row.editHistory_infoFrom
              ? `${String(row.editHistory_infoFrom)}; migrated-meow-${todayStamp(now)}`
              : `migrated-meow-${todayStamp(now)}`,
          },
        }
        upsertPrimeRecordInDb(targetDb, record)
        migratedRecords.push(record)
      }
      targetDb.exec('COMMIT')
    } catch (txErr) {
      try { targetDb.exec('ROLLBACK') } catch {}
      throw txErr
    }

    // 事务 COMMIT 成功后再批量追写 JSONL 事实源，杜绝回滚留下孤儿 JSONL 行
    for (const rec of migratedRecords) {
      appendJsonlRecord(targetDbPath, rec)
    }
    const migratedCount = migratedRecords.length

    const tmpMarker = `${markerPath}.tmp.${process.pid}`
    fs.writeFileSync(
      tmpMarker,
      JSON.stringify(
        {
          migrated_at: new Date(now).toISOString(),
          source_path: legacyDbPath,
          count: migratedCount,
        },
        null,
        2,
      ),
      'utf8',
    )
    fs.renameSync(tmpMarker, markerPath)
    return { migrated: true, count: migratedCount, reason: 'ok' }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err)
    console.warn(`[dsh-web-nav] migrateLegacyMeowMemories failed: ${msg}`)
    return { migrated: false, count: 0, reason: `error:${msg}` }
  } finally {
    try { legacyDb?.close() } catch {}
    try { targetDb?.close() } catch {}
  }
}

function openDb(dbPath, { createIfMissing = false, autoMigrate = true } = {}) {
  const resolved = resolveMemoryDbPath(dbPath)
  if (autoMigrate) {
    const mig = migrateLegacyMeowMemories({ dbPath })
    if (mig.reason && mig.reason.startsWith('error:')) {
      console.warn(`[dsh-web-nav] auto legacy memory migration error: ${mig.reason}`)
    }
  }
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
    ensurePrimeSchema(db)
  }
  return { db, dbPath: resolved, exists: true }
}

function mapPrimeRow(row) {
  const meta = parseMetadata(row.metadata_json)
  const catKey = primeTypeToCategoryKey(row.type, meta)
  const catMeta = CATEGORY_MAP.get(catKey) || CATEGORY_MAP.get('fact')
  const rawProj = String(meta.project || row.scene_name || '').trim()
  const project = catMeta.hasProject && rawProj && rawProj !== '全局' && rawProj !== 'global' && rawProj !== 'default'
    ? rawProj
    : ''
  const createdAt = parseTimestampMs(row.created_time, 0)
  const updatedAt = parseTimestampMs(row.updated_time, createdAt)
  const retired = isRecordRetired(meta)
  const title = typeof meta.title === 'string' ? meta.title.trim() : ''
  const keywords = parseKeywords(meta.keywords)
  const isCreate = createdAt > 0 && Math.abs(updatedAt - createdAt) < 2000

  return {
    id: String(row.record_id || ''),
    category: catMeta.key,
    category_label: catMeta.label,
    title,
    content: String(row.content || ''),
    importance: priorityToImportance(row.priority),
    keywords,
    status: retired ? 'retired' : 'active',
    project,
    goal: catMeta.hasGoal && typeof meta.goal === 'string' ? meta.goal.trim() : '',
    source_session: row.session_id && row.session_id !== 'default' ? String(row.session_id) : '',
    hit_count: 0,
    created_at: createdAt,
    updated_at: updatedAt,
    edit_history: typeof meta.edit_history === 'string' ? meta.edit_history : '',
    source_label: parseSourceLabel(meta, isCreate),
    prime_type: String(row.type || ''),
    family: String(row.family || 'work'),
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
    if (!tables.has('l1_records')) {
      return {
        ok: true,
        db_exists: true,
        total: 0,
        counts: emptyCounts,
        projects: [],
        categories: MEMORY_CATEGORIES,
        items: [],
      }
    }
    const rows = db
      .prepare('SELECT * FROM l1_records ORDER BY updated_time DESC, created_time DESC')
      .all()

    const allItems = []
    const counts = { ...emptyCounts }
    const projectSet = new Set()

    for (const row of rows) {
      const mapped = mapPrimeRow(row)
      if (status !== 'all' && mapped.status !== status) continue
      counts[mapped.category] = (counts[mapped.category] || 0) + 1
      if (mapped.project) projectSet.add(mapped.project)
      allItems.push(mapped)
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
  const title = String(payload.title || '').trim()
  const importance = normalizeImportance(payload.importance, 2)
  const keywords = parseKeywords(payload.keywords)
  const project = normalizeProjectValue(catMeta, payload.project)
  const goal = catMeta.hasGoal ? String(payload.goal || '').trim() : ''
  const now = Date.now()
  const id = `manual-${now.toString(36)}-${crypto.randomBytes(6).toString('hex')}`
  const primeMap = CATEGORY_TO_PRIME_TYPE[catMeta.key] || { type: 'work_fact', family: 'work' }
  const sceneName = project && project !== '全局' ? project : ''
  const record = {
    id,
    content,
    type: primeMap.type,
    priority: importanceToPriority(importance),
    scene_name: sceneName,
    sessionId: 'manual',
    version: 1,
    timestamps: { str: '', start: '', end: '' },
    createdAt: now,
    updatedAt: now,
    family: primeMap.family,
    scope: 'global',
    workspaceId: '',
    metadata: {
      ui_category: catMeta.key,
      title,
      keywords,
      project: sceneName,
      goal,
      source: 'user-create',
      edit_history: `user-create-${todayStamp(now)}`,
    },
  }

  const { db, dbPath } = openDb(opts.dbPath, { createIfMissing: true })
  try {
    db.exec('BEGIN')
    try {
      upsertPrimeRecordInDb(db, record)
      db.exec('COMMIT')
    } catch (txErr) {
      try { db.exec('ROLLBACK') } catch {}
      throw txErr
    }
    appendJsonlRecord(dbPath, record)
    const row = db.prepare('SELECT * FROM l1_records WHERE record_id = ?').get(id)
    return { ok: true, item: mapPrimeRow(row) }
  } finally {
    db.close()
  }
}

export function updateMemory(payload = {}, opts = {}) {
  const id = String(payload.id || '').trim()
  if (!id) {
    const err = new Error('缺少有效的记忆标识')
    err.status = 400
    throw err
  }
  const requestedCatKey = String(payload.next_category || payload.category || '').trim()
  if (requestedCatKey && !CATEGORY_MAP.has(requestedCatKey)) {
    const err = new Error('目标记忆分类无效')
    err.status = 400
    throw err
  }

  const { db, dbPath, exists } = openDb(opts.dbPath, { createIfMissing: false })
  if (!db || !exists) {
    const err = new Error('记忆记录不存在')
    err.status = 404
    throw err
  }
  try {
    const tables = listExistingTables(db)
    if (!tables.has('l1_records')) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const existing = db.prepare('SELECT * FROM l1_records WHERE record_id = ?').get(id)
    if (!existing) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const prevMeta = parseMetadata(existing.metadata_json)
    if (isRecordRetired(prevMeta)) {
      const err = new Error('记忆记录已删除')
      err.status = 404
      throw err
    }

    const prevCatKey = primeTypeToCategoryKey(existing.type, prevMeta)
    const nextCatKey = requestedCatKey || prevCatKey
    const nextCatMeta = CATEGORY_MAP.get(nextCatKey) || CATEGORY_MAP.get('fact')
    const content = payload.content !== undefined ? String(payload.content || '').trim() : String(existing.content || '').trim()
    if (!content) {
      const err = new Error('记忆内容不能为空')
      err.status = 400
      throw err
    }
    const title = payload.title !== undefined
      ? String(payload.title || '').trim()
      : (typeof prevMeta.title === 'string' ? prevMeta.title : '')
    const importance = payload.importance !== undefined
      ? normalizeImportance(payload.importance, priorityToImportance(existing.priority))
      : priorityToImportance(existing.priority)
    const keywords = payload.keywords !== undefined
      ? parseKeywords(payload.keywords)
      : parseKeywords(prevMeta.keywords)
    const rawProject = payload.project !== undefined
      ? payload.project
      : (prevMeta.project || existing.scene_name || '')
    const project = normalizeProjectValue(nextCatMeta, rawProject)
    const sceneName = project && project !== '全局' ? project : ''
    const goal = nextCatMeta.hasGoal
      ? (payload.goal !== undefined ? String(payload.goal || '').trim() : (typeof prevMeta.goal === 'string' ? prevMeta.goal : ''))
      : ''

    const now = Date.now()
    const prevHist = String(prevMeta.edit_history || '').trim()
    const nextHist = prevHist ? `${prevHist}; user-edit-${todayStamp(now)}` : `user-edit-${todayStamp(now)}`
    const primeMap = nextCatKey !== prevCatKey
      ? (CATEGORY_TO_PRIME_TYPE[nextCatKey] || { type: existing.type || 'work_fact', family: existing.family || 'work' })
      : { type: existing.type || CATEGORY_TO_PRIME_TYPE[nextCatKey].type, family: existing.family || CATEGORY_TO_PRIME_TYPE[nextCatKey].family }

    const nextMeta = {
      ...prevMeta,
      ui_category: nextCatKey,
      title,
      keywords,
      project: sceneName,
      goal,
      source: 'user-edit',
      edit_history: nextHist,
    }
    const nextRecord = {
      id,
      content,
      type: primeMap.type,
      priority: importanceToPriority(importance),
      scene_name: sceneName,
      sessionId: existing.session_id || 'manual',
      version: Number(existing.version || 0) + 1,
      timestamps: {
        str: String(existing.timestamp_str || ''),
        start: String(existing.timestamp_start || ''),
        end: String(existing.timestamp_end || ''),
      },
      createdAt: parseTimestampMs(existing.created_time, now),
      updatedAt: now,
      family: primeMap.family,
      scope: existing.scope || 'global',
      workspaceId: existing.workspace_id || '',
      metadata: nextMeta,
    }

    db.exec('BEGIN')
    try {
      upsertPrimeRecordInDb(db, nextRecord)
      db.exec('COMMIT')
    } catch (txErr) {
      try { db.exec('ROLLBACK') } catch {}
      throw txErr
    }
    appendJsonlRecord(dbPath, nextRecord)
    const updated = db.prepare('SELECT * FROM l1_records WHERE record_id = ?').get(id)
    return { ok: true, item: mapPrimeRow(updated) }
  } finally {
    db.close()
  }
}

export function deleteMemory(payload = {}, opts = {}) {
  const id = String(payload.id || '').trim()
  if (!id) {
    const err = new Error('缺少有效的记忆标识')
    err.status = 400
    throw err
  }
  const { db, dbPath, exists } = openDb(opts.dbPath, { createIfMissing: false })
  if (!db || !exists) {
    const err = new Error('记忆记录不存在')
    err.status = 404
    throw err
  }
  try {
    const tables = listExistingTables(db)
    if (!tables.has('l1_records')) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const existing = db.prepare('SELECT * FROM l1_records WHERE record_id = ?').get(id)
    if (!existing) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const prevMeta = parseMetadata(existing.metadata_json)
    if (isRecordRetired(prevMeta)) {
      const err = new Error('记忆记录不存在')
      err.status = 404
      throw err
    }
    const catKey = primeTypeToCategoryKey(existing.type, prevMeta)
    const now = Date.now()
    const nextMeta = {
      ...prevMeta,
      [SUPERSEDE_METADATA_KEY]: {
        at: new Date(now).toISOString(),
        reason: 'manual',
        by: 'user',
      },
    }
    const retiredRecord = {
      id,
      content: String(existing.content || ''),
      type: String(existing.type || ''),
      priority: Number(existing.priority ?? 50),
      scene_name: String(existing.scene_name || ''),
      sessionId: String(existing.session_id || 'default'),
      version: Number(existing.version || 0) + 1,
      timestamps: {
        str: String(existing.timestamp_str || ''),
        start: String(existing.timestamp_start || ''),
        end: String(existing.timestamp_end || ''),
      },
      createdAt: parseTimestampMs(existing.created_time, now),
      updatedAt: now,
      family: String(existing.family || 'work'),
      scope: String(existing.scope || 'global'),
      workspaceId: String(existing.workspace_id || ''),
      metadata: nextMeta,
    }

    // 遵循 dsh-prime-memory 退场不变量：写入 dsh_superseded 标记、撤出 l1_fts 检索面，并落盘 retire-journal.jsonl 防重建复活
    db.exec('BEGIN')
    try {
      upsertPrimeRecordInDb(db, retiredRecord)
      db.exec('COMMIT')
    } catch (txErr) {
      try { db.exec('ROLLBACK') } catch {}
      throw txErr
    }
    const contentHash = crypto
      .createHash('sha256')
      .update(String(existing.content || '').replace(/\s+/g, ' ').trim().toLowerCase(), 'utf8')
      .digest('hex')
    appendRetireJournalRecord(dbPath, {
      ev: 'retire',
      id,
      ts: new Date(now).toISOString(),
      reason: 'manual',
      hash: contentHash,
      ...(existing.ext_key ? { extKey: String(existing.ext_key) } : {}),
    })
    return { ok: true, deleted: true, id, category: catKey }
  } finally {
    db.close()
  }
}

function readPrimeTraceDistillEvents(dbPath, limit = 60) {
  const traceDir = path.join(path.dirname(dbPath), 'trace')
  if (!fs.existsSync(traceDir)) return []
  let files = []
  try {
    files = fs
      .readdirSync(traceDir)
      .filter((f) => f.startsWith('trace-') && f.endsWith('.jsonl'))
      .sort()
      .reverse()
      .slice(0, 7)
  } catch {
    return []
  }

  const events = []
  for (const fn of files) {
    if (events.length >= limit) break
    let lines = []
    try {
      lines = fs.readFileSync(path.join(traceDir, fn), 'utf8').split(/\r?\n/)
    } catch {
      continue
    }
    for (let i = lines.length - 1; i >= 0 && events.length < limit; i -= 1) {
      const trimmed = lines[i].trim()
      if (!trimmed) continue
      let row = null
      try {
        row = JSON.parse(trimmed)
      } catch {
        continue
      }
      if (!row || typeof row !== 'object') continue
      const kind = String(row.kind || '').toLowerCase()
      if (!kind || (!kind.includes('distill') && !kind.includes('ruminate') && !kind.includes('reconcile'))) {
        continue
      }
      const at = parseTimestampMs(row.ts || row.time || row.at, 0)
      const layer = String(row.layer || '').toUpperCase()
      const layerTag = layer ? `（${layer}）` : ''
      let summaryText = ''
      if (row.ok === false) {
        const errHint = String(row.errorKind || row.error || '模型调用异常').trim()
        summaryText = `后台蒸馏${layerTag}本次未完成，将在下轮自动重试（${errHint}）`
      } else {
        const byKind = row.byKind && typeof row.byKind === 'object' ? row.byKind : {}
        const added =
          Number(
            row.newRecords ??
              byKind.add ??
              row.added ??
              row.created ??
              row.l1Added ??
              row.extracted ??
              0,
          ) || 0
        const updated =
          Number(
            (Number(byKind.update || 0) + Number(byKind.merge || 0)) ||
              row.updated ||
              row.merged ||
              0,
          ) || 0
        summaryText =
          added > 0 || updated > 0
            ? `后台静默蒸馏${layerTag}完成：新增 ${added} 条、更新 ${updated} 条长期记忆`
            : (typeof row.summary === 'string' && row.summary.trim()) ||
              `后台分层记忆蒸馏${layerTag}巡检完成，现有记忆保持最新`
      }
      events.push({
        id: `distill:${fn}:${i}:${at}`,
        kind: 'dream',
        at,
        category: 'dream',
        category_label: '后台蒸馏',
        project: '',
        entry_id: '',
        title: '后台分层记忆蒸馏',
        summary: summaryText,
        note: '',
        source_label: '后台自动蒸馏',
      })
    }
  }
  return events
}

export function listMemoryTimeline(opts = {}) {
  const limit = Math.max(10, Math.min(200, Number(opts.limit || 120)))
  const { db, dbPath, exists } = openDb(opts.dbPath, { createIfMissing: false })
  if (!db || !exists) {
    return { ok: true, db_exists: false, events: [] }
  }
  try {
    const tables = listExistingTables(db)
    const events = []

    if (tables.has('l1_records')) {
      const rows = db
        .prepare('SELECT * FROM l1_records ORDER BY updated_time DESC, created_time DESC')
        .all()
      for (const row of rows) {
        const item = mapPrimeRow(row)
        if (item.status !== 'active') continue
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

    for (const ev of readPrimeTraceDistillEvents(dbPath, 60)) {
      events.push(ev)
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

  // 启动期执行一次幂等无感迁移：将旧版 `.dsh-meow/memory.db` 存量记忆平滑迁入 `$DSH_HOME/memory/memory.db`
  const log = typeof ctx.logger === 'function' ? ctx.logger(name) : ctx.logger
  try {
    const mig = migrateLegacyMeowMemories()
    if (mig.migrated) {
      log?.info?.(`dsh-web-nav: migrated ${mig.count} legacy personal memories into dsh-prime-memory`)
    } else if (mig.reason && mig.reason.startsWith('error:')) {
      log?.warn?.(`dsh-web-nav: legacy memory migration failed: ${mig.reason}`)
    }
  } catch (err) {
    log?.warn?.(`dsh-web-nav: legacy memory migration threw: ${err instanceof Error ? err.message : String(err)}`)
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
            if (!isAdminTraceRequest(req)) {
              return jsonResp(
                {
                  ok: false,
                  code: 'admin_only_trace_export',
                  error: '会话诊断轨迹导出仅对平台管理员开放',
                },
                403,
              )
            }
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
