// dsh-web-library 宿主侧（ADR 0006 纯个人多级层级资料库）：
// 1. 直接映射个人容器单一工作空间 /home/dsh/工作空间（全路径经 path.resolve + realpath 边界与防软链接逃逸锁死，AGENTS.md/.log 等正常文件全面开放）；
// 2. 按需懒建目录、自动清理已退役 0 文件空系统目录与五源自动归整（无 YYYY-MM 日期层）：
//    - 实例启动与目录同步阶段不再预建空目录；已退役/停用的 0 文件空系统目录（及空待整理/）自动清理，含文件目录与用户手建空目录 100% 保留
//    - 点选数字员工会话产出 → 首次落盘时按需创建 <数字员工中文名称>/
//    - 默认办公助手会话产出 → 首次落盘时按需创建 办公助手/
//    - 聊天框 ＋ 上传附件同步 & 资料库根级直接上传/新建 → 首次落盘时按需创建 个人上传与笔记/
//    - 无活跃会话归属的外部脚本/历史根级裸文件 → 待整理/（每 30m + 回合空闲 15s 防抖 + 手动「一键整理」，同步清理临时锁残留）
//    - 用户手建任意多级文件夹及内部文件 → 登记于 .univer-office-cache/user-folders.json，原位保留绝不误删；
// 3. 防抖提取可检索正文并增量同步至平台 POST /api/library/personal/sync，支撑全文检索、@ 引用与 MCP 检索。
import { spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { Readable } from 'node:stream'

export const name = 'dsh-web-library'
export const inject = {
  connection: { required: false },
  webServer: { required: false },
  agents: { required: false },
  agentPresets: { required: false },
  fs: { required: false },
}

const { readHostHubToken } = await import(
  fs.existsSync('/opt/dsh-web/host-token.mjs')
    ? '/opt/dsh-web/host-token.mjs'
    : new URL('../../host-token.mjs', import.meta.url).href
)
const { isCrossSiteWrite } = await import(
  fs.existsSync('/opt/dsh-web/host-csrf.mjs')
    ? '/opt/dsh-web/host-csrf.mjs'
    : new URL('../../host-csrf.mjs', import.meta.url).href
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
const SEEN_EMPLOYEE_FOLDERS_FILE = path.join(DSH_HOME, 'storages', 'seen-employee-folders.json')
const RECENT_TURNS_SYM = Symbol.for('dsh.recentAgentTurns')
const ENABLED_EMPLOYEE_FOLDERS_SYM = Symbol.for('dsh.enabledEmployeeFolders')

export const PERSONAL_UPLOAD_FOLDER = '个人上传与笔记'
export const PRESENTATIONS_WORKBENCH_FOLDER = '演示文稿'
export const MEETINGS_WORKBENCH_FOLDER = '会议纪要'
export const UNTIDIED_FALLBACK_FOLDER = '待整理'
export const GENERAL_ASSISTANT_FOLDER = '办公助手'

// 历史版本已退役或已更名的内置数字员工目录名（仅在严格 0 文件且非用户手建时自动清理；含旧文件 100% 保留）
export const KNOWN_RETIRED_EMPLOYEE_FOLDERS = new Set([
  '通用助手',
  '公文与材料助手',
  'PPT 助手',
  '表格与数据助手',
  'PPT 与导图助手',
  '办公事务助手',
  '公文与汇报成稿专员',
  '内网邮件专员',
  '合同与制度审校专员',
  '表格对账与数据专员',
  '门户采编与调研专员',
  '公文排版专员',
  '合同审查专员',
  '表格核对专员',
  '网络调研专员',
  '会议纪要专员',
  '知识库顾问',
  '制度与合规审校专员',
  '技术方案架构师',
  '信息门户巡检专员',
  '平台使用助手',
  'DSH 扩展开发助手',
])

const HIDDEN_DIR_NAMES = new Set([
  'node_modules',
  '__pycache__',
  '资料库引用',
  '.trash',
  '.scratch',
  '.sgcc-sso-state',
  '.univer-office-cache',
  '.univer-cache',
  '.git',
  '.venv',
  '.dsh',
  '.dsh-meow',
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

// 二进制 SQLite 数据库文件（如历史遗留的个人分析库 .db / WAL 伴生文件）无法在线预览或全文检索，
// 资料库展示与全文索引默认隐藏（底层文件仍保留在磁盘，不影响终端或分析脚本访问）。
export const HIDDEN_DATABASE_SUFFIXES = [
  '.db',
  '.sqlite',
  '.sqlite3',
  '.db-wal',
  '.db-shm',
  '.db-journal',
  '.sqlite-wal',
  '.sqlite-shm',
  '.sqlite-journal',
  '.sqlite3-wal',
  '.sqlite3-shm',
  '.sqlite3-journal',
]

export function isHiddenDatabaseFile(name) {
  const lower = String(name || '').trim().toLowerCase()
  if (!lower) return false
  return HIDDEN_DATABASE_SUFFIXES.some((sfx) => lower.endsWith(sfx))
}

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
const AUDIO_EXTS = new Set(['.mp3', '.m4a', '.wav', '.webm', '.ogg'])
export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024
const MAX_INDEX_FILE_BYTES = 50 * 1024 * 1024
const MAX_TEXT_READ_BYTES = 5 * 1024 * 1024
const TIDY_INTERVAL_MS = 30 * 60 * 1000
const POST_TURN_TIDY_DEBOUNCE_MS = 15 * 1000
const ACTIVE_TURN_MATCH_WINDOW_MS = 5 * 60 * 1000
export const TRASH_DIR_NAME = '.trash'
export const TRASH_RETENTION_DAYS = 7
export const TRASH_RETENTION_MS = TRASH_RETENTION_DAYS * 24 * 60 * 60 * 1000
export const MEETING_RECORDINGS_SUBFOLDER = MEETINGS_WORKBENCH_FOLDER
const ACTIVE_RECORDINGS_FILE = path.join(DSH_HOME, 'storages', 'active-recordings.json')

const MIME_BY_EXT = {
  '.pdf': 'application/pdf',
  '.ofd': 'application/ofd',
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
  '.mp3': 'audio/mpeg',
  '.m4a': 'audio/mp4',
  '.wav': 'audio/wav',
  '.webm': 'audio/webm',
  '.ogg': 'audio/ogg',
  '.mp4': 'video/mp4',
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

const MAX_UPLOAD_NEST_DEPTH = 12

export function resolveUploadTarget(wsRoot, rawParent, rawFilename, rawRelativePath = '') {
  const relStr = String(rawRelativePath || '').trim()
  const parentStr = String(rawParent || '')
    .replace(/\\/g, '/')
    .trim()
    .replace(/^\/+|\/+$/g, '')
  const parentDepth = parentStr ? parentStr.split('/').filter(Boolean).length : 0
  let dirParts = []
  let leafCandidate = String(rawFilename || '').trim()

  if (relStr) {
    if (relStr.includes('\0') || /[\x00-\x1f\x7f]/.test(relStr)) {
      throw new LibraryPathError('上传相对路径包含非法控制字符', 400)
    }
    if (/^[A-Za-z]:/.test(relStr) || relStr.startsWith('//') || relStr.startsWith('\\\\')) {
      throw new LibraryPathError('禁止使用绝对盘符或网络路径', 403)
    }
    const rawSegs = relStr.replace(/\\/g, '/').replace(/^\/+|\/+$/g, '').split('/')
    for (const rawSeg of rawSegs) {
      const seg = rawSeg.trim()
      if (!seg || seg === '.' || seg === '..') {
        throw new LibraryPathError('非法相对路径段', 403)
      }
    }
    if (rawSegs.length > 1) {
      const rawDirs = rawSegs.slice(0, -1)
      if (parentDepth + rawDirs.length > MAX_UPLOAD_NEST_DEPTH) {
        throw new LibraryPathError(`上传文件夹层级过深（最多支持 ${MAX_UPLOAD_NEST_DEPTH} 级目录）`, 400)
      }
      for (const rawDir of rawDirs) {
        const dSeg = rawDir.trim()
        if (HIDDEN_DIR_NAMES.has(dSeg) || isTempOrHiddenEntry(dSeg)) {
          throw new LibraryPathError('受保护的系统或隐藏目录不可上传', 400)
        }
        const safeDir = sanitizeSegmentName(dSeg, { allowDotExt: false })
        if (!safeDir) {
          throw new LibraryPathError('子目录名称不合法或属于受保护系统目录', 400)
        }
        dirParts.push(safeDir)
      }
    }
    leafCandidate = rawSegs[rawSegs.length - 1].trim() || leafCandidate
  }

  if (!leafCandidate) {
    throw new LibraryPathError('缺少上传文件名', 400)
  }
  const leafName = leafCandidate.replace(/\\/g, '/').split('/').pop() || ''
  const safeName = sanitizeSegmentName(leafName)
  if (!safeName) {
    throw new LibraryPathError('文件名不合法或属于受保护系统文件', 400)
  }

  const isFolderUpload = dirParts.length > 0
  const effectiveParent = isFolderUpload
    ? [parentStr, ...dirParts].filter(Boolean).join('/')
    : parentStr || PERSONAL_UPLOAD_FOLDER
  const { fullPath: parentFull, relPath: parentRel } = resolveSafeWorkspacePath(
    wsRoot,
    effectiveParent,
  )
  return {
    parentFull,
    parentRel,
    safeName,
    isFolderUpload,
    isRootFolderUpload: isFolderUpload && !parentStr,
  }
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

const PAGE_PREVIEW_EXTS = new Set(['.ofd', '.pdf', '.pptx', '.doc', '.xls', '.ppt'])

async function convertPngPagesViaOpenDocService(filename, srcBuf, dpi = 168) {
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
      target_format: 'png_pages',
      response_mode: 'json',
      dpi,
    }),
    signal: AbortSignal.timeout(90_000),
  })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok || !data || data.ok === false || !Array.isArray(data.pages) || data.pages.length === 0) {
    throw new Error((data && data.error) || `公共文档版式渲染服务返回 HTTP ${resp.status}`)
  }
  return data
}

export async function renderDocumentPreviewPages(wsRoot = WS_ROOT, rawPath = '') {
  const relCandidate = normalizeClientWorkspaceInput(wsRoot, rawPath)
  const { fullPath, relPath, realRoot } = resolveSafeWorkspacePath(wsRoot, relCandidate)
  if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
    throw new LibraryPathError('原文件不存在', 404)
  }
  const ext = path.extname(fullPath).toLowerCase()
  if (!PAGE_PREVIEW_EXTS.has(ext)) {
    throw new LibraryPathError('仅支持对 .ofd / .pdf / .pptx / .doc / .xls / .ppt 执行版式页图预览', 400)
  }
  const srcBuf = fs.readFileSync(fullPath)
  const cacheKey = crypto
    .createHash('sha256')
    .update(`v1:${ext}\0`)
    .update(srcBuf)
    .digest('hex')
    .slice(0, 24)
  const cacheDir = path.join(realRoot, '.univer-office-cache', 'page-renders', cacheKey)
  fs.mkdirSync(cacheDir, { recursive: true })
  const manifestPath = path.join(cacheDir, 'manifest.json')
  if (fs.existsSync(manifestPath)) {
    try {
      const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'))
      if (
        manifest &&
        Array.isArray(manifest.pages) &&
        manifest.pages.length > 0 &&
        manifest.pages.every((p) => {
          const pngFile = path.join(cacheDir, `page-${String(p.page).padStart(4, '0')}.png`)
          return fs.existsSync(pngFile) && fs.statSync(pngFile).size > 0
        })
      ) {
        return {
          sourceRelPath: relPath,
          cacheKey,
          pageCount: Number(manifest.pageCount) || manifest.pages.length,
          pages: manifest.pages,
          cached: true,
        }
      }
    } catch {}
  }

  const converted = await convertPngPagesViaOpenDocService(path.basename(fullPath), srcBuf, 168)
  const pagesMeta = []
  for (const item of converted.pages) {
    const pageNo = Number(item.page) || pagesMeta.length + 1
    const pngBytes = Buffer.from(String(item.content_base64 || ''), 'base64')
    if (!pngBytes.length) continue
    const finalPng = path.join(cacheDir, `page-${String(pageNo).padStart(4, '0')}.png`)
    const tmpPng = `${finalPng}.${process.pid}.tmp`
    fs.writeFileSync(tmpPng, pngBytes)
    fs.renameSync(tmpPng, finalPng)
    pagesMeta.push({
      page: pageNo,
      width: Number(item.width) || 1240,
      height: Number(item.height) || 1754,
    })
  }
  if (!pagesMeta.length) {
    throw new Error('文档未能生成有效预览页面')
  }
  const pageCount = Number(converted.page_count) || pagesMeta.length
  const tmpManifest = `${manifestPath}.${process.pid}.tmp`
  fs.writeFileSync(tmpManifest, JSON.stringify({ pageCount, pages: pagesMeta }), 'utf8')
  fs.renameSync(tmpManifest, manifestPath)
  return {
    sourceRelPath: relPath,
    cacheKey,
    pageCount,
    pages: pagesMeta,
    cached: false,
  }
}

export function resolveCachedPreviewPagePng(wsRoot = WS_ROOT, rawKey = '', rawPage = '') {
  const key = String(rawKey || '').trim().toLowerCase()
  const pageNo = Number.parseInt(String(rawPage || ''), 10)
  if (!/^[0-9a-f]{24}$/.test(key) || !Number.isInteger(pageNo) || pageNo < 1 || pageNo > 999) {
    throw new LibraryPathError('预览页图参数不合法', 400)
  }
  const { realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const cacheDir = path.join(realRoot, '.univer-office-cache', 'page-renders', key)
  const pngPath = path.resolve(cacheDir, `page-${String(pageNo).padStart(4, '0')}.png`)
  if (path.dirname(pngPath) !== cacheDir || !pngPath.startsWith(`${realRoot}${path.sep}`)) {
    throw new LibraryPathError('预览缓存路径越界', 403)
  }
  if (!fs.existsSync(pngPath) || !fs.statSync(pngPath).isFile()) {
    throw new LibraryPathError('预览页图不存在或已过期', 404)
  }
  return pngPath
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

export async function renderOfdPreviewPdf(wsRoot = WS_ROOT, rawPath = '') {
  const relCandidate = normalizeClientWorkspaceInput(wsRoot, rawPath)
  const { fullPath, relPath, realRoot } = resolveSafeWorkspacePath(wsRoot, relCandidate)
  if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
    throw new LibraryPathError('原 OFD 文件不存在', 404)
  }
  const ext = path.extname(fullPath).toLowerCase()
  if (ext !== '.ofd') {
    throw new LibraryPathError('仅支持对 .ofd 电子公文或电子发票执行保真预览转换', 400)
  }
  const srcBuf = fs.readFileSync(fullPath)
  const hash12 = crypto
    .createHash('sha256')
    .update(`${relPath}\0`)
    .update(srcBuf)
    .digest('hex')
    .slice(0, 12)
  const rawStem = path.basename(fullPath, ext)
  const cleanOriginalStem = sanitizeSegmentName(rawStem, { allowDotExt: false }) || 'ofd_doc'
  const outName = `${cleanOriginalStem}.pdf`
  const cacheSubDir = `.univer-office-cache/ofd-preview/${hash12}`
  const cacheDir = path.join(realRoot, '.univer-office-cache', 'ofd-preview', hash12)
  fs.mkdirSync(cacheDir, { recursive: true })
  const cachedPdf = path.resolve(cacheDir, outName)
  if (path.dirname(cachedPdf) !== cacheDir || !cachedPdf.startsWith(`${realRoot}${path.sep}`)) {
    throw new LibraryPathError('预览缓存路径校验未通过', 403)
  }
  const previewRelPath = `${cacheSubDir}/${outName}`
  const sourceTitle = `${cleanOriginalStem}.ofd`
  fs.writeFileSync(path.join(cacheDir, 'display-title.txt'), `${sourceTitle}\n`, 'utf8')

  if (fs.existsSync(cachedPdf) && fs.statSync(cachedPdf).size > 0) {
    return {
      sourceRelPath: relPath,
      previewRelPath,
      pdfFullPath: cachedPdf,
      filename: outName,
      sourceTitle,
      cached: true,
    }
  }

  const pdfBuf = await convertViaOpenDocService(path.basename(fullPath), srcBuf, 'pdf')
  const tmpPdf = `${cachedPdf}.${process.pid}.tmp`
  fs.writeFileSync(tmpPdf, pdfBuf)
  fs.renameSync(tmpPdf, cachedPdf)
  return {
    sourceRelPath: relPath,
    previewRelPath,
    pdfFullPath: cachedPdf,
    filename: outName,
    sourceTitle,
    cached: false,
  }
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
      fs.cpSync(srcFull, destFull, { recursive: true })
      fs.rmSync(srcFull, { recursive: true, force: true })
      return
    }
    throw err
  }
}

function calcEntrySizeBytes(targetFull, maxDepth = 10) {
  if (maxDepth < 0) return 0
  let lst
  try {
    lst = fs.lstatSync(targetFull)
  } catch {
    return 0
  }
  if (lst.isSymbolicLink()) return 0
  if (lst.isFile()) return lst.size || 0
  if (!lst.isDirectory()) return 0
  let sum = 0
  let entries = []
  try {
    entries = fs.readdirSync(targetFull, { withFileTypes: true })
  } catch {
    return 0
  }
  for (const ent of entries) {
    if (ent.isSymbolicLink()) continue
    sum += calcEntrySizeBytes(path.join(targetFull, ent.name), maxDepth - 1)
  }
  return sum
}

function getTrashDirAndIndex(wsRoot = WS_ROOT) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const trashDir = path.join(realRoot, TRASH_DIR_NAME)
  const indexFile = path.join(trashDir, 'index.json')
  return { realRoot, trashDir, indexFile }
}

function readTrashIndex(indexFile) {
  const raw = loadJsonFile(indexFile, { version: 1, items: [] })
  return Array.isArray(raw?.items) ? raw.items : []
}

function writeTrashIndex(indexFile, items) {
  saveJsonFileAtomic(indexFile, { version: 1, items })
}

export function purgeExpiredTrash(wsRoot = WS_ROOT, nowMs = Date.now()) {
  const { trashDir, indexFile } = getTrashDirAndIndex(wsRoot)
  if (!fs.existsSync(trashDir)) return { purgedCount: 0, remaining: [] }

  const curItems = readTrashIndex(indexFile)
  const kept = []
  const keptStoredNames = new Set()
  let purgedCount = 0

  for (const item of curItems) {
    if (!item || !item.id || !item.storedName) continue
    const storedFull = path.resolve(trashDir, String(item.storedName))
    if (!storedFull.startsWith(`${trashDir}${path.sep}`)) continue
    const deletedMs = Date.parse(String(item.deletedAt || '')) || 0
    const expired = deletedMs > 0 && nowMs - deletedMs > TRASH_RETENTION_MS
    const exists = fs.existsSync(storedFull)
    if (expired || !exists) {
      if (exists) {
        try {
          fs.rmSync(storedFull, { recursive: true, force: true })
        } catch {}
      }
      purgedCount += 1
      continue
    }
    kept.push(item)
    keptStoredNames.add(String(item.storedName))
  }

  // 顺带清理 .trash 下未登记且超过 7 天的孤立残留
  try {
    for (const ent of fs.readdirSync(trashDir, { withFileTypes: true })) {
      if (ent.name === 'index.json' || ent.name.endsWith('.tmp')) continue
      if (keptStoredNames.has(ent.name)) continue
      const full = path.join(trashDir, ent.name)
      const st = fs.lstatSync(full)
      if (nowMs - (st.mtimeMs || 0) > TRASH_RETENTION_MS) {
        fs.rmSync(full, { recursive: true, force: true })
        purgedCount += 1
      }
    }
  } catch {}

  if (purgedCount > 0 || kept.length !== curItems.length) {
    writeTrashIndex(indexFile, kept)
  }
  return { purgedCount, remaining: kept }
}

function getDismissedFoldersFile(wsRoot = WS_ROOT) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  return path.join(realRoot, '.univer-office-cache', 'dismissed-folders.json')
}

function getUserCreatedFoldersFile(wsRoot = WS_ROOT) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  return path.join(realRoot, '.univer-office-cache', 'user-folders.json')
}

export function loadDismissedTopFolders(wsRoot = WS_ROOT) {
  try {
    const raw = loadJsonFile(getDismissedFoldersFile(wsRoot), [])
    const list = Array.isArray(raw) ? raw : Array.isArray(raw?.dismissed) ? raw.dismissed : []
    return new Set(
      list.map((x) => sanitizeSegmentName(x, { allowDotExt: false })).filter(Boolean),
    )
  } catch {
    return new Set()
  }
}

export function loadUserCreatedTopFolders(wsRoot = WS_ROOT) {
  try {
    const raw = loadJsonFile(getUserCreatedFoldersFile(wsRoot), [])
    const list = Array.isArray(raw) ? raw : Array.isArray(raw?.folders) ? raw.folders : []
    return new Set(
      list.map((x) => sanitizeSegmentName(x, { allowDotExt: false })).filter(Boolean),
    )
  } catch {
    return new Set()
  }
}

function updateDismissedTopFolders(wsRoot = WS_ROOT, mutator) {
  try {
    const file = getDismissedFoldersFile(wsRoot)
    const set = loadDismissedTopFolders(wsRoot)
    const before = JSON.stringify([...set].sort())
    mutator(set)
    const sorted = [...set].sort()
    if (JSON.stringify(sorted) !== before) {
      saveJsonFileAtomic(file, sorted)
    }
    return set
  } catch {
    return new Set()
  }
}

export function updateUserCreatedTopFolders(wsRoot = WS_ROOT, mutator) {
  try {
    const file = getUserCreatedFoldersFile(wsRoot)
    const set = loadUserCreatedTopFolders(wsRoot)
    const before = JSON.stringify([...set].sort())
    mutator(set)
    const sorted = [...set].sort()
    if (JSON.stringify(sorted) !== before) {
      saveJsonFileAtomic(file, sorted)
    }
    return set
  } catch {
    return new Set()
  }
}

export function isDirectoryStrictlyEmpty(absDir, depth = 0) {
  if (depth > 8) return false
  let lst
  try {
    lst = fs.lstatSync(absDir)
  } catch {
    return false
  }
  if (lst.isSymbolicLink() || !lst.isDirectory()) return false
  let entries = []
  try {
    entries = fs.readdirSync(absDir, { withFileTypes: true })
  } catch {
    return false
  }
  for (const ent of entries) {
    if (ent.isSymbolicLink()) return false
    const lower = ent.name.toLowerCase()
    if (ent.isFile() && HIDDEN_FILE_NAMES_LOWER.has(lower)) {
      continue
    }
    if (ent.isDirectory()) {
      if (!isDirectoryStrictlyEmpty(path.join(absDir, ent.name), depth + 1)) {
        return false
      }
      continue
    }
    return false
  }
  return true
}

export function moveToTrash(wsRoot = WS_ROOT, rawTarget = '', nowMs = Date.now()) {
  const relCandidate = normalizeClientWorkspaceInput(wsRoot, rawTarget)
  const { fullPath, relPath } = resolveSafeWorkspacePath(wsRoot, relCandidate)
  if (!fs.existsSync(fullPath)) {
    throw new LibraryPathError('目标文件或文件夹不存在', 404)
  }
  const lst = fs.lstatSync(fullPath)
  const isFolder = lst.isDirectory()
  const origName = path.basename(fullPath)
  const sizeBytes = calcEntrySizeBytes(fullPath)

  const { trashDir, indexFile } = getTrashDirAndIndex(wsRoot)
  fs.mkdirSync(trashDir, { recursive: true })
  purgeExpiredTrash(wsRoot, nowMs)

  const id = `${nowMs.toString(36)}_${crypto.randomBytes(4).toString('hex')}`
  const safeLeaf = origName.replace(/[/\\:\x00-\x1f]/g, '_').slice(0, 100) || 'item'
  const storedName = `${id}__${safeLeaf}`
  const storedFull = path.join(trashDir, storedName)

  moveFileAcrossDevices(fullPath, storedFull)
  if (isFolder && !relPath.includes('/')) {
    updateDismissedTopFolders(wsRoot, (s) => s.add(origName))
    updateUserCreatedTopFolders(wsRoot, (s) => s.delete(origName))
  }

  const entry = {
    id,
    storedName,
    origName,
    origPath: relPath,
    parentPath: path.posix.dirname(relPath) === '.' ? '' : path.posix.dirname(relPath),
    ext: isFolder ? '' : path.extname(origName).toLowerCase(),
    is_folder: isFolder,
    size_bytes: sizeBytes,
    deletedAt: new Date(nowMs).toISOString(),
    expiresAt: new Date(nowMs + TRASH_RETENTION_MS).toISOString(),
  }

  const cur = readTrashIndex(indexFile)
  cur.unshift(entry)
  writeTrashIndex(indexFile, cur)
  return entry
}

export function listTrashItems(wsRoot = WS_ROOT, nowMs = Date.now()) {
  const { remaining } = purgeExpiredTrash(wsRoot, nowMs)
  return [...remaining].sort(
    (a, b) => (Date.parse(b.deletedAt || '') || 0) - (Date.parse(a.deletedAt || '') || 0),
  )
}

export function restoreTrashItem(wsRoot = WS_ROOT, trashId = '') {
  const cleanId = String(trashId || '').trim()
  if (!cleanId) throw new LibraryPathError('缺少回收站条目 ID', 400)

  const { realRoot, trashDir, indexFile } = getTrashDirAndIndex(wsRoot)
  const items = readTrashIndex(indexFile)
  const idx = items.findIndex((it) => it && String(it.id) === cleanId)
  if (idx < 0) {
    throw new LibraryPathError('该回收站条目不存在或已过期清理', 404)
  }

  const entry = items[idx]
  const storedFull = path.resolve(trashDir, String(entry.storedName || ''))
  if (!storedFull.startsWith(`${trashDir}${path.sep}`) || !fs.existsSync(storedFull)) {
    items.splice(idx, 1)
    writeTrashIndex(indexFile, items)
    throw new LibraryPathError('回收站原文件已不存在', 404)
  }

  const origParentRel =
    path.posix.dirname(String(entry.origPath || '')) === '.'
      ? ''
      : path.posix.dirname(String(entry.origPath || ''))
  const { fullPath: parentFull, relPath: parentRel } = resolveSafeWorkspacePath(
    realRoot,
    origParentRel,
    { allowRoot: true },
  )
  fs.mkdirSync(parentFull, { recursive: true })
  const desiredName =
    sanitizeSegmentName(entry.origName, { allowDotExt: !entry.is_folder }) || '恢复文件'
  const allocated = allocateNonConflictingPath(parentFull, desiredName)

  moveFileAcrossDevices(storedFull, allocated.fullPath)
  items.splice(idx, 1)
  writeTrashIndex(indexFile, items)

  const restoredRel = parentRel ? `${parentRel}/${allocated.filename}` : allocated.filename
  const topRestored = restoredRel.split('/')[0]
  if (topRestored && (entry.is_folder || parentRel)) {
    updateDismissedTopFolders(realRoot, (s) => s.delete(topRestored))
    if (entry.is_folder && !parentRel) {
      updateUserCreatedTopFolders(realRoot, (s) => s.add(topRestored))
    }
  }
  return {
    id: cleanId,
    origPath: entry.origPath,
    restoredPath: restoredRel,
    title: allocated.filename,
    is_folder: Boolean(entry.is_folder),
  }
}

export function emptyTrash(wsRoot = WS_ROOT, onlyId = '') {
  const { trashDir, indexFile } = getTrashDirAndIndex(wsRoot)
  if (!fs.existsSync(trashDir)) return { removedCount: 0 }

  const cleanOnlyId = String(onlyId || '').trim()
  const items = readTrashIndex(indexFile)
  if (cleanOnlyId) {
    const rest = []
    let removedCount = 0
    for (const it of items) {
      if (it && String(it.id) === cleanOnlyId) {
        const storedFull = path.resolve(trashDir, String(it.storedName || ''))
        if (storedFull.startsWith(`${trashDir}${path.sep}`) && fs.existsSync(storedFull)) {
          fs.rmSync(storedFull, { recursive: true, force: true })
        }
        removedCount += 1
      } else {
        rest.push(it)
      }
    }
    writeTrashIndex(indexFile, rest)
    return { removedCount }
  }

  let removedCount = 0
  for (const ent of fs.readdirSync(trashDir, { withFileTypes: true })) {
    if (ent.name === 'index.json') continue
    try {
      fs.rmSync(path.join(trashDir, ent.name), { recursive: true, force: true })
      removedCount += 1
    } catch {}
  }
  writeTrashIndex(indexFile, [])
  return { removedCount }
}

// 30 秒缓存的个人存储空间统计与平台配额查询
export const DEFAULT_QUOTA_MB = 2048
const PLATFORM_CONFIG_PATH = process.env.DSH_PLATFORM_CONFIG_PATH || '/tmp/dsh-platform-config.json'
const QUOTA_CACHE_TTL_MS = 30_000
let quotaCache = { ts: 0, usedBytes: 0, quotaMb: DEFAULT_QUOTA_MB }

export function invalidateQuotaCache() {
  quotaCache.ts = 0
}

async function resolvePlatformQuotaMb(fetchImpl = globalThis.fetch) {
  let fallbackMb = Number(process.env.DSH_LIBRARY_QUOTA_MB || 0) || DEFAULT_QUOTA_MB
  try {
    if (fs.existsSync(PLATFORM_CONFIG_PATH)) {
      const cfg = JSON.parse(fs.readFileSync(PLATFORM_CONFIG_PATH, 'utf8'))
      if (Number(cfg?.library_quota_mb) > 0) fallbackMb = Number(cfg.library_quota_mb)
    }
  } catch {}
  if (typeof fetchImpl !== 'function' || !PLATFORM) return fallbackMb
  try {
    const headers = {}
    if (TOKEN) headers.Authorization = `token ${TOKEN}`
    const r = await fetchImpl(`${PLATFORM}/api/public-config`, {
      headers,
      signal: AbortSignal.timeout(2500),
    })
    if (r.ok) {
      const data = await r.json().catch(() => null)
      if (Number(data?.library_quota_mb) > 0) {
        return Number(data.library_quota_mb)
      }
    }
  } catch {}
  return fallbackMb
}

export async function computeWorkspaceQuota(wsRoot = WS_ROOT, { force = false, fetchImpl = globalThis.fetch } = {}) {
  const now = Date.now()
  if (!force && quotaCache.ts > 0 && now - quotaCache.ts < QUOTA_CACHE_TTL_MS) {
    return {
      used_bytes: quotaCache.usedBytes,
      quota_mb: quotaCache.quotaMb,
      quota_bytes: quotaCache.quotaMb * 1024 * 1024,
    }
  }

  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const skipQuotaDirs = new Set([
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
    '.univer-office-cache',
    '.univer-cache',
  ])

  const walkSize = (dirPath, depth) => {
    if (depth > 12) return 0
    let entries = []
    try {
      entries = fs.readdirSync(dirPath, { withFileTypes: true })
    } catch {
      return 0
    }
    let total = 0
    for (const ent of entries) {
      if (ent.isSymbolicLink()) continue
      if (skipQuotaDirs.has(ent.name)) continue
      const full = path.join(dirPath, ent.name)
      if (ent.isDirectory()) {
        total += walkSize(full, depth + 1)
      } else if (ent.isFile()) {
        try {
          total += fs.statSync(full).size || 0
        } catch {}
      }
    }
    return total
  }

  const usedBytes = walkSize(realRoot, 0)
  const quotaMb = await resolvePlatformQuotaMb(fetchImpl)
  quotaCache = { ts: Date.now(), usedBytes, quotaMb }
  return {
    used_bytes: usedBytes,
    quota_mb: quotaMb,
    quota_bytes: quotaMb * 1024 * 1024,
  }
}

function formatQuotaBytesZh(bytes) {
  const n = Math.max(0, Number(bytes || 0))
  if (n >= 1024 * 1024 * 1024) return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`
  if (n >= 1024) return `${Math.round(n / 1024)} KB`
  return `${n} B`
}

export async function assertWorkspaceQuotaAvailable(
  incomingBytes,
  { wsRoot = WS_ROOT, fetchImpl = globalThis.fetch } = {},
) {
  const need = Math.max(0, Number(incomingBytes || 0))
  if (need <= 0) return
  const q = await computeWorkspaceQuota(wsRoot, { force: true, fetchImpl })
  if (q.quota_bytes > 0 && q.used_bytes + need > q.quota_bytes) {
    const remain = Math.max(0, q.quota_bytes - q.used_bytes)
    throw new LibraryPathError(
      `个人资料库存储空间不足：当前已用 ${formatQuotaBytesZh(q.used_bytes)} / 上限 ${q.quota_mb} MB（剩余 ${formatQuotaBytesZh(remain)}），无法写入 ${formatQuotaBytesZh(need)}。请清理不需要的文件或清空回收站后重试`,
      413,
    )
  }
}

// 会议录音 30s 分片防丢追加与定稿归档（直接写入 个人上传与笔记/会议录音/ 正式音频文件，关页零丢失）
function sanitizeRecordingId(rawId) {
  const clean = String(rawId || '').trim().replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 64)
  if (!clean) throw new LibraryPathError('缺少有效的录音会话标识 recordingId', 400)
  return clean
}

function formatRecordingTimestamp(nowMs = Date.now()) {
  const parts = {}
  for (const p of new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).formatToParts(new Date(nowMs))) {
    parts[p.type] = p.value
  }
  const hh = parts.hour === '24' ? '00' : parts.hour
  return `${parts.year}${parts.month}${parts.day}_${hh}${parts.minute}${parts.second}`
}

export function appendMeetingRecordingChunk({
  wsRoot = WS_ROOT,
  stateFile = ACTIVE_RECORDINGS_FILE,
  recordingId,
  chunkBuffer,
  ext = '.webm',
  title = '',
  targetFolder = '',
} = {}) {
  const recId = sanitizeRecordingId(recordingId)
  if (!Buffer.isBuffer(chunkBuffer) || chunkBuffer.byteLength === 0) {
    throw new LibraryPathError('录音分片数据为空', 400)
  }

  const allowedRecExts = new Set(['.webm', '.mp3', '.m4a', '.wav', '.ogg'])
  const normExt = allowedRecExts.has(String(ext || '').toLowerCase())
    ? String(ext).toLowerCase()
    : '.webm'

  const desiredFolder = String(targetFolder || '').trim() || MEETING_RECORDINGS_SUBFOLDER
  const { fullPath: recDirFull, relPath: recDirRel } = resolveSafeWorkspacePath(
    wsRoot,
    desiredFolder,
  )
  fs.mkdirSync(recDirFull, { recursive: true })

  const state = loadJsonFile(stateFile, {})
  let sessionMeta = state[recId]
  let targetFull = ''

  if (sessionMeta && sessionMeta.relPath) {
    try {
      const resolved = resolveSafeWorkspacePath(wsRoot, sessionMeta.relPath)
      if (fs.existsSync(resolved.fullPath)) {
        targetFull = resolved.fullPath
      }
    } catch {
      targetFull = ''
    }
  }

  if (!targetFull) {
    const baseStem =
      sanitizeSegmentName(title, { allowDotExt: false }) ||
      `会议录音_${formatRecordingTimestamp()}`
    const desiredFilename = baseStem.toLowerCase().endsWith(normExt)
      ? baseStem
      : `${baseStem}${normExt}`
    const allocated = allocateNonConflictingPath(recDirFull, desiredFilename)
    targetFull = allocated.fullPath
    const relPath = `${recDirRel}/${allocated.filename}`
    sessionMeta = {
      recordingId: recId,
      relPath,
      filename: allocated.filename,
      ext: normExt,
      createdAt: new Date().toISOString(),
    }
    state[recId] = sessionMeta
  }

  const existingSize = fs.existsSync(targetFull) ? fs.statSync(targetFull).size : 0
  if (existingSize + chunkBuffer.byteLength > MAX_UPLOAD_BYTES) {
    throw new LibraryPathError('会议录音总大小超出 200 MB 上限', 413)
  }

  fs.appendFileSync(targetFull, chunkBuffer)
  const st = fs.statSync(targetFull)
  sessionMeta.updatedAt = new Date(st.mtimeMs).toISOString()
  sessionMeta.size_bytes = st.size
  state[recId] = sessionMeta
  saveJsonFileAtomic(stateFile, state)

  return {
    recordingId: recId,
    relPath: sessionMeta.relPath,
    filename: sessionMeta.filename,
    size_bytes: st.size,
  }
}

export function finalizeMeetingRecording({
  wsRoot = WS_ROOT,
  stateFile = ACTIVE_RECORDINGS_FILE,
  recordingId,
  title = '',
} = {}) {
  const recId = sanitizeRecordingId(recordingId)
  const state = loadJsonFile(stateFile, {})
  const sessionMeta = state[recId]
  if (!sessionMeta || !sessionMeta.relPath) {
    throw new LibraryPathError('未找到进行中的会议录音记录', 404)
  }

  const { fullPath: curFull, relPath: curRel } = resolveSafeWorkspacePath(wsRoot, sessionMeta.relPath)
  if (!fs.existsSync(curFull)) {
    delete state[recId]
    saveJsonFileAtomic(stateFile, state)
    throw new LibraryPathError('录音文件不存在或已被移除', 404)
  }

  let finalFull = curFull
  let finalRel = curRel
  let finalFilename = path.basename(curFull)
  const curExt = path.extname(finalFilename).toLowerCase()

  const customStem = sanitizeSegmentName(title, { allowDotExt: false })
  if (customStem) {
    const desiredName = customStem.toLowerCase().endsWith(curExt)
      ? customStem
      : `${customStem}${curExt}`
    if (desiredName !== finalFilename) {
      const dirFull = path.dirname(curFull)
      const dirRel = path.posix.dirname(curRel) === '.' ? '' : path.posix.dirname(curRel)
      const allocated = allocateNonConflictingPath(dirFull, desiredName)
      moveFileAcrossDevices(curFull, allocated.fullPath)
      finalFull = allocated.fullPath
      finalFilename = allocated.filename
      finalRel = dirRel ? `${dirRel}/${finalFilename}` : finalFilename
    }
  }

  delete state[recId]
  saveJsonFileAtomic(stateFile, state)
  const st = fs.statSync(finalFull)
  return {
    id: finalRel,
    relPath: finalRel,
    parentPath: path.posix.dirname(finalRel) === '.' ? '' : path.posix.dirname(finalRel),
    name: finalFilename,
    title: finalFilename,
    ext: curExt,
    size_bytes: st.size,
    updated_at: new Date(st.mtimeMs).toISOString(),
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
  [PRESENTATIONS_WORKBENCH_FOLDER, 815],
  [MEETINGS_WORKBENCH_FOLDER, 820],
  [GENERAL_ASSISTANT_FOLDER, 850],
  [UNTIDIED_FALLBACK_FOLDER, 900],
])

export function ensureWorkspaceEmployeeFolders({
  wsRoot = WS_ROOT,
  foldersFile = ENABLED_EMPLOYEE_FOLDERS_FILE,
  seenFoldersFile = SEEN_EMPLOYEE_FOLDERS_FILE,
  folderNames = null,
  retiredFolderNames = null,
  includeDefaults = true,
  dryRun = false,
  skipPruneNames = null,
} = {}) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const dismissed = loadDismissedTopFolders(realRoot)
  const userFolders = loadUserCreatedTopFolders(realRoot)
  const skipSet = new Set(Array.isArray(skipPruneNames) ? skipPruneNames : [])
  const active = new Set()
  if (includeDefaults) {
    if (!dismissed.has(PERSONAL_UPLOAD_FOLDER)) active.add(PERSONAL_UPLOAD_FOLDER)
    if (!dismissed.has(GENERAL_ASSISTANT_FOLDER)) active.add(GENERAL_ASSISTANT_FOLDER)
  }
  const sourceList = Array.isArray(folderNames)
    ? folderNames
    : Array.isArray(globalThis[ENABLED_EMPLOYEE_FOLDERS_SYM])
      ? globalThis[ENABLED_EMPLOYEE_FOLDERS_SYM]
      : loadJsonFile(foldersFile, [])
  if (Array.isArray(sourceList)) {
    for (const raw of sourceList) {
      const clean = sanitizeSegmentName(raw, { allowDotExt: false })
      if (clean && !dismissed.has(clean)) active.add(clean)
    }
  }

  // 按需懒创建：不再在启动或刷新阶段预建空的数字员工目录；
  // 仅自动清理已退役/停用的 0 文件空系统目录（与空「待整理/」），100% 保留含文件目录与用户手建空目录。
  const pruneCandidates = new Set(KNOWN_RETIRED_EMPLOYEE_FOLDERS)
  pruneCandidates.add(UNTIDIED_FALLBACK_FOLDER)
  const seenList = loadJsonFile(seenFoldersFile, [])
  if (Array.isArray(seenList)) {
    for (const raw of seenList) {
      const clean = sanitizeSegmentName(raw, { allowDotExt: false })
      if (clean) pruneCandidates.add(clean)
    }
  }
  if (Array.isArray(retiredFolderNames)) {
    for (const raw of retiredFolderNames) {
      const clean = sanitizeSegmentName(raw, { allowDotExt: false })
      if (clean) pruneCandidates.add(clean)
    }
  }

  const prunedRetiredEmpty = []
  for (const dirName of pruneCandidates) {
    if (!dirName) continue
    if (skipSet.has(dirName)) continue
    if (dirName !== UNTIDIED_FALLBACK_FOLDER && active.has(dirName)) continue
    if (userFolders.has(dirName)) continue
    try {
      const { fullPath } = resolveSafeWorkspacePath(realRoot, dirName)
      if (!fs.existsSync(fullPath)) continue
      if (!isDirectoryStrictlyEmpty(fullPath)) continue
      if (!dryRun) {
        fs.rmSync(fullPath, { recursive: true, force: false })
      }
      prunedRetiredEmpty.push(dirName)
    } catch {}
  }

  return {
    ensured: [...active],
    active: [...active],
    created: [],
    prunedRetiredEmpty,
    dismissed: [...dismissed],
    userFolders: [...userFolders],
  }
}

const FORMAL_OFFICE_EXTS = new Set([
  '.docx',
  '.xlsx',
  '.pptx',
  '.pdf',
  '.ofd',
  '.doc',
  '.xls',
  '.ppt',
  '.csv',
  '.txt',
  '.md',
])

const PROCESS_META_EXTS = new Set(['.json', '.jsonl', '.log'])

function fileDisplayPriority(entry) {
  const nameLower = String(entry?.name || '').toLowerCase()
  if (nameLower === 'agents.md' || nameLower === 'claude.md') return 2
  const ext = String(entry?.ext || path.extname(nameLower)).toLowerCase()
  if (PROCESS_META_EXTS.has(ext)) return 2
  if (FORMAL_OFFICE_EXTS.has(ext)) return 0
  return 1
}

function compareEntries(a, b, depth) {
  if (a.is_folder !== b.is_folder) return a.is_folder ? -1 : 1
  if (a.is_folder && depth === 0) {
    const rankA = SYSTEM_TOP_ORDER.get(a.name) ?? 100
    const rankB = SYSTEM_TOP_ORDER.get(b.name) ?? 100
    if (rankA !== rankB) return rankA - rankB
  }
  if (!a.is_folder) {
    const prioDiff = fileDisplayPriority(a) - fileDisplayPriority(b)
    if (prioDiff !== 0) return prioDiff
    if (a.updated_ms !== b.updated_ms) {
      return b.updated_ms - a.updated_ms
    }
  }
  return a.name.localeCompare(b.name, 'zh-CN')
}

export function buildWorkspaceTree(wsRoot = WS_ROOT) {
  const { fullPath: realRoot } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const userFolders = loadUserCreatedTopFolders(realRoot)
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
      if (ent.isFile() && isHiddenDatabaseFile(ent.name)) continue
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
        if (
          depth === 0 &&
          ent.name === UNTIDIED_FALLBACK_FOLDER &&
          sub.children.length === 0 &&
          !userFolders.has(ent.name)
        ) {
          continue
        }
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
  flatFiles.sort(
    (a, b) =>
      fileDisplayPriority(a) - fileDisplayPriority(b) ||
      b.updated_ms - a.updated_ms ||
      a.name.localeCompare(b.name, 'zh-CN'),
  )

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
  dryRun = false,
} = {}) {
  const { fullPath: realWs } = resolveSafeWorkspacePath(wsRoot, '', { allowRoot: true })
  const attRes = dryRun
    ? { synced: 0 }
    : syncChatAttachmentsToPersonalFolder({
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
        if (!dryRun) fs.rmSync(legacyUniverDir, { recursive: true, force: true })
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
      if (dryRun) {
        cleanedTempCount += 1
      } else {
        try {
          fs.unlinkSync(full)
          cleanedTempCount += 1
        } catch {}
      }
      continue
    }
    if (ent.name.startsWith('.')) continue
    if (isHiddenDatabaseFile(ent.name)) continue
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
    if (dryRun) {
      moved.push({
        from: ent.name,
        to: `${targetFolder}/${safeName}`,
        folder: targetFolder,
      })
      continue
    }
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
        if (dryRun) {
          cleanedTempCount += 1
        } else {
          try {
            fs.unlinkSync(full)
            cleanedTempCount += 1
          } catch {}
        }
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
      if (dryRun) {
        moved.push({
          from: ent.name,
          to: `${targetFolder}/${safeName}`,
          folder: targetFolder,
        })
        continue
      }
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

  const movedTargetFolders = [...new Set(moved.map((m) => m.folder).filter(Boolean))]
  const pruneRes = ensureWorkspaceEmployeeFolders({
    wsRoot: realWs,
    dryRun,
    skipPruneNames: movedTargetFolders,
  })
  const prunedEmptyFolders = Array.isArray(pruneRes?.prunedRetiredEmpty)
    ? pruneRes.prunedRetiredEmpty
    : []

  return {
    moved,
    movedCount: moved.length,
    cleanedTempCount,
    syncedAttachments: attRes.synced,
    prunedEmptyFolders,
    prunedEmptyCount: prunedEmptyFolders.length,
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
  if (sizeBytes <= 0 || sizeBytes > MAX_INDEX_FILE_BYTES) return ''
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

async function extractTextViaOpenDocService(
  fullPath,
  { platformUrl = PLATFORM, token = TOKEN, fetchImpl = globalThis.fetch } = {},
) {
  if (typeof fetchImpl !== 'function') return { ok: false, text: '' }
  const openBase = String(
    process.env.DSH_OPEN_API_URL || `${String(platformUrl || PLATFORM).replace(/\/+$/, '')}/api/open/v1`,
  ).replace(/\/+$/, '')
  const headers = { 'content-type': 'application/json' }
  if (!openBase.includes('127.0.0.1:18935') && token) {
    headers.authorization = `token ${token}`
  }
  try {
    const srcBuf = fs.readFileSync(fullPath)
    const resp = await fetchImpl(`${openBase}/doc/extract`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        filename: path.basename(fullPath),
        content_base64: srcBuf.toString('base64'),
        include_chunks: false,
      }),
      signal: AbortSignal.timeout(30_000),
    })
    if (!resp || !resp.ok) return { ok: false, text: '' }
    const data = await resp.json().catch(() => ({}))
    if (!data || data.ok === false) return { ok: false, text: '' }
    const rawText =
      typeof data.markdown === 'string'
        ? data.markdown
        : typeof data.text === 'string'
          ? data.text
          : ''
    return { ok: true, text: rawText.trim().slice(0, 48_000) }
  } catch {
    return { ok: false, text: '' }
  }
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

      const items = []
      for (const f of indexableFiles) {
        const full = path.join(realRoot, ...f.relPath.split('/'))
        const sig = (() => {
          try {
            const st = fs.statSync(full)
            return `${Math.floor(st.mtimeMs)}:${st.size}`
          } catch {
            return ''
          }
        })()
        let contentText = ''
        if (sig && textCache[f.relPath]?.sig === sig) {
          contentText = String(textCache[f.relPath].text || '')
          nextCache[f.relPath] = textCache[f.relPath]
        } else if (f.ext === '.ofd' && f.size_bytes > 0 && f.size_bytes <= MAX_INDEX_FILE_BYTES) {
          const ofdRes = await extractTextViaOpenDocService(full, {
            platformUrl: cleanPlatform,
            token,
            fetchImpl,
          })
          contentText = ofdRes.text
          if (sig && ofdRes.ok) {
            nextCache[f.relPath] = { sig, text: contentText }
          }
        } else {
          contentText = extractIndexableText(
            full,
            f.ext,
            f.size_bytes,
            textCache,
            f.relPath,
          )
          if (sig && textCache[f.relPath]) {
            nextCache[f.relPath] = textCache[f.relPath]
          }
        }
        items.push({
          rel_path: f.relPath,
          title: f.title,
          ext: f.ext,
          size_bytes: f.size_bytes,
          updated_at: f.updated_at,
          content_text: contentText || f.title,
        })
      }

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
    purgeExpiredTrash(WS_ROOT)
    const res = runWorkspaceTidy()
    invalidateQuotaCache()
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
              const reqMethod = String(req?.method || methods[0] || 'GET').toUpperCase()
              if (
                ['POST', 'PUT', 'PATCH', 'DELETE'].includes(reqMethod) &&
                isCrossSiteWrite(req)
              ) {
                return jsonResp({ ok: false, error: '禁止跨站调用资料库写入接口' }, 403)
              }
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
      if (attSync.synced > 0) {
        invalidateQuotaCache()
        scheduleIndexSync(600)
      }
      const tree = buildWorkspaceTree(WS_ROOT)
      return jsonResp({ ok: true, ...tree })
    })

    reg('/api/dsh-web-library/files', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const limit = Math.max(1, Math.min(100, Number(u.searchParams.get('limit') || 30)))
      const tree = buildWorkspaceTree(WS_ROOT)
      return jsonResp({ ok: true, items: tree.flatFiles.slice(0, limit) })
    })

    reg('/api/dsh-web-library/quota', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const force = u.searchParams.get('refresh') === '1'
      const quota = await computeWorkspaceQuota(WS_ROOT, { force })
      return jsonResp({ ok: true, ...quota })
    })

    reg('/api/dsh-web-library/trash', ['GET'], async () => {
      const items = listTrashItems(WS_ROOT)
      return jsonResp({ ok: true, items, retention_days: TRASH_RETENTION_DAYS })
    })

    reg('/api/dsh-web-library/trash/restore', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const restored = restoreTrashItem(WS_ROOT, body.id)
      invalidateQuotaCache()
      scheduleIndexSync(600)
      return jsonResp({ ok: true, ...restored })
    })

    reg('/api/dsh-web-library/trash/empty', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const res = emptyTrash(WS_ROOT, body.id || '')
      invalidateQuotaCache()
      return jsonResp({ ok: true, ...res })
    })

    reg('/api/dsh-web-library/recording/append', ['POST'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const ctype = String(req.headers?.get?.('content-type') || '').toLowerCase()
      let recordingId = String(u.searchParams.get('recordingId') || '').trim()
      let ext = String(u.searchParams.get('ext') || '.webm').trim()
      let title = String(u.searchParams.get('title') || '').trim()
      let targetFolder = String(u.searchParams.get('targetFolder') || '').trim()
      let chunkBuf = null

      if (!recordingId && ctype.includes('application/json')) {
        const body = await req.json().catch(() => ({}))
        recordingId = String(body.recordingId || '').trim()
        ext = String(body.ext || '.webm').trim()
        title = String(body.title || '').trim()
        targetFolder = String(body.targetFolder || '').trim()
        chunkBuf = Buffer.from(String(body.chunk_b64 || ''), 'base64')
      } else {
        chunkBuf = Buffer.from(await req.arrayBuffer())
      }

      await assertWorkspaceQuotaAvailable(chunkBuf.byteLength, { wsRoot: WS_ROOT })
      const res = appendMeetingRecordingChunk({
        wsRoot: WS_ROOT,
        recordingId,
        chunkBuffer: chunkBuf,
        ext,
        title,
        targetFolder,
      })
      invalidateQuotaCache()
      return jsonResp({ ok: true, ...res })
    })

    reg('/api/dsh-web-library/recording/finalize', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const file = finalizeMeetingRecording({
        wsRoot: WS_ROOT,
        recordingId: body.recordingId,
        title: body.title || '',
      })
      invalidateQuotaCache()
      scheduleIndexSync(800)
      return jsonResp({ ok: true, file })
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
      const topCreated = relPath.split('/')[0]
      if (topCreated) {
        updateDismissedTopFolders(WS_ROOT, (s) => s.delete(topCreated))
        updateUserCreatedTopFolders(WS_ROOT, (s) => s.add(topCreated))
      }
      return jsonResp({ ok: true, relPath, name: path.basename(fullPath) })
    })

    const finalizeUploadedTempFile = async (rawParent, rawFilename, tmpFilePath, byteLen, rawRelativePath = '') => {
      const cleanupTmp = () => {
        try {
          if (tmpFilePath && fs.existsSync(tmpFilePath)) fs.unlinkSync(tmpFilePath)
        } catch {}
      }
      try {
        if (byteLen > MAX_UPLOAD_BYTES) {
          throw new LibraryPathError('单个上传文件不能超过 200 MB', 413)
        }
        const { parentFull, parentRel, safeName, isRootFolderUpload } = resolveUploadTarget(
          WS_ROOT,
          rawParent,
          rawFilename,
          rawRelativePath,
        )
        await assertWorkspaceQuotaAvailable(byteLen, { wsRoot: WS_ROOT })
        fs.mkdirSync(parentFull, { recursive: true })
        const topUploaded = parentRel.split('/')[0]
        if (topUploaded) {
          updateDismissedTopFolders(WS_ROOT, (s) => s.delete(topUploaded))
          if (isRootFolderUpload) {
            updateUserCreatedTopFolders(WS_ROOT, (s) => s.add(topUploaded))
          }
        }
        const allocated = allocateNonConflictingPath(parentFull, safeName)
        moveFileAcrossDevices(tmpFilePath, allocated.fullPath)

        const st = fs.statSync(allocated.fullPath)
        const fileRel = `${parentRel}/${allocated.filename}`
        invalidateQuotaCache()
        scheduleIndexSync(800)
        return {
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
        }
      } catch (err) {
        cleanupTmp()
        throw err
      }
    }

    const webServerSvc = scope.webServer || ctx.webServer || null
    if (webServerSvc && typeof webServerSvc.register === 'function') {
      scope.effect(
        () =>
          webServerSvc.register({
            auth: 'required',
            kind: 'exact',
            path: '/api/dsh-web-library/upload',
            handler: async (req, res, peer) => {
              const sendNodeJson = (status, obj) => {
                if (res.headersSent) return
                const payload = JSON.stringify(obj)
                res.writeHead(status, {
                  'content-type': 'application/json; charset=utf-8',
                  'content-length': Buffer.byteLength(payload),
                })
                res.end(payload)
              }
              let tmpFile = ''
              try {
                if (peer && peer.signal?.aborted) {
                  sendNodeJson(401, { ok: false, error: 'unauthorized' })
                  return
                }
                if (!peer && typeof scope.connection?.requestRejection === 'function') {
                  const rej = scope.connection.requestRejection(req)
                  if (rej) {
                    sendNodeJson(typeof rej === 'number' ? rej : 401, { ok: false, error: 'unauthorized' })
                    return
                  }
                }
                if (String(req.method || '').toUpperCase() !== 'POST') {
                  sendNodeJson(405, { ok: false, error: 'method not allowed' })
                  return
                }

                const u = new URL(req.url || '/', 'http://127.0.0.1')
                const ctype = String(req.headers['content-type'] || '').toLowerCase()
                const { fullPath: realRoot } = resolveSafeWorkspacePath(WS_ROOT, '', { allowRoot: true })
                const stageDir = path.join(realRoot, '.univer-office-cache', 'upload-staging')
                fs.mkdirSync(stageDir, { recursive: true })
                tmpFile = path.join(
                  stageDir,
                  `up_${Date.now()}_${crypto.randomBytes(6).toString('hex')}.part`,
                )

                if (!u.searchParams.get('filename') && ctype.includes('application/json')) {
                  const chunks = []
                  let rawTotal = 0
                  for await (const chunk of req) {
                    rawTotal += chunk.length
                    if (rawTotal > Math.ceil(MAX_UPLOAD_BYTES * 1.4)) {
                      sendNodeJson(413, { ok: false, error: '单个上传文件不能超过 200 MB' })
                      return
                    }
                    chunks.push(chunk)
                  }
                  const body = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}')
                  const buf = Buffer.from(String(body.content_b64 || ''), 'base64')
                  fs.writeFileSync(tmpFile, buf)
                  const out = await finalizeUploadedTempFile(
                    String(body.parentPath || '').trim(),
                    String(body.filename || body.title || '').trim(),
                    tmpFile,
                    buf.byteLength,
                    String(body.relativePath || '').trim(),
                  )
                  sendNodeJson(200, out)
                  return
                }

                const rawParent = String(u.searchParams.get('parentPath') || '').trim()
                const rawFilename = String(u.searchParams.get('filename') || '').trim()
                const rawRelativePath = String(u.searchParams.get('relativePath') || '').trim()
                // 流写磁盘前先校验目标路径合法性，非法路径与隐藏目录秒级拦截零写盘
                resolveUploadTarget(WS_ROOT, rawParent, rawFilename, rawRelativePath)
                let written = 0
                let exceeded = false
                const ws = fs.createWriteStream(tmpFile)
                const waitDrain = () =>
                  new Promise((resolve, reject) => {
                    const cleanup = () => {
                      ws.off('drain', onDrain)
                      ws.off('error', onErr)
                      ws.off('close', onClose)
                    }
                    const onDrain = () => { cleanup(); resolve() }
                    const onErr = (e) => { cleanup(); reject(e) }
                    const onClose = () => { cleanup(); resolve() }
                    ws.once('drain', onDrain)
                    ws.once('error', onErr)
                    ws.once('close', onClose)
                  })
                try {
                  for await (const chunk of req) {
                    written += chunk.length
                    if (written > MAX_UPLOAD_BYTES) {
                      exceeded = true
                      break
                    }
                    if (!ws.write(chunk)) {
                      await waitDrain()
                    }
                  }
                } finally {
                  if (!ws.destroyed) {
                    await new Promise((r) => ws.end(r))
                  }
                }
                if (exceeded) {
                  try { fs.unlinkSync(tmpFile) } catch {}
                  sendNodeJson(413, { ok: false, error: '单个上传文件不能超过 200 MB' })
                  return
                }
                const out = await finalizeUploadedTempFile(rawParent, rawFilename, tmpFile, written, rawRelativePath)
                sendNodeJson(200, out)
              } catch (err) {
                if (tmpFile) {
                  try {
                    if (fs.existsSync(tmpFile)) fs.unlinkSync(tmpFile)
                  } catch {}
                }
                if (err instanceof LibraryPathError) {
                  sendNodeJson(err.status || 400, { ok: false, error: err.message })
                  return
                }
                sendNodeJson(500, { ok: false, error: String(err?.message || '上传文件失败') })
              }
            },
          }),
        'dsh-web-library: streaming POST /api/dsh-web-library/upload',
      )
    } else {
      reg('/api/dsh-web-library/upload', ['POST'], async (req) => {
        const u = new URL(req.url || '/', 'http://127.0.0.1')
        const ctype = String(req.headers?.get?.('content-type') || '').toLowerCase()
        const { fullPath: realRoot } = resolveSafeWorkspacePath(WS_ROOT, '', { allowRoot: true })
        const stageDir = path.join(realRoot, '.univer-office-cache', 'upload-staging')
        fs.mkdirSync(stageDir, { recursive: true })
        const tmpFile = path.join(
          stageDir,
          `up_${Date.now()}_${crypto.randomBytes(6).toString('hex')}.part`,
        )

        if (!u.searchParams.get('filename') && ctype.includes('application/json')) {
          const body = await req.json().catch(() => ({}))
          const buf = Buffer.from(String(body.content_b64 || ''), 'base64')
          fs.writeFileSync(tmpFile, buf)
          return jsonResp(
            await finalizeUploadedTempFile(
              String(body.parentPath || '').trim(),
              String(body.filename || body.title || '').trim(),
              tmpFile,
              buf.byteLength,
              String(body.relativePath || '').trim(),
            ),
          )
        }

        const rawParent = String(u.searchParams.get('parentPath') || '').trim()
        const rawFilename = String(u.searchParams.get('filename') || '').trim()
        const rawRelativePath = String(u.searchParams.get('relativePath') || '').trim()
        try {
          resolveUploadTarget(WS_ROOT, rawParent, rawFilename, rawRelativePath)
          if (req.body && typeof req.body[Symbol.asyncIterator] === 'function') {
            let written = 0
            let exceeded = false
            const ws = fs.createWriteStream(tmpFile)
            const waitDrain = () =>
              new Promise((resolve, reject) => {
                const cleanup = () => {
                  ws.off('drain', onDrain)
                  ws.off('error', onErr)
                  ws.off('close', onClose)
                }
                const onDrain = () => { cleanup(); resolve() }
                const onErr = (e) => { cleanup(); reject(e) }
                const onClose = () => { cleanup(); resolve() }
                ws.once('drain', onDrain)
                ws.once('error', onErr)
                ws.once('close', onClose)
              })
            try {
              for await (const chunk of req.body) {
                const bufChunk = Buffer.from(chunk)
                written += bufChunk.byteLength
                if (written > MAX_UPLOAD_BYTES) {
                  exceeded = true
                  break
                }
                if (!ws.write(bufChunk)) {
                  await waitDrain()
                }
              }
            } finally {
              if (!ws.destroyed) {
                await new Promise((r) => ws.end(r))
              }
            }
            if (exceeded) {
              try { if (fs.existsSync(tmpFile)) fs.unlinkSync(tmpFile) } catch {}
              return jsonResp({ ok: false, error: '单个上传文件不能超过 200 MB' }, 413)
            }
            return jsonResp(await finalizeUploadedTempFile(rawParent, rawFilename, tmpFile, written, rawRelativePath))
          }

          const buf = Buffer.from(await req.arrayBuffer())
          fs.writeFileSync(tmpFile, buf)
          return jsonResp(await finalizeUploadedTempFile(rawParent, rawFilename, tmpFile, buf.byteLength, rawRelativePath))
        } catch (err) {
          try { if (fs.existsSync(tmpFile)) fs.unlinkSync(tmpFile) } catch {}
          if (err instanceof LibraryPathError) {
            return jsonResp({ ok: false, error: err.message }, err.status || 400)
          }
          return jsonResp({ ok: false, error: String(err?.message || '上传文件失败') }, 500)
        }
      })
    }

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
      if (isDir) {
        updateDismissedTopFolders(WS_ROOT, (s) => {
          if (!srcRel.includes('/')) s.add(origBase)
          if (!newRel.includes('/')) s.delete(desiredBase)
        })
        updateUserCreatedTopFolders(WS_ROOT, (s) => {
          if (!srcRel.includes('/') && srcRel !== newRel) s.delete(origBase)
          if (!newRel.includes('/')) s.add(desiredBase)
        })
      }
      scheduleIndexSync(800)
      return jsonResp({ ok: true, relPath: newRel, name: desiredBase, is_folder: isDir })
    })

    const permanentDeletePath = (targetRaw) => {
      const normalized = normalizeClientWorkspaceInput(WS_ROOT, targetRaw)
      const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, normalized)
      if (!fs.existsSync(fullPath)) {
        return { found: false, relPath }
      }
      const isTopDir = !relPath.includes('/') && fs.lstatSync(fullPath).isDirectory()
      const origTopName = path.basename(fullPath)
      fs.rmSync(fullPath, { recursive: true, force: false })
      if (isTopDir) {
        updateDismissedTopFolders(WS_ROOT, (s) => s.add(origTopName))
        updateUserCreatedTopFolders(WS_ROOT, (s) => s.delete(origTopName))
      }
      return { found: true, relPath }
    }

    reg('/api/dsh-web-library/delete', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      if (body.permanent === true) {
        const res = permanentDeletePath(targetRaw)
        if (!res.found) {
          return jsonResp({ ok: false, error: '目标文件或文件夹不存在' }, 404)
        }
        invalidateQuotaCache()
        scheduleIndexSync(600)
        return jsonResp({ ok: true, deleted: res.relPath, permanent: true })
      }
      const trashed = moveToTrash(WS_ROOT, targetRaw)
      invalidateQuotaCache()
      scheduleIndexSync(600)
      return jsonResp({
        ok: true,
        deleted: trashed.origPath,
        trashed,
      })
    })

    reg('/api/dsh-web-library/batch-delete', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const rawPaths = Array.isArray(body.paths) ? body.paths : []
      const uniquePaths = []
      const seen = new Set()
      for (const p of rawPaths) {
        const s = String(p || '').trim()
        if (!s || seen.has(s)) continue
        seen.add(s)
        uniquePaths.push(s)
      }
      if (uniquePaths.length === 0) {
        return jsonResp({ ok: false, error: '请选择至少一项文件或文件夹' }, 400)
      }
      if (uniquePaths.length > 200) {
        return jsonResp({ ok: false, error: '单次批量操作最多支持 200 项' }, 400)
      }
      const permanent = body.permanent === true
      const deleted = []
      const failed = []
      for (const rawTarget of uniquePaths) {
        try {
          if (permanent) {
            const res = permanentDeletePath(rawTarget)
            if (!res.found) {
              failed.push({ path: rawTarget, error: '目标文件或文件夹不存在' })
              continue
            }
            deleted.push(res.relPath)
          } else {
            const trashed = moveToTrash(WS_ROOT, rawTarget)
            deleted.push(trashed.origPath)
          }
        } catch (err) {
          failed.push({ path: rawTarget, error: String(err && err.message ? err.message : err) })
        }
      }
      if (deleted.length > 0) {
        invalidateQuotaCache()
        scheduleIndexSync(600)
      }
      if (deleted.length === 0 && failed.length > 0) {
        return jsonResp(
          {
            ok: false,
            error: failed[0].error || '批量删除失败',
            deleted,
            failed,
            count: 0,
            permanent,
          },
          400,
        )
      }
      return jsonResp({
        ok: true,
        deleted,
        failed,
        count: deleted.length,
        permanent,
      })
    })

    reg('/api/dsh-web-library/download', ['GET', 'HEAD'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const inline = u.searchParams.get('inline') === '1'
      const { fullPath } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
      if (!fs.existsSync(fullPath)) {
        return jsonResp({ ok: false, error: '文件不存在' }, 404)
      }
      const st = fs.statSync(fullPath)
      if (!st.isFile()) {
        return jsonResp({ ok: false, error: '文件不存在' }, 404)
      }
      const filename = path.basename(fullPath)
      const ext = path.extname(filename).toLowerCase()
      const safeInline =
        inline &&
        (ext === '.pdf' || IMAGE_EXTS.has(ext) || AUDIO_EXTS.has(ext)) &&
        ext !== '.svg'
      const contentType = safeInline
        ? MIME_BY_EXT[ext] || 'application/octet-stream'
        : ext === '.html' || ext === '.htm' || ext === '.svg'
          ? 'application/octet-stream'
          : MIME_BY_EXT[ext] || 'application/octet-stream'
      const disposition = `${safeInline ? 'inline' : 'attachment'}; filename*=UTF-8''${encodeURIComponent(filename)}`
      const rangeHeader = String(req?.headers?.get?.('range') || '').trim()
      if (rangeHeader && /^bytes=\d*-\d*$/i.test(rangeHeader) && st.size > 0) {
        const [, spec] = rangeHeader.split('=')
        const [rawStart, rawEnd] = spec.split('-')
        let start = rawStart ? Number.parseInt(rawStart, 10) : 0
        let end = rawEnd ? Number.parseInt(rawEnd, 10) : st.size - 1
        if (!rawStart && rawEnd) {
          const tail = Number.parseInt(rawEnd, 10)
          start = Math.max(0, st.size - tail)
          end = st.size - 1
        }
        if (Number.isNaN(start) || Number.isNaN(end) || start < 0 || start >= st.size || end < start) {
          return new Response(null, {
            status: 416,
            headers: { 'content-range': `bytes */${st.size}` },
          })
        }
        end = Math.min(end, st.size - 1)
        const chunkLen = end - start + 1
        const partHeaders = {
          'content-type': contentType,
          'content-length': String(chunkLen),
          'content-range': `bytes ${start}-${end}/${st.size}`,
          'accept-ranges': 'bytes',
          'content-disposition': disposition,
          'x-content-type-options': 'nosniff',
          'cache-control': 'no-store',
        }
        if (req?.method === 'HEAD') {
          return new Response(null, { status: 206, headers: partHeaders })
        }
        const partStream = Readable.toWeb(fs.createReadStream(fullPath, { start, end }))
        return new Response(partStream, { status: 206, headers: partHeaders })
      }

      const headers = {
        'content-type': contentType,
        'content-length': String(st.size),
        'accept-ranges': 'bytes',
        'content-disposition': disposition,
        'x-content-type-options': 'nosniff',
        'cache-control': 'no-store',
      }
      if (req?.method === 'HEAD') {
        return new Response(null, { status: 200, headers })
      }
      const stream = Readable.toWeb(fs.createReadStream(fullPath))
      return new Response(stream, { status: 200, headers })
    })

    reg('/api/dsh-web-library/preview-ofd', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      const res = await renderOfdPreviewPdf(WS_ROOT, targetRaw)
      return jsonResp({
        ok: true,
        source_rel_path: res.sourceRelPath,
        preview_rel_path: res.previewRelPath,
        preview_url: `/api/dsh-web-library/ofd-preview-pdf?path=${encodeURIComponent(res.sourceRelPath)}`,
        filename: res.filename,
        source_title: res.sourceTitle,
        cached: res.cached,
      })
    })

    reg('/api/dsh-web-library/ofd-preview-meta', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const res = await renderOfdPreviewPdf(WS_ROOT, targetRaw)
      return jsonResp({
        ok: true,
        source_rel_path: res.sourceRelPath,
        preview_rel_path: res.previewRelPath,
        preview_url: `/api/dsh-web-library/ofd-preview-pdf?path=${encodeURIComponent(res.sourceRelPath)}`,
        filename: res.filename,
        source_title: res.sourceTitle,
        cached: res.cached,
      })
    })

    reg('/api/dsh-web-library/ofd-preview-pdf', ['GET', 'HEAD'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const { pdfFullPath, filename } = await renderOfdPreviewPdf(WS_ROOT, targetRaw)
      const st = fs.statSync(pdfFullPath)
      const headers = {
        'content-type': 'application/pdf',
        'content-length': String(st.size),
        'content-disposition': `inline; filename*=UTF-8''${encodeURIComponent(filename)}`,
        'x-content-type-options': 'nosniff',
        'cache-control': 'private, max-age=120',
      }
      if (req?.method === 'HEAD') {
        return new Response(null, { status: 200, headers })
      }
      return new Response(Readable.toWeb(fs.createReadStream(pdfFullPath)), {
        status: 200,
        headers,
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

    reg('/api/dsh-web-library/preview-pages', ['GET'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const targetRaw = u.searchParams.get('path') || ''
      const res = await renderDocumentPreviewPages(WS_ROOT, targetRaw)
      return jsonResp({ ok: true, ...res })
    })

    reg('/api/dsh-web-library/preview-page-image', ['GET', 'HEAD'], async (req) => {
      const u = new URL(req.url || '/', 'http://127.0.0.1')
      const pngPath = resolveCachedPreviewPagePng(
        WS_ROOT,
        u.searchParams.get('key') || '',
        u.searchParams.get('page') || '',
      )
      const st = fs.statSync(pngPath)
      const headers = {
        'content-type': 'image/png',
        'content-length': String(st.size),
        'x-content-type-options': 'nosniff',
        'cache-control': 'private, max-age=3600',
      }
      if (req?.method === 'HEAD') {
        return new Response(null, { status: 200, headers })
      }
      return new Response(Readable.toWeb(fs.createReadStream(pngPath)), {
        status: 200,
        headers,
      })
    })

    reg('/api/dsh-web-library/convert-legacy-office', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      const res = await convertLegacyOfficeToModern(WS_ROOT, targetRaw)
      scheduleIndexSync(600)
      return jsonResp({ ok: true, ...res })
    })

    const callOpenGatewayJson = async (subPath, payload, timeoutMs = 120_000) => {
      const openBase = String(process.env.DSH_OPEN_API_URL || `${PLATFORM}/api/open/v1`).replace(/\/+$/, '')
      const headers = { 'content-type': 'application/json' }
      if (!openBase.includes('127.0.0.1:18935') && TOKEN) {
        headers.authorization = `token ${TOKEN}`
      }
      const resp = await fetch(`${openBase}/${subPath.replace(/^\/+/, '')}`, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(timeoutMs),
      })
      const data = await resp.json().catch(() => null)
      if (!resp.ok || !data || data.ok === false) {
        throw new LibraryPathError(
          (data && (data.error || data.detail)) || `文档能力网关返回 HTTP ${resp.status}`,
          resp.status >= 400 && resp.status < 600 ? resp.status : 502,
        )
      }
      return data
    }

    const saveToolboxBufferToWorkspace = async (rawParentDir, desiredFilename, outBuf) => {
      await assertWorkspaceQuotaAvailable(outBuf.length, { wsRoot: WS_ROOT })
      const effParent = String(rawParentDir || '').trim() || PERSONAL_UPLOAD_FOLDER
      const { fullPath: parentFull, relPath: parentRel } = resolveSafeWorkspacePath(
        WS_ROOT,
        effParent,
        { allowRoot: true },
      )
      fs.mkdirSync(parentFull, { recursive: true })
      const topSeg = parentRel.split('/')[0]
      if (topSeg) {
        updateDismissedTopFolders(WS_ROOT, (s) => s.delete(topSeg))
      }
      const cleanLeaf = sanitizeSegmentName(desiredFilename) || '处理结果.pdf'
      const allocated = allocateNonConflictingPath(parentFull, cleanLeaf)
      fs.writeFileSync(allocated.fullPath, outBuf)
      const st = fs.statSync(allocated.fullPath)
      const outRel = parentRel ? `${parentRel}/${allocated.filename}` : allocated.filename
      return {
        id: outRel,
        relPath: outRel,
        parentPath: parentRel,
        name: allocated.filename,
        title: allocated.filename,
        ext: path.extname(allocated.filename).toLowerCase(),
        size_bytes: st.size,
        updated_at: new Date(st.mtimeMs).toISOString(),
      }
    }

    const buildXlsxFromTablesJson = (tablesJson, outPath) => {
      const py = resolvePythonBin()
      const script = `
import json, sys, openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

tables = json.loads(sys.stdin.read() or "[]")
wb = openpyxl.Workbook()
default_ws = wb.active
if not tables:
    default_ws.title = "提取结果"
    default_ws.append(["未在文档中检测到结构化表格"])
else:
    for idx, tbl in enumerate(tables[:30], start=1):
        ws = default_ws if idx == 1 else wb.create_sheet()
        pg = tbl.get("page")
        ws.title = f"第{pg}页_表{idx}" if pg else f"表格_{idx}"
        rows = tbl.get("rows") if isinstance(tbl, dict) else (tbl if isinstance(tbl, list) else [])
        for r_i, row in enumerate(rows, start=1):
            if not isinstance(row, list):
                continue
            vals = [("" if c is None else str(c).strip()) for c in row]
            ws.append(vals)
            if r_i == 1:
                for col_i in range(1, len(vals) + 1):
                    cell = ws.cell(row=1, column=col_i)
                    cell.font = Font(bold=True)
                    cell.fill = PatternFill("solid", fgColor="EDF4F2")
                    cell.alignment = Alignment(horizontal="center", vertical="center")
wb.save(sys.argv[1])
`
      const res = spawnSync(py, ['-c', script, outPath], {
        input: JSON.stringify(tablesJson || []),
        encoding: 'utf8',
        timeout: 25_000,
      })
      if (res.status !== 0) {
        throw new LibraryPathError(`生成 Excel 表格失败：${(res.stderr || '').slice(0, 240)}`, 500)
      }
    }

    const buildDocxFromMarkdownPages = (docTitle, pageTexts, outPath) => {
      const py = resolvePythonBin()
      const script = `
import json, sys, docx
from docx.shared import Pt

payload = json.loads(sys.stdin.read() or "{}")
doc = docx.Document()
doc.add_heading(payload.get("title") or "OCR 识别文稿", level=1)
pages = payload.get("pages") or []
for idx, txt in enumerate(pages, start=1):
    if len(pages) > 1:
        doc.add_heading(f"第 {idx} 页", level=2)
    for ln in str(txt or "").splitlines():
        s = ln.strip()
        if s:
            p = doc.add_paragraph(s)
            p.paragraph_format.line_spacing = Pt(22)
doc.save(sys.argv[1])
`
      const res = spawnSync(py, ['-c', script, outPath], {
        input: JSON.stringify({ title: docTitle, pages: pageTexts }),
        encoding: 'utf8',
        timeout: 25_000,
      })
      if (res.status !== 0) {
        throw new LibraryPathError(`生成 OCR Word 文稿失败：${(res.stderr || '').slice(0, 240)}`, 500)
      }
    }

    reg('/api/dsh-web-library/archive/list', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const rawTarget = String(body.path || '').trim()
      const relCand = normalizeClientWorkspaceInput(WS_ROOT, rawTarget)
      const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, relCand)
      if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
        throw new LibraryPathError('归档压缩包不存在', 404)
      }
      const srcBuf = fs.readFileSync(fullPath)
      const filename = path.basename(fullPath)
      const res = await callOpenGatewayJson('doc/archive/list', {
        filename,
        content_base64: srcBuf.toString('base64'),
      })
      return jsonResp({
        ok: true,
        relPath,
        filename,
        member_count: res.member_count || 0,
        members: Array.isArray(res.members) ? res.members : [],
      })
    })

    reg('/api/dsh-web-library/archive/extract', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const rawTarget = String(body.path || '').trim()
      const relCand = normalizeClientWorkspaceInput(WS_ROOT, rawTarget)
      const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, relCand)
      if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
        throw new LibraryPathError('归档压缩包不存在', 404)
      }
      const srcBuf = fs.readFileSync(fullPath)
      const filename = path.basename(fullPath)
      const stem = path.basename(filename, path.extname(filename)) || '解压文件'
      const defaultParent = path.posix.dirname(relPath) === '.' ? '' : path.posix.dirname(relPath)
      const targetBaseDir =
        String(body.targetDir || '').trim() ||
        (defaultParent ? `${defaultParent}/${stem}` : `${PERSONAL_UPLOAD_FOLDER}/${stem}`)

      let wantedMembers = Array.isArray(body.members)
        ? body.members.map((m) => String(m || '').trim()).filter(Boolean)
        : []
      if (!wantedMembers.length) {
        const listRes = await callOpenGatewayJson('doc/archive/list', {
          filename,
          content_base64: srcBuf.toString('base64'),
        })
        wantedMembers = (listRes.members || [])
          .filter((m) => m && !m.is_dir && m.path)
          .map((m) => String(m.path))
      }
      if (!wantedMembers.length) {
        throw new LibraryPathError('压缩包内没有可解压的文件成员', 422)
      }
      if (wantedMembers.length > 150) {
        throw new LibraryPathError('单次最多解压 150 个包内文件，请分批勾选提取', 400)
      }

      const b64Archive = srcBuf.toString('base64')
      const extractedFiles = []
      for (const memberPath of wantedMembers) {
        const cleanParts = memberPath
          .replace(/\\/g, '/')
          .split('/')
          .map((seg) => sanitizeSegmentName(seg))
          .filter(Boolean)
        if (!cleanParts.length) continue
        const subDir =
          cleanParts.length > 1
            ? `${targetBaseDir}/${cleanParts.slice(0, -1).join('/')}`
            : targetBaseDir
        const leafName = cleanParts[cleanParts.length - 1]
        const extRes = await callOpenGatewayJson('doc/archive/extract', {
          filename,
          content_base64: b64Archive,
          member: memberPath,
          response_mode: 'json',
        })
        const outBuf = Buffer.from(String(extRes.content_base64 || ''), 'base64')
        const saved = await saveToolboxBufferToWorkspace(subDir, leafName, outBuf)
        extractedFiles.push(saved)
      }
      invalidateQuotaCache()
      scheduleIndexSync(800)
      return jsonResp({
        ok: true,
        outputDir: targetBaseDir,
        extractedCount: extractedFiles.length,
        files: extractedFiles,
      })
    })

    reg('/api/dsh-web-library/doc-toolbox/run', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const action = String(body.action || '').trim()
      const rawPaths = Array.isArray(body.paths)
        ? body.paths.map((p) => String(p || '').trim()).filter(Boolean)
        : body.path
          ? [String(body.path).trim()]
          : []
      if (!rawPaths.length) {
        throw new LibraryPathError('请至少选择 1 份资料库待处理文件', 400)
      }
      const opts = body.options && typeof body.options === 'object' ? body.options : {}
      const resolvedInputs = rawPaths.map((rp) => {
        const cand = normalizeClientWorkspaceInput(WS_ROOT, rp)
        const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, cand)
        if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
          throw new LibraryPathError(`找不到待处理文件：${rp}`, 404)
        }
        return {
          fullPath,
          relPath,
          filename: path.basename(fullPath),
          stem: path.basename(fullPath, path.extname(fullPath)),
          ext: path.extname(fullPath).toLowerCase(),
          parentDir: path.posix.dirname(relPath) === '.' ? '' : path.posix.dirname(relPath),
        }
      })

      const targetDir =
        String(body.targetDir || '').trim() ||
        resolvedInputs[0].parentDir ||
        PERSONAL_UPLOAD_FOLDER
      const outputs = []

      if (action === 'word_gbt9704') {
        for (const inp of resolvedInputs) {
          const buf = fs.readFileSync(inp.fullPath)
          const res = await callOpenGatewayJson('doc/word/clean', {
            operation: 'gbt9704_clean',
            filename: inp.filename,
            content_base64: buf.toString('base64'),
            response_mode: 'json',
          })
          const outBuf = Buffer.from(String(res.content_base64 || ''), 'base64')
          outputs.push(
            await saveToolboxBufferToWorkspace(
              targetDir,
              res.filename || `${inp.stem}-国网公文版.docx`,
              outBuf,
            ),
          )
        }
      } else if (action === 'word_merge') {
        if (resolvedInputs.length < 2) {
          throw new LibraryPathError('多材料合册请至少选择 2 份 Word 或 Markdown 文件', 400)
        }
        const mergeTitle = String(opts.title || '综合材料汇编').trim() || '综合材料汇编'
        const res = await callOpenGatewayJson('doc/word/clean', {
          operation: 'merge_docx',
          title: mergeTitle,
          files: resolvedInputs.map((inp) => ({
            filename: inp.filename,
            content_base64: fs.readFileSync(inp.fullPath).toString('base64'),
          })),
          response_mode: 'json',
        })
        const outBuf = Buffer.from(String(res.content_base64 || ''), 'base64')
        outputs.push(
          await saveToolboxBufferToWorkspace(
            targetDir,
            res.filename || `${mergeTitle}.docx`,
            outBuf,
          ),
        )
      } else if (action === 'word_to_pdf') {
        for (const inp of resolvedInputs) {
          const pdfBuf = await convertViaOpenDocService(
            inp.filename,
            fs.readFileSync(inp.fullPath),
            'pdf',
          )
          outputs.push(await saveToolboxBufferToWorkspace(targetDir, `${inp.stem}.pdf`, pdfBuf))
        }
      } else if (action === 'legacy_upgrade') {
        for (const inp of resolvedInputs) {
          const conv = await convertLegacyOfficeToModern(WS_ROOT, inp.relPath)
          if (conv && conv.file) outputs.push(conv.file)
        }
      } else if (action === 'pdf_watermark') {
        const wmText = String(opts.watermark_text || '').trim()
        if (!wmText) throw new LibraryPathError('请输入防泄密水印文字', 400)
        for (const inp of resolvedInputs) {
          const res = await callOpenGatewayJson('doc/pdf/watermark', {
            filename: inp.filename,
            content_base64: fs.readFileSync(inp.fullPath).toString('base64'),
            watermark_text: wmText,
            opacity: Number(opts.opacity || 0.22),
            angle: Number(opts.angle || 32),
            pages: String(opts.pages || '').trim(),
            response_mode: 'json',
          })
          const outBuf = Buffer.from(String(res.content_base64 || ''), 'base64')
          outputs.push(
            await saveToolboxBufferToWorkspace(
              targetDir,
              res.filename || `${inp.stem}-已加水印.pdf`,
              outBuf,
            ),
          )
        }
      } else if (action === 'pdf_merge') {
        if (resolvedInputs.length < 2) {
          throw new LibraryPathError('多文档混排合并请至少选择 2 份文档', 400)
        }
        const outName = String(opts.output_filename || '合并汇编文档.pdf').trim() || '合并汇编文档.pdf'
        const res = await callOpenGatewayJson('doc/pdf/manipulate', {
          operation: 'merge',
          output_filename: outName.toLowerCase().endsWith('.pdf') ? outName : `${outName}.pdf`,
          files: resolvedInputs.map((inp) => ({
            filename: inp.filename,
            content_base64: fs.readFileSync(inp.fullPath).toString('base64'),
          })),
          response_mode: 'json',
        })
        const outBuf = Buffer.from(String(res.content_base64 || ''), 'base64')
        outputs.push(
          await saveToolboxBufferToWorkspace(targetDir, res.filename || outName, outBuf),
        )
      } else if (action === 'pdf_split_edit') {
        const subOp = String(opts.sub_operation || 'split').trim()
        const pagesSpec = String(opts.pages || '').trim()
        const angle = Number(opts.angle || 90)
        const inp = resolvedInputs[0]
        const res = await callOpenGatewayJson('doc/pdf/manipulate', {
          operation: subOp,
          filename: inp.filename,
          content_base64: fs.readFileSync(inp.fullPath).toString('base64'),
          pages: pagesSpec,
          angle,
          response_mode: 'json',
        })
        const outBuf = Buffer.from(String(res.content_base64 || ''), 'base64')
        outputs.push(
          await saveToolboxBufferToWorkspace(
            targetDir,
            res.filename || `${inp.stem}-已处理.pdf`,
            outBuf,
          ),
        )
      } else if (action === 'ofd_convert') {
        const fmt = String(opts.target_format || 'pdf').trim().toLowerCase() === 'docx' ? 'docx' : 'pdf'
        for (const inp of resolvedInputs) {
          const srcBuf = fs.readFileSync(inp.fullPath)
          if (fmt === 'pdf') {
            const pdfBuf = await convertViaOpenDocService(inp.filename, srcBuf, 'pdf')
            outputs.push(await saveToolboxBufferToWorkspace(targetDir, `${inp.stem}.pdf`, pdfBuf))
          } else {
            const extData = await callOpenGatewayJson('doc/extract', {
              filename: inp.filename,
              content_base64: srcBuf.toString('base64'),
            })
            const mdText = String(extData.markdown || '').trim()
            if (!mdText) {
              throw new LibraryPathError('该 OFD 文件未提取到可转换的文字层，建议转为可浏览 PDF 或使用扫描件 OCR', 422)
            }
            const cleanRes = await callOpenGatewayJson('doc/word/clean', {
              operation: 'gbt9704_clean',
              filename: `${inp.stem}.md`,
              content_base64: Buffer.from(mdText, 'utf8').toString('base64'),
              response_mode: 'json',
            })
            const dxBuf = Buffer.from(String(cleanRes.content_base64 || ''), 'base64')
            outputs.push(await saveToolboxBufferToWorkspace(targetDir, `${inp.stem}.docx`, dxBuf))
          }
        }
      } else if (action === 'pdf_tables_to_xlsx') {
        for (const inp of resolvedInputs) {
          const extData = await callOpenGatewayJson('doc/extract', {
            filename: inp.filename,
            content_base64: fs.readFileSync(inp.fullPath).toString('base64'),
          })
          const tables = Array.isArray(extData.tables) ? extData.tables : []
          if (!tables.length) {
            throw new LibraryPathError(`未在《${inp.filename}》中检测到可抽取的结构化表格`, 422)
          }
          const tmpXlsx = path.join(os.tmpdir(), `dsh-tbl-${Date.now()}-${Math.random().toString(36).slice(2)}.xlsx`)
          try {
            buildXlsxFromTablesJson(tables, tmpXlsx)
            const xlsxBuf = fs.readFileSync(tmpXlsx)
            outputs.push(
              await saveToolboxBufferToWorkspace(targetDir, `${inp.stem}-提取表格.xlsx`, xlsxBuf),
            )
          } finally {
            try {
              if (fs.existsSync(tmpXlsx)) fs.unlinkSync(tmpXlsx)
            } catch {}
          }
        }
      } else if (action === 'ocr_to_docx') {
        const openBase = String(process.env.DSH_OPEN_API_URL || `${PLATFORM}/api/open/v1`).replace(/\/+$/, '')
        const ocrHeaders = {}
        if (!openBase.includes('127.0.0.1:18935') && TOKEN) {
          ocrHeaders.authorization = `token ${TOKEN}`
        }
        const runSingleImageOcr = async (imgName, imgBuf) => {
          const fd = new FormData()
          fd.append('file', new Blob([imgBuf]), imgName)
          const r = await fetch(`${openBase}/vision/ocr`, {
            method: 'POST',
            headers: ocrHeaders,
            body: fd,
            signal: AbortSignal.timeout(90_000),
          })
          const d = await r.json().catch(() => ({}))
          if (!r.ok || d.ok === false) {
            throw new LibraryPathError(
              d.error || '视觉 OCR 服务尚未在「运营管理台 → 服务与模型」配置或调用失败',
              r.status >= 400 ? r.status : 503,
            )
          }
          return String(d.markdown || d.text || '').trim()
        }

        const MAX_OCR_PAGES = 20
        const ocrWarnings = []
        for (const inp of resolvedInputs) {
          const srcBuf = fs.readFileSync(inp.fullPath)
          const pageTexts = []
          let totalPages = 1
          let processedPages = 1
          if (['.png', '.jpg', '.jpeg', '.webp', '.bmp'].includes(inp.ext)) {
            pageTexts.push(await runSingleImageOcr(inp.filename, srcBuf))
          } else if (inp.ext === '.pdf' || inp.ext === '.ofd') {
            const pageData = await convertPngPagesViaOpenDocService(inp.filename, srcBuf, 160)
            const allPages = Array.isArray(pageData.pages) ? pageData.pages : []
            totalPages = Number(pageData.total_pages || pageData.page_count || allPages.length || 0)
            const pages = allPages.slice(0, MAX_OCR_PAGES)
            processedPages = pages.length
            if (totalPages > processedPages) {
              ocrWarnings.push(
                `《${inp.filename}》共 ${totalPages} 页，单次扫描 OCR 仅识别前 ${processedPages} 页，剩余页请先拆分后分批识别。`,
              )
            }
            for (const pg of pages) {
              const pgBuf = Buffer.from(String(pg.content_base64 || ''), 'base64')
              pageTexts.push(await runSingleImageOcr(`page-${pg.page}.png`, pgBuf))
            }
          } else {
            throw new LibraryPathError('扫描 OCR 仅支持 PDF / OFD 或常见图片（PNG/JPG/WEBP）', 400)
          }
          const tmpDocx = path.join(os.tmpdir(), `dsh-ocr-${Date.now()}-${Math.random().toString(36).slice(2)}.docx`)
          try {
            buildDocxFromMarkdownPages(inp.stem, pageTexts, tmpDocx)
            const dxBuf = fs.readFileSync(tmpDocx)
            const savedOut = await saveToolboxBufferToWorkspace(targetDir, `${inp.stem}-OCR识别.docx`, dxBuf)
            outputs.push({ ...savedOut, totalPages, processedPages })
          } finally {
            try {
              if (fs.existsSync(tmpDocx)) fs.unlinkSync(tmpDocx)
            } catch {}
          }
        }
        invalidateQuotaCache()
        scheduleIndexSync(800)
        return jsonResp({ ok: true, action, outputs, warnings: ocrWarnings })
      } else {
        throw new LibraryPathError(`未知的文档处理工具动作：${action}`, 400)
      }

      invalidateQuotaCache()
      scheduleIndexSync(800)
      return jsonResp({ ok: true, action, outputs })
    })

    // -----------------------------------------------------------------------
    // 独立「会议纪要」一级工作台接口（存储于 /home/dsh/工作空间/会议纪要/，同源接入 7 天 .trash/）
    // -----------------------------------------------------------------------
    const MEETING_META_FILENAME = '.meeting.json'

    const fmtSecText = (rawSec) => {
      const n = Math.max(0, Math.floor(Number(rawSec) || 0))
      const mm = String(Math.floor(n / 60)).padStart(2, '0')
      const ss = String(n % 60).padStart(2, '0')
      return `${mm}:${ss}`
    }

    const buildTranscriptMarkdownFromMeta = (meta) => {
      const title = String(meta?.title || '未命名会议').trim()
      const segs = Array.isArray(meta?.rawSegments) ? meta.rawSegments : []
      const spMap = meta?.speakerMap && typeof meta.speakerMap === 'object' ? meta.speakerMap : {}
      const lines = [`# ${title}（会议声纹分离转写实录）`, '']
      if (segs.length > 0) {
        for (const seg of segs) {
          const orig = String(seg?.speaker || '发言人 1').trim()
          const speaker = String(spMap[orig] || '').trim() || orig
          const text = String(seg?.text || '').trim()
          if (!text) continue
          lines.push(`- **[${fmtSecText(seg?.start)} - ${fmtSecText(seg?.end)}] ${speaker}**：${text}`)
        }
      } else if (String(meta?.rawFullText || '').trim()) {
        let full = String(meta.rawFullText).trim()
        for (const [orig, mapped] of Object.entries(spMap)) {
          const mClean = String(mapped || '').trim()
          if (orig && mClean && orig !== mClean) {
            full = full.split(orig).join(mClean)
          }
        }
        lines.push(full)
      } else {
        return ''
      }
      return `${lines.join('\n')}\n`
    }

    const scanSingleMeetingFolder = (wsRoot, folderFull, folderRel) => {
      const metaPath = path.join(folderFull, MEETING_META_FILENAME)
      let meta = loadJsonFile(metaPath, null)
      let childEntries = []
      try {
        childEntries = fs.readdirSync(folderFull, { withFileTypes: true })
      } catch {
        return null
      }
      let detectedAudioRel = ''
      let detectedAudioName = ''
      let detectedDocxRel = ''
      let detectedXlsxRel = ''
      let detectedMdRel = ''
      let latestMtime = 0
      for (const ent of childEntries) {
        if (!ent.isFile() || ent.name.startsWith('.') || ent.name.startsWith('~$')) continue
        const cFull = path.join(folderFull, ent.name)
        let st = null
        try {
          st = fs.statSync(cFull)
          if (st.mtimeMs > latestMtime) latestMtime = st.mtimeMs
        } catch {}
        const ext = path.extname(ent.name).toLowerCase()
        const cRel = `${folderRel}/${ent.name}`
        if (!detectedAudioRel && AUDIO_EXTS.has(ext)) {
          detectedAudioRel = cRel
          detectedAudioName = ent.name
        } else if (!detectedDocxRel && ext === '.docx') {
          detectedDocxRel = cRel
        } else if (!detectedXlsxRel && ext === '.xlsx') {
          detectedXlsxRel = cRel
        } else if (!detectedMdRel && ext === '.md') {
          detectedMdRel = cRel
        }
      }

      const folderName = path.posix.basename(folderRel)
      if (!meta || typeof meta !== 'object') {
        let recoveredText = ''
        if (detectedMdRel) {
          try {
            const { fullPath: mdFull } = resolveSafeWorkspacePath(wsRoot, detectedMdRel)
            recoveredText = fs.readFileSync(mdFull, 'utf-8').slice(0, 120_000)
          } catch {}
        }
        const dirStat = fs.statSync(folderFull)
        const nowIso = new Date(latestMtime || dirStat.mtimeMs || Date.now()).toISOString()
        meta = {
          id: `mtg_${crypto.createHash('sha1').update(folderRel).digest('hex').slice(0, 12)}`,
          title: folderName,
          folderRelPath: folderRel,
          createdAt: nowIso,
          updatedAt: nowIso,
          audioRelPath: detectedAudioRel,
          audioFilename: detectedAudioName,
          durationSec: 0,
          rawSegments: [],
          rawFullText: recoveredText,
          speakerMap: {},
          templateId: 'gbt9704',
          summaryData: null,
          docxRelPath: detectedDocxRel,
          xlsxRelPath: detectedXlsxRel,
        }
      } else {
        meta.folderRelPath = folderRel
        if (!meta.title) meta.title = folderName
        if (meta.audioRelPath) {
          try {
            const { fullPath: af } = resolveSafeWorkspacePath(wsRoot, meta.audioRelPath)
            if (!fs.existsSync(af)) meta.audioRelPath = detectedAudioRel
          } catch {
            meta.audioRelPath = detectedAudioRel
          }
        } else if (detectedAudioRel) {
          meta.audioRelPath = detectedAudioRel
          meta.audioFilename = meta.audioFilename || detectedAudioName
        }
        if (meta.docxRelPath) {
          try {
            const { fullPath: df } = resolveSafeWorkspacePath(wsRoot, meta.docxRelPath)
            if (!fs.existsSync(df)) meta.docxRelPath = detectedDocxRel
          } catch {
            meta.docxRelPath = detectedDocxRel
          }
        } else if (detectedDocxRel) {
          meta.docxRelPath = detectedDocxRel
        }
        if (meta.xlsxRelPath) {
          try {
            const { fullPath: xf } = resolveSafeWorkspacePath(wsRoot, meta.xlsxRelPath)
            if (!fs.existsSync(xf)) meta.xlsxRelPath = detectedXlsxRel
          } catch {
            meta.xlsxRelPath = detectedXlsxRel
          }
        } else if (detectedXlsxRel) {
          meta.xlsxRelPath = detectedXlsxRel
        }
      }
      return meta
    }

    const listWorkspaceMeetings = (wsRoot = WS_ROOT) => {
      const { fullPath: baseFull, relPath: baseRel } = resolveSafeWorkspacePath(
        wsRoot,
        MEETINGS_WORKBENCH_FOLDER,
      )
      if (!fs.existsSync(baseFull)) return []
      let entries = []
      try {
        entries = fs.readdirSync(baseFull, { withFileTypes: true })
      } catch {
        return []
      }
      const items = []
      const referencedAudios = new Set()
      for (const ent of entries) {
        if (ent.name.startsWith('.') || ent.name.startsWith('~$') || ent.isSymbolicLink()) continue
        if (ent.isDirectory()) {
          const fFull = path.join(baseFull, ent.name)
          const fRel = `${baseRel}/${ent.name}`
          const meta = scanSingleMeetingFolder(wsRoot, fFull, fRel)
          if (meta) {
            if (meta.audioRelPath) referencedAudios.add(meta.audioRelPath)
            items.push(meta)
          }
        }
      }
      for (const ent of entries) {
        if (!ent.isFile() || ent.name.startsWith('.') || ent.name.startsWith('~$')) continue
        const ext = path.extname(ent.name).toLowerCase()
        if (!AUDIO_EXTS.has(ext)) continue
        const audioRel = `${baseRel}/${ent.name}`
        if (referencedAudios.has(audioRel)) continue
        let st = null
        try {
          st = fs.statSync(path.join(baseFull, ent.name))
        } catch {
          continue
        }
        const tsIso = new Date(st.mtimeMs).toISOString()
        const stem = path.basename(ent.name, ext)
        items.push({
          id: `mtg_loose_${crypto.createHash('sha1').update(audioRel).digest('hex').slice(0, 10)}`,
          title: stem,
          folderRelPath: '',
          createdAt: tsIso,
          updatedAt: tsIso,
          audioRelPath: audioRel,
          audioFilename: ent.name,
          durationSec: 0,
          rawSegments: [],
          rawFullText: '',
          speakerMap: {},
          templateId: 'gbt9704',
          summaryData: null,
          docxRelPath: '',
          xlsxRelPath: '',
        })
      }
      items.sort((a, b) => String(b.updatedAt || '').localeCompare(String(a.updatedAt || '')))
      return items
    }

    reg('/api/dsh-web-library/meetings', ['GET'], async () => {
      const meetings = listWorkspaceMeetings(WS_ROOT)
      return jsonResp({ ok: true, meetings })
    })

    reg('/api/dsh-web-library/meetings/save', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const { fullPath: baseFull, relPath: baseRel } = resolveSafeWorkspacePath(
        WS_ROOT,
        MEETINGS_WORKBENCH_FOLDER,
      )
      fs.mkdirSync(baseFull, { recursive: true })

      const rawTitle = String(body.title || '').trim() || `会议纪要_${formatRecordingTimestamp().slice(0, 8)}`
      const safeFolderStem = sanitizeSegmentName(rawTitle, { allowDotExt: false }) || '会议纪要'
      let folderRel = String(body.folderRelPath || '').trim()
      let folderFull = ''
      let existingMeta = null

      if (folderRel) {
        const resolved = resolveSafeWorkspacePath(WS_ROOT, folderRel)
        if (fs.existsSync(resolved.fullPath) && fs.statSync(resolved.fullPath).isDirectory()) {
          folderFull = resolved.fullPath
          folderRel = resolved.relPath
          existingMeta = loadJsonFile(path.join(folderFull, MEETING_META_FILENAME), null)
        } else {
          folderRel = ''
        }
      }

      if (!folderFull) {
        let candidateName = safeFolderStem
        let suffix = 2
        while (fs.existsSync(path.join(baseFull, candidateName))) {
          candidateName = `${safeFolderStem}_${suffix}`
          suffix += 1
        }
        folderFull = path.join(baseFull, candidateName)
        fs.mkdirSync(folderFull, { recursive: true })
        folderRel = `${baseRel}/${candidateName}`
      } else if (body.renameFolder === true) {
        const curLeaf = path.posix.basename(folderRel)
        if (safeFolderStem && safeFolderStem !== curLeaf) {
          let candidateName = safeFolderStem
          let suffix = 2
          while (
            candidateName !== curLeaf &&
            fs.existsSync(path.join(baseFull, candidateName))
          ) {
            candidateName = `${safeFolderStem}_${suffix}`
            suffix += 1
          }
          if (candidateName !== curLeaf) {
            const newFull = path.join(baseFull, candidateName)
            const oldRelPrefix = `${folderRel}/`
            const newFolderRel = `${baseRel}/${candidateName}`
            moveFileAcrossDevices(folderFull, newFull)
            folderFull = newFull
            folderRel = newFolderRel
            const remapRel = (p) =>
              typeof p === 'string' && p.startsWith(oldRelPrefix)
                ? `${newFolderRel}/${p.slice(oldRelPrefix.length)}`
                : p
            if (existingMeta) {
              existingMeta.audioRelPath = remapRel(existingMeta.audioRelPath)
              existingMeta.docxRelPath = remapRel(existingMeta.docxRelPath)
              existingMeta.xlsxRelPath = remapRel(existingMeta.xlsxRelPath)
            }
            if (typeof body.audioRelPath === 'string') body.audioRelPath = remapRel(body.audioRelPath)
          }
        }
      }

      // 若关联的是散落在根目录的录音原件，自动归入当前会议专属子文件夹
      let audioRelPath = String(
        body.audioRelPath !== undefined ? body.audioRelPath : existingMeta?.audioRelPath || '',
      ).trim()
      let audioFilename = String(
        body.audioFilename !== undefined ? body.audioFilename : existingMeta?.audioFilename || '',
      ).trim()
      if (audioRelPath && !audioRelPath.startsWith(`${folderRel}/`)) {
        try {
          const { fullPath: srcAudioFull } = resolveSafeWorkspacePath(WS_ROOT, audioRelPath)
          if (fs.existsSync(srcAudioFull) && fs.statSync(srcAudioFull).isFile()) {
            const leaf = path.basename(srcAudioFull)
            const alloc = allocateNonConflictingPath(folderFull, leaf)
            moveFileAcrossDevices(srcAudioFull, alloc.fullPath)
            audioRelPath = `${folderRel}/${alloc.filename}`
            audioFilename = alloc.filename
          }
        } catch {}
      }

      const nowIso = new Date().toISOString()
      const nextMeta = {
        id: String(existingMeta?.id || body.id || `mtg_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`),
        title: rawTitle,
        folderRelPath: folderRel,
        createdAt: existingMeta?.createdAt || nowIso,
        updatedAt: nowIso,
        audioRelPath,
        audioFilename: audioFilename || (audioRelPath ? path.posix.basename(audioRelPath) : ''),
        durationSec: Number(body.durationSec !== undefined ? body.durationSec : existingMeta?.durationSec || 0),
        rawSegments: Array.isArray(body.rawSegments)
          ? body.rawSegments
          : Array.isArray(existingMeta?.rawSegments)
            ? existingMeta.rawSegments
            : [],
        rawFullText:
          body.rawFullText !== undefined
            ? String(body.rawFullText || '')
            : String(existingMeta?.rawFullText || ''),
        speakerMap:
          body.speakerMap && typeof body.speakerMap === 'object'
            ? body.speakerMap
            : existingMeta?.speakerMap || {},
        templateId: String(body.templateId || existingMeta?.templateId || 'gbt9704'),
        summaryData:
          body.summaryData !== undefined ? body.summaryData : existingMeta?.summaryData || null,
        docxRelPath: String(
          body.docxRelPath !== undefined ? body.docxRelPath : existingMeta?.docxRelPath || '',
        ),
        xlsxRelPath: String(
          body.xlsxRelPath !== undefined ? body.xlsxRelPath : existingMeta?.xlsxRelPath || '',
        ),
      }

      saveJsonFileAtomic(path.join(folderFull, MEETING_META_FILENAME), nextMeta)

      const mdContent = buildTranscriptMarkdownFromMeta(nextMeta)
      if (mdContent) {
        fs.writeFileSync(path.join(folderFull, '转写对话实录.md'), mdContent, 'utf-8')
      }

      invalidateQuotaCache()
      scheduleIndexSync(800)
      return jsonResp({ ok: true, meeting: nextMeta })
    })

    reg('/api/dsh-web-library/meetings/delete', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRel = String(body.folderRelPath || body.audioRelPath || '').trim()
      if (!targetRel) throw new LibraryPathError('请指定要移入回收站的会议记录', 400)
      const trashed = moveToTrash(WS_ROOT, targetRel)
      invalidateQuotaCache()
      scheduleIndexSync(600)
      return jsonResp({ ok: true, ...trashed })
    })

    reg('/api/dsh-web-library/meetings/synthesize', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const transcript = String(body.transcript || '').trim()
      if (!transcript) {
        throw new LibraryPathError('请先执行多人声纹分离转写或录入会议发言内容', 400)
      }
      const title = String(body.title || '会议纪要').trim()
      const templateId = String(body.templateId || 'gbt9704').trim()
      const participants = Array.isArray(body.participants) ? body.participants.filter(Boolean) : []

      const templateHintMap = {
        gbt9704:
          '国网标准行政/专题会议纪要（重点提炼正式议题讨论共识、明确领导部署要求与责任分工）',
        weekly_actions:
          '部门例会与行动待办清单（重点梳理各岗位工作进展、跨部门卡点与精确到责任人和时限的待办项）',
        tech_review:
          '项目/方案技术评审纪要（重点提炼评审背景、专家组核心意见、风险整改要求与最终评审结论）',
      }
      const tplDesc = templateHintMap[templateId] || templateHintMap.gbt9704
      const todayStr = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Shanghai',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
      }).format(new Date())

      const sysPrompt = [
        '你是企业级办公会议纪要结构化提炼引擎。请严格依据用户提供的真实会议转写实录，提炼结构化 JSON，严禁编造实录中不存在的事实。',
        `当前纪要模板风格：${tplDesc}。`,
        '只允许输出合法 JSON 对象（不要包含 ```json 代码块围栏），字段结构必须严格如下：',
        JSON.stringify({
          meeting_date: todayStr,
          host: '主持人姓名（未提及时留空）',
          attendees: '参会人员顿号分隔字符串',
          overview: '120字以内的会议背景与核心结论总述',
          topics: [
            {
              title: '议题名称',
              discussion: '各方讨论重点与关键事实纪要',
              conclusion: '议定结论或评审意见',
            },
          ],
          action_items: [
            {
              task: '具体行动待办事项',
              owner: '责任人姓名',
              dept: '归口部门（未提及时留空）',
              deadline: '完成时限（如本周五/月底/待定）',
              quote: '对应发言原话简短摘录',
            },
          ],
        }),
      ].join('\n')

      const userPrompt = [
        `会议主题：${title}`,
        participants.length ? `已识别参会人：${participants.join('、')}` : '',
        '会议转写实录如下：',
        transcript.slice(0, 24_000),
      ]
        .filter(Boolean)
        .join('\n\n')

      const llmRes = await callOpenGatewayJson(
        'llm/chat/completions',
        {
          model: 'dsh-fast',
          temperature: 0.2,
          messages: [
            { role: 'system', content: sysPrompt },
            { role: 'user', content: userPrompt },
          ],
        },
        120_000,
      )

      const rawContent = String(
        llmRes?.choices?.[0]?.message?.content || '',
      ).trim()
      if (!rawContent) {
        throw new LibraryPathError('模型返回内容为空，请重试或直接在右侧表格手工录入', 502)
      }
      const cleanedJson = rawContent
        .replace(/^```(?:json)?\s*/i, '')
        .replace(/\s*```$/i, '')
        .trim()
      let parsed = null
      try {
        parsed = JSON.parse(cleanedJson)
      } catch {
        const firstBrace = cleanedJson.indexOf('{')
        const lastBrace = cleanedJson.lastIndexOf('}')
        if (firstBrace >= 0 && lastBrace > firstBrace) {
          try {
            parsed = JSON.parse(cleanedJson.slice(firstBrace, lastBrace + 1))
          } catch {}
        }
      }
      if (!parsed || typeof parsed !== 'object') {
        throw new LibraryPathError('模型未返回有效结构化纪要数据，请重试', 502)
      }
      const summaryData = {
        meeting_date: String(parsed.meeting_date || todayStr).trim(),
        host: String(parsed.host || '').trim(),
        attendees: Array.isArray(parsed.attendees)
          ? parsed.attendees.join('、')
          : String(parsed.attendees || participants.join('、')).trim(),
        overview: String(parsed.overview || '').trim(),
        topics: Array.isArray(parsed.topics)
          ? parsed.topics.map((t) => ({
              title: String(t?.title || '').trim(),
              discussion: String(t?.discussion || '').trim(),
              conclusion: String(t?.conclusion || '').trim(),
            }))
          : [],
        action_items: Array.isArray(parsed.action_items)
          ? parsed.action_items.map((a) => ({
              task: String(a?.task || '').trim(),
              owner: String(a?.owner || '').trim(),
              dept: String(a?.dept || '').trim(),
              deadline: String(a?.deadline || '').trim(),
              quote: String(a?.quote || '').trim(),
            }))
          : [],
      }
      return jsonResp({ ok: true, summaryData })
    })

    reg('/api/dsh-web-library/meetings/export', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const rawTitle = String(body.title || '会议纪要').trim()
      const safeStem = sanitizeSegmentName(rawTitle, { allowDotExt: false }) || '会议纪要'
      const templateId = String(body.templateId || 'gbt9704').trim()
      const exportFormat = String(body.exportFormat || 'both').trim() // 'docx' | 'xlsx' | 'both'
      const summaryData = body.summaryData && typeof body.summaryData === 'object' ? body.summaryData : {}

      let folderRel = String(body.folderRelPath || '').trim()
      let folderFull = ''
      if (folderRel) {
        const resolved = resolveSafeWorkspacePath(WS_ROOT, folderRel)
        fs.mkdirSync(resolved.fullPath, { recursive: true })
        folderFull = resolved.fullPath
        folderRel = resolved.relPath
      } else {
        const { fullPath: baseFull, relPath: baseRel } = resolveSafeWorkspacePath(
          WS_ROOT,
          MEETINGS_WORKBENCH_FOLDER,
        )
        fs.mkdirSync(baseFull, { recursive: true })
        folderFull = path.join(baseFull, safeStem)
        fs.mkdirSync(folderFull, { recursive: true })
        folderRel = `${baseRel}/${safeStem}`
      }

      const pyScript = [
        'import json, re, sys',
        'payload = json.loads(sys.stdin.read())',
        'tpl = payload.get("templateId") or "gbt9704"',
        'def _xml_safe(v): return re.sub(r"[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f]", "", str(v or ""))',
        'title = _xml_safe(payload.get("title") or "会议纪要")',
        'sd = payload.get("summaryData") or {}',
        'docx_out = payload.get("docxPath")',
        'xlsx_out = payload.get("xlsxPath")',
        'def cn_num(n):',
        '    d = ["","一","二","三","四","五","六","七","八","九"]',
        '    if n <= 10: return "十" if n == 10 else d[n]',
        '    if n < 20: return "十" + d[n - 10]',
        '    if n < 100: return d[n // 10] + "十" + (d[n % 10] if n % 10 else "")',
        '    return str(n)',
        'if docx_out:',
        '    import docx',
        '    from docx.shared import Mm, Pt, RGBColor',
        '    from docx.enum.table import WD_TABLE_ALIGNMENT',
        '    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING',
        '    from docx.oxml import OxmlElement',
        '    from docx.oxml.ns import qn',
        '    def _el(tag, **kw):',
        '        e = OxmlElement("w:" + tag)',
        '        for k, v in kw.items(): e.set(qn("w:" + k), str(v))',
        '        return e',
        '    def cjk(run, fn, pt, bold=False, color=(0,0,0)):',
        '        run.font.name = fn',
        '        run.font.size = Pt(pt)',
        '        run.font.bold = bold',
        '        run.font.italic = False',
        '        run.font.color.rgb = RGBColor(*color)',
        '        rpr = run._element.get_or_add_rPr()',
        '        rf = rpr.get_or_add_rFonts()',
        '        for th in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"): rf.attrib.pop(qn("w:" + th), None)',
        '        for k in ("ascii", "hAnsi", "eastAsia", "cs"): rf.set(qn("w:" + k), fn)',
        '        rf.set(qn("w:hint"), "eastAsia")',
        '        hp = str(int(round(pt * 2)))',
        '        for stag in ("sz", "szCs"):',
        '            se = rpr.find(qn("w:" + stag))',
        '            if se is None: se = _el(stag); rpr.append(se)',
        '            se.set(qn("w:val"), hp)',
        '    def gbt_p(p, indent=2, align="justify", line=29, single=False):',
        '        pf = p.paragraph_format',
        '        pf.space_before = pf.space_after = Pt(0)',
        '        pf.widow_control = False',
        '        if single: pf.line_spacing_rule = WD_LINE_SPACING.SINGLE',
        '        else:',
        '            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY',
        '            pf.line_spacing = Pt(line)',
        '        pf.first_line_indent = Pt(16 * indent) if indent else Pt(0)',
        '        p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}[align]',
        '        ppr = p._p.get_or_add_pPr()',
        '        ind = ppr.find(qn("w:ind")) or _el("ind")',
        '        if ind.getparent() is None: ppr.append(ind)',
        '        ind.set(qn("w:firstLineChars"), str(int(round(indent * 100))))',
        '        ind.set(qn("w:firstLine"), str(int(round(16 * indent * 20))))',
        '        if ppr.find(qn("w:snapToGrid")) is None: ppr.append(_el("snapToGrid", val="0"))',
        '    d = docx.Document()',
        '    if d.settings.element.find(qn("w:updateFields")) is None: d.settings.element.append(_el("updateFields", val="true"))',
        '    d.settings.odd_and_even_pages_header_footer = True',
        '    for s in d.sections:',
        '        s.page_width, s.page_height = Mm(210), Mm(297)',
        '        s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = Mm(37), Mm(35), Mm(28), Mm(26)',
        '        s.header_distance, s.footer_distance = Mm(15), Mm(25)',
        '        old_grid = s._sectPr.find(qn("w:docGrid"))',
        '        if old_grid is not None: s._sectPr.remove(old_grid)',
        '        s._sectPr.append(_el("docGrid", type="linesAndChars", linePitch="579", charSpace="-1025"))',
        '        for ftr, al in ((s.footer, "right"), (s.even_page_footer, "left")):',
        '            fp = ftr.paragraphs[0]',
        '            gbt_p(fp, 0, al, 18)',
        '            fp.paragraph_format.left_indent = Pt(14 if al == "left" else 0)',
        '            fp.paragraph_format.right_indent = Pt(14 if al == "right" else 0)',
        '            for piece in ("— ", None, " —"):',
        '                rr = fp.add_run()',
        '                cjk(rr, "宋体", 14)',
        '                if piece is not None: rr.text = piece',
        '                else:',
        '                    rr._r.append(_el("fldChar", fldCharType="begin"))',
        '                    ins = _el("instrText"); ins.set(qn("xml:space"), "preserve"); ins.text = " PAGE "; rr._r.append(ins)',
        '                    rr._r.append(_el("fldChar", fldCharType="separate")); rr._r.append(_el("fldChar", fldCharType="end"))',
        '    p_hdr = d.add_paragraph()',
        '    gbt_p(p_hdr, 0, "center", 28)',
        '    p_hdr.paragraph_format.keep_with_next = True',
        '    hdr_suffix = "技术评审会议纪要" if tpl == "tech_review" else ("例会行动纪要" if tpl == "weekly_actions" else "会议纪要")',
        '    full_t = title if title.endswith("纪要") else f"{title}{hdr_suffix}"',
        '    cjk(p_hdr.add_run(full_t), "方正小标宋_GBK", 22, False)',
        '    p_gap = d.add_paragraph(); gbt_p(p_gap, 2, "justify", 29); cjk(p_gap.add_run(""), "方正仿宋_GBK", 16)',
        '    meta_lines = []',
        '    if sd.get("meeting_date"): meta_lines.append(f"会议时间：{_xml_safe(sd[\'meeting_date\'])}")',
        '    if sd.get("host"): meta_lines.append(f"主 持 人：{_xml_safe(sd[\'host\'])}")',
        '    if sd.get("attendees"): meta_lines.append(f"参会人员：{_xml_safe(sd[\'attendees\'])}")',
        '    for ml in meta_lines:',
        '        pm = d.add_paragraph()',
        '        gbt_p(pm, 2, "justify", 29)',
        '        cjk(pm.add_run(ml), "方正楷体_GBK", 16)',
        '    if sd.get("overview"):',
        '        po = d.add_paragraph()',
        '        gbt_p(po, 2, "justify", 29)',
        '        cjk(po.add_run(_xml_safe(sd["overview"])), "方正仿宋_GBK", 16)',
        '    topics = [t for t in (sd.get("topics") or []) if (t.get("title") or t.get("discussion") or t.get("conclusion"))]',
        '    sec_idx = 0',
        '    for idx, tp in enumerate(topics):',
        '        sec_idx += 1',
        '        num = cn_num(sec_idx)',
        '        ph = d.add_paragraph()',
        '        gbt_p(ph, 2, "justify", 29)',
        '        ph.paragraph_format.keep_with_next = True',
        '        cjk(ph.add_run(f"{num}、{_xml_safe(tp.get(\'title\') or f\'议题{idx+1}\')}"), "方正黑体_GBK", 16)',
        '        if tp.get("discussion"):',
        '            pd = d.add_paragraph()',
        '            gbt_p(pd, 2, "justify", 29)',
        '            lbl = "评审讨论：" if tpl == "tech_review" else "进展与讨论："',
        '            if tpl != "gbt9704": cjk(pd.add_run(lbl), "方正楷体_GBK", 16)',
        '            cjk(pd.add_run(_xml_safe(tp["discussion"])), "方正仿宋_GBK", 16)',
        '        if tp.get("conclusion"):',
        '            pc = d.add_paragraph()',
        '            gbt_p(pc, 2, "justify", 29)',
        '            clbl = "评审结论：" if tpl == "tech_review" else "议定结论："',
        '            cjk(pc.add_run(clbl), "方正楷体_GBK", 16)',
        '            cjk(pc.add_run(_xml_safe(tp["conclusion"])), "方正仿宋_GBK", 16)',
        '    actions = [a for a in (sd.get("action_items") or []) if a.get("task")]',
        '    if actions:',
        '        sec_idx += 1',
        '        num = cn_num(sec_idx)',
        '        pa_h = d.add_paragraph()',
        '        gbt_p(pa_h, 2, "justify", 29)',
        '        pa_h.paragraph_format.keep_with_next = True',
        '        cjk(pa_h.add_run(f"{num}、{\'整改与行动责任清单\' if tpl == \'tech_review\' else \'行动待办与责任分工\'}"), "方正黑体_GBK", 16)',
        '        p_cap = d.add_paragraph()',
        '        gbt_p(p_cap, 0, "center", 29)',
        '        p_cap.paragraph_format.keep_with_next = True',
        '        cjk(p_cap.add_run("表1 会议行动待办与责任分工表"), "方正仿宋_GBK", 16)',
        '        tbl = d.add_table(rows=len(actions) + 1, cols=5)',
        '        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER',
        '        tbl.autofit = False',
        '        col_mm = [14, 64, 24, 30, 24]',
        '        tblpr = tbl._tbl.tblPr',
        '        if tblpr is None: tblpr = _el("tblPr"); tbl._tbl.insert(0, tblpr)',
        '        for tg in ("tblW", "tblLayout", "tblCellMar"):',
        '            old = tblpr.find(qn("w:" + tg))',
        '            if old is not None: tblpr.remove(old)',
        '        tblpr.append(_el("tblW", w=str(int(round(sum(col_mm) * 1440 / 25.4))), type="dxa"))',
        '        tblpr.append(_el("tblLayout", type="fixed"))',
        '        tmar = _el("tblCellMar")',
        '        for sk, sv in (("top","0"),("left","108"),("bottom","0"),("right","108")): tmar.append(_el(sk, w=sv, type="dxa"))',
        '        tblpr.append(tmar)',
        '        for ci, wmm in enumerate(col_mm): tbl.columns[ci].width = Mm(wmm)',
        '        hdrs = ["序号", "待办事项", "责任人", "归口部门", "完成时限"]',
        '        for ri in range(len(actions) + 1):',
        '            trpr = tbl.rows[ri]._tr.get_or_add_trPr()',
        '            trpr.append(_el("cantSplit"))',
        '            if ri == 0: trpr.append(_el("tblHeader"))',
        '            vals = hdrs if ri == 0 else [str(ri), _xml_safe(actions[ri-1].get("task") or ""), _xml_safe(actions[ri-1].get("owner") or "待定"), _xml_safe(actions[ri-1].get("dept") or "-"), _xml_safe(actions[ri-1].get("deadline") or "待定")]',
        '            for ci, vv in enumerate(vals):',
        '                cell = tbl.cell(ri, ci)',
        '                cell.width = Mm(col_mm[ci])',
        '                tcpr = cell._tc.get_or_add_tcPr()',
        '                bdr = _el("tcBorders")',
        '                for sd_k in ("top", "left", "bottom", "right"): bdr.append(_el(sd_k, val="single", sz="4", space="0", color="000000"))',
        '                tcpr.append(bdr)',
        '                if ri == 0: tcpr.append(_el("shd", val="clear", color="auto", fill="D7D7D7"))',
        '                cp = cell.paragraphs[0]',
        '                gbt_p(cp, 0, "center" if (ri == 0 or ci in (0, 2, 4)) else "left", single=True)',
        '                cp.paragraph_format.keep_with_next = (ri == 0)',
        '                cjk(cp.add_run(vv), "方正仿宋_GBK", 14, bold=(ri == 0))',
        '    if tpl == "tech_review":',
        '        ps = d.add_paragraph()',
        '        gbt_p(ps, 0, "right", 29)',
        '        cjk(ps.add_run("专家组组长签字：__________________        日期：__________________"), "方正仿宋_GBK", 16)',
        '    d.save(docx_out)',
        'if xlsx_out:',
        '    import openpyxl',
        '    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side',
        '    from openpyxl.utils import get_column_letter',
        '    wb = openpyxl.Workbook()',
        '    ws = wb.active',
        '    ws.title = "会议行动待办台账"',
        '    headers = ["序号", "待办事项", "责任人", "归口部门", "计划完成时间", "来源发言摘录", "当前状态"]',
        '    ws.append(headers)',
        '    ws.freeze_panes = "A2"',
        '    hfill = PatternFill("solid", fgColor="1E6F5C")',
        '    hfont = Font(name="Microsoft YaHei", size=11, bold=True, color="FFFFFF")',
        '    bfont = Font(name="Microsoft YaHei", size=10.5, color="1F2937")',
        '    thin = Side(border_style="thin", color="D1D5DB")',
        '    bdr = Border(left=thin, right=thin, top=thin, bottom=thin)',
        '    for ci in range(1, len(headers) + 1):',
        '        c = ws.cell(row=1, column=ci)',
        '        c.fill, c.font, c.border = hfill, hfont, bdr',
        '        c.alignment = Alignment(horizontal="center", vertical="center")',
        '    actions = [a for a in (sd.get("action_items") or []) if a.get("task")]',
        '    for idx, act in enumerate(actions, start=1):',
        '        row_vals = [idx, str(act.get("task") or ""), str(act.get("owner") or "待定"), str(act.get("dept") or ""), str(act.get("deadline") or "待定"), str(act.get("quote") or ""), "待推进"]',
        '        ws.append(row_vals)',
        '        for ci in range(1, len(headers) + 1):',
        '            cell = ws.cell(row=idx + 1, column=ci)',
        '            cell.font, cell.border = bfont, bdr',
        '            cell.alignment = Alignment(horizontal="center" if ci in (1,3,5,7) else "left", vertical="center", wrap_text=True)',
        '    widths = [8, 42, 14, 18, 16, 36, 12]',
        '    for ci, w in enumerate(widths, start=1):',
        '        ws.column_dimensions[get_column_letter(ci)].width = w',
        '    wb.save(xlsx_out)',
      ].join('\n')

      const wantDocx = exportFormat === 'docx' || exportFormat === 'both'
      const wantXlsx = exportFormat === 'xlsx' || exportFormat === 'both'
      const tmpDocx = wantDocx
        ? path.join(os.tmpdir(), `dsh-mtg-${Date.now()}-${Math.random().toString(36).slice(2)}.docx`)
        : ''
      const tmpXlsx = wantXlsx
        ? path.join(os.tmpdir(), `dsh-mtg-${Date.now()}-${Math.random().toString(36).slice(2)}.xlsx`)
        : ''

      try {
        const proc = spawnSync(resolvePythonBin(), ['-c', pyScript], {
          input: JSON.stringify({
            templateId,
            title: rawTitle,
            summaryData,
            docxPath: tmpDocx,
            xlsxPath: tmpXlsx,
          }),
          encoding: 'utf-8',
          timeout: 30_000,
        })
        if (proc.status !== 0) {
          throw new LibraryPathError(
            `导出会议成品失败：${String(proc.stderr || proc.stdout || '').slice(-300)}`,
            500,
          )
        }

        let docxFile = null
        let xlsxFile = null
        const tplSuffixMap = {
          gbt9704: '会议纪要',
          weekly_actions: '例会行动纪要',
          tech_review: '技术评审纪要',
        }
        const docSuffix = tplSuffixMap[templateId] || '会议纪要'

        if (tmpDocx && fs.existsSync(tmpDocx)) {
          const buf = fs.readFileSync(tmpDocx)
          await assertWorkspaceQuotaAvailable(buf.byteLength, { wsRoot: WS_ROOT })
          const outName = `${safeStem}-${docSuffix}.docx`
          const destFull = path.join(folderFull, outName)
          fs.writeFileSync(destFull, buf)
          const st = fs.statSync(destFull)
          docxFile = {
            id: `${folderRel}/${outName}`,
            relPath: `${folderRel}/${outName}`,
            parentPath: folderRel,
            name: outName,
            title: outName,
            ext: '.docx',
            size_bytes: st.size,
            updated_at: new Date(st.mtimeMs).toISOString(),
          }
        }

        if (tmpXlsx && fs.existsSync(tmpXlsx)) {
          const buf = fs.readFileSync(tmpXlsx)
          await assertWorkspaceQuotaAvailable(buf.byteLength, { wsRoot: WS_ROOT })
          const outName = `${safeStem}-行动待办台账.xlsx`
          const destFull = path.join(folderFull, outName)
          fs.writeFileSync(destFull, buf)
          const st = fs.statSync(destFull)
          xlsxFile = {
            id: `${folderRel}/${outName}`,
            relPath: `${folderRel}/${outName}`,
            parentPath: folderRel,
            name: outName,
            title: outName,
            ext: '.xlsx',
            size_bytes: st.size,
            updated_at: new Date(st.mtimeMs).toISOString(),
          }
        }

        const metaPath = path.join(folderFull, MEETING_META_FILENAME)
        const prevMeta = loadJsonFile(metaPath, {}) || {}
        const nowIso = new Date().toISOString()
        const updatedMeta = {
          ...prevMeta,
          id: prevMeta.id || `mtg_${Date.now().toString(36)}`,
          title: rawTitle,
          folderRelPath: folderRel,
          createdAt: prevMeta.createdAt || nowIso,
          updatedAt: nowIso,
          templateId,
          summaryData,
          docxRelPath: docxFile ? docxFile.relPath : prevMeta.docxRelPath || '',
          xlsxRelPath: xlsxFile ? xlsxFile.relPath : prevMeta.xlsxRelPath || '',
        }
        saveJsonFileAtomic(metaPath, updatedMeta)

        invalidateQuotaCache()
        scheduleIndexSync(600)
        return jsonResp({
          ok: true,
          docxFile,
          xlsxFile,
          meeting: updatedMeta,
        })
      } finally {
        try {
          if (tmpDocx && fs.existsSync(tmpDocx)) fs.unlinkSync(tmpDocx)
          if (tmpXlsx && fs.existsSync(tmpXlsx)) fs.unlinkSync(tmpXlsx)
        } catch {}
      }
    })

    reg('/api/dsh-web-library/tidy', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      if (body && body.dryRun) {
        const preview = runWorkspaceTidy({ dryRun: true })
        return jsonResp({ ok: true, dryRun: true, ...preview })
      }
      const res = await runTidyAndSync()
      return jsonResp({ ok: true, dryRun: false, ...res })
    })
  }

  const wrapFsDeleteToWorkspaceTrash = (fsSvc) => {
    if (!fsSvc || typeof fsSvc.deleteFile !== 'function' || fsSvc.__dshWorkspaceTrashWrapped) return
    const origDelete = fsSvc.deleteFile.bind(fsSvc)
    fsSvc.__dshWorkspaceTrashWrapped = true
    fsSvc.deleteFile = async (targetPath, options) => {
      try {
        const rawStr = typeof targetPath === 'string' ? targetPath : String(targetPath?.path || targetPath || '')
        if (rawStr && path.isAbsolute(rawStr)) {
          const { fullPath: realWs } = resolveSafeWorkspacePath(WS_ROOT, '', { allowRoot: true })
          const absCandidate = path.resolve(rawStr)
          if (absCandidate.startsWith(`${realWs}${path.sep}`) && fs.existsSync(absCandidate)) {
            const relPosix = path.relative(realWs, absCandidate).split(path.sep).join('/')
            const parts = relPosix.split('/').filter(Boolean)
            const leaf = parts[parts.length - 1] || ''
            const isInternalDot = parts.some((seg) => seg.startsWith('.'))
            const isTempLock = isCleanableTempFile(leaf, { includeLog: false })
            if (!isInternalDot && !isTempLock) {
              const lst = fs.lstatSync(absCandidate)
              if (!lst.isSymbolicLink()) {
                moveToTrash(realWs, relPosix)
                scheduleIndexSync(800)
                return
              }
            }
          }
        }
      } catch {
        // 非工作空间用户普通文件或校验未命中时回退宿主原始删除行为
      }
      return origDelete(targetPath, options)
    }
  }

  let hasDirectFs = false
  try {
    hasDirectFs = Boolean(ctx.fs)
  } catch {
    hasDirectFs = false
  }
  if (hasDirectFs) {
    wrapFsDeleteToWorkspaceTrash(ctx.fs)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['fs'], (scope) => {
      if (scope.fs) wrapFsDeleteToWorkspaceTrash(scope.fs)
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
