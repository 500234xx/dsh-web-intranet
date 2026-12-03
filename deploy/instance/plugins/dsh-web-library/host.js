// dsh-web-library 宿主侧（ADR 0006 纯个人多级层级资料库）：
// 1. 直接映射个人容器单一工作空间 /home/dsh/工作空间（全路径经 path.resolve + realpath 边界与防软链接逃逸锁死，AGENTS.md/.log 等正常文件全面开放）；
// 2. 按已启用数字员工幂等实建专属目录与五源自动归整（无 YYYY-MM 日期层）：
//    - 实例启动与目录同步时幂等实建已启用的各 <数字员工中文名称>/、通用助手/ 与 个人上传与笔记/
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
const ENABLED_EMPLOYEE_FOLDERS_FILE = path.join(DSH_HOME, 'storages', 'enabled-employee-folders.json')
const RECENT_TURNS_SYM = Symbol.for('dsh.recentAgentTurns')
const ENABLED_EMPLOYEE_FOLDERS_SYM = Symbol.for('dsh.enabledEmployeeFolders')

export const PERSONAL_UPLOAD_FOLDER = '个人上传与笔记'
export const UNTIDIED_FALLBACK_FOLDER = '待整理'
export const GENERAL_ASSISTANT_FOLDER = '通用助手'

const HIDDEN_DIR_NAMES = new Set([
  'node_modules',
  '__pycache__',
  '资料库引用',
  '.univer-cache',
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
  '.ds_store',
  'thumbs.db',
])

const INDEX_SKIPPED_ROOT_FILES_LOWER = new Set([
  'agents.md',
  'claude.md',
])

const HOME_TOP_DELIVERABLE_EXTS = new Set([
  '.univer',
  '.docx',
  '.doc',
  '.xlsx',
  '.xls',
  '.pptx',
  '.ppt',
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
  '.log',
  '.drawio',
  '.mm',
])

const RICH_INDEXABLE_EXTS = new Set(['.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt', '.pdf'])
const LEGACY_OFFICE_CONVERT_MAP = new Map([
  ['.doc', 'docx'],
  ['.xls', 'xlsx'],
  ['.ppt', 'pptx'],
])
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
  '.doc': 'application/msword',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.xls': 'application/vnd.ms-excel',
  '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  '.ppt': 'application/vnd.ms-powerpoint',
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
    lower.endsWith('.part')
  )
}

export function isCleanableTempFile(name, { includeLog = false } = {}) {
  if (!name) return false
  const lower = String(name).toLowerCase()
  if (lower === '.ds_store' || lower === 'thumbs.db') return true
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

function normalizeClientWorkspaceInput(wsRoot, rawInput) {
  const s = String(rawInput ?? '').trim()
  if (!s) return ''
  const rootNorm = path.resolve(wsRoot).replace(/\\/g, '/').replace(/\/+$/, '')
  const inNorm = s.replace(/\\/g, '/')
  if (inNorm === rootNorm) return ''
  if (inNorm.startsWith(`${rootNorm}/`)) {
    return inNorm.slice(rootNorm.length + 1)
  }
  return s
}

async function convertViaOpenDocService(filename, srcBuf, targetFormat) {
  const openBase = String(
    process.env.DSH_OPEN_API_URL || `${PLATFORM}/api/open/v1`,
  ).replace(/\/+$/, '')
  const headers = { 'content-type': 'application/json' }
  if (!openBase.includes('127.0.0.1:18935') && TOKEN) {
    headers.authorization = `token ${TOKEN}`
  }
  const resp = await fetch(`${openBase}/doc/convert`, {
    method: 'POST',
    headers,
    body: JSON.stringify({
      filename,
      content_base64: srcBuf.toString('base64'),
      target_format: targetFormat,
      response_mode: 'binary',
    }),
    signal: AbortSignal.timeout(90_000),
  })
  if (!resp.ok) {
    const errTxt = await resp.text().catch(() => '')
    let msg = `公共文档转换服务返回 HTTP ${resp.status}`
    try {
      const parsed = JSON.parse(errTxt)
      if (parsed && parsed.error) msg = String(parsed.error)
    } catch {}
    throw new Error(msg)
  }
  const ctype = String(resp.headers.get('content-type') || '').toLowerCase()
  if (ctype.includes('application/json')) {
    const data = await resp.json()
    if (data && data.content_base64) {
      return Buffer.from(String(data.content_base64), 'base64')
    }
    throw new Error((data && data.error) || '文档转换响应缺少二进制载荷')
  }
  return Buffer.from(await resp.arrayBuffer())
}

export async function renderLegacyOfficePreviewPdf(wsRoot = WS_ROOT, rawPath = '') {
  const relCandidate = normalizeClientWorkspaceInput(wsRoot, rawPath)
  const { fullPath, realRoot } = resolveSafeWorkspacePath(wsRoot, relCandidate)
  if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
    throw new LibraryPathError('原文件不存在', 404)
  }
  const ext = path.extname(fullPath).toLowerCase()
  if (!LEGACY_OFFICE_CONVERT_MAP.has(ext)) {
    throw new LibraryPathError('仅支持 .doc / .xls / .ppt 旧版文档预览转换', 400)
  }
  const srcBuf = fs.readFileSync(fullPath)
  const sha = crypto.createHash('sha256').update(srcBuf).digest('hex')
  const cacheDir = path.join(realRoot, '.univer-office-cache', 'legacy-pdf')
  fs.mkdirSync(cacheDir, { recursive: true })
  const cachedPdf = path.join(cacheDir, `${sha}.pdf`)
  if (fs.existsSync(cachedPdf) && fs.statSync(cachedPdf).size > 0) {
    return { pdfBuf: fs.readFileSync(cachedPdf), filename: `${path.basename(fullPath, ext)}.pdf`, cached: true }
  }
  const pdfBuf = await convertViaOpenDocService(path.basename(fullPath), srcBuf, 'pdf')
  const tmpPdf = `${cachedPdf}.${process.pid}.tmp`
  fs.writeFileSync(tmpPdf, pdfBuf)
  fs.renameSync(tmpPdf, cachedPdf)
  return { pdfBuf, filename: `${path.basename(fullPath, ext)}.pdf`, cached: false }
}

export async function convertLegacyOfficeToModern(wsRoot = WS_ROOT, rawPath = '') {
  const relCandidate = normalizeClientWorkspaceInput(wsRoot, rawPath)
  const { fullPath, relPath, realRoot } = resolveSafeWorkspacePath(wsRoot, relCandidate)
  if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
    throw new LibraryPathError('原文件不存在', 404)
  }
  const ext = path.extname(fullPath).toLowerCase()
  const targetFmt = LEGACY_OFFICE_CONVERT_MAP.get(ext)
  if (!targetFmt) {
    throw new LibraryPathError('仅支持将 .doc / .xls / .ppt 转换为新版 Office 格式', 400)
  }
  const srcBuf = fs.readFileSync(fullPath)
  const modernBuf = await convertViaOpenDocService(path.basename(fullPath), srcBuf, targetFmt)
  const dirFull = path.dirname(fullPath)
  const stem = path.basename(fullPath, ext)
  const desiredFilename = `${stem}.${targetFmt}`
  const { filename: outFilename, fullPath: outFullPath } = allocateNonConflictingPath(dirFull, desiredFilename)
  const tmpOut = `${outFullPath}.${process.pid}.tmp`
  fs.writeFileSync(tmpOut, modernBuf)
  fs.renameSync(tmpOut, outFullPath)
  const outRelPath = path.relative(realRoot, outFullPath).split(path.sep).join('/')
  return {
    source_rel_path: relPath,
    file: {
      id: outRelPath,
      relPath: outRelPath,
      title: outFilename,
      ext: `.${targetFmt}`,
      size_bytes: modernBuf.length,
    },
  }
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

export function ensureWorkspaceEmployeeFolders({
  wsRoot = WS_ROOT,
  foldersFile = ENABLED_EMPLOYEE_FOLDERS_FILE,
  folderNames = null,
  includeDefaults = true,
} = {}) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const wanted = new Set()
  if (includeDefaults) {
    wanted.add(PERSONAL_UPLOAD_FOLDER)
    wanted.add(GENERAL_ASSISTANT_FOLDER)
  }
  const sourceList = Array.isArray(folderNames)
    ? folderNames
    : Array.isArray(globalThis[ENABLED_EMPLOYEE_FOLDERS_SYM])
      ? globalThis[ENABLED_EMPLOYEE_FOLDERS_SYM]
      : loadJsonFile(foldersFile, [])
  if (Array.isArray(sourceList)) {
    for (const raw of sourceList) {
      const clean = sanitizeSegmentName(raw, { allowDotExt: false })
      if (clean) wanted.add(clean)
    }
  }
  const created = []
  for (const dirName of wanted) {
    try {
      const { fullPath } = resolveSafeWorkspacePath(realRoot, dirName)
      if (!fs.existsSync(fullPath)) {
        fs.mkdirSync(fullPath, { recursive: true })
        created.push(dirName)
      }
    } catch {}
  }
  return { ensured: [...wanted], created }
}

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
    const officeDeliverableStems = new Set()
    for (const ent of dirEntries) {
      if (!ent.isFile() || ent.isSymbolicLink()) continue
      const lowerExt = path.extname(ent.name).toLowerCase()
      if (lowerExt === '.xlsx' || lowerExt === '.csv' || lowerExt === '.tsv' || lowerExt === '.docx' || lowerExt === '.pptx') {
        officeDeliverableStems.add(ent.name.slice(0, ent.name.length - lowerExt.length).toLowerCase())
      }
    }

    for (const ent of dirEntries) {
      if (ent.isSymbolicLink()) continue
      if (HIDDEN_DIR_NAMES.has(ent.name) || isTempOrHiddenEntry(ent.name)) continue
      if (ent.isFile() && path.extname(ent.name).toLowerCase() === '.univer') {
        const stemLower = ent.name.slice(0, ent.name.length - 7).toLowerCase()
        if (officeDeliverableStems.has(stemLower)) continue
      }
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

  // 0. 自动清理历史遗留的 .univer-cache 伴生目录残留
  const legacyUniverDir = path.join(realWs, '.univer-cache')
  if (fs.existsSync(legacyUniverDir)) {
    try {
      const lst = fs.lstatSync(legacyUniverDir)
      if (!lst.isSymbolicLink() && lst.isDirectory()) {
        fs.rmSync(legacyUniverDir, { recursive: true, force: true })
        cleanedTempCount += 1
      }
    } catch {}
  }

  // 1. 清理工作区顶层临时锁残留并归整散落裸文件（绝不触碰任何子文件夹及内部层级！）
  let wsTopEntries = []
  try {
    wsTopEntries = fs.readdirSync(realWs, { withFileTypes: true })
  } catch {}

  for (const ent of wsTopEntries) {
    if (ent.isSymbolicLink() || ent.isDirectory()) continue
    if (!ent.isFile()) continue
    const full = path.join(realWs, ent.name)
    if (isCleanableTempFile(ent.name, { includeLog: false })) {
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

const OFFICE_TEXT_EXTRACT_PY = `
import json, pathlib, sys

target = pathlib.Path(sys.argv[1])
ext = target.suffix.lower()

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
        import openpyxl
        wb = openpyxl.load_workbook(str(target), data_only=True, read_only=True)
        try:
            for name in wb.sheetnames[:8]:
                ws = wb[name]
                chunks.append(f"[{name}]")
                for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if r_idx >= 200:
                        break
                    vals = [str(v).strip() for v in row[:24] if v is not None and str(v).strip()]
                    if vals:
                        chunks.append(" | ".join(vals))
        finally:
            wb.close()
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

try:
    extract_text()
except Exception as e:
    print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
`

function runOfficeTextExtractor(fullPath) {
  const py = resolvePythonBin()
  const res = spawnSync(py, ["-c", OFFICE_TEXT_EXTRACT_PY, fullPath], {
    encoding: "utf8",
    timeout: 20_000,
    maxBuffer: 16 * 1024 * 1024,
  })
  if (res.status !== 0 || !res.stdout) return { ok: false }
  try {
    return JSON.parse(res.stdout.trim().split("\n").pop() || "{}")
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
    const parsed = runOfficeTextExtractor(fullPath)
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
      const indexableFiles = tree.flatFiles.filter(
        (f) => f.parentPath || !INDEX_SKIPPED_ROOT_FILES_LOWER.has(f.name.toLowerCase()),
      )
      const digestSource = indexableFiles
        .map((f) => `${f.relPath}:${Math.floor(f.updated_ms)}:${f.size_bytes}`)
        .join('|')
      const nextDigest = crypto.createHash('sha256').update(digestSource).digest('hex')
      if (!force && nextDigest === lastTreeDigest) {
        return { ok: true, synced: 0, unchanged: true }
      }

      const textCache = loadJsonFile(cacheFile, {})
      const nextCache = {}
      const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })

      const items = indexableFiles.map((f) => {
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
    ensureWorkspaceEmployeeFolders()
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

  const registerLibraryRoutes = (scope) => {
    const reg = (pathUrl, methods, handler) =>
      scope.effect(
        () =>
          scope.connection.fetch.register({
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
      ensureWorkspaceEmployeeFolders()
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

    reg('/api/dsh-web-library/download', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const inline = u.searchParams.get('inline') === '1'
      const { fullPath } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
      if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
        return jsonResp({ ok: false, error: '文件不存在' }, 404)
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

    reg('/api/dsh-web-library/legacy-preview-pdf', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const { pdfBuf, filename } = await renderLegacyOfficePreviewPdf(WS_ROOT, targetRaw)
      return new Response(pdfBuf, {
        status: 200,
        headers: {
          'content-type': 'application/pdf',
          'content-disposition': `inline; filename*=UTF-8''${encodeURIComponent(filename)}`,
          'x-content-type-options': 'nosniff',
          'cache-control': 'private, max-age=60',
        },
      })
    })

    reg('/api/dsh-web-library/convert-legacy-office', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      const res = await convertLegacyOfficeToModern(WS_ROOT, targetRaw)
      scheduleIndexSync(600)
      return jsonResp({ ok: true, ...res })
    })

    reg('/api/dsh-web-library/tidy', ['POST'], async () => {
      const res = await runTidyAndSync()
      return jsonResp({ ok: true, ...res })
    })
  }

  if (ctx.connection?.fetch?.register) {
    registerLibraryRoutes(ctx)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['connection'], (scope) => {
      if (scope.connection?.fetch?.register) {
        registerLibraryRoutes(scope)
      }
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
