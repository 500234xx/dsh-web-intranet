// dsh-web-library 宿主侧（ADR 0006 纯个人多级层级资料库）：
// 1. 直接映射个人容器单一工作空间 /home/dsh/工作空间（全路径经 path.resolve + realpath 边界与防软链接逃逸锁死，AGENTS.md/.log 等正常文件全面开放）；
// 2. 按需懒建目录、自动清理已退役 0 文件空系统目录与五源自动归整（无 YYYY-MM 日期层）：
//    - 实例启动与目录同步阶段不再预建空目录；已退役/停用的 0 文件空系统目录（及空待整理/）自动清理，含文件目录与用户手建空目录 100% 保留
//    - 点选数字员工会话产出 → 首次落盘时按需创建 <数字员工中文名称>/
//    - 默认通用助手会话产出 → 首次落盘时按需创建 通用助手/
//    - 聊天框 ＋ 上传附件同步 & 资料库根级直接上传/新建 → 首次落盘时按需创建 个人上传与笔记/
//    - 无活跃会话归属的外部脚本/历史根级裸文件 → 待整理/（每 30m + 回合空闲 15s 防抖 + 手动「一键整理」，同步清理临时锁残留）
//    - 用户手建任意多级文件夹及内部文件 → 登记于 .univer-office-cache/user-folders.json，原位保留绝不误删；
// 3. 防抖提取可检索正文并增量同步至平台 POST /api/library/personal/sync，支撑全文检索、@ 引用与 MCP 检索。
import { spawnSync } from 'node:child_process'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { Readable } from 'node:stream'

export const name = 'dsh-web-library'
export const inject = {
  connection: { required: false },
  webServer: { required: false },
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
const SEEN_EMPLOYEE_FOLDERS_FILE = path.join(DSH_HOME, 'storages', 'seen-employee-folders.json')
const RECENT_TURNS_SYM = Symbol.for('dsh.recentAgentTurns')
const ENABLED_EMPLOYEE_FOLDERS_SYM = Symbol.for('dsh.enabledEmployeeFolders')

export const PERSONAL_UPLOAD_FOLDER = '个人上传与笔记'
export const UNTIDIED_FALLBACK_FOLDER = '待整理'
export const GENERAL_ASSISTANT_FOLDER = '通用助手'

// 历史版本已退役的内置数字员工目录名（仅在严格 0 文件且非用户手建时自动清理）
export const KNOWN_RETIRED_EMPLOYEE_FOLDERS = new Set([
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
// 资料库展示与全文索引默认隐藏（底层文件仍保留在磁盘，不影响终端或 mcp-sqlite 访问）。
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
export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024
const MAX_INDEX_FILE_BYTES = 50 * 1024 * 1024
const MAX_TEXT_READ_BYTES = 5 * 1024 * 1024
const TIDY_INTERVAL_MS = 30 * 60 * 1000
const POST_TURN_TIDY_DEBOUNCE_MS = 15 * 1000
const ACTIVE_TURN_MATCH_WINDOW_MS = 5 * 60 * 1000
export const TRASH_DIR_NAME = '.trash'
export const TRASH_RETENTION_DAYS = 7
export const TRASH_RETENTION_MS = TRASH_RETENTION_DAYS * 24 * 60 * 60 * 1000
export const MEETING_RECORDINGS_SUBFOLDER = `${PERSONAL_UPLOAD_FOLDER}/会议录音`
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
} = {}) {
  const recId = sanitizeRecordingId(recordingId)
  if (!Buffer.isBuffer(chunkBuffer) || chunkBuffer.byteLength === 0) {
    throw new LibraryPathError('录音分片数据为空', 400)
  }

  const allowedRecExts = new Set(['.webm', '.mp3', '.m4a', '.wav', '.ogg'])
  const normExt = allowedRecExts.has(String(ext || '').toLowerCase())
    ? String(ext).toLowerCase()
    : '.webm'

  const { fullPath: recDirFull, relPath: recDirRel } = resolveSafeWorkspacePath(
    wsRoot,
    MEETING_RECORDINGS_SUBFOLDER,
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
      let chunkBuf = null

      if (!recordingId && ctype.includes('application/json')) {
        const body = await req.json().catch(() => ({}))
        recordingId = String(body.recordingId || '').trim()
        ext = String(body.ext || '.webm').trim()
        title = String(body.title || '').trim()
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

    const finalizeUploadedTempFile = async (rawParent, rawFilename, tmpFilePath, byteLen) => {
      const cleanupTmp = () => {
        try {
          if (tmpFilePath && fs.existsSync(tmpFilePath)) fs.unlinkSync(tmpFilePath)
        } catch {}
      }
      try {
        if (!rawFilename) {
          throw new LibraryPathError('缺少上传文件名', 400)
        }
        if (byteLen > MAX_UPLOAD_BYTES) {
          throw new LibraryPathError('单个上传文件不能超过 200 MB', 413)
        }
        const leafName = rawFilename.replace(/\\/g, '/').split('/').pop() || ''
        const safeName = sanitizeSegmentName(leafName)
        if (!safeName) {
          throw new LibraryPathError('文件名不合法或属于受保护系统文件', 400)
        }
        await assertWorkspaceQuotaAvailable(byteLen, { wsRoot: WS_ROOT })
        const effectiveParent = rawParent || PERSONAL_UPLOAD_FOLDER
        const { fullPath: parentFull, relPath: parentRel } = resolveSafeWorkspacePath(
          WS_ROOT,
          effectiveParent,
        )
        fs.mkdirSync(parentFull, { recursive: true })
        const topUploaded = parentRel.split('/')[0]
        if (topUploaded) {
          updateDismissedTopFolders(WS_ROOT, (s) => s.delete(topUploaded))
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
                  )
                  sendNodeJson(200, out)
                  return
                }

                const rawParent = String(u.searchParams.get('parentPath') || '').trim()
                const rawFilename = String(u.searchParams.get('filename') || '').trim()
                let written = 0
                let exceeded = false
                const ws = fs.createWriteStream(tmpFile)
                try {
                  for await (const chunk of req) {
                    written += chunk.length
                    if (written > MAX_UPLOAD_BYTES) {
                      exceeded = true
                      break
                    }
                    if (!ws.write(chunk)) {
                      await new Promise((r) => ws.once('drain', r))
                    }
                  }
                } finally {
                  await new Promise((r) => ws.end(r))
                }
                if (exceeded) {
                  try { fs.unlinkSync(tmpFile) } catch {}
                  sendNodeJson(413, { ok: false, error: '单个上传文件不能超过 200 MB' })
                  return
                }
                const out = await finalizeUploadedTempFile(rawParent, rawFilename, tmpFile, written)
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
            ),
          )
        }

        const rawParent = String(u.searchParams.get('parentPath') || '').trim()
        const rawFilename = String(u.searchParams.get('filename') || '').trim()
        if (req.body && typeof req.body[Symbol.asyncIterator] === 'function') {
          let written = 0
          const ws = fs.createWriteStream(tmpFile)
          try {
            for await (const chunk of req.body) {
              const bufChunk = Buffer.from(chunk)
              written += bufChunk.byteLength
              if (written > MAX_UPLOAD_BYTES) {
                ws.destroy()
                try { fs.unlinkSync(tmpFile) } catch {}
                return jsonResp({ ok: false, error: '单个上传文件不能超过 200 MB' }, 413)
              }
              if (!ws.write(bufChunk)) {
                await new Promise((r) => ws.once('drain', r))
              }
            }
          } finally {
            await new Promise((r) => ws.end(r))
          }
          return jsonResp(await finalizeUploadedTempFile(rawParent, rawFilename, tmpFile, written))
        }

        const buf = Buffer.from(await req.arrayBuffer())
        fs.writeFileSync(tmpFile, buf)
        return jsonResp(await finalizeUploadedTempFile(rawParent, rawFilename, tmpFile, buf.byteLength))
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

    reg('/api/dsh-web-library/delete', ['POST'], async (req) => {
      const body = await req.json().catch(() => ({}))
      const targetRaw = String(body.path || '').trim()
      if (body.permanent === true) {
        const { fullPath, relPath } = resolveSafeWorkspacePath(WS_ROOT, targetRaw)
        if (!fs.existsSync(fullPath)) {
          return jsonResp({ ok: false, error: '目标文件或文件夹不存在' }, 404)
        }
        const isTopDir = !relPath.includes('/') && fs.lstatSync(fullPath).isDirectory()
        const origTopName = path.basename(fullPath)
        fs.rmSync(fullPath, { recursive: true, force: false })
        if (isTopDir) {
          updateDismissedTopFolders(WS_ROOT, (s) => s.add(origTopName))
          updateUserCreatedTopFolders(WS_ROOT, (s) => s.delete(origTopName))
        }
        invalidateQuotaCache()
        scheduleIndexSync(600)
        return jsonResp({ ok: true, deleted: relPath, permanent: true })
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
      const safeInline = inline && (ext === '.pdf' || IMAGE_EXTS.has(ext)) && ext !== '.svg'
      const contentType = safeInline
        ? MIME_BY_EXT[ext] || 'application/octet-stream'
        : ext === '.html' || ext === '.htm' || ext === '.svg'
          ? 'application/octet-stream'
          : MIME_BY_EXT[ext] || 'application/octet-stream'
      const disposition = `${safeInline ? 'inline' : 'attachment'}; filename*=UTF-8''${encodeURIComponent(filename)}`
      const headers = {
        'content-type': contentType,
        'content-length': String(st.size),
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
