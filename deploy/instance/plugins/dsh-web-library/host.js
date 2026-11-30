// dsh-web-library 宿主侧（ADR 0006 纯个人多级层级资料库）：
// 1. 直接映射个人容器单一工作空间 /home/dsh/工作空间（全路径经 path.resolve + realpath 边界与防软链接逃逸锁死）；
// 2. 五源按需懒建夹与自动归整（无 YYYY-MM 日期层）：
//    - 点选数字员工会话产出 → <数字员工中文名称>/
//    - 默认通用助手会话产出 → 通用助手/
//    - 聊天框 ＋ 上传附件同步 & 资料库根级直接上传/新建 → 个人上传与笔记/
//    - 无活跃会话归属的外部脚本/历史根级裸文件 → 待整理/（每 30m + 回合空闲 15s 防抖 + 手动「一键整理」，同步清理临时锁残留）
//    - 用户手建任意多级文件夹及内部文件 → 原位保留绝不打乱；
// 3. 防抖提取可检索正文并增量同步至平台 POST /api/library/personal/sync，支撑全文检索、@ 引用与 MCP 检索。
import { spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'

export const name = 'dsh-web-library'
export const inject = {
  connection: { required: false },
  agents: { required: false },
  agentPresets: { required: false },
  univer: { required: false },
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
const ATTACHMENT_STATE_FILE = path.join(DSH_HOME, '.library-attachment-sync.json')
const INDEX_CACHE_FILE = path.join(DSH_HOME, '.library-personal-index-cache.json')
const RECENT_TURNS_FILE = path.join(DSH_HOME, 'storages', 'recent-agent-turns.json')
const RECENT_TURNS_SYM = Symbol.for('dsh.recentAgentTurns')

export const PERSONAL_UPLOAD_FOLDER = '个人上传与笔记'
export const UNTIDIED_FALLBACK_FOLDER = '待整理'
export const GENERAL_ASSISTANT_FOLDER = '通用助手'

const HIDDEN_DIR_NAMES = new Set([
  'node_modules',
  '__pycache__',
  '资料库引用',
  '.git',
  '.venv',
  '.dsh',
  '.local',
  '.config',
  '.cache',
  '.npm',
  '.pnpm-store',
])

const HIDDEN_FILE_NAMES_LOWER = new Set([
  'agents.md',
  'claude.md',
  '.ds_store',
  'thumbs.db',
])

const HOME_TOP_DELIVERABLE_EXTS = new Set([
  '.docx',
  '.xlsx',
  '.xls',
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
  '.txt',
])

const HOME_TOP_IGNORED_LOWER = new Set([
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
  'readme.md',
])

const TEXT_EDITABLE_EXTS = new Set([
  '.md',
  '.markdown',
  '.txt',
  '.csv',
  '.tsv',
  '.json',
  '.py',
  '.js',
  '.mjs',
  '.cjs',
  '.ts',
  '.tsx',
  '.jsx',
  '.sh',
  '.yml',
  '.yaml',
  '.toml',
  '.ini',
  '.conf',
  '.xml',
  '.sql',
  '.css',
  '.drawio',
  '.mm',
])

const RICH_INDEXABLE_EXTS = new Set(['.docx', '.xlsx', '.pptx', '.pdf'])
const UNIVER_SUPPORTED_EXTS = new Set(['.xlsx', '.xls', '.csv', '.tsv', '.docx', '.pptx'])
const UNIVER_CACHE_DIR_NAME = '.univer-cache'
const IMAGE_EXTS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'])
const MAX_UPLOAD_BYTES = 50 * 1024 * 1024
const MAX_TEXT_READ_BYTES = 5 * 1024 * 1024
const TIDY_INTERVAL_MS = 30 * 60 * 1000
const POST_TURN_TIDY_DEBOUNCE_MS = 15 * 1000
const ACTIVE_TURN_MATCH_WINDOW_MS = 5 * 60 * 1000

const MIME_BY_EXT = {
  '.pdf': 'application/pdf',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.svg': 'image/svg+xml',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.xls': 'application/vnd.ms-excel',
  '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  '.csv': 'text/csv; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
}

function resolvePythonBin() {
  const localVenv = path.resolve(process.cwd(), '.venv/bin/python')
  if (fs.existsSync(localVenv)) return localVenv
  return 'python3'
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

export class LibraryPathError extends Error {
  constructor(message, status = 400) {
    super(message)
    this.status = status
  }
}

export function isTempOrHiddenEntry(name) {
  if (!name) return true
  const lower = String(name).toLowerCase()
  return (
    name.startsWith('.') ||
    name.startsWith('~$') ||
    HIDDEN_FILE_NAMES_LOWER.has(lower) ||
    lower.endsWith('.tmp') ||
    lower.endsWith('.temp') ||
    lower.endsWith('.part') ||
    lower.endsWith('.log')
  )
}

export function isCleanableTempFile(name, { includeLog = true } = {}) {
  if (!name) return false
  const lower = String(name).toLowerCase()
  if (name === '.DS_Store' || name === 'Thumbs.db') return true
  if (name.startsWith('~$')) return true
  if (lower.endsWith('.tmp') || lower.endsWith('.temp') || lower.endsWith('.part')) return true
  if (includeLog && lower.endsWith('.log')) return true
  return false
}

export function sanitizeSegmentName(rawName, { allowDotExt = true } = {}) {
  let s = String(rawName || '')
    .replace(/[\x00-\x1f\x7f]/g, '')
    .replace(/[<>:"/\\|?*]+/g, '_')
    .trim()
  s = s.replace(/^(?:~\$|\.+)+/, '').trim()
  if (!allowDotExt) {
    s = s.replace(/\.+$/, '').trim()
  }
  if (!s || s === '.' || s === '..') return ''
  if (HIDDEN_DIR_NAMES.has(s) || HIDDEN_FILE_NAMES_LOWER.has(s.toLowerCase())) return ''
  if (isTempOrHiddenEntry(s)) return ''
  return Array.from(s).slice(0, 120).join('')
}

export function resolveSafeWorkspacePath(
  wsRoot = WS_ROOT,
  rawInput = '',
  { allowRoot = false } = {},
) {
  const rootResolved = path.resolve(wsRoot)
  fs.mkdirSync(rootResolved, { recursive: true })
  const realRoot = fs.realpathSync(rootResolved)

  const rawStr = String(rawInput ?? '')
  if (rawStr.includes('\0') || /[\x00-\x1f\x7f]/.test(rawStr)) {
    throw new LibraryPathError('路径包含非法控制字符', 400)
  }
  if (/^[A-Za-z]:/.test(rawStr) || rawStr.startsWith('//') || rawStr.startsWith('\\\\')) {
    throw new LibraryPathError('禁止使用绝对盘符或网络路径', 403)
  }

  const normalized = rawStr.replace(/\\/g, '/').trim().replace(/^\/+|\/+$/g, '')
  if (!normalized) {
    if (allowRoot) {
      return { fullPath: realRoot, relPath: '', realRoot }
    }
    throw new LibraryPathError('文件路径不能为空', 400)
  }

  const segments = normalized.split('/')
  for (const seg of segments) {
    if (!seg || seg === '.' || seg === '..') {
      throw new LibraryPathError('非法相对路径段', 403)
    }
    if (HIDDEN_DIR_NAMES.has(seg) || isTempOrHiddenEntry(seg)) {
      throw new LibraryPathError('受保护的系统或隐藏路径不可访问', 403)
    }
  }

  const candidate = path.resolve(realRoot, segments.join(path.sep))
  if (candidate !== realRoot && !candidate.startsWith(`${realRoot}${path.sep}`)) {
    throw new LibraryPathError('越权路径访问已被拒绝', 403)
  }

  // 逐级向上核验已存在祖先目录的真实路径，彻底阻断目录软链接逃逸
  let probe = candidate
  while (probe && probe !== path.dirname(probe)) {
    let lst = null
    try {
      lst = fs.lstatSync(probe)
    } catch {
      lst = null
    }
    if (lst) {
      if (lst.isSymbolicLink()) {
        throw new LibraryPathError('禁止通过软链接访问工作空间外部路径', 403)
      }
      const realProbe = fs.realpathSync(probe)
      if (realProbe !== realRoot && !realProbe.startsWith(`${realRoot}${path.sep}`)) {
        throw new LibraryPathError('路径解析超出个人工作空间边界', 403)
      }
      break
    }
    probe = path.dirname(probe)
  }

  const relPath = path.relative(realRoot, candidate).split(path.sep).join('/')
  return { fullPath: candidate, relPath, realRoot }
}

function allocateNonConflictingPath(dirFull, desiredFilename) {
  const ext = path.extname(desiredFilename)
  const stem = ext ? desiredFilename.slice(0, -ext.length) : desiredFilename
  let candidateName = desiredFilename
  let idx = 2
  while (fs.existsSync(path.join(dirFull, candidateName))) {
    candidateName = `${stem} (${idx})${ext}`
    idx += 1
  }
  return {
    filename: candidateName,
    fullPath: path.join(dirFull, candidateName),
  }
}

function loadJsonFile(filePath, fallback) {
  try {
    if (fs.existsSync(filePath)) {
      const parsed = JSON.parse(fs.readFileSync(filePath, 'utf8'))
      if (parsed && typeof parsed === 'object') return parsed
    }
  } catch {}
  return fallback
}

function saveJsonFileAtomic(filePath, data) {
  try {
    fs.mkdirSync(path.dirname(filePath), { recursive: true })
    const tmp = `${filePath}.${process.pid}.tmp`
    fs.writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n', 'utf8')
    fs.renameSync(tmp, filePath)
  } catch {}
}

function moveFileAcrossDevices(srcFull, destFull) {
  try {
    fs.renameSync(srcFull, destFull)
  } catch (err) {
    if (err && err.code === 'EXDEV') {
      fs.copyFileSync(srcFull, destFull)
      fs.unlinkSync(srcFull)
      return
    }
    throw err
  }
}

export function syncChatAttachmentsToPersonalFolder({
  wsRoot = WS_ROOT,
  attachmentsDir = ATTACHMENTS_FILES_DIR,
  stateFile = ATTACHMENT_STATE_FILE,
} = {}) {
  const resolvedAtt = attachmentsDir ? path.resolve(attachmentsDir) : ''
  if (!resolvedAtt || !fs.existsSync(resolvedAtt)) return { synced: 0, files: [] }

  const state = loadJsonFile(stateFile, {})
  let dirty = false
  const syncedFiles = []

  const walk = (curDir, depth) => {
    if (depth > 4) return
    let entries = []
    try {
      entries = fs.readdirSync(curDir, { withFileTypes: true })
    } catch {
      return
    }
    for (const ent of entries) {
      if (ent.name.startsWith('.') || ent.isSymbolicLink()) continue
      const fullPath = path.join(curDir, ent.name)
      if (ent.isDirectory()) {
        walk(fullPath, depth + 1)
      } else if (ent.isFile() && depth >= 1) {
        if (isTempOrHiddenEntry(ent.name)) continue
        if (ent.name.toLowerCase() === 'meta.json') continue
        let st
        try {
          st = fs.statSync(fullPath)
        } catch {
          continue
        }
        if (st.size <= 0 || st.size > MAX_UPLOAD_BYTES) continue
        const relSub = path.relative(resolvedAtt, fullPath).replace(/\\/g, '/')
        const sig = `${Math.floor(st.mtimeMs)}:${st.size}`
        if (state[relSub] === sig) continue

        let buf
        try {
          buf = fs.readFileSync(fullPath)
        } catch {
          continue
        }
        const sha = crypto.createHash('sha256').update(buf).digest('hex').slice(0, 24)
        const shaKey = `sha256:${ent.name}:${sha}`
        if (state[shaKey]) {
          state[relSub] = sig
          dirty = true
          continue
        }

        const safeName = sanitizeSegmentName(ent.name)
        if (!safeName) continue

        // 按需懒创建「个人上传与笔记/」，无文件不预建空目录
        const { fullPath: uploadDirFull } = resolveSafeWorkspacePath(wsRoot, PERSONAL_UPLOAD_FOLDER)
        fs.mkdirSync(uploadDirFull, { recursive: true })
        const allocated = allocateNonConflictingPath(uploadDirFull, safeName)
        fs.writeFileSync(allocated.fullPath, buf)
        state[relSub] = sig
        state[shaKey] = `${PERSONAL_UPLOAD_FOLDER}/${allocated.filename}`
        dirty = true
        syncedFiles.push(`${PERSONAL_UPLOAD_FOLDER}/${allocated.filename}`)
      }
    }
  }

  walk(resolvedAtt, 0)
  if (dirty) saveJsonFileAtomic(stateFile, state)
  return { synced: syncedFiles.length, files: syncedFiles }
}

const SYSTEM_TOP_ORDER = new Map([
  [PERSONAL_UPLOAD_FOLDER, 800],
  [GENERAL_ASSISTANT_FOLDER, 850],
  [UNTIDIED_FALLBACK_FOLDER, 900],
])

function compareEntries(a, b, depth) {
  if (a.is_folder !== b.is_folder) return a.is_folder ? -1 : 1
  if (a.is_folder && depth === 0) {
    const rankA = SYSTEM_TOP_ORDER.get(a.name) ?? 100
    const rankB = SYSTEM_TOP_ORDER.get(b.name) ?? 100
    if (rankA !== rankB) return rankA - rankB
  }
  if (!a.is_folder && a.updated_ms !== b.updated_ms) {
    return b.updated_ms - a.updated_ms
  }
  return a.name.localeCompare(b.name, 'zh-CN')
}

export function buildWorkspaceTree(wsRoot = WS_ROOT) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const flatFiles = []
  const folders = []

  function walkDir(absDir, relDir, depth) {
    if (depth > 12) return { children: [], fileCount: 0, updatedMs: 0 }
    let dirEntries = []
    try {
      dirEntries = fs.readdirSync(absDir, { withFileTypes: true })
    } catch {
      return { children: [], fileCount: 0, updatedMs: 0 }
    }

    const children = []
    let totalFiles = 0
    let latestMs = 0

    for (const ent of dirEntries) {
      if (ent.isSymbolicLink()) continue
      if (HIDDEN_DIR_NAMES.has(ent.name) || isTempOrHiddenEntry(ent.name)) continue
      const childAbs = path.join(absDir, ent.name)
      const childRel = relDir ? `${relDir}/${ent.name}` : ent.name

      let st
      try {
        st = fs.statSync(childAbs)
      } catch {
        continue
      }

      if (ent.isDirectory()) {
        const sub = walkDir(childAbs, childRel, depth + 1)
        const dirUpdatedMs = Math.max(st.mtimeMs || 0, sub.updatedMs || 0)
        if (dirUpdatedMs > latestMs) latestMs = dirUpdatedMs
        totalFiles += sub.fileCount
        const folderNode = {
          id: childRel,
          name: ent.name,
          title: ent.name,
          relPath: childRel,
          parentPath: relDir,
          is_folder: true,
          depth: depth + 1,
          fileCount: sub.fileCount,
          directCount: sub.children.length,
          size_bytes: 0,
          updated_at: new Date(dirUpdatedMs || Date.now()).toISOString(),
          updated_ms: dirUpdatedMs,
          children: sub.children,
        }
        children.push(folderNode)
      } else if (ent.isFile()) {
        const ext = path.extname(ent.name).toLowerCase()
        const fileUpdatedMs = st.mtimeMs || Date.now()
        if (fileUpdatedMs > latestMs) latestMs = fileUpdatedMs
        totalFiles += 1
        const fileNode = {
          id: childRel,
          name: ent.name,
          title: ent.name,
          relPath: childRel,
          parentPath: relDir,
          is_folder: false,
          ext,
          size_bytes: st.size,
          updated_at: new Date(fileUpdatedMs).toISOString(),
          updated_ms: fileUpdatedMs,
        }
        children.push(fileNode)
        flatFiles.push(fileNode)
      }
    }

    children.sort((a, b) => compareEntries(a, b, depth))
    for (const c of children) {
      if (c.is_folder) {
        folders.push({
          relPath: c.relPath,
          parentPath: c.parentPath,
          name: c.name,
          depth: c.depth,
          fileCount: c.fileCount,
        })
      }
    }
    return { children, fileCount: totalFiles, updatedMs: latestMs }
  }

  const rootRes = walkDir(realRoot, '', 0)
  flatFiles.sort((a, b) => b.updated_ms - a.updated_ms || a.name.localeCompare(b.name, 'zh-CN'))

  return {
    root: {
      id: '',
      name: '全部资料',
      title: '全部资料',
      relPath: '',
      parentPath: '',
      is_folder: true,
      depth: 0,
      fileCount: rootRes.fileCount,
      directCount: rootRes.children.length,
      children: rootRes.children,
    },
    folders,
    flatFiles,
  }
}

function readRecentAgentTurns(recentTurnsFile = RECENT_TURNS_FILE) {
  const merged = new Map()
  const diskRows = loadJsonFile(recentTurnsFile, [])
  if (Array.isArray(diskRows)) {
    for (const r of diskRows) {
      if (r && r.sessionId) merged.set(String(r.sessionId), r)
    }
  }
  const memMap = globalThis[RECENT_TURNS_SYM]
  if (memMap instanceof Map) {
    for (const [k, v] of memMap.entries()) {
      if (v && k) merged.set(String(k), v)
    }
  }
  return [...merged.values()]
}

function resolveOwnerFolderForBareFile(mtimeMs, nowMs, turns) {
  let bestTurn = null
  let bestScore = -1
  for (const t of turns) {
    if (!t || !t.folderName) continue
    const startedAt = Number(t.startedAt || 0)
    const endedAt = t.running ? nowMs : Number(t.endedAt || startedAt || 0)
    if (!startedAt && !endedAt) continue
    const recency = nowMs - endedAt
    if (!t.running && recency > ACTIVE_TURN_MATCH_WINDOW_MS) continue
    if (mtimeMs >= startedAt - 5000 && mtimeMs <= endedAt + 60_000) {
      if (endedAt > bestScore) {
        bestScore = endedAt
        bestTurn = t
      }
    }
  }
  if (bestTurn) {
    const clean = sanitizeSegmentName(bestTurn.folderName, { allowDotExt: false })
    if (clean) return clean
  }
  return UNTIDIED_FALLBACK_FOLDER
}

export function runWorkspaceTidy({
  wsRoot = WS_ROOT,
  userHome = USER_HOME,
  attachmentsDir = ATTACHMENTS_FILES_DIR,
  attachmentStateFile = ATTACHMENT_STATE_FILE,
  recentTurnsFile = RECENT_TURNS_FILE,
  turnsOverride = null,
  nowMs = Date.now(),
} = {}) {
  const { fullPath: realWs } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const attRes = syncChatAttachmentsToPersonalFolder({
    wsRoot: realWs,
    attachmentsDir,
    stateFile: attachmentStateFile,
  })

  const turns = Array.isArray(turnsOverride)
    ? turnsOverride
    : readRecentAgentTurns(recentTurnsFile)

  let cleanedTempCount = 0
  const moved = []

  // 1. 清理工作区顶层临时锁残留并归整散落裸文件（绝不触碰任何子文件夹及内部层级！）
  let wsTopEntries = []
  try {
    wsTopEntries = fs.readdirSync(realWs, { withFileTypes: true })
  } catch {}

  for (const ent of wsTopEntries) {
    if (ent.isSymbolicLink() || ent.isDirectory()) continue
    if (!ent.isFile()) continue
    const full = path.join(realWs, ent.name)
    if (isCleanableTempFile(ent.name, { includeLog: true })) {
      try {
        fs.unlinkSync(full)
        cleanedTempCount += 1
      } catch {}
      continue
    }
    if (ent.name.startsWith('.')) continue
    const lower = ent.name.toLowerCase()
    if (lower === 'agents.md' || lower === 'claude.md' || lower === 'readme.md') continue

    let st
    try {
      st = fs.statSync(full)
    } catch {
      continue
    }
    const targetFolder = resolveOwnerFolderForBareFile(st.mtimeMs || nowMs, nowMs, turns)
    const safeName = sanitizeSegmentName(ent.name)
    if (!safeName) continue

    const targetDirFull = path.join(realWs, targetFolder)
    fs.mkdirSync(targetDirFull, { recursive: true })
    const allocated = allocateNonConflictingPath(targetDirFull, safeName)
    try {
      moveFileAcrossDevices(full, allocated.fullPath)
      moved.push({
        from: ent.name,
        to: `${targetFolder}/${allocated.filename}`,
        folder: targetFolder,
      })
    } catch {}
  }

  // 2. 清理并归整 /home/dsh 顶层误落盘的办公交付裸文件（非递归，绝不触碰任何目录或隐藏配置）
  const resolvedHome = userHome ? path.resolve(userHome) : ''
  if (resolvedHome && resolvedHome !== realWs && fs.existsSync(resolvedHome)) {
    let homeEntries = []
    try {
      homeEntries = fs.readdirSync(resolvedHome, { withFileTypes: true })
    } catch {}
    for (const ent of homeEntries) {
      if (ent.isSymbolicLink() || ent.isDirectory() || !ent.isFile()) continue
      const full = path.join(resolvedHome, ent.name)
      if (isCleanableTempFile(ent.name, { includeLog: false })) {
        try {
          fs.unlinkSync(full)
          cleanedTempCount += 1
        } catch {}
        continue
      }
      if (ent.name.startsWith('.')) continue
      const lower = ent.name.toLowerCase()
      if (HOME_TOP_IGNORED_LOWER.has(lower)) continue
      const ext = path.extname(lower)
      if (!HOME_TOP_DELIVERABLE_EXTS.has(ext)) continue

      let st
      try {
        st = fs.statSync(full)
      } catch {
        continue
      }
      const targetFolder = resolveOwnerFolderForBareFile(st.mtimeMs || nowMs, nowMs, turns)
      const safeName = sanitizeSegmentName(ent.name)
      if (!safeName) continue

      const targetDirFull = path.join(realWs, targetFolder)
      fs.mkdirSync(targetDirFull, { recursive: true })
      const allocated = allocateNonConflictingPath(targetDirFull, safeName)
      try {
        moveFileAcrossDevices(full, allocated.fullPath)
        moved.push({
          from: ent.name,
          to: `${targetFolder}/${allocated.filename}`,
          folder: targetFolder,
        })
      } catch {}
    }
  }

  return {
    moved,
    movedCount: moved.length,
    cleanedTempCount,
    syncedAttachments: attRes.synced,
  }
}

const OFFICE_HELPER_PY = `
import ast, json, pathlib, re, sys

mode = sys.argv[1]
target = pathlib.Path(sys.argv[2])
ext = target.suffix.lower()

_CELL_REF_RE = re.compile(r"(?:'[^']+'!|[A-Za-z0-9_]+!)?\\$?([A-Za-z]{1,3})\\$?(\\d+)")
_RANGE_RE = re.compile(r"^(?:'[^']+'!|[A-Za-z0-9_]+!)?\\$?([A-Za-z]{1,3})\\$?(\\d+):\\$?([A-Za-z]{1,3})\\$?(\\d+)$")
_FUNC_CALL_RE = re.compile(r"\\b(SUM|AVERAGE|AVG|COUNT|COUNTA|MIN|MAX|ROUND|ABS)\\s*\\(([^()]*)\\)", re.IGNORECASE)

def _col_to_idx(col_str):
    n = 0
    for ch in col_str.upper():
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1

def _fmt_num(val):
    if isinstance(val, bool):
        return str(val)
    f = float(val)
    if f.is_integer():
        return str(int(f))
    return f"{round(f, 6):.6f}".rstrip("0").rstrip(".")

def _safe_arith_eval(expr):
    node = ast.parse(expr, mode="eval")
    def _eval(n):
        if isinstance(n, ast.Expression):
            return _eval(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            v = _eval(n.operand)
            return v if isinstance(n.op, ast.UAdd) else -v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            l, r = _eval(n.left), _eval(n.right)
            if isinstance(n.op, ast.Add):
                return l + r
            if isinstance(n.op, ast.Sub):
                return l - r
            if isinstance(n.op, ast.Mult):
                return l * r
            if r == 0:
                raise ZeroDivisionError("div0")
            return l / r
        raise ValueError("unsupported expr")
    return _eval(node)

def _load_xlsx_sheet_rows_with_formulas(xlsx_path, max_sheets=10, max_rows=160, max_cols=26):
    import openpyxl
    wb_val = openpyxl.load_workbook(str(xlsx_path), read_only=True, data_only=True)
    wb_fml = None
    out_sheets = []
    try:
        for name in wb_val.sheetnames[:max_sheets]:
            ws_val = wb_val[name]
            val_grid = []
            truncated = False
            has_none = False
            for r_idx, row in enumerate(ws_val.iter_rows(values_only=True)):
                if r_idx >= max_rows:
                    truncated = True
                    break
                sliced = list(row or [])[:max_cols]
                if any(v is None for v in sliced):
                    has_none = True
                val_grid.append(sliced)

            fml_grid = None
            if has_none:
                if wb_fml is None:
                    wb_fml = openpyxl.load_workbook(str(xlsx_path), read_only=True, data_only=False)
                if name in wb_fml.sheetnames:
                    ws_fml = wb_fml[name]
                    fml_grid = []
                    for r_idx, row in enumerate(ws_fml.iter_rows(values_only=True)):
                        if r_idx >= max_rows:
                            break
                        fml_grid.append(list(row or [])[:max_cols])

            memo = {}
            def get_raw(r, c):
                if fml_grid is not None and 0 <= r < len(fml_grid) and 0 <= c < len(fml_grid[r]):
                    fv = fml_grid[r][c]
                    if isinstance(fv, str) and fv.strip().startswith("="):
                        return fv.strip()
                if 0 <= r < len(val_grid) and 0 <= c < len(val_grid[r]):
                    return val_grid[r][c]
                return None

            def to_float(v):
                if v is None or isinstance(v, bool):
                    return None
                if isinstance(v, (int, float)):
                    return float(v)
                s = str(v).strip().replace(",", "")
                if not s:
                    return None
                if s.endswith("%"):
                    try:
                        return float(s[:-1]) / 100.0
                    except Exception:
                        return None
                try:
                    return float(s)
                except Exception:
                    return None

            def resolve_cell(r, c, visiting):
                if (r, c) in memo:
                    return memo[(r, c)]
                if 0 <= r < len(val_grid) and 0 <= c < len(val_grid[r]) and val_grid[r][c] is not None:
                    memo[(r, c)] = val_grid[r][c]
                    return val_grid[r][c]
                raw = get_raw(r, c)
                if not (isinstance(raw, str) and raw.startswith("=")):
                    memo[(r, c)] = raw
                    return raw
                if (r, c) in visiting:
                    return raw
                visiting = visiting | {(r, c)}
                expr = raw[1:].strip()
                try:
                    for _ in range(8):
                        m = _FUNC_CALL_RE.search(expr)
                        if not m:
                            break
                        fn = m.group(1).upper()
                        arg_str = m.group(2).strip()
                        parts = [p.strip() for p in arg_str.split(",") if p.strip()] if arg_str else []
                        nums = []
                        non_empty = 0
                        for part in parts:
                            rm = _RANGE_RE.match(part)
                            if rm:
                                c1, r1 = _col_to_idx(rm.group(1)), int(rm.group(2)) - 1
                                c2, r2 = _col_to_idx(rm.group(3)), int(rm.group(4)) - 1
                                for rr in range(min(r1, r2), max(r1, r2) + 1):
                                    for cc in range(min(c1, c2), max(c1, c2) + 1):
                                        cv = resolve_cell(rr, cc, visiting)
                                        if cv is not None and str(cv).strip() != "":
                                            non_empty += 1
                                        nf = to_float(cv)
                                        if nf is not None:
                                            nums.append(nf)
                            else:
                                cm = _CELL_REF_RE.fullmatch(part)
                                if cm:
                                    cv = resolve_cell(int(cm.group(2)) - 1, _col_to_idx(cm.group(1)), visiting)
                                    if cv is not None and str(cv).strip() != "":
                                        non_empty += 1
                                    nf = to_float(cv)
                                    if nf is not None:
                                        nums.append(nf)
                                else:
                                    val_sub = _CELL_REF_RE.sub(
                                        lambda cm2: str(to_float(resolve_cell(int(cm2.group(2)) - 1, _col_to_idx(cm2.group(1)), visiting)) or 0.0),
                                        part,
                                    )
                                    nf = _safe_arith_eval(val_sub)
                                    non_empty += 1
                                    nums.append(nf)
                        if fn == "SUM":
                            rep = sum(nums)
                        elif fn in ("AVERAGE", "AVG"):
                            rep = (sum(nums) / len(nums)) if nums else 0.0
                        elif fn == "COUNT":
                            rep = float(len(nums))
                        elif fn == "COUNTA":
                            rep = float(non_empty)
                        elif fn == "MIN":
                            rep = min(nums) if nums else 0.0
                        elif fn == "MAX":
                            rep = max(nums) if nums else 0.0
                        elif fn == "ROUND":
                            rep = round(nums[0], int(nums[1]) if len(nums) > 1 else 0) if nums else 0.0
                        elif fn == "ABS":
                            rep = abs(nums[0]) if nums else 0.0
                        else:
                            raise ValueError("unsupported fn")
                        expr = expr[:m.start()] + repr(float(rep)) + expr[m.end():]

                    expr_sub = _CELL_REF_RE.sub(
                        lambda cm: repr(
                            float(
                                to_float(resolve_cell(int(cm.group(2)) - 1, _col_to_idx(cm.group(1)), visiting))
                                or 0.0
                            )
                        ),
                        expr,
                    )
                    expr_sub = re.sub(r"(\\d+(?:\\.\\d+)?)%", r"(\\1/100.0)", expr_sub)
                    computed = _safe_arith_eval(expr_sub)
                    res_str = _fmt_num(computed)
                    memo[(r, c)] = res_str
                    return res_str
                except Exception:
                    memo[(r, c)] = raw
                    return raw

            rows = []
            row_count = max(len(val_grid), len(fml_grid) if fml_grid is not None else 0)
            for r_idx in range(row_count):
                col_count = max(
                    len(val_grid[r_idx]) if r_idx < len(val_grid) else 0,
                    len(fml_grid[r_idx]) if (fml_grid is not None and r_idx < len(fml_grid)) else 0,
                )
                vals = []
                for c_idx in range(min(col_count, max_cols)):
                    v = resolve_cell(r_idx, c_idx, set())
                    vals.append("" if v is None else (_fmt_num(v) if isinstance(v, float) else str(v)))
                while vals and vals[-1] == "":
                    vals.pop()
                rows.append(vals)
            max_c = max([len(r) for r in rows], default=0)
            norm_rows = [r + [""] * (max_c - len(r)) for r in rows] if max_c > 0 else []
            out_sheets.append({"name": name, "rows": norm_rows, "truncated": truncated})
    finally:
        wb_val.close()
        if wb_fml is not None:
            wb_fml.close()
    return out_sheets

def create_blank():
    title = sys.argv[3] if len(sys.argv) > 3 else target.stem
    if ext == ".docx":
        import docx
        doc = docx.Document()
        doc.add_heading(title, level=1)
        doc.add_paragraph("")
        doc.save(str(target))
        print(json.dumps({"ok": True}))
        return
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "数据表1"
        ws.append(["序号", "事项名称", "负责人", "备注"])
        wb.save(str(target))
        print(json.dumps({"ok": True}))
        return
    print(json.dumps({"ok": False, "error": "unsupported blank ext"}))

def extract_text():
    chunks = []
    if ext == ".docx":
        import docx
        doc = docx.Document(str(target))
        for p in doc.paragraphs:
            t = (p.text or "").strip()
            if t:
                chunks.append(t)
        for tbl in doc.tables:
            for row in tbl.rows:
                cells = [(c.text or "").strip().replace("\\n", " ") for c in row.cells]
                if any(cells):
                    chunks.append(" | ".join(cells))
    elif ext in (".xlsx", ".xls"):
        for sh in _load_xlsx_sheet_rows_with_formulas(target, max_sheets=8, max_rows=200, max_cols=24):
            chunks.append(f"[{sh['name']}]")
            for row in sh["rows"]:
                vals = [c.strip() for c in row if c and c.strip()]
                if vals:
                    chunks.append(" | ".join(vals))
    elif ext == ".pptx":
        import pptx
        prs = pptx.Presentation(str(target))
        for i, slide in enumerate(prs.slides, 1):
            parts = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    t = (shape.text_frame.text or "").strip()
                    if t:
                        parts.append(t)
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        vals = [(c.text or "").strip().replace("\\n", " ") for c in row.cells]
                        if any(vals):
                            parts.append(" | ".join(vals))
            if parts:
                chunks.append(f"[第{i}页] " + " ".join(parts))
    elif ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(target))
        for page in reader.pages[:40]:
            t = (page.extract_text() or "").strip()
            if t:
                chunks.append(t)
    out = "\\n".join(chunks)[:48000]
    print(json.dumps({"ok": True, "text": out}, ensure_ascii=False))

def preview_structured():
    if ext in (".xlsx", ".xls"):
        sheets = _load_xlsx_sheet_rows_with_formulas(target, max_sheets=10, max_rows=160, max_cols=26)
        print(json.dumps({"ok": True, "mode": "xlsx", "sheets": sheets}, ensure_ascii=False))
        return
    if ext == ".docx":
        import docx
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        doc = docx.Document(str(target))
        blocks = []
        plain = []
        for child in doc.element.body.iterchildren():
            if isinstance(child, CT_P):
                p = Paragraph(child, doc)
                txt = (p.text or "").strip()
                if not txt:
                    continue
                plain.append(txt)
                style_name = str(getattr(p.style, "name", "") or "").lower()
                if "heading 1" in style_name or "title" in style_name:
                    blocks.append({"kind": "heading", "level": 1, "text": txt})
                elif "heading 2" in style_name:
                    blocks.append({"kind": "heading", "level": 2, "text": txt})
                elif "heading 3" in style_name:
                    blocks.append({"kind": "heading", "level": 3, "text": txt})
                else:
                    blocks.append({"kind": "paragraph", "text": txt})
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, doc)
                rows = []
                for row in tbl.rows[:120]:
                    rows.append([(c.text or "").strip() for c in row.cells[:20]])
                if rows:
                    blocks.append({"kind": "table", "rows": rows})
            if len(blocks) >= 260:
                break
        print(json.dumps({"ok": True, "mode": "docx", "blocks": blocks, "content_text": "\\n\\n".join(plain)[:32000]}, ensure_ascii=False))
        return
    if ext == ".pptx":
        import pptx
        prs = pptx.Presentation(str(target))
        slides = []
        for idx, slide in enumerate(prs.slides[:50], 1):
            title = ""
            if slide.shapes.title and slide.shapes.title.text:
                title = slide.shapes.title.text.strip()
            bullets = []
            tables = []
            for shape in slide.shapes:
                if shape == slide.shapes.title:
                    continue
                if getattr(shape, "has_text_frame", False):
                    for para in shape.text_frame.paragraphs:
                        t = (para.text or "").strip()
                        if t:
                            bullets.append(t)
                if getattr(shape, "has_table", False):
                    t_rows = []
                    for row in shape.table.rows[:30]:
                        t_rows.append([(c.text or "").strip() for c in row.cells[:12]])
                    if t_rows:
                        tables.append(t_rows)
            slides.append({"index": idx, "title": title or f"第 {idx} 页", "bullets": bullets[:24], "tables": tables})
        print(json.dumps({"ok": True, "mode": "pptx", "slides": slides}, ensure_ascii=False))
        return
    print(json.dumps({"ok": False, "error": "unsupported preview ext"}))

try:
    if mode == "create_blank":
        create_blank()
    elif mode == "text":
        extract_text()
    elif mode == "preview":
        preview_structured()
except Exception as e:
    print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
`

function runOfficeHelper(mode, fullPath, extraArg = '') {
  const py = resolvePythonBin()
  const args = ['-c', OFFICE_HELPER_PY, mode, fullPath]
  if (extraArg) args.push(extraArg)
  const res = spawnSync(py, args, {
    encoding: 'utf8',
    timeout: 15_000,
    maxBuffer: 16 * 1024 * 1024,
  })
  if (res.status !== 0 || !res.stdout) return { ok: false }
  try {
    return JSON.parse(res.stdout.trim().split('\n').pop() || '{}')
  } catch {
    return { ok: false }
  }
}

export function extractIndexableText(fullPath, ext, sizeBytes, textCache = null, cacheKey = '') {
  if (sizeBytes <= 0 || sizeBytes > MAX_UPLOAD_BYTES) return ''
  const sig = (() => {
    try {
      const st = fs.statSync(fullPath)
      return `${Math.floor(st.mtimeMs)}:${st.size}`
    } catch {
      return ''
    }
  })()
  if (textCache && cacheKey && sig && textCache[cacheKey]?.sig === sig) {
    return String(textCache[cacheKey].text || '')
  }

  let extracted = ''
  if (TEXT_EDITABLE_EXTS.has(ext) && sizeBytes <= MAX_TEXT_READ_BYTES) {
    try {
      extracted = fs.readFileSync(fullPath, 'utf8').slice(0, 48_000)
    } catch {
      extracted = ''
    }
  } else if (RICH_INDEXABLE_EXTS.has(ext)) {
    const parsed = runOfficeHelper('text', fullPath)
    if (parsed && parsed.ok && typeof parsed.text === 'string') {
      extracted = parsed.text
    }
  }

  if (textCache && cacheKey && sig) {
    textCache[cacheKey] = { sig, text: extracted }
  }
  return extracted
}

export function createPersonalIndexSyncer({
  platformUrl = PLATFORM,
  token = TOKEN,
  wsRoot = WS_ROOT,
  cacheFile = INDEX_CACHE_FILE,
  fetchImpl = globalThis.fetch,
} = {}) {
  let syncing = false
  let rerunNeeded = false
  let lastTreeDigest = ''
  const cleanPlatform = String(platformUrl || '').replace(/\/$/, '')

  return async function syncPersonalIndex({ force = false } = {}) {
    if (!token || typeof fetchImpl !== 'function') return { ok: false, synced: 0 }
    if (syncing) {
      rerunNeeded = true
      return { ok: true, synced: 0, queued: true }
    }
    syncing = true
    try {
      const tree = buildWorkspaceTree(wsRoot)
      const digestSource = tree.flatFiles
        .map((f) => `${f.relPath}:${Math.floor(f.updated_ms)}:${f.size_bytes}`)
        .join('|')
      const nextDigest = crypto.createHash('sha256').update(digestSource).digest('hex')
      if (!force && nextDigest === lastTreeDigest) {
        return { ok: true, synced: 0, unchanged: true }
      }

      const textCache = loadJsonFile(cacheFile, {})
      const nextCache = {}
      const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })

      const items = tree.flatFiles.map((f) => {
        const full = path.join(realRoot, ...f.relPath.split('/'))
        const contentText = extractIndexableText(
          full,
          f.ext,
          f.size_bytes,
          nextCache,
          f.relPath,
        )
        return {
          rel_path: f.relPath,
          title: f.title,
          ext: f.ext,
          size_bytes: f.size_bytes,
          updated_at: f.updated_at,
          content_text: contentText || f.title,
        }
      })

      saveJsonFileAtomic(cacheFile, nextCache)

      const resp = await fetchImpl(`${cleanPlatform}/api/library/personal/sync`, {
        method: 'POST',
        headers: {
          Authorization: `token ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ items, prune_missing: true }),
        signal: AbortSignal.timeout(20_000),
      })
      if (resp.ok) {
        lastTreeDigest = nextDigest
        const data = await resp.json().catch(() => ({}))
        return { ok: true, synced: Number(data.synced ?? items.length) }
      }
      return { ok: false, synced: 0, status: resp.status }
    } catch {
      return { ok: false, synced: 0 }
    } finally {
      syncing = false
      if (rerunNeeded) {
        rerunNeeded = false
        setTimeout(() => void syncPersonalIndex({ force: false }), 500)
      }
    }
  }
}

function buildLocalSnippet(text, query) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim()
  if (!clean) return ''
  const qLower = String(query || '').trim().toLowerCase()
  const idx = qLower ? clean.toLowerCase().indexOf(qLower) : -1
  if (idx < 0) return clean.slice(0, 180)
  const start = Math.max(0, idx - 50)
  const slice = clean.slice(start, start + 180)
  return `${start > 0 ? '…' : ''}${slice}${start + 180 < clean.length ? '…' : ''}`
}

export async function searchPersonalWorkspace({
  query,
  limit = 20,
  wsRoot = WS_ROOT,
  platformUrl = PLATFORM,
  token = TOKEN,
  cacheFile = INDEX_CACHE_FILE,
  fetchImpl = globalThis.fetch,
} = {}) {
  const q = String(query || '').trim()
  const tree = buildWorkspaceTree(wsRoot)
  const cap = Math.max(1, Math.min(50, Number(limit) || 20))

  if (!q) {
    return tree.flatFiles.slice(0, cap).map((f) => ({
      doc_id: f.relPath,
      rel_path: f.relPath,
      title: f.title,
      parent_path: f.parentPath,
      snippet: f.parentPath ? `位于「${f.parentPath}」` : '根目录',
      ext: f.ext,
      size_bytes: f.size_bytes,
      updated_at: f.updated_at,
    }))
  }

  const byRel = new Map(tree.flatFiles.map((f) => [f.relPath, f]))
  const resultsMap = new Map()
  const cleanPlatform = String(platformUrl || '').replace(/\/$/, '')

  // 1. 远程分块全文检索（PostgreSQL 索引）
  if (token && typeof fetchImpl === 'function') {
    try {
      const resp = await fetchImpl(
        `${cleanPlatform}/api/library/personal/search?q=${encodeURIComponent(q)}&limit=${cap}`,
        {
          headers: { Authorization: `token ${token}` },
          signal: AbortSignal.timeout(8_000),
        },
      )
      if (resp.ok) {
        const data = await resp.json().catch(() => ({}))
        for (const item of data.items || []) {
          const rel = String(item.rel_path || '').trim()
          if (!rel || !byRel.has(rel)) continue
          const localMeta = byRel.get(rel)
          resultsMap.set(rel, {
            doc_id: item.doc_id || rel,
            rel_path: rel,
            title: localMeta.title,
            parent_path: localMeta.parentPath,
            snippet: String(item.snippet || ''),
            ext: localMeta.ext,
            size_bytes: localMeta.size_bytes,
            updated_at: localMeta.updated_at,
          })
        }
      }
    } catch {}
  }

  // 2. 本地文件名/路径与缓存正文即时匹配（保障刚生成尚未刷入索引的文件 0 延迟可搜）
  const qLower = q.toLowerCase()
  const textCache = loadJsonFile(cacheFile, {})
  for (const f of tree.flatFiles) {
    if (resultsMap.size >= cap && resultsMap.has(f.relPath)) continue
    const pathHit = f.relPath.toLowerCase().includes(qLower)
    const cachedText = String(textCache[f.relPath]?.text || '')
    const bodyHit = !pathHit && cachedText.toLowerCase().includes(qLower)
    if (!pathHit && !bodyHit) continue
    if (!resultsMap.has(f.relPath) && resultsMap.size < cap) {
      resultsMap.set(f.relPath, {
        doc_id: f.relPath,
        rel_path: f.relPath,
        title: f.title,
        parent_path: f.parentPath,
        snippet: bodyHit
          ? buildLocalSnippet(cachedText, q)
          : f.parentPath
            ? `所属文件夹：${f.parentPath}`
            : '根目录文件',
        ext: f.ext,
        size_bytes: f.size_bytes,
        updated_at: f.updated_at,
      })
    }
  }

  return [...resultsMap.values()].slice(0, cap)
}

export async function ensureCompanionUniverFile({
  univerService,
  wsRoot = WS_ROOT,
  targetPath,
} = {}) {
  const { fullPath: srcFull, relPath, realRoot } = resolveSafeWorkspacePath(wsRoot, targetPath)
  if (!fs.existsSync(srcFull) || !fs.statSync(srcFull).isFile()) {
    throw new LibraryPathError('目标办公文档不存在', 404)
  }
  const ext = path.extname(srcFull).toLowerCase()
  if (!UNIVER_SUPPORTED_EXTS.has(ext)) {
    throw new LibraryPathError('该文件格式不支持转换为 Univer 工作簿', 400)
  }
  if (
    ext === '.xls' ||
    !univerService ||
    typeof univerService.newFile !== 'function' ||
    typeof univerService.worktree !== 'function' ||
    typeof univerService.importUnitContent !== 'function'
  ) {
    return {
      ok: true,
      fallback: true,
      sourceRelPath: relPath,
      univerRelPath: relPath,
    }
  }

  const cacheRoot = path.resolve(realRoot, UNIVER_CACHE_DIR_NAME)
  const univerRelPath = `${UNIVER_CACHE_DIR_NAME}/${relPath}.univer`
  const univerFullPath = path.resolve(realRoot, ...univerRelPath.split('/'))
  if (!univerFullPath.startsWith(`${cacheRoot}${path.sep}`)) {
    throw new LibraryPathError('伴生缓存路径越界', 403)
  }
  const metaFullPath = `${univerFullPath}.meta.json`

  const srcStat = fs.statSync(srcFull)
  const srcMtimeMs = Math.floor(srcStat.mtimeMs)
  const prevMeta = loadJsonFile(metaFullPath, null)

  if (
    fs.existsSync(univerFullPath) &&
    prevMeta &&
    prevMeta.sourceMtimeMs === srcMtimeMs &&
    prevMeta.sourceSize === srcStat.size
  ) {
    return {
      ok: true,
      cached: true,
      sourceRelPath: relPath,
      univerRelPath,
      containerPath: univerFullPath,
      unitId: String(prevMeta.unitId || ''),
    }
  }

  fs.mkdirSync(path.dirname(univerFullPath), { recursive: true })
  if (fs.existsSync(univerFullPath)) {
    fs.rmSync(univerFullPath, { force: true })
  }

  await univerService.newFile({ workspace: realRoot, file: univerFullPath })
  const wtCreated = await univerService.worktree({
    action: 'create',
    workspace: realRoot,
    file: univerFullPath,
    name: 'library-import',
  })
  const wtId = String(wtCreated?.result?.worktreeId || '').trim()
  if (!wtId) {
    throw new Error('创建 Univer 导入工作树失败')
  }

  const unitName = path.basename(srcFull, ext).trim() || '办公文档'
  const imported = await univerService.importUnitContent({
    workspace: realRoot,
    file: univerFullPath,
    source: srcFull,
    worktreeId: wtId,
    name: unitName,
    ...(ext === '.docx' ? { docType: 'traditional' } : {}),
  })
  await univerService.worktree({
    action: 'ready',
    workspace: realRoot,
    file: univerFullPath,
    worktreeId: wtId,
  })
  await univerService.worktree({
    action: 'merge',
    workspace: realRoot,
    file: univerFullPath,
    worktreeId: wtId,
  })

  let resolvedUnitId = String(imported?.result?.unitId || '').trim()
  if (!resolvedUnitId && typeof univerService.status === 'function') {
    const stInfo = await univerService
      .status({ workspace: realRoot, file: univerFullPath })
      .catch(() => null)
    resolvedUnitId = String(stInfo?.result?.trunk?.units?.[0]?.unitId || '').trim()
  }

  const uStat = fs.statSync(univerFullPath)
  saveJsonFileAtomic(metaFullPath, {
    sourceRelPath: relPath,
    sourceMtimeMs: srcMtimeMs,
    sourceSize: srcStat.size,
    univerMtimeMs: Math.floor(uStat.mtimeMs),
    unitId: resolvedUnitId,
  })

  return {
    ok: true,
    cached: false,
    sourceRelPath: relPath,
    univerRelPath,
    containerPath: univerFullPath,
    unitId: resolvedUnitId,
  }
}

async function syncCompanionUniverBackIfEdited({
  univerService,
  realRoot,
  relPath,
  srcFullPath,
} = {}) {
  if (!univerService || typeof univerService.exportUnitContent !== 'function') return false
  const ext = path.extname(srcFullPath).toLowerCase()
  if (!UNIVER_SUPPORTED_EXTS.has(ext) || ext === '.xls') return false

  const cacheRoot = path.resolve(realRoot, UNIVER_CACHE_DIR_NAME)
  const univerFullPath = path.resolve(realRoot, UNIVER_CACHE_DIR_NAME, ...relPath.split('/')) + '.univer'
  if (!univerFullPath.startsWith(`${cacheRoot}${path.sep}`) || !fs.existsSync(univerFullPath)) {
    return false
  }
  const metaFullPath = `${univerFullPath}.meta.json`
  const meta = loadJsonFile(metaFullPath, null)
  if (!meta) return false

  let uStat
  let srcStat
  try {
    uStat = fs.statSync(univerFullPath)
    srcStat = fs.statSync(srcFullPath)
  } catch {
    return false
  }
  const uMtime = Math.floor(uStat.mtimeMs)
  const sMtime = Math.floor(srcStat.mtimeMs)
  if (sMtime !== meta.sourceMtimeMs || uMtime <= Number(meta.univerMtimeMs || 0) + 50) {
    return false
  }

  let targetUnitId = String(meta.unitId || '').trim()
  if (!targetUnitId && typeof univerService.status === 'function') {
    const stInfo = await univerService
      .status({ workspace: realRoot, file: univerFullPath })
      .catch(() => null)
    targetUnitId = String(stInfo?.result?.trunk?.units?.[0]?.unitId || '').trim()
  }
  if (!targetUnitId) return false

  try {
    await univerService.exportUnitContent({
      workspace: realRoot,
      file: univerFullPath,
      output: srcFullPath,
      unitId: targetUnitId,
    })
    const nextSrc = fs.statSync(srcFullPath)
    const nextUni = fs.statSync(univerFullPath)
    saveJsonFileAtomic(metaFullPath, {
      ...meta,
      sourceMtimeMs: Math.floor(nextSrc.mtimeMs),
      sourceSize: nextSrc.size,
      univerMtimeMs: Math.floor(nextUni.mtimeMs),
      unitId: targetUnitId,
    })
    return true
  } catch {
    return false
  }
}

export async function apply(ctx) {
  const syncPersonalIndex = createPersonalIndexSyncer()
  let indexSyncTimer = null
  let postTurnTidyTimer = null

  const scheduleIndexSync = (delayMs = 1200) => {
    if (indexSyncTimer) clearTimeout(indexSyncTimer)
    indexSyncTimer = setTimeout(() => {
      indexSyncTimer = null
      void syncPersonalIndex()
    }, delayMs)
    indexSyncTimer.unref?.()
  }

  const runTidyAndSync = async () => {
    const res = runWorkspaceTidy()
    await syncPersonalIndex()
    return res
  }

  const schedulePostTurnTidy = () => {
    if (postTurnTidyTimer) clearTimeout(postTurnTidyTimer)
    postTurnTidyTimer = setTimeout(() => {
      postTurnTidyTimer = null
      const anyRunning =
        ctx.agents && typeof ctx.agents.list === 'function'
          ? ctx.agents.list().some((a) => a && a.status === 'running')
          : false
      if (anyRunning) {
        schedulePostTurnTidy()
        return
      }
      void runTidyAndSync()
    }, POST_TURN_TIDY_DEBOUNCE_MS)
    postTurnTidyTimer.unref?.()
  }

  if (typeof ctx.on === 'function') {
    ctx.on('agent/status', (payload) => {
      if (payload?.status === 'idle') {
        schedulePostTurnTidy()
      }
    })
  }

  if (ctx.connection) {
    const reg = (pathUrl, methods, handler) =>
      ctx.effect(
        () =>
          ctx.connection.fetch.register({
            path: pathUrl,
            methods,
            requestBody: 'buffered',
            fetch: async (req) => {
              try {
                return await handler(req)
              } catch (err) {
                if (err instanceof LibraryPathError) {
                  return jsonResp({ ok: false, error: err.message }, err.status || 400)
                }
                return jsonResp(
                  { ok: false, error: String(err?.message || '资料库文件操作失败') },
                  500,
                )
              }
            },
          }),
        `dsh-web-library: ${methods.join('/')} ${pathUrl}`,
      )

    reg('/api/dsh-web-library/tree', ['GET'], async () => {
      const attSync = syncChatAttachmentsToPersonalFolder()
      if (attSync.synced > 0) scheduleIndexSync(600)
      const tree = buildWorkspaceTree(WS_ROOT)
      return jsonResp({ ok: true, ...tree })
    })

    reg('/api/dsh-web-library/search', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const q = u.searchParams.get('q') || ''
      const limit = Number(u.searchParams.get('limit') || 20)
      const items = await searchPersonalWorkspace({ query: q, limit })
      return jsonResp({ ok: true, items })
    })

    reg('/api/dsh-web-library/mkdir', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const parentRaw = String(body.parentPath || '').trim()
      const rawName = String(body.name || body.path || '').trim()
      if (!rawName) return jsonResp({ ok: false, error: '请输入文件夹名称' }, 400)

      const subParts = rawName
        .replace(/\\/g, '/')
        .split('/')
        .map((seg) => sanitizeSegmentName(seg, { allowDotExt: false }))
        .filter(Boolean)
      if (subParts.length === 0) {
        return jsonResp({ ok: false, error: '文件夹名称不合法或属于保留名称' }, 400)
      }

      const combinedRel = [parentRaw, ...subParts].filter(Boolean).join('/')
      const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, combinedRel)
      if (fs.existsSync(fullPath)) {
        return jsonResp({ ok: false, error: '该位置已存在同名文件夹或文件' }, 409)
      }
      fs.mkdirSync(fullPath, { recursive: true })
      return jsonResp({ ok: true, relPath, name: path.basename(fullPath) })
    })

    reg('/api/dsh-web-library/create-doc', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const rawParent = String(body.parentPath || '').trim()
      // 根级未选定子目录时，新建文档/笔记统一归入「个人上传与笔记/」
      const effectiveParent = rawParent || PERSONAL_UPLOAD_FOLDER
      const { fullPath: parentFull, relPath: parentRel } = resolveSafeWorkspacePath(
        WS_ROOT,
        effectiveParent,
      )

      let ext = String(body.ext || '.md').trim().toLowerCase()
      if (!ext.startsWith('.')) ext = `.${ext}`
      if (!['.md', '.csv', '.txt', '.docx', '.xlsx', '.json'].includes(ext)) {
        return jsonResp({ ok: false, error: '不支持的新建文档类型' }, 400)
      }

      const rawTitle = String(body.title || '未命名文档').trim()
      const stem = rawTitle.toLowerCase().endsWith(ext)
        ? rawTitle.slice(0, -ext.length)
        : rawTitle
      const safeFilename = sanitizeSegmentName(`${stem || '未命名文档'}${ext}`)
      if (!safeFilename) {
        return jsonResp({ ok: false, error: '请输入有效的文档名称' }, 400)
      }

      fs.mkdirSync(parentFull, { recursive: true })
      const allocated = allocateNonConflictingPath(parentFull, safeFilename)
      const displayStem = path.basename(allocated.filename, ext)

      if (ext === '.docx' || ext === '.xlsx') {
        const created = runOfficeHelper('create_blank', allocated.fullPath, displayStem)
        if (!created.ok) {
          return jsonResp({ ok: false, error: created.error || '初始化空白办公文档失败' }, 500)
        }
      } else {
        const defaultContent =
          typeof body.content === 'string'
            ? body.content
            : ext === '.md'
              ? `# ${displayStem}\n\n`
              : ext === '.csv'
                ? '列名 1,列名 2,列名 3\n,,\n'
                : ext === '.json'
                  ? '{\n  \n}\n'
                  : ''
        fs.writeFileSync(allocated.fullPath, defaultContent, 'utf8')
      }

      const st = fs.statSync(allocated.fullPath)
      const fileRel = `${parentRel}/${allocated.filename}`
      scheduleIndexSync(800)
      return jsonResp({
        ok: true,
        file: {
          id: fileRel,
          relPath: fileRel,
          parentPath: parentRel,
          name: allocated.filename,
          title: allocated.filename,
          ext,
          size_bytes: st.size,
          updated_at: new Date(st.mtimeMs).toISOString(),
        },
      })
    })

    reg('/api/dsh-web-library/upload', ['POST'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const ctype = String(req.headers?.get?.('content-type') || '').toLowerCase()
      let rawParent = ''
      let rawFilename = ''
      let buf = null

      if (!u.searchParams.get('filename') && ctype.includes('application/json')) {
        const body = await req.json().catch(() => ({}))
        rawParent = String(body.parentPath || '').trim()
        rawFilename = String(body.filename || body.title || '').trim()
        buf = Buffer.from(String(body.content_b64 || ''), 'base64')
      } else {
        rawParent = String(u.searchParams.get('parentPath') || '').trim()
        rawFilename = String(u.searchParams.get('filename') || '').trim()
        buf = Buffer.from(await req.arrayBuffer())
      }

      if (!rawFilename) return jsonResp({ ok: false, error: '缺少上传文件名' }, 400)
      if (!buf || buf.byteLength > MAX_UPLOAD_BYTES) {
        return jsonResp({ ok: false, error: '单个上传文件不能超过 50 MB' }, 413)
      }

      const leafName = rawFilename.replace(/\\/g, '/').split('/').pop() || ''
      const safeName = sanitizeSegmentName(leafName)
      if (!safeName) {
        return jsonResp({ ok: false, error: '文件名不合法或属于受保护系统文件' }, 400)
      }

      // 根级未选定子目录时，默认存入「个人上传与笔记/」
      const effectiveParent = rawParent || PERSONAL_UPLOAD_FOLDER
      const { fullPath: parentFull, relPath: parentRel } = resolveSafeWorkspacePath(
        WS_ROOT,
        effectiveParent,
      )
      fs.mkdirSync(parentFull, { recursive: true })
      const allocated = allocateNonConflictingPath(parentFull, safeName)
      fs.writeFileSync(allocated.fullPath, buf)

      const st = fs.statSync(allocated.fullPath)
      const fileRel = `${parentRel}/${allocated.filename}`
      scheduleIndexSync(800)
      return jsonResp({
        ok: true,
        file: {
          id: fileRel,
          relPath: fileRel,
          parentPath: parentRel,
          name: allocated.filename,
          title: allocated.filename,
          ext: path.extname(allocated.filename).toLowerCase(),
          size_bytes: st.size,
          updated_at: new Date(st.mtimeMs).toISOString(),
        },
      })
    })

    reg('/api/dsh-web-library/move', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const fromRaw = String(body.fromPath || '').trim()
      if (!fromRaw) return jsonResp({ ok: false, error: '缺少源路径' }, 400)
      const { fullPath: srcFull, relPath: srcRel, realRoot } = resolveSafeWorkspacePath(
        WS_ROOT,
        fromRaw,
      )
      if (!fs.existsSync(srcFull)) {
        return jsonResp({ ok: false, error: '源文件或文件夹不存在' }, 404)
      }
      const srcStat = fs.lstatSync(srcFull)
      const isDir = srcStat.isDirectory()
      const origBase = path.basename(srcFull)

      const targetDirRaw =
        body.toDir !== undefined ? String(body.toDir || '').trim() : path.posix.dirname(srcRel) === '.' ? '' : path.posix.dirname(srcRel)
      const { fullPath: destDirFull, relPath: destDirRel } = resolveSafeWorkspacePath(
        WS_ROOT,
        targetDirRaw,
        { allowRoot: true },
      )
      if (!fs.existsSync(destDirFull) || !fs.statSync(destDirFull).isDirectory()) {
        return jsonResp({ ok: false, error: '目标文件夹不存在' }, 404)
      }

      let desiredBase = origBase
      if (typeof body.newName === 'string' && body.newName.trim()) {
        let candidateName = body.newName.trim()
        if (!isDir) {
          const prevExt = path.extname(origBase)
          if (prevExt && !candidateName.toLowerCase().endsWith(prevExt.toLowerCase())) {
            candidateName = `${candidateName}${prevExt}`
          }
        }
        const safe = sanitizeSegmentName(candidateName, { allowDotExt: !isDir })
        if (!safe) return jsonResp({ ok: false, error: '新名称不合法或属于系统保留名称' }, 400)
        desiredBase = safe
      }

      const destFull = path.resolve(destDirFull, desiredBase)
      if (destFull !== realRoot && !destFull.startsWith(`${realRoot}${path.sep}`)) {
        return jsonResp({ ok: false, error: '目标路径越界' }, 403)
      }
      if (destFull === srcFull) {
        return jsonResp({ ok: true, relPath: srcRel, name: origBase })
      }
      if (isDir && (destFull === srcFull || destFull.startsWith(`${srcFull}${path.sep}`))) {
        return jsonResp({ ok: false, error: '不能将文件夹移动到其自身或下级子文件夹中' }, 400)
      }
      if (fs.existsSync(destFull)) {
        return jsonResp({ ok: false, error: '目标位置已存在同名文件或文件夹' }, 409)
      }

      moveFileAcrossDevices(srcFull, destFull)
      const newRel = destDirRel ? `${destDirRel}/${desiredBase}` : desiredBase
      scheduleIndexSync(800)
      return jsonResp({ ok: true, relPath: newRel, name: desiredBase, is_folder: isDir })
    })

    reg('/api/dsh-web-library/delete', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
      if (!fs.existsSync(fullPath)) {
        return jsonResp({ ok: false, error: '目标文件或文件夹不存在' }, 404)
      }
      fs.rmSync(fullPath, { recursive: true, force: false })
      scheduleIndexSync(600)
      return jsonResp({ ok: true, deleted: relPath })
    })

    const resolveUniverService = () =>
      ctx.univer || (typeof ctx.get === 'function' ? ctx.get('univer') : null)

    reg('/api/dsh-web-library/open-univer', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      if (!targetRaw) return jsonResp({ ok: false, error: '缺少目标文件路径' }, 400)
      const result = await ensureCompanionUniverFile({
        univerService: resolveUniverService(),
        wsRoot: WS_ROOT,
        targetPath: targetRaw,
      })
      return jsonResp(result)
    })

    reg('/api/dsh-web-library/read', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const { fullPath, relPath, realRoot } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
      if (!fs.existsSync(fullPath)) {
        return jsonResp({ ok: false, error: '未找到该文件' }, 404)
      }
      if (
        await syncCompanionUniverBackIfEdited({
          univerService: resolveUniverService(),
          realRoot,
          relPath,
          srcFullPath: fullPath,
        })
      ) {
        scheduleIndexSync(800)
      }
      const st = fs.statSync(fullPath)
      if (!st.isFile()) {
        return jsonResp({ ok: false, error: '目标路径是文件夹，无法按文件读取' }, 400)
      }

      const title = path.basename(fullPath)
      const ext = path.extname(title).toLowerCase()
      const baseMeta = {
        ok: true,
        id: relPath,
        relPath,
        parentPath: path.posix.dirname(relPath) === '.' ? '' : path.posix.dirname(relPath),
        title,
        ext,
        size_bytes: st.size,
        updated_at: new Date(st.mtimeMs).toISOString(),
      }

      if (TEXT_EDITABLE_EXTS.has(ext) && st.size <= MAX_TEXT_READ_BYTES) {
        const content = fs.readFileSync(fullPath, 'utf8')
        const mode = ext === '.csv' ? 'csv' : ext === '.md' || ext === '.markdown' ? 'markdown' : 'text'
        return jsonResp({ ...baseMeta, mode, editable: true, content })
      }
      if (ext === '.xlsx' || ext === '.xls' || ext === '.docx' || ext === '.pptx') {
        const preview = runOfficeHelper('preview', fullPath)
        if (preview && preview.ok) {
          return jsonResp({ ...baseMeta, ...preview, editable: false })
        }
      }
      if (ext === '.pdf') {
        return jsonResp({ ...baseMeta, mode: 'pdf', editable: false })
      }
      if (IMAGE_EXTS.has(ext)) {
        return jsonResp({ ...baseMeta, mode: 'image', editable: false })
      }
      return jsonResp({ ...baseMeta, mode: 'card', editable: false })
    })

    reg('/api/dsh-web-library/write', ['PUT'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
      if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
        return jsonResp({ ok: false, error: '目标文件不存在' }, 404)
      }
      const ext = path.extname(fullPath).toLowerCase()
      if (!TEXT_EDITABLE_EXTS.has(ext)) {
        return jsonResp({ ok: false, error: '该格式请使用工作台专业编辑器修改保存' }, 400)
      }
      const content = typeof body.content === 'string' ? body.content : ''
      fs.writeFileSync(fullPath, content, 'utf8')
      const st = fs.statSync(fullPath)
      scheduleIndexSync(800)
      return jsonResp({
        ok: true,
        file: {
          id: relPath,
          relPath,
          parentPath: path.posix.dirname(relPath) === '.' ? '' : path.posix.dirname(relPath),
          name: path.basename(fullPath),
          title: path.basename(fullPath),
          ext,
          size_bytes: st.size,
          updated_at: new Date(st.mtimeMs).toISOString(),
        },
      })
    })

    reg('/api/dsh-web-library/download', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const inline = u.searchParams.get('inline') === '1'
      const { fullPath, relPath, realRoot } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
      if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
        return jsonResp({ ok: false, error: '文件不存在' }, 404)
      }
      if (
        await syncCompanionUniverBackIfEdited({
          univerService: resolveUniverService(),
          realRoot,
          relPath,
          srcFullPath: fullPath,
        })
      ) {
        scheduleIndexSync(800)
      }
      const filename = path.basename(fullPath)
      const ext = path.extname(filename).toLowerCase()
      const safeInline = inline && (ext === '.pdf' || IMAGE_EXTS.has(ext)) && ext !== '.svg'
      const contentType = safeInline
        ? MIME_BY_EXT[ext] || 'application/octet-stream'
        : ext === '.html' || ext === '.htm' || ext === '.svg'
          ? 'application/octet-stream'
          : MIME_BY_EXT[ext] || 'application/octet-stream'
      const disposition = `${safeInline ? 'inline' : 'attachment'}; filename*=UTF-8''${encodeURIComponent(filename)}`
      const buf = fs.readFileSync(fullPath)
      return new Response(buf, {
        status: 200,
        headers: {
          'content-type': contentType,
          'content-disposition': disposition,
          'x-content-type-options': 'nosniff',
          'cache-control': 'no-store',
        },
      })
    })

    reg('/api/dsh-web-library/tidy', ['POST'], async () => {
      const res = await runTidyAndSync()
      return jsonResp({ ok: true, ...res })
    })
  }

  ctx.effect(() => {
    const bootTimer = setTimeout(() => {
      void runTidyAndSync()
    }, 3_500)
    bootTimer.unref?.()
    const periodicTimer = setInterval(() => {
      void runTidyAndSync()
    }, TIDY_INTERVAL_MS)
    periodicTimer.unref?.()
    return () => {
      clearTimeout(bootTimer)
      clearInterval(periodicTimer)
      if (indexSyncTimer) clearTimeout(indexSyncTimer)
      if (postTurnTidyTimer) clearTimeout(postTurnTidyTimer)
    }
  }, 'dsh-web-library: workspace tidier & personal index sync')
}
