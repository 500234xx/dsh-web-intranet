// dsh-web-market 宿主侧（ADR 0009 收敛定版）：
// 1. 履约平台已授权且启用的数字员工（全能「办公助手」、按需扩展开发助手及业务应用随包专员）、技能（含全员默认内置 skill-platform-help 等 7 项）与受控连接器；
// 2. 自动清理 plugins-manifest.json 中已退役的旧插件/旧技能/旧预设残留，保持全能办公助手与已授权场景专员纯净；
// 3. 同步员工「我的工坊」个人自建技能（落 ~/.dsh/skills/custom-*）、白名单远程连接器与个人自建数字员工（落 ~/.dsh/custom-presets/）；
// 4. 通过 ctx.systemPrompt.context 动态注入会话单轮挂载的「技能 / MCP 连接器 / @个人资料库文件」上下文，并记录会话所属数字员工供资料库自动归整。
import { spawn, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  chmodSync,
  copyFileSync,
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  realpathSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, extname, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  DEFAULT_STANDARD_MCPS,
  DEFAULT_STANDARD_SKILLS,
  PresetHotManager,
  buildActiveEmployeeFolders,
  loadCustomPresetFiles,
  removeCustomPresetFile,
  resolveAuthorizedAppDigitalEmployees,
  sanitizeEmployeeFolderName,
  writeCustomPresetFile,
} from './presets.mjs'

export const name = 'dsh-web-market'
export const inject = {
  mcpManager: { required: true },
  pluginManager: { required: true },
  connection: { required: true },
  agentDefaultModel: { required: false },
  agentPresets: { required: false },
  agents: { required: false },
  systemPrompt: { required: false },
}

const { readHostHubToken } = await import(
  existsSync('/opt/dsh-web/host-token.mjs')
    ? '/opt/dsh-web/host-token.mjs'
    : new URL('../../host-token.mjs', import.meta.url).href
)

const { deriveModelMaxTokens } = await import(
  existsSync('/opt/dsh-web/compaction-policy.mjs')
    ? '/opt/dsh-web/compaction-policy.mjs'
    : new URL('../../compaction-policy.mjs', import.meta.url).href
)

function loadRetiredBuiltinIds() {
  const candidates = [
    process.env.DSH_PLUGINS_MANIFEST,
    '/opt/dsh-web/plugins-manifest.json',
    fileURLToPath(new URL('../../../plugins-manifest.json', import.meta.url)),
  ].filter(Boolean)
  for (const p of candidates) {
    try {
      if (existsSync(p)) {
        const parsed = JSON.parse(readFileSync(p, 'utf8'))
        if (Array.isArray(parsed?.retired_builtin_ids)) {
          return new Set(parsed.retired_builtin_ids.map((x) => String(x).trim()).filter(Boolean))
        }
      }
    } catch {}
  }
  return new Set(['preset-platform-guide', 'mcp-office-toolkit', 'mcp-enterprise-utils', 'skill-sgcc-gongwen'])
}

const RETIRED_BUILTIN_IDS = loadRetiredBuiltinIds()
const RECENT_TURNS_SYM = Symbol.for('dsh.recentAgentTurns')
if (!(globalThis[RECENT_TURNS_SYM] instanceof Map)) {
  globalThis[RECENT_TURNS_SYM] = new Map()
}

const PLATFORM = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/$/, '')
const TOKEN = readHostHubToken()
const DSH_HOME = process.env.DSH_HOME || '/home/dsh/.dsh'
const WS_ROOT = resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const SKILLS_DIR = join(DSH_HOME, 'skills')
const PROFILE_PKG = join(DSH_HOME, 'profiles', 'web', 'package.json')
const STATE_FILE = join(SKILLS_DIR, '.dsh-web-market.json')
const RECENT_TURNS_FILE = join(DSH_HOME, 'storages', 'recent-agent-turns.json')
const ENABLED_EMPLOYEE_FOLDERS_FILE = join(DSH_HOME, 'storages', 'enabled-employee-folders.json')
const SEEN_EMPLOYEE_FOLDERS_FILE = join(DSH_HOME, 'storages', 'seen-employee-folders.json')
const ENABLED_EMPLOYEE_FOLDERS_SYM = Symbol.for('dsh.enabledEmployeeFolders')

export const STAGED_CITATION_EXTS = new Set([
  '.docx',
  '.xlsx',
  '.xls',
  '.pptx',
  '.drawio',
  '.csv',
  '.pdf',
  '.mm',
])

function normalizeExt(raw) {
  const s = String(raw || '').trim().toLowerCase()
  if (!s) return ''
  return s.startsWith('.') ? s : `.${s}`
}

export function isBusinessAppRow(row) {
  if (!row || typeof row !== 'object') return false
  if (row.category === 'plugin') return false
  if (row.category === 'app') return true
  let spec = {}
  try {
    spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
  } catch {}
  return spec.appKind === 'business-app'
}

export function sanitizeCitationFilename(rawTitle, rawExt = '', fallbackId = 'doc') {
  const leaf = String(rawTitle || '')
    .replace(/\\/g, '/')
    .split('/')
    .pop()
    .trim()
  const ext = normalizeExt(rawExt) || extname(leaf).toLowerCase()
  let stem = ext && leaf.toLowerCase().endsWith(ext) ? leaf.slice(0, -ext.length) : leaf
  stem = stem
    .replace(/[\x00-\x1f\x7f]/g, '')
    .replace(/[<>:"/\\|?*]+/g, '_')
    .replace(/^(?:~\$|\.+)+/, '')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\.+$/, '')
  if (!stem || stem === '.' || stem === '..') {
    stem =
      String(fallbackId || 'doc')
        .replace(/[^a-zA-Z0-9_-]/g, '_')
        .slice(0, 32) || '引用文档'
  }
  const cappedStem = Array.from(stem).slice(0, 64).join('')
  return `${cappedStem}${ext}`
}

function resolveLocalWorkspaceCitation(resolvedWs, rawRelOrId) {
  const relClean = String(rawRelOrId || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .trim()
  if (!relClean || relClean.includes('\0') || relClean.split('/').includes('..')) return null
  const full = resolve(resolvedWs, relClean)
  if (!full.startsWith(`${resolvedWs}${sep}`)) return null
  try {
    if (!existsSync(full)) return null
    const lst = lstatSync(full)
    if (lst.isSymbolicLink() || !lst.isFile()) return null
    const realRoot = realpathSync(resolvedWs)
    const realFull = realpathSync(full)
    if (realFull !== realRoot && !realFull.startsWith(`${realRoot}${sep}`)) return null
    return {
      fullPath: realFull,
      relPath: relative(realRoot, realFull).replace(/\\/g, '/'),
    }
  } catch {
    return null
  }
}

function listWorkspaceRelativeFiles(wsRoot = WS_ROOT, prefixFilter = '', maxItems = 30) {
  const out = []
  const hiddenDirs = new Set([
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
    '.local',
    '.config',
    '.cache',
    '.npm',
    '.pnpm-store',
  ])
  const hiddenFiles = new Set(['agents.md', 'claude.md', '.ds_store', 'thumbs.db'])
  const normPrefix = String(prefixFilter || '')
    .replace(/\\/g, '/')
    .replace(/^\/+|\/+$/g, '')
    .trim()

  const walk = (dirFull, relBase) => {
    if (out.length >= maxItems) return
    let entries = []
    try {
      entries = readdirSync(dirFull, { withFileTypes: true })
    } catch {
      return
    }
    for (const ent of entries) {
      if (out.length >= maxItems) break
      if (!ent || !ent.name || ent.name.startsWith('.') || ent.name.startsWith('~$')) continue
      if (ent.isSymbolicLink()) continue
      const childRel = relBase ? `${relBase}/${ent.name}` : ent.name
      const childFull = join(dirFull, ent.name)
      if (ent.isDirectory()) {
        if (hiddenDirs.has(ent.name)) continue
        if (
          normPrefix &&
          childRel !== normPrefix &&
          !childRel.startsWith(`${normPrefix}/`) &&
          !normPrefix.startsWith(`${childRel}/`)
        ) {
          continue
        }
        walk(childFull, childRel)
      } else if (ent.isFile()) {
        const lower = ent.name.toLowerCase()
        if (hiddenFiles.has(lower) || lower.endsWith('.tmp') || lower.endsWith('.temp') || lower.endsWith('.part')) continue
        if (normPrefix && childRel !== normPrefix && !childRel.startsWith(`${normPrefix}/`)) {
          continue
        }
        out.push(childRel)
      }
    }
  }

  try {
    if (existsSync(wsRoot)) walk(resolve(wsRoot), '')
  } catch {}
  return out
}

export async function stageSessionCitations(
  citations,
  {
    wsRoot = WS_ROOT,
    platformUrl = PLATFORM,
    token = TOKEN,
    fetchImpl = globalThis.fetch,
    docOwnerByFilename = null,
  } = {},
) {
  if (!Array.isArray(citations) || citations.length === 0) return []
  const cleanPlatform = String(platformUrl || '').replace(/\/$/, '')
  const resolvedWs = resolve(wsRoot)
  const citeDir = resolve(resolvedWs, '资料库引用')
  const out = []

  for (const c of citations) {
    if (!c || typeof c !== 'object' || (!c.id && !c.relPath)) {
      out.push(c)
      continue
    }
    const docId = String(c.id || c.relPath).trim()
    if (
      c.scope === 'all' ||
      c.scope === 'folder' ||
      docId === '__library_all__' ||
      docId.startsWith('__folder__:')
    ) {
      out.push(c)
      continue
    }
    const initialExt =
      normalizeExt(c.ext) ||
      extname(String(c.relPath || c.title || docId)).toLowerCase()

    // 1. 优先从本人 /home/dsh/工作空间 同源路径直接同步原件工作副本（零网络开销）
    const localHit = resolveLocalWorkspaceCitation(resolvedWs, c.relPath || docId)
    if (localHit) {
      const resolvedExt = initialExt || extname(localHit.fullPath).toLowerCase()
      if (!STAGED_CITATION_EXTS.has(resolvedExt)) {
        out.push({ ...c, id: docId, relPath: localHit.relPath, ext: resolvedExt })
        continue
      }
      let safeFile = sanitizeCitationFilename(
        c.title || localHit.relPath.split('/').pop(),
        resolvedExt,
        docId,
      )
      if (docOwnerByFilename instanceof Map) {
        const prevDoc = docOwnerByFilename.get(safeFile)
        if (prevDoc && prevDoc !== localHit.relPath) {
          const baseWithoutExt = safeFile.slice(0, -resolvedExt.length)
          const suffix = localHit.relPath.replace(/[^a-zA-Z0-9_-]/g, '').slice(-6) || 'ref'
          safeFile = `${baseWithoutExt}_${suffix}${resolvedExt}`
        }
        docOwnerByFilename.set(safeFile, localHit.relPath)
      }
      const destPath = resolve(citeDir, safeFile)
      if (!destPath.startsWith(`${citeDir}${sep}`)) {
        out.push({ ...c, id: docId, relPath: localHit.relPath })
        continue
      }
      try {
        mkdirSync(citeDir, { recursive: true })
        if (localHit.fullPath !== destPath) {
          copyFileSync(localHit.fullPath, destPath)
        }
        out.push({
          ...c,
          id: docId,
          relPath: localHit.relPath,
          ext: resolvedExt,
          stagedFile: safeFile,
          stagedRelPath: `资料库引用/${safeFile}`,
        })
      } catch {
        out.push({ ...c, id: docId, relPath: localHit.relPath })
      }
      continue
    }

    if (initialExt && !STAGED_CITATION_EXTS.has(initialExt)) {
      out.push(c)
      continue
    }
    if (!token || typeof fetchImpl !== 'function') {
      out.push(c)
      continue
    }

    try {
      const resp = await fetchImpl(
        `${cleanPlatform}/api/instance/library/docs/${encodeURIComponent(docId)}/raw`,
        {
          headers: { Authorization: `token ${token}` },
          signal: AbortSignal.timeout(15_000),
        },
      )
      if (!resp.ok) {
        out.push(c)
        continue
      }
      const hdrExt = normalizeExt(resp.headers?.get?.('x-doc-ext') || '')
      let hdrTitle = ''
      try {
        const rawHdrTitle = resp.headers?.get?.('x-doc-title') || ''
        if (rawHdrTitle) hdrTitle = decodeURIComponent(rawHdrTitle)
      } catch {}
      const resolvedExt = initialExt || hdrExt || extname(hdrTitle).toLowerCase()
      if (!STAGED_CITATION_EXTS.has(resolvedExt)) {
        out.push(c)
        continue
      }

      let safeFile = sanitizeCitationFilename(c.title || hdrTitle, resolvedExt, docId)
      if (docOwnerByFilename instanceof Map) {
        const prevDoc = docOwnerByFilename.get(safeFile)
        if (prevDoc && prevDoc !== docId) {
          const baseWithoutExt = safeFile.slice(0, -resolvedExt.length)
          const suffix = docId.replace(/[^a-zA-Z0-9_-]/g, '').slice(-6) || 'ref'
          safeFile = `${baseWithoutExt}_${suffix}${resolvedExt}`
        }
        docOwnerByFilename.set(safeFile, docId)
      }

      const destPath = resolve(citeDir, safeFile)
      if (!destPath.startsWith(`${citeDir}${sep}`)) {
        out.push(c)
        continue
      }
      const buf = Buffer.from(await resp.arrayBuffer())
      mkdirSync(citeDir, { recursive: true })
      writeFileSync(destPath, buf)
      out.push({
        ...c,
        ext: resolvedExt,
        stagedFile: safeFile,
        stagedRelPath: `资料库引用/${safeFile}`,
      })
    } catch {
      out.push(c)
    }
  }
  return out
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

async function fetchInstanceFulfillment() {
  if (!TOKEN) return []
  try {
    const r = await fetch(`${PLATFORM}/api/instance/market`, {
      headers: { authorization: `token ${TOKEN}` },
      signal: AbortSignal.timeout(10_000),
    })
    if (!r.ok) return []
    const items = (await r.json()).items || []
    return items.filter((row) => row && row.item && !RETIRED_BUILTIN_IDS.has(String(row.item).trim()))
  } catch {
    return []
  }
}

async function fetchMyWorkshop() {
  if (!TOKEN) return { ok: false, items: [] }
  try {
    const r = await fetch(`${PLATFORM}/api/workshop/items`, {
      headers: { authorization: `token ${TOKEN}` },
      signal: AbortSignal.timeout(10_000),
    })
    if (!r.ok) return { ok: false, items: [] }
    return { ok: true, items: (await r.json()).items || [] }
  } catch {
    return { ok: false, items: [] }
  }
}

function sanitizeSkillDirName(item) {
  const noScope = String(item || '').replace(/^@[^/]+\//, '').trim()
  const cleaned = noScope
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64)
    .replace(/-+$/g, '')
  return cleaned || 'custom-skill'
}

const skillDir = (item) => join(SKILLS_DIR, sanitizeSkillDirName(item))

function writeSkillExtraFiles(dest, files) {
  const destRoot = resolve(dest)
  const destPrefix = destRoot.endsWith(sep) ? destRoot : destRoot + sep
  for (const f of files || []) {
    const rel = String(f.path || '').replace(/\\/g, '/').replace(/^\/+/, '')
    const segs = rel ? rel.split('/') : []
    if (
      !rel ||
      rel.endsWith('/') ||
      segs.some((s) => !s || s === '.' || s === '..') ||
      rel.toLowerCase() === 'skill.md'
    ) {
      continue
    }
    const target = resolve(destRoot, rel)
    if (!target.startsWith(destPrefix)) continue
    mkdirSync(dirname(target), { recursive: true })
    writeFileSync(target, Buffer.from(String(f.content_b64 || ''), 'base64'))
    if (rel.startsWith('scripts/') || /\.(py|sh|mjs|js|cjs)$/i.test(rel)) {
      try {
        chmodSync(target, 0o755)
      } catch {}
    }
  }
}

function parseCliArgs(rawArgs) {
  const s = String(rawArgs || '').trim()
  if (!s) return []
  const out = []
  let cur = ''
  let quote = ''
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i]
    if (quote) {
      if (ch === quote) quote = ''
      else cur += ch
    } else if (ch === '"' || ch === "'") {
      quote = ch
    } else if (/\s/.test(ch)) {
      if (cur) {
        out.push(cur)
        cur = ''
      }
    } else {
      cur += ch
    }
  }
  if (cur) out.push(cur)
  return out.slice(0, 20)
}

function escapeRegExp(s) {
  return String(s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function sanitizeSandboxOutput(rawText, { runDir, sandboxWorkspace, wsDir }) {
  let out = String(rawText || '')
  if (!out) return ''
  if (sandboxWorkspace) {
    out = out.replace(new RegExp(escapeRegExp(sandboxWorkspace), 'g'), '个人资料库')
  }
  if (runDir) {
    out = out.replace(new RegExp(escapeRegExp(runDir), 'g'), '<技能目录>')
  }
  out = out.replace(/\/tmp\/dsh-skill-sandbox-[a-zA-Z0-9_-]+\/workspace/g, '个人资料库')
  out = out.replace(/\/tmp\/dsh-skill-sandbox-[a-zA-Z0-9_-]+/g, '<技能目录>')
  if (wsDir) {
    out = out.replace(new RegExp(escapeRegExp(wsDir), 'g'), '个人资料库')
  }
  out = out.replace(/\/home\/dsh\/工作空间/g, '个人资料库')
  out = out.replace(/\/home\/dsh\/\.dsh\/skills/g, '<技能目录>')
  out = out.replace(/\/home\/dsh\/\.dsh/g, '<个人配置>')
  out = out.replace(/\/home\/dsh/g, '个人资料库')
  return out
}

function collectSandboxGeneratedFiles(rootDir, curDir = rootDir, depth = 0, out = [], sanitizeOpts = null) {
  if (depth > 2 || out.length >= 12) return out
  let entries = []
  try {
    entries = readdirSync(curDir, { withFileTypes: true })
  } catch {
    return out
  }
  const textExtRe = /\.(txt|md|json|csv|tsv|yaml|yml|xml|html|log|py|js|sql|ini|toml)$/i
  for (const ent of entries) {
    if (ent.name.startsWith('.')) continue
    const full = join(curDir, ent.name)
    if (ent.isDirectory()) {
      collectSandboxGeneratedFiles(rootDir, full, depth + 1, out, sanitizeOpts)
    } else if (ent.isFile()) {
      try {
        const st = statSync(full)
        if (st.size > 0) {
          const relName = relative(rootDir, full).replace(/\\/g, '/')
          let preview = ''
          if (out.length < 8 && st.size <= 32 * 1024 && textExtRe.test(relName)) {
            try {
              const rawTxt = readFileSync(full, 'utf8').slice(0, 4000)
              preview = sanitizeOpts ? sanitizeSandboxOutput(rawTxt, sanitizeOpts) : rawTxt
            } catch {}
          }
          out.push({
            name: relName,
            sizeBytes: st.size,
            ...(preview ? { preview } : {}),
          })
        }
      } catch {}
    }
  }
  return out
}

function runSkillScriptInSandbox({ targetFile, content, args, skillMd, files }) {
  return new Promise((resolve) => {
    const rel = String(targetFile || '').replace(/\\/g, '/').replace(/^\/+/, '')
    if (!rel || rel.split('/').includes('..') || !/\.(py|mjs|js|cjs|sh)$/i.test(rel)) {
      resolve({
        ok: false,
        exitCode: 1,
        stdout: '',
        stderr: '仅支持试运行 .py / .mjs / .js / .sh 脚本文件',
        durationMs: 0,
        generatedFiles: [],
      })
      return
    }
    const runDir = mkdtempSync(join(tmpdir(), 'dsh-skill-sandbox-'))
    const sandboxWorkspace = join(runDir, 'workspace')
    const wsDir = process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间'
    try {
      mkdirSync(sandboxWorkspace, { recursive: true })
      if (skillMd) {
        writeFileSync(join(runDir, 'SKILL.md'), String(skillMd), 'utf8')
      }
      writeSkillExtraFiles(runDir, files)
      const scriptPath = join(runDir, rel)
      mkdirSync(dirname(scriptPath), { recursive: true })
      if (typeof content === 'string') {
        writeFileSync(scriptPath, content, 'utf8')
      }
      try {
        chmodSync(scriptPath, 0o755)
      } catch {}

      const cmd = /\.py$/i.test(rel)
        ? 'python3'
        : /\.sh$/i.test(rel)
          ? 'bash'
          : 'node'
      const cliArgs = [scriptPath, ...parseCliArgs(args)]
      const started = Date.now()
      let stdout = ''
      let stderr = ''
      let killedByTimeout = false

      const { JUPYTERHUB_API_TOKEN: _dropTok, ...cleanBaseEnv } = process.env
      const child = spawn(cmd, cliArgs, {
        cwd: sandboxWorkspace,
        env: {
          ...cleanBaseEnv,
          LANG: cleanBaseEnv.LANG || 'C.UTF-8',
          DSH_DOC_RUNTIME_DIR: cleanBaseEnv.DSH_DOC_RUNTIME_DIR || '/opt/dsh-runtime',
          DSH_OPEN_API_URL: cleanBaseEnv.DSH_OPEN_API_URL || 'http://127.0.0.1:18935/api/open/v1',
          SKILL_DIR: runDir,
          WORKSPACE_DIR: sandboxWorkspace,
          PYTHONIOENCODING: 'utf-8',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      })

      const timer = setTimeout(() => {
        killedByTimeout = true
        try {
          child.kill('SIGKILL')
        } catch {}
      }, 35_000)

      child.stdout.on('data', (chunk) => {
        if (stdout.length < 256_000) stdout += chunk.toString('utf8')
      })
      child.stderr.on('data', (chunk) => {
        if (stderr.length < 256_000) stderr += chunk.toString('utf8')
      })
      child.on('error', (err) => {
        clearTimeout(timer)
        rmSync(runDir, { recursive: true, force: true })
        resolve({
          ok: false,
          exitCode: 1,
          stdout: sanitizeSandboxOutput(stdout, { runDir, sandboxWorkspace, wsDir }),
          stderr: sanitizeSandboxOutput(`${stderr}\n${err.message}`.trim(), {
            runDir,
            sandboxWorkspace,
            wsDir,
          }),
          durationMs: Date.now() - started,
          generatedFiles: [],
        })
      })
      child.on('close', (code) => {
        clearTimeout(timer)
        const generatedFiles = collectSandboxGeneratedFiles(sandboxWorkspace, sandboxWorkspace, 0, [], {
          runDir,
          sandboxWorkspace,
          wsDir,
        })
        rmSync(runDir, { recursive: true, force: true })
        const rawErr = killedByTimeout
          ? `${stderr}\n[沙箱保护] 脚本执行超过 35 秒已自动终止`.trim()
          : stderr
        resolve({
          ok: !killedByTimeout && code === 0,
          exitCode: killedByTimeout ? 124 : (code ?? 1),
          stdout: sanitizeSandboxOutput(stdout, { runDir, sandboxWorkspace, wsDir }),
          stderr: sanitizeSandboxOutput(rawErr, { runDir, sandboxWorkspace, wsDir }),
          durationMs: Date.now() - started,
          generatedFiles,
        })
      })
    } catch (err) {
      rmSync(runDir, { recursive: true, force: true })
      resolve({
        ok: false,
        exitCode: 1,
        stdout: '',
        stderr: sanitizeSandboxOutput(String(err?.message || err), {
          runDir,
          sandboxWorkspace,
          wsDir,
        }),
        durationMs: 0,
        generatedFiles: [],
      })
    }
  })
}

const FORBIDDEN_CONNECTOR_HOSTS = new Set([
  'platform',
  'hub',
  'verdaccio',
  'pypi',
  'model-gateway',
  'platform-db',
  'litellm-db',
  'egress-proxy',
  'mock-isc',
])

function parseIpv4Uint(ipStr) {
  const parts = String(ipStr || '').trim().split('.')
  if (parts.length !== 4) return null
  const nums = parts.map((p) => (/^\d{1,3}$/.test(p) ? Number(p) : NaN))
  if (nums.some((n) => Number.isNaN(n) || n < 0 || n > 255)) return null
  return ((nums[0] << 24) | (nums[1] << 16) | (nums[2] << 8) | nums[3]) >>> 0
}

function ipv4MatchesCidr(ipStr, cidr) {
  const [netAddr, bitsRaw] = String(cidr || '').split('/')
  const bits = Number(bitsRaw)
  const ipNum = parseIpv4Uint(ipStr)
  const netNum = parseIpv4Uint(netAddr)
  if (ipNum === null || netNum === null || Number.isNaN(bits) || bits < 0 || bits > 32) {
    return false
  }
  const mask = bits === 0 ? 0 : (~0 << (32 - bits)) >>> 0
  return (ipNum & mask) === (netNum & mask)
}

function isPrivateIpv4Literal(host) {
  if (parseIpv4Uint(host) === null) return false
  return (
    ipv4MatchesCidr(host, '10.0.0.0/8') ||
    ipv4MatchesCidr(host, '172.16.0.0/12') ||
    ipv4MatchesCidr(host, '192.168.0.0/16') ||
    ipv4MatchesCidr(host, '100.64.0.0/10')
  )
}

function connectorDomainMatches(host, pattern) {
  const h = String(host || '').toLowerCase().replace(/^\.+|\.+$/g, '')
  let p = String(pattern || '').toLowerCase().trim()
  if (p.startsWith('*.')) p = p.slice(2)
  p = p.replace(/^\.+|\.+$/g, '')
  return Boolean(p) && (h === p || h.endsWith(`.${p}`))
}

export function validateConnectorTargetSync(rawUrl, { idpMode = process.env.DSH_IDP || '' } = {}) {
  const cleanUrl = String(rawUrl || '').trim()
  if (!/^https?:\/\/[^\s/$.?#].[^\s]*$/i.test(cleanUrl)) {
    return {
      ok: false,
      status: 0,
      latencyMs: 0,
      message: '请输入以 http:// 或 https:// 开头的完整服务地址',
    }
  }
  let u
  try {
    u = new URL(cleanUrl)
  } catch {
    return {
      ok: false,
      status: 0,
      latencyMs: 0,
      message: '请输入合法的 http:// 或 https:// 服务地址',
    }
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') {
    return { ok: false, status: 0, latencyMs: 0, message: '连接器仅支持 http:// 或 https:// 协议' }
  }
  if (u.username || u.password) {
    return { ok: false, status: 400, latencyMs: 0, message: '服务地址禁止内嵌账号口令，请使用认证请求头配置' }
  }
  const rawHost = u.hostname.toLowerCase()
  const host = rawHost.replace(/^\[|\]$/g, '').replace(/\.+$/, '')
  const port = u.port ? Number(u.port) : u.protocol === 'https:' ? 443 : 80
  if (!host || !Number.isInteger(port) || port <= 0 || port > 65535) {
    return { ok: false, status: 400, latencyMs: 0, message: '目标主机或端口号无效' }
  }

  if (
    host === 'localhost' ||
    host.endsWith('.localhost') ||
    host === '127.0.0.1' ||
    ipv4MatchesCidr(host, '127.0.0.0/8') ||
    host === '::1' ||
    host === '0:0:0:0:0:0:0:1' ||
    rawHost === '[::1]' ||
    /^::ffff:127\./i.test(host) ||
    host === '0.0.0.0' ||
    ipv4MatchesCidr(host, '0.0.0.0/8') ||
    host === '::' ||
    rawHost === '[::]' ||
    host === '169.254.169.254' ||
    ipv4MatchesCidr(host, '169.254.0.0/16') ||
    /^fe80:/i.test(host)
  ) {
    return {
      ok: false,
      status: 403,
      latencyMs: 0,
      message: '安全策略拦截：禁止探测本地回环、未指定地址或云主机元数据地址',
    }
  }

  if (FORBIDDEN_CONNECTOR_HOSTS.has(host) || /^dsh-(?:web|app)-/i.test(host)) {
    return {
      ok: false,
      status: 403,
      latencyMs: 0,
      message: '安全策略拦截：禁止探测平台内部核心基础设施服务',
    }
  }

  return { ok: true, cleanUrl, host, port, pathname: u.pathname, protocol: u.protocol }
}

export async function checkConnectorEgressAllowed(
  rawUrl,
  {
    platformUrl = PLATFORM,
    token = TOKEN,
    idpMode = process.env.DSH_IDP || '',
    fetchImpl = globalThis.fetch,
  } = {},
) {
  const baseCheck = validateConnectorTargetSync(rawUrl, { idpMode })
  if (!baseCheck.ok) return baseCheck

  const { cleanUrl, host, port } = baseCheck

  let mode = 'open'
  let rules = []
  if (token && typeof fetchImpl === 'function') {
    try {
      const r = await fetchImpl(`${String(platformUrl || '').replace(/\/$/, '')}/api/instance/egress-whitelist`, {
        headers: { Authorization: `token ${token}` },
        signal: AbortSignal.timeout(5_000),
      })
      if (!r.ok) {
        return {
          ok: false,
          status: 403,
          latencyMs: 0,
          message: '无法核验平台联网访问策略，请稍后重试',
        }
      }
      const data = await r.json()
      mode = String(data.mode || 'open').toLowerCase()
      rules = Array.isArray(data.rules) ? data.rules : []
    } catch {
      return {
        ok: false,
        status: 403,
        latencyMs: 0,
        message: '无法连接平台策略服务校验出站权限，请稍后重试',
      }
    }
  }

  for (const r of rules) {
    if (String(r.rule_type || 'allow') !== 'deny') continue
    const rh = String(r.host || '').toLowerCase()
    const rp = r.port != null ? Number(r.port) : null
    if (rp !== null && rp !== port) continue
    if (rh.includes('/') ? ipv4MatchesCidr(host, rh) : connectorDomainMatches(host, rh)) {
      return {
        ok: false,
        status: 403,
        latencyMs: 0,
        message: `该地址命中平台禁止访问黑名单（${r.target || rh}）`,
      }
    }
  }

  let matchedAllow = false
  for (const r of rules) {
    if (String(r.rule_type || 'allow') === 'deny') continue
    const rh = String(r.host || '').toLowerCase()
    const rp = r.port != null ? Number(r.port) : null
    if (rp !== null && rp !== port) continue
    if (rh.includes('/') ? ipv4MatchesCidr(host, rh) : connectorDomainMatches(host, rh)) {
      matchedAllow = true
      break
    }
  }

  if (!matchedAllow && connectorDomainMatches(host, 'api.weixin.qq.com')) {
    return {
      ok: false,
      status: 403,
      latencyMs: 0,
      message: '目标地址命中平台默认禁止外发名单，请联系管理员审批开通',
    }
  }

  if (!matchedAllow && isPrivateIpv4Literal(host)) {
    return {
      ok: false,
      status: 403,
      latencyMs: 0,
      message: '内网私有地址须先由管理员在「联网访问控制」添加允许规则后方可测试连接',
    }
  }

  if (mode === 'whitelist' && !matchedAllow) {
    return {
      ok: false,
      status: 403,
      latencyMs: 0,
      message: '当前处于严格白名单模式，该地址未在允许访问白名单中登记，请联系管理员添加',
    }
  }

  return { ok: true, cleanUrl }
}

const CONNECTOR_PROBE_PY = `
import ipaddress, json, os, re, socket, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request

MCP_PROTO_VER = "2025-03-26"
BASE_STDIO_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "TZ", "DSH_OPEN_API_URL")
FORBIDDEN_STDIO_ENV = {
    "LD_PRELOAD", "LD_LIBRARY_PATH", "NODE_OPTIONS", "PYTHONPATH", "PYTHONSTARTUP",
    "BASH_ENV", "ENV", "JUPYTERHUB_API_TOKEN", "DSH_PLATFORM_API_TOKEN", "DSH_SERVICE_TOKEN",
    "DSH_PLATFORM_SECRET", "LITELLM_MASTER_KEY", "DATABASE_URL",
}

class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirects disabled by security policy", headers, fp)

FORBIDDEN_HTTP_HOSTS = {
    "localhost", "0.0.0.0", "platform", "hub", "verdaccio", "pypi",
    "model-gateway", "egress-proxy", "mock-isc", "platform-db", "litellm-db",
}

def check_resolved_ip_safe(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("blocked non-http scheme or missing host")
    host = (parsed.hostname or "").strip().lower().strip("[]").rstrip(".")
    if (
        not host
        or host in FORBIDDEN_HTTP_HOSTS
        or host.endswith(".localhost")
        or host.startswith("dsh-web-")
        or host.startswith("dsh-app-")
    ):
        raise ValueError("blocked internal/local address")
    try:
        ip_lit = ipaddress.ip_address(host)
        if isinstance(ip_lit, ipaddress.IPv6Address) and ip_lit.ipv4_mapped is not None:
            ip_lit = ip_lit.ipv4_mapped
        if ip_lit.is_loopback or ip_lit.is_link_local or ip_lit.is_multicast or ip_lit.is_unspecified:
            raise ValueError("blocked local/metadata address")
    except ValueError as e:
        if "blocked" in str(e):
            raise

def parse_mcp_body(raw):
    text = raw.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    last_obj = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("data:"):
            payload = s[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                last_obj = json.loads(payload)
            except Exception:
                pass
    return last_obj

def norm_tools(raw_tools):
    names, schemas = [], []
    for t in (raw_tools or [])[:60]:
        if isinstance(t, dict) and t.get("name"):
            tname = str(t.get("name"))[:120]
            names.append(tname)
            schemas.append({
                "name": tname,
                "description": str(t.get("description") or "")[:300],
                "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object", "properties": {}},
            })
    return names, schemas

def norm_resources(raw_res):
    out = []
    for r in (raw_res or [])[:60]:
        if isinstance(r, dict) and r.get("uri"):
            out.append({
                "uri": str(r.get("uri"))[:400],
                "name": str(r.get("name") or r.get("uri"))[:120],
                "description": str(r.get("description") or "")[:300],
                "mimeType": str(r.get("mimeType") or "")[:120],
            })
    return out

def norm_prompts(raw_prompts):
    out = []
    for p in (raw_prompts or [])[:60]:
        if isinstance(p, dict) and p.get("name"):
            out.append({
                "name": str(p.get("name"))[:120],
                "description": str(p.get("description") or "")[:300],
                "arguments": [
                    {
                        "name": str(a.get("name") or "")[:80],
                        "description": str(a.get("description") or "")[:240],
                        "required": bool(a.get("required")),
                    }
                    for a in (p.get("arguments") or [])[:20]
                    if isinstance(a, dict) and a.get("name")
                ],
            })
    return out

def fmt_rpc_outcome(parsed, raw_fallback=""):
    if isinstance(parsed, dict):
        if "error" in parsed and isinstance(parsed["error"], dict):
            return {"ok": False, "text": str(parsed["error"].get("message") or json.dumps(parsed["error"], ensure_ascii=False)), "raw": parsed["error"]}
        res_obj = parsed.get("result")
        if isinstance(res_obj, dict):
            if isinstance(res_obj.get("content"), list):
                parts = [str(c.get("text") or json.dumps(c, ensure_ascii=False)) for c in res_obj["content"] if isinstance(c, dict)]
                return {"ok": not bool(res_obj.get("isError")), "text": "\\n".join(parts) if parts else json.dumps(res_obj, ensure_ascii=False), "raw": res_obj}
            if isinstance(res_obj.get("contents"), list):
                parts = [str(c.get("text") or f"[binary {c.get('mimeType') or ''}]") for c in res_obj["contents"] if isinstance(c, dict)]
                return {"ok": True, "text": "\\n".join(parts) if parts else json.dumps(res_obj, ensure_ascii=False), "raw": res_obj}
            if isinstance(res_obj.get("messages"), list):
                return {"ok": True, "text": json.dumps(res_obj, ensure_ascii=False, indent=2), "raw": res_obj}
            return {"ok": not bool(res_obj.get("isError")), "text": json.dumps(res_obj, ensure_ascii=False, indent=2), "raw": res_obj}
    return {"ok": False, "text": raw_fallback or "未收到有效 JSON-RPC 响应"}

def run_stdio_probe(cfg, t0):
    cmd = str(cfg.get("command") or "").strip()
    if not cmd or len(cmd) > 120 or ".." in cmd or re.search(r"[\\r\\n\\x00;|&$\\x60<>]", cmd):
        return {"ok": False, "status": 400, "latencyMs": 0, "message": "stdio 命令格式非法，禁止换行及 Shell 元字符"}
    args = [str(a) for a in (cfg.get("args") or []) if a is not None][:32]
    safe_env = {k: os.environ[k] for k in BASE_STDIO_ENV_KEYS if os.environ.get(k)}
    for k, v in (cfg.get("env") or {}).items():
        sk = str(k or "").strip()
        if sk and sk.upper() not in FORBIDDEN_STDIO_ENV:
            safe_env[sk] = str(v)
    cwd = str(cfg.get("cwd") or "").strip()
    if not cwd or not os.path.isdir(cwd):
        cwd = os.environ.get("DSH_WORKSPACE_ROOT") or "/home/dsh/工作空间"
    if not os.path.isdir(cwd):
        cwd = "/tmp"

    try:
        proc = subprocess.Popen(
            [cmd, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=safe_env,
            cwd=cwd,
        )
    except FileNotFoundError:
        return {"ok": False, "status": 400, "latencyMs": int((time.monotonic() - t0) * 1000), "message": f"容器内未找到可执行命令 '{cmd}'，请确认命令名称或是否已安装"}
    except Exception as exc:
        return {"ok": False, "status": 500, "latencyMs": int((time.monotonic() - t0) * 1000), "message": f"启动 stdio 进程失败：{exc}"}

    responses = {}
    waiters = {}
    lock = threading.Lock()
    closed_ev = threading.Event()

    def _reader():
        try:
            for raw_line in proc.stdout:
                txt = raw_line.decode("utf-8", errors="replace").strip()
                if not txt.startswith("{"):
                    continue
                try:
                    msg = json.loads(txt)
                except Exception:
                    continue
                if isinstance(msg, dict) and "id" in msg:
                    mid = msg["id"]
                    with lock:
                        responses[mid] = msg
                        ev = waiters.get(mid)
                        if ev:
                            ev.set()
        finally:
            closed_ev.set()
            with lock:
                for ev in waiters.values():
                    ev.set()

    th = threading.Thread(target=_reader, daemon=True)
    th.start()

    def _rpc(mid, method, params, timeout=15.0):
        ev = threading.Event()
        with lock:
            waiters[mid] = ev
        payload = (json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}, ensure_ascii=False) + "\\n").encode("utf-8")
        proc.stdin.write(payload)
        proc.stdin.flush()
        ev.wait(timeout)
        with lock:
            waiters.pop(mid, None)
            return responses.pop(mid, None)

    try:
        init_msg = _rpc(1, "initialize", {
            "protocolVersion": MCP_PROTO_VER,
            "capabilities": {},
            "clientInfo": {"name": "dsh-mcp-inspector", "version": "2.0.0"},
        }, timeout=10.0)
        if not isinstance(init_msg, dict) or ("result" not in init_msg and "error" not in init_msg):
            err_tail = ""
            try:
                proc.terminate()
                err_tail = proc.stderr.read(1500).decode("utf-8", errors="replace").strip()
            except Exception:
                pass
            return {"ok": False, "status": 502, "latencyMs": int((time.monotonic() - t0) * 1000), "message": f"stdio MCP 握手超时或进程提前退出{('：' + err_tail) if err_tail else ''}"}
        if "error" in init_msg:
            return {"ok": False, "status": 400, "latencyMs": int((time.monotonic() - t0) * 1000), "message": f"stdio MCP 初始化失败：{init_msg['error']}"}
        init_res = init_msg.get("result") or {}
        server_info = init_res.get("serverInfo") if isinstance(init_res.get("serverInfo"), dict) else {}
        proto_ver = str(init_res.get("protocolVersion") or MCP_PROTO_VER)
        try:
            proc.stdin.write((json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}) + "\\n").encode("utf-8"))
            proc.stdin.flush()
        except Exception:
            pass
        t_msg = _rpc(2, "tools/list", {}, timeout=10.0)
        tools, tool_schemas = norm_tools(((t_msg or {}).get("result") or {}).get("tools"))
        r_msg = _rpc(3, "resources/list", {}, timeout=4.0)
        resources = norm_resources(((r_msg or {}).get("result") or {}).get("resources"))
        p_msg = _rpc(4, "prompts/list", {}, timeout=4.0)
        prompts = norm_prompts(((p_msg or {}).get("result") or {}).get("prompts"))

        call_output = None
        res_output = None
        prompt_output = None
        call_tool = cfg.get("call_tool") if isinstance(cfg.get("call_tool"), dict) else None
        read_res = cfg.get("read_resource") if isinstance(cfg.get("read_resource"), dict) else None
        get_pr = cfg.get("get_prompt") if isinstance(cfg.get("get_prompt"), dict) else None
        if call_tool and call_tool.get("name"):
            cm = _rpc(5, "tools/call", {"name": str(call_tool["name"]), "arguments": call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {}}, timeout=22.0)
            call_output = fmt_rpc_outcome(cm, "调用超时")
        if read_res and read_res.get("uri"):
            rm = _rpc(6, "resources/read", {"uri": str(read_res["uri"])}, timeout=15.0)
            res_output = fmt_rpc_outcome(rm, "读取资源超时")
        if get_pr and get_pr.get("name"):
            pm = _rpc(7, "prompts/get", {"name": str(get_pr["name"]), "arguments": get_pr.get("arguments") if isinstance(get_pr.get("arguments"), dict) else {}}, timeout=15.0)
            prompt_output = fmt_rpc_outcome(pm, "获取模板超时")
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": True,
            "status": 200,
            "transport": "stdio",
            "protocolVersion": proto_ver,
            "serverInfo": server_info,
            "latencyMs": ms,
            "tools": tools,
            "toolSchemas": tool_schemas,
            "resources": resources,
            "prompts": prompts,
            "callOutput": call_output,
            "resourceOutput": res_output,
            "promptOutput": prompt_output,
            "message": f"stdio 连接成功（耗时 {ms} ms，发现 {len(tools)} 工具 / {len(resources)} 资源 / {len(prompts)} 模板）",
        }
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

def run_sse_probe(cfg, opener, base_headers, t0):
    url = str(cfg.get("url") or "").strip()
    trusted_bridge = bool(cfg.get("trusted_platform_bridge"))
    if not trusted_bridge:
        check_resolved_ip_safe(url)
    sse_hdrs = {k: v for k, v in base_headers.items() if k.lower() != "content-type"}
    sse_hdrs["Accept"] = "text/event-stream"
    resp = opener.open(urllib.request.Request(url, headers=sse_hdrs, method="GET"), timeout=30)

    endpoint_box = {"url": "", "err": ""}
    ep_ev = threading.Event()
    responses = {}
    waiters = {}
    lock = threading.Lock()

    def _pump():
        cur_ev = "message"
        data_buf = []
        def _flush():
            nonlocal cur_ev, data_buf
            if not data_buf:
                cur_ev = "message"
                return
            payload = "\\n".join(data_buf).strip()
            evn = cur_ev
            cur_ev = "message"
            data_buf = []
            if evn == "endpoint":
                if payload:
                    endpoint_box["url"] = payload
                    ep_ev.set()
                return
            try:
                msg = json.loads(payload)
            except Exception:
                return
            if isinstance(msg, dict) and "id" in msg:
                with lock:
                    responses[msg["id"]] = msg
                    w = waiters.get(msg["id"])
                    if w:
                        w.set()
        try:
            while True:
                raw_ln = resp.readline()
                if not raw_ln:
                    break
                ln = raw_ln.decode("utf-8", errors="replace").rstrip("\\r\\n")
                if not ln:
                    _flush()
                elif ln.startswith(":"):
                    continue
                elif ln.startswith("event:"):
                    cur_ev = ln[6:].strip() or "message"
                elif ln.startswith("data:"):
                    val_p = ln[5:]
                    data_buf.append(val_p[1:] if val_p.startswith(" ") else val_p)
            _flush()
        except Exception as exc:
            endpoint_box["err"] = str(exc)
        finally:
            ep_ev.set()
            with lock:
                for w in waiters.values():
                    w.set()

    th = threading.Thread(target=_pump, daemon=True)
    th.start()
    try:
        ep_ev.wait(10.0)
        if not endpoint_box["url"]:
            return {"ok": False, "status": 502, "latencyMs": int((time.monotonic() - t0) * 1000), "message": "SSE 握手超时：服务端未返回 event: endpoint 消息地址"}
        post_url = urllib.parse.urljoin(url, endpoint_box["url"].strip())
        src_p = urllib.parse.urlsplit(url)
        dst_p = urllib.parse.urlsplit(post_url)
        src_port = src_p.port or (443 if src_p.scheme == "https" else 80)
        dst_port = dst_p.port or (443 if dst_p.scheme == "https" else 80)
        if (
            dst_p.scheme not in ("http", "https")
            or dst_p.scheme != src_p.scheme
            or (dst_p.hostname or "").lower() != (src_p.hostname or "").lower()
            or dst_port != src_port
        ):
            return {"ok": False, "status": 403, "latencyMs": int((time.monotonic() - t0) * 1000), "message": "SSE 返回的投递地址必须与初始 SSE 地址保持同源"}
        if not trusted_bridge:
            check_resolved_ip_safe(post_url)

        def _sse_rpc(mid, method, params, timeout=15.0):
            ev = threading.Event()
            with lock:
                waiters[mid] = ev
            body = json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}, ensure_ascii=False).encode("utf-8")
            with opener.open(urllib.request.Request(post_url, data=body, headers=base_headers, method="POST"), timeout=timeout) as pr:
                direct = parse_mcp_body(pr.read(131072).decode("utf-8", errors="replace"))
            if isinstance(direct, dict) and ("result" in direct or "error" in direct):
                with lock:
                    waiters.pop(mid, None)
                return direct
            ev.wait(timeout)
            with lock:
                waiters.pop(mid, None)
                return responses.pop(mid, None)

        init_msg = _sse_rpc(1, "initialize", {
            "protocolVersion": MCP_PROTO_VER,
            "capabilities": {},
            "clientInfo": {"name": "dsh-mcp-inspector", "version": "2.0.0"},
        }, timeout=10.0)
        if not isinstance(init_msg, dict) or "error" in init_msg:
            return {"ok": False, "status": 400, "latencyMs": int((time.monotonic() - t0) * 1000), "message": f"SSE MCP 初始化失败：{(init_msg or {}).get('error') or '无响应'}"}
        init_res = init_msg.get("result") or {}
        server_info = init_res.get("serverInfo") if isinstance(init_res.get("serverInfo"), dict) else {}
        proto_ver = str(init_res.get("protocolVersion") or MCP_PROTO_VER)
        try:
            notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}).encode("utf-8")
            opener.open(urllib.request.Request(post_url, data=notif, headers=base_headers, method="POST"), timeout=4).read(4096)
        except Exception:
            pass
        t_msg = _sse_rpc(2, "tools/list", {}, timeout=10.0)
        tools, tool_schemas = norm_tools(((t_msg or {}).get("result") or {}).get("tools"))
        try:
            r_msg = _sse_rpc(3, "resources/list", {}, timeout=4.0)
        except Exception:
            r_msg = None
        resources = norm_resources(((r_msg or {}).get("result") or {}).get("resources"))
        try:
            p_msg = _sse_rpc(4, "prompts/list", {}, timeout=4.0)
        except Exception:
            p_msg = None
        prompts = norm_prompts(((p_msg or {}).get("result") or {}).get("prompts"))

        call_output = None
        res_output = None
        prompt_output = None
        call_tool = cfg.get("call_tool") if isinstance(cfg.get("call_tool"), dict) else None
        read_res = cfg.get("read_resource") if isinstance(cfg.get("read_resource"), dict) else None
        get_pr = cfg.get("get_prompt") if isinstance(cfg.get("get_prompt"), dict) else None
        if call_tool and call_tool.get("name"):
            cm = _sse_rpc(5, "tools/call", {"name": str(call_tool["name"]), "arguments": call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {}}, timeout=22.0)
            call_output = fmt_rpc_outcome(cm, "调用超时")
        if read_res and read_res.get("uri"):
            rm = _sse_rpc(6, "resources/read", {"uri": str(read_res["uri"])}, timeout=15.0)
            res_output = fmt_rpc_outcome(rm, "读取资源超时")
        if get_pr and get_pr.get("name"):
            pm = _sse_rpc(7, "prompts/get", {"name": str(get_pr["name"]), "arguments": get_pr.get("arguments") if isinstance(get_pr.get("arguments"), dict) else {}}, timeout=15.0)
            prompt_output = fmt_rpc_outcome(pm, "获取模板超时")
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": True,
            "status": 200,
            "transport": "sse",
            "protocolVersion": proto_ver,
            "serverInfo": server_info,
            "latencyMs": ms,
            "tools": tools,
            "toolSchemas": tool_schemas,
            "resources": resources,
            "prompts": prompts,
            "callOutput": call_output,
            "resourceOutput": res_output,
            "promptOutput": prompt_output,
            "message": f"SSE 连接成功（耗时 {ms} ms，发现 {len(tools)} 工具 / {len(resources)} 资源 / {len(prompts)} 模板）",
        }
    finally:
        try:
            resp.close()
        except Exception:
            pass

def main():
    cfg = json.loads(sys.stdin.read() or "{}")
    transport = str(cfg.get("transport") or "streamable-http").strip().lower()
    t0 = time.monotonic()
    if transport == "stdio":
        print(json.dumps(run_stdio_probe(cfg, t0), ensure_ascii=False))
        return

    url = str(cfg.get("url") or "").strip()
    trusted_bridge = bool(cfg.get("trusted_platform_bridge"))
    call_tool = cfg.get("call_tool") if isinstance(cfg.get("call_tool"), dict) else None
    read_res = cfg.get("read_resource") if isinstance(cfg.get("read_resource"), dict) else None
    get_pr = cfg.get("get_prompt") if isinstance(cfg.get("get_prompt"), dict) else None
    extra_headers = cfg.get("headers") or {}
    base_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    for k, v in extra_headers.items():
        if k and v:
            base_headers[str(k)] = str(v)
    opener = urllib.request.build_opener(_NoRedirectHandler())
    try:
        if transport == "sse":
            print(json.dumps(run_sse_probe(cfg, opener, base_headers, t0), ensure_ascii=False))
            return

        if not trusted_bridge:
            check_resolved_ip_safe(url)
        init_body = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTO_VER,
                "capabilities": {},
                "clientInfo": {"name": "dsh-mcp-inspector", "version": "2.0.0"},
            },
        }).encode("utf-8")
        req = urllib.request.Request(url, data=init_body, headers=base_headers, method="POST")
        with opener.open(req, timeout=10) as resp:
            status = resp.status
            sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id") or ""
            raw = resp.read(131072).decode("utf-8", errors="replace")
        ms = int((time.monotonic() - t0) * 1000)
        parsed = parse_mcp_body(raw)
        tools, tool_schemas, resources, prompts = [], [], [], []
        call_output = None
        res_output = None
        prompt_output = None
        if isinstance(parsed, dict) and ("result" in parsed or "jsonrpc" in parsed):
            init_res = parsed.get("result") if isinstance(parsed.get("result"), dict) else {}
            server_info = init_res.get("serverInfo") if isinstance(init_res.get("serverInfo"), dict) else {}
            proto_ver = str(init_res.get("protocolVersion") or MCP_PROTO_VER)
            h2 = dict(base_headers)
            if sid:
                h2["Mcp-Session-Id"] = sid
            try:
                notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}).encode("utf-8")
                opener.open(urllib.request.Request(url, data=notif, headers=h2, method="POST"), timeout=4).read(4096)
            except Exception:
                pass
            def _post_rpc(mid, method, params, timeout=10):
                b = json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}, ensure_ascii=False).encode("utf-8")
                with opener.open(urllib.request.Request(url, data=b, headers=h2, method="POST"), timeout=timeout) as rr:
                    return parse_mcp_body(rr.read(262144).decode("utf-8", errors="replace"))
            try:
                p2 = _post_rpc(2, "tools/list", {}, timeout=10)
                if isinstance(p2, dict):
                    tools, tool_schemas = norm_tools((p2.get("result") or {}).get("tools"))
            except Exception:
                pass
            try:
                p_res = _post_rpc(3, "resources/list", {}, timeout=5)
                if isinstance(p_res, dict):
                    resources = norm_resources((p_res.get("result") or {}).get("resources"))
            except Exception:
                pass
            try:
                p_pr = _post_rpc(4, "prompts/list", {}, timeout=5)
                if isinstance(p_pr, dict):
                    prompts = norm_prompts((p_pr.get("result") or {}).get("prompts"))
            except Exception:
                pass
            if call_tool and call_tool.get("name"):
                try:
                    p3 = _post_rpc(5, "tools/call", {"name": str(call_tool["name"]), "arguments": call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {}}, timeout=24)
                    call_output = fmt_rpc_outcome(p3)
                except Exception as ce:
                    call_output = {"ok": False, "text": f"工具试调异常：{ce}"}
            if read_res and read_res.get("uri"):
                try:
                    p4 = _post_rpc(6, "resources/read", {"uri": str(read_res["uri"])}, timeout=15)
                    res_output = fmt_rpc_outcome(p4)
                except Exception as re_exc:
                    res_output = {"ok": False, "text": f"读取资源异常：{re_exc}"}
            if get_pr and get_pr.get("name"):
                try:
                    p5 = _post_rpc(7, "prompts/get", {"name": str(get_pr["name"]), "arguments": get_pr.get("arguments") if isinstance(get_pr.get("arguments"), dict) else {}}, timeout=15)
                    prompt_output = fmt_rpc_outcome(p5)
                except Exception as pe_exc:
                    prompt_output = {"ok": False, "text": f"获取模板异常：{pe_exc}"}
            ms = int((time.monotonic() - t0) * 1000)
            print(json.dumps({
                "ok": True,
                "status": status,
                "transport": "streamable-http",
                "protocolVersion": proto_ver,
                "serverInfo": server_info,
                "latencyMs": ms,
                "tools": tools,
                "toolSchemas": tool_schemas,
                "resources": resources,
                "prompts": prompts,
                "callOutput": call_output,
                "resourceOutput": res_output,
                "promptOutput": prompt_output,
                "message": f"连接成功（耗时 {ms} ms，发现 {len(tools)} 工具 / {len(resources)} 资源 / {len(prompts)} 模板）",
            }, ensure_ascii=False))
            return
        print(json.dumps({
            "ok": False,
            "status": status,
            "latencyMs": ms,
            "message": f"目标地址已连通（HTTP {status}），但未返回标准 MCP 握手响应，请核对接口路径或传输协议（Streamable HTTP / SSE）",
        }, ensure_ascii=False))
    except urllib.error.HTTPError as e:
        ms = int((time.monotonic() - t0) * 1000)
        code = int(getattr(e, "code", 0) or 0)
        err_txt = ""
        try:
            err_txt = e.read(2048).decode("utf-8", errors="replace")
        except Exception:
            pass
        if "redirects disabled" in str(getattr(e, "msg", "")):
            msg = "安全策略拦截：连接器测试禁止跟随跨地址重定向跳转"
        elif code in (401, 403) and ("egress" in err_txt.lower() or "白名单" in err_txt or "forbidden" in err_txt.lower() and not extra_headers):
            msg = "该地址未在平台联网访问允许范围内，请联系管理员核对联网访问策略"
        elif code in (401, 403):
            msg = f"目标服务拒绝访问（HTTP {code}），请检查认证请求头或联网访问白名单"
        else:
            msg = f"目标服务返回异常状态（HTTP {code}），请检查接口地址是否正确"
        print(json.dumps({"ok": False, "status": code, "latencyMs": ms, "message": msg}, ensure_ascii=False))
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        reason = str(e)
        if "blocked local" in reason:
            msg = "安全策略拦截：禁止探测本地回环或元数据地址"
        elif "403" in reason or "Tunnel connection failed" in reason:
            msg = "连接被平台联网访问策略拦截，请联系管理员将该地址加入允许名单"
        elif "timed out" in reason.lower():
            msg = "连接目标服务超时，请检查地址与端口是否可达"
        else:
            msg = f"无法连接目标服务：{reason[:180]}"
        print(json.dumps({"ok": False, "status": 0, "latencyMs": ms, "message": msg}, ensure_ascii=False))

main()
`

const STDIO_FORBIDDEN_ENV = new Set([
  'LD_PRELOAD',
  'LD_LIBRARY_PATH',
  'NODE_OPTIONS',
  'PYTHONPATH',
  'PYTHONSTARTUP',
  'BASH_ENV',
  'ENV',
  'JUPYTERHUB_API_TOKEN',
  'DSH_PLATFORM_API_TOKEN',
  'DSH_SERVICE_TOKEN',
  'DSH_PLATFORM_SECRET',
  'LITELLM_MASTER_KEY',
  'DATABASE_URL',
])

function buildSafeStdioEnv(rawEnv = {}) {
  const out = {}
  for (const k of ['PATH', 'HOME', 'LANG', 'LC_ALL', 'TMPDIR', 'USER', 'TZ', 'DSH_OPEN_API_URL']) {
    if (process.env[k]) out[k] = process.env[k]
  }
  if (rawEnv && typeof rawEnv === 'object') {
    for (const [k, v] of Object.entries(rawEnv)) {
      const sk = String(k || '').trim()
      if (!sk || STDIO_FORBIDDEN_ENV.has(sk.toUpperCase())) continue
      out[sk] = String(v ?? '')
    }
  }
  return out
}

function isTrustedTokenOrigin(targetUrl) {
  try {
    const u = new URL(String(targetUrl || '').trim())
    const p = new URL(PLATFORM)
    if (u.origin === p.origin) return true
    if (u.origin === 'http://127.0.0.1:18935' || u.origin === 'http://localhost:18935') return true
    return false
  } catch {
    return false
  }
}

function isPlatformWorkshopBridgeUrl(targetUrl) {
  try {
    const u = new URL(String(targetUrl || '').trim())
    const p = new URL(PLATFORM)
    return u.origin === p.origin && /^\/api\/workshop\/mcp-bridge\/\d+\/mcp$/.test(u.pathname)
  } catch {
    return false
  }
}

function expandHeaderValForUrl(rawVal, targetUrl) {
  let out = String(rawVal || '').replaceAll('${DSH_PLATFORM_URL}', PLATFORM)
  if (isTrustedTokenOrigin(targetUrl) && TOKEN) {
    out = out.replaceAll('${JUPYTERHUB_API_TOKEN}', TOKEN)
  }
  return out
}

async function probeRemoteConnector({
  transport = 'streamable-http',
  url,
  headers,
  command,
  args,
  env,
  cwd,
  workshopId,
  callTool = null,
  readResource = null,
  getPrompt = null,
}) {
  const cleanTransport = String(transport || 'streamable-http').trim().toLowerCase()
  const finalTransport =
    cleanTransport === 'stdio' ? 'stdio' : cleanTransport === 'sse' ? 'sse' : 'streamable-http'

  let probePayload = null
  if (finalTransport === 'stdio') {
    let storedEnv = {}
    const rawEnvObj = Array.isArray(env)
      ? env
      : env && typeof env === 'object'
        ? Object.entries(env).map(([k, v]) => ({ key: k, value: v }))
        : []
    if (workshopId && rawEnvObj.some((r) => r && (r.useStoredSecret || r.value === '******'))) {
      const wsData = await fetchMyWorkshop()
      const found = (wsData.items || []).find(
        (w) => String(w.id) === String(workshopId) && w.category === 'mcp',
      )
      if (found && found.spec && typeof found.spec.env === 'object') {
        storedEnv = found.spec.env
      }
    }
    const mergedEnv = {}
    for (const r of rawEnvObj) {
      const k = String((r && r.key) || '').trim()
      if (!k || STDIO_FORBIDDEN_ENV.has(k.toUpperCase())) continue
      if (r.value && r.value !== '******') {
        mergedEnv[k] = String(r.value)
      } else if ((r.useStoredSecret || r.value === '******') && storedEnv[k] !== undefined) {
        mergedEnv[k] = String(storedEnv[k])
      }
    }
    probePayload = {
      transport: 'stdio',
      command: String(command || '').trim(),
      args: Array.isArray(args) ? args.map(String) : [],
      env: mergedEnv,
      cwd: String(cwd || WS_ROOT).trim(),
      call_tool: callTool && typeof callTool === 'object' ? callTool : null,
      read_resource: readResource && typeof readResource === 'object' ? readResource : null,
      get_prompt: getPrompt && typeof getPrompt === 'object' ? getPrompt : null,
    }
  } else {
    const expandedUrl = String(url || '')
      .trim()
      .replaceAll('${DSH_PLATFORM_URL}', PLATFORM)
    const isPlatformWorkshopBridge = isPlatformWorkshopBridgeUrl(expandedUrl)
    let cleanUrl = expandedUrl
    if (!isPlatformWorkshopBridge) {
      const policyVerdict = await checkConnectorEgressAllowed(expandedUrl)
      if (!policyVerdict.ok) {
        return {
          ok: false,
          status: policyVerdict.status || 0,
          latencyMs: 0,
          message: policyVerdict.message,
        }
      }
      cleanUrl = policyVerdict.cleanUrl
    }
    const mergedHeaders = {}
    if (isPlatformWorkshopBridge && TOKEN) {
      mergedHeaders.Authorization = `token ${TOKEN}`
    }
    let storedHeaders = {}
    const rows = Array.isArray(headers) ? headers : []
    if (workshopId && rows.some((r) => r && r.useStoredSecret && !r.value)) {
      const wsData = await fetchMyWorkshop()
      const found = (wsData.items || []).find(
        (w) => String(w.id) === String(workshopId) && w.category === 'mcp',
      )
      if (found && found.spec && typeof found.spec.headers === 'object') {
        storedHeaders = found.spec.headers
      }
    }
    for (const r of rows) {
      const k = String((r && r.key) || '').trim()
      if (!k || k.toLowerCase().startsWith('x-dsh-')) continue
      if (r.value) {
        mergedHeaders[k] = expandHeaderValForUrl(r.value, cleanUrl)
      } else if (r.useStoredSecret && storedHeaders[k]) {
        mergedHeaders[k] = expandHeaderValForUrl(storedHeaders[k], cleanUrl)
      }
    }
    probePayload = {
      transport: finalTransport,
      url: cleanUrl,
      headers: mergedHeaders,
      trusted_platform_bridge: isPlatformWorkshopBridge,
      call_tool: callTool && typeof callTool === 'object' ? callTool : null,
      read_resource: readResource && typeof readResource === 'object' ? readResource : null,
      get_prompt: getPrompt && typeof getPrompt === 'object' ? getPrompt : null,
    }
  }

  const { JUPYTERHUB_API_TOKEN: _dropProbeTok, ...cleanProbeEnv } = process.env
  return new Promise((resolve) => {
    let stdout = ''
    const child = spawn('python3', ['-c', CONNECTOR_PROBE_PY], {
      env: { ...cleanProbeEnv, PYTHONIOENCODING: 'utf-8' },
      stdio: ['pipe', 'pipe', 'pipe'],
    })
    const timer = setTimeout(() => {
      try {
        child.kill('SIGKILL')
      } catch {}
    }, 35_000)
    child.stdout.on('data', (chunk) => {
      if (stdout.length < 262_144) stdout += chunk.toString('utf8')
    })
    child.on('error', () => {
      clearTimeout(timer)
      resolve({ ok: false, status: 0, latencyMs: 0, message: '连接测试组件暂时不可用' })
    })
    child.on('close', () => {
      clearTimeout(timer)
      try {
        const parsed = JSON.parse(stdout.trim())
        resolve(parsed)
      } catch {
        resolve({ ok: false, status: 0, latencyMs: 0, message: '连接测试未收到有效响应，请核对目标配置' })
      }
    })
    try {
      child.stdin.write(JSON.stringify(probePayload))
      child.stdin.end()
    } catch {
      clearTimeout(timer)
      resolve({ ok: false, status: 0, latencyMs: 0, message: '发送连接测试请求失败' })
    }
  })
}

const HOST_SERVICE_SIGNAL_RE =
  /\b(?:connection|fetch\.register|agentTools|mcpManager|commands|agentPresets|systemPrompt|import\s*\(|require\s*\(|node:)\b/

function detectRequiresHostBoot(pkgRoot, manifest = {}, spec = {}) {
  const dshMeta = manifest && typeof manifest.dsh === 'object' ? manifest.dsh : {}
  if (dshMeta.requiresHostBoot === true || spec.requiresHostBoot === true) return true
  if (dshMeta.requiresHostBoot === false) return false
  const hasExternalBackend = Boolean(
    (dshMeta.backend && (dshMeta.backend.serviceName || dshMeta.backend.name)) ||
      spec.managedService ||
      spec.managed_service,
  )
  if (hasExternalBackend) return false
  if (spec.hasHostService === true) return true

  const hasPatch = Boolean(
    (dshMeta.bundle && dshMeta.bundle.patch) ||
      (pkgRoot && existsSync(join(pkgRoot, 'cordis.patch.yml'))) ||
      (pkgRoot && existsSync(join(pkgRoot, 'cordis.patch.yaml'))),
  )
  if (!hasPatch) return false

  const deps = manifest && typeof manifest.dependencies === 'object' ? manifest.dependencies : {}
  if (Object.keys(deps).some((k) => k && k !== '@dsh-web/ui')) return true

  const mainRel = String(manifest.main || 'host.js').replace(/^\.\//, '').replace(/^\/+/, '')
  if (pkgRoot && mainRel && !mainRel.split('/').includes('..')) {
    const absRoot = resolve(pkgRoot)
    const rootPrefix = absRoot.endsWith(sep) ? absRoot : absRoot + sep
    const hostPath = resolve(absRoot, mainRel)
    if (hostPath.startsWith(rootPrefix) && existsSync(hostPath)) {
      try {
        const rawHost = readFileSync(hostPath, 'utf8')
        const stripped = rawHost.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '')
        if (HOST_SERVICE_SIGNAL_RE.test(stripped)) return true
      } catch {}
    }
  }
  return false
}

function resolveClientBundleFromDir(pkgRoot, spec = {}) {
  if (!existsSync(pkgRoot)) return null
  let manifest = {}
  const pkgJsonPath = join(pkgRoot, 'package.json')
  if (existsSync(pkgJsonPath)) {
    try {
      manifest = JSON.parse(readFileSync(pkgJsonPath, 'utf8'))
    } catch {}
  }
  const expClient = manifest && manifest.exports && manifest.exports['./client']
  const rawRel =
    (typeof expClient === 'string' ? expClient : expClient && expClient.default) ||
    (manifest && manifest.dsh && manifest.dsh.client && manifest.dsh.client.entry) ||
    './lib/client.js'
  const cleanRel = String(rawRel).replace(/^\.\//, '').replace(/^\/+/, '')
  if (!cleanRel || cleanRel.split('/').includes('..')) {
    return { error: '应用客户端入口声明非法', status: 400 }
  }
  const absRoot = resolve(pkgRoot)
  const rootPrefix = absRoot.endsWith(sep) ? absRoot : absRoot + sep
  const clientPath = resolve(absRoot, cleanRel)
  if (!clientPath.startsWith(rootPrefix) || !existsSync(clientPath)) {
    return { error: '该应用包不含前端客户端模块（package/lib/client.js）', status: 404 }
  }
  return {
    code: readFileSync(clientPath, 'utf8'),
    manifest,
    requiresHostBoot: detectRequiresHostBoot(pkgRoot, manifest, spec),
  }
}

function normalizeSkillMarkdown(rawMd, skillId, rowMeta = {}) {
  const trimmed = String(rawMd || '').replace(/^\uFEFF/, '').trim()
  if (!trimmed) return ''
  const safeName = sanitizeSkillDirName(skillId)
  const fallbackDesc = String(rowMeta.description || rowMeta.title || safeName)
    .replace(/\r?\n/g, ' ')
    .trim()
    .slice(0, 1024)
  const fmMatch = trimmed.match(/^[ \t]*---[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*---[ \t]*(?:\r?\n|$)/)
  if (fmMatch) {
    let fmBlock = fmMatch[1]
    const body = trimmed.slice(fmMatch[0].length).replace(/^\s+/, '')
    if (/^name\s*:/m.test(fmBlock)) {
      fmBlock = fmBlock.replace(/^name\s*:.*$/m, `name: ${safeName}`)
    } else {
      fmBlock = `name: ${safeName}\n${fmBlock}`
    }
    if (!/^description\s*:/m.test(fmBlock)) {
      fmBlock = `${fmBlock}\ndescription: ${JSON.stringify(fallbackDesc || safeName)}`
    }
    return body ? `---\n${fmBlock.trim()}\n---\n\n${body}\n` : `---\n${fmBlock.trim()}\n---\n`
  }
  return `---\nname: ${safeName}\ndescription: ${JSON.stringify(fallbackDesc || safeName)}\n---\n\n${trimmed}\n`
}

function computeSkillContentStamp(version, normalizedMd, extraFiles) {
  const h = createHash('sha256')
  h.update(String(version || '1.0.0'))
  h.update('\0')
  h.update(String(normalizedMd || ''))
  for (const f of extraFiles || []) {
    if (!f || !f.path) continue
    h.update('\0')
    h.update(String(f.path))
    h.update('\0')
    h.update(String(f.content_b64 || ''))
  }
  return h.digest('hex')
}

function installCatalogSkill(ctx, item, spec, row = {}) {
  const registry = String((spec && spec.registry) || '').replace(/\/$/, '')
  const version = spec && spec.version
  const extraFiles = Array.isArray(spec && spec.files) ? spec.files : []
  if (registry && version) {
    const dest = skillDir(item)
    const installedPkgPath = join(dest, 'package.json')
    if (existsSync(join(dest, 'SKILL.md')) && existsSync(installedPkgPath)) {
      try {
        const installedPkg = JSON.parse(readFileSync(installedPkgPath, 'utf8'))
        if (
          installedPkg &&
          String(installedPkg.version || '').trim() === String(version).trim()
        ) {
          return true
        }
      } catch {}
    }
    const meta = spawnSync(
      'npm',
      ['view', `${item}@${version}`, 'dist.tarball', '--registry', registry],
      { encoding: 'utf8', timeout: 30_000 },
    )
    const url = (meta.stdout || '').trim().split('\n').pop()
    if (meta.status === 0 && url && url.startsWith('http')) {
      const dir = mkdtempSync(join(tmpdir(), 'dsh-skill-'))
      try {
        const tgz = join(dir, 'pkg.tgz')
        const got = spawnSync('curl', ['-fsSL', '-o', tgz, url], { timeout: 60_000 })
        if (got.status === 0) {
          const un = spawnSync('tar', ['-xzf', tgz, '-C', dir], { timeout: 30_000 })
          if (un.status === 0) {
            mkdirSync(SKILLS_DIR, { recursive: true })
            rmSync(dest, { recursive: true, force: true })
            spawnSync('cp', ['-Rf', join(dir, 'package'), dest])
            const unpackedSkillMd = join(dest, 'SKILL.md')
            if (existsSync(unpackedSkillMd)) {
              const cleaned = normalizeSkillMarkdown(readFileSync(unpackedSkillMd, 'utf8'), item, row)
              writeFileSync(unpackedSkillMd, cleaned, 'utf8')
            }
            writeSkillExtraFiles(dest, extraFiles)
            if (existsSync(unpackedSkillMd)) return true
          }
        }
      } finally {
        rmSync(dir, { recursive: true, force: true })
      }
    } else {
      ctx.logger.warn(`dsh-web-market: ${item} tarball 地址取不到，尝试回退内联 SKILL.md`)
    }
  }
  if (spec && typeof spec.skill_md === 'string' && spec.skill_md.trim()) {
    const dest = skillDir(item)
    const normalizedMd = normalizeSkillMarkdown(spec.skill_md, item, row)
    const skillMdFile = join(dest, 'SKILL.md')
    const verFile = join(dest, '.skill-version')
    const targetVer = computeSkillContentStamp(version, normalizedMd, extraFiles)
    if (existsSync(skillMdFile) && existsSync(verFile)) {
      try {
        if (
          readFileSync(verFile, 'utf8').trim() === targetVer &&
          readFileSync(skillMdFile, 'utf8') === normalizedMd
        ) {
          return true
        }
      } catch {}
    }
    rmSync(dest, { recursive: true, force: true })
    mkdirSync(dest, { recursive: true })
    writeFileSync(skillMdFile, normalizedMd, 'utf8')
    writeSkillExtraFiles(dest, extraFiles)
    writeFileSync(verFile, `${targetVer}\n`, 'utf8')
    return true
  }
  return false
}

function installPersonalWorkshopSkill(wsRow) {
  const dest = skillDir(`custom-${wsRow.slug}`)
  const spec = wsRow.spec || {}
  const normalizedMd = normalizeSkillMarkdown(
    spec.skill_md,
    `custom-${wsRow.slug}`,
    { title: wsRow.title, description: wsRow.description },
  )
  if (!normalizedMd) return false
  rmSync(dest, { recursive: true, force: true })
  mkdirSync(dest, { recursive: true })
  writeFileSync(join(dest, 'SKILL.md'), normalizedMd, 'utf8')
  writeSkillExtraFiles(dest, spec.files)
  return true
}

function reconcileSkills(ctx, wantedKeys) {
  let prev = []
  try {
    prev = JSON.parse(readFileSync(STATE_FILE, 'utf8'))
  } catch {}
  const toPrune = new Set([...prev, ...RETIRED_BUILTIN_IDS])
  for (const key of toPrune) {
    if (wantedKeys.has(key)) continue
    const dest = skillDir(key)
    if (dest.startsWith(`${SKILLS_DIR}${sep}`) && existsSync(dest)) {
      rmSync(dest, { recursive: true, force: true })
    }
  }
  try {
    mkdirSync(SKILLS_DIR, { recursive: true })
    writeFileSync(STATE_FILE, JSON.stringify([...wantedKeys]) + '\n')
  } catch (e) {
    ctx.logger.warn(`dsh-web-market: 状态文件写失败: ${e}`)
  }
}

function profileDeps() {
  try {
    return JSON.parse(readFileSync(PROFILE_PKG, 'utf8')).dependencies || {}
  } catch {
    return {}
  }
}

function profilePluginVersions() {
  const deps = profileDeps()
  const out = {}
  for (const [k, rawV] of Object.entries(deps)) {
    const vStr = String(rawV || '').trim()
    if (!vStr) continue
    const isPersonalFileDep = vStr.startsWith('file:') && vStr.includes('.cache/workshop-bundles/')
    if (vStr.startsWith('file:') && !isPersonalFileDep) continue
    let resolved = isPersonalFileDep ? '' : vStr.replace(/^[\^~]/, '')
    try {
      const nmPkgJson = join(
        DSH_HOME,
        'profiles',
        'web',
        'node_modules',
        ...k.split('/'),
        'package.json',
      )
      if (existsSync(nmPkgJson)) {
        const parsed = JSON.parse(readFileSync(nmPkgJson, 'utf8'))
        if (parsed && parsed.version) resolved = String(parsed.version).trim()
      }
    } catch {}
    out[k] = resolved
  }
  return out
}

const SAFE_PKG_RE = /^(?:@[a-z0-9._-]+\/)?[a-z0-9._-]+$/i
const APP_CLIENT_CACHE_DIR = join(DSH_HOME, '.cache', 'app-clients')
const appClientBundleCache = new Map() // key: `${pkg}@${version}` -> { code, manifest }

function cacheBundleInMemory(cacheKey, cached) {
  if (appClientBundleCache.size > 32 && !appClientBundleCache.has(cacheKey)) {
    const oldest = appClientBundleCache.keys().next().value
    if (oldest) appClientBundleCache.delete(oldest)
  }
  appClientBundleCache.set(cacheKey, cached)
}

function normalizeAppEntry(row, staticVersions = {}) {
  const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
  const version = String(row.version || spec.version || '1.0.0')
  const managedService = String(
    row.managedService || spec.managedService || spec.managed_service || '',
  ).trim()
  const managedGatewayPrefix = String(
    row.managedGatewayPrefix ||
      spec.managedGatewayPrefix ||
      (managedService ? `/services/platform/apps/${managedService}` : ''),
  ).trim()
  const staticBootVersion = String(staticVersions[row.item] || '')
  const requiresHostBoot = Boolean(row.requiresHostBoot || spec.requiresHostBoot)
  const hasHostService = Boolean(
    requiresHostBoot || (!managedService && (row.hasHostService || spec.hasHostService)),
  )
  return {
    item: row.item,
    category: 'app',
    kind: row.kind || 'plugin',
    title: row.title || (spec.market && spec.market.title) || row.item,
    description: row.description || (spec.market && spec.market.description) || '',
    version,
    staticBootVersion,
    requiresHostBoot,
    hasHostService,
    managedService,
    managedGatewayPrefix,
    spec: {
      ...spec,
      version,
      ...(hasHostService ? { hasHostService: true } : {}),
      ...(requiresHostBoot ? { requiresHostBoot: true } : {}),
      ...(managedService ? { managedService, managedGatewayPrefix } : {}),
    },
  }
}

function encodeNpmPackagePath(pkg) {
  return String(pkg || '')
    .split('/')
    .map((seg, idx) =>
      idx === 0 && seg.startsWith('@') ? `@${encodeURIComponent(seg.slice(1))}` : encodeURIComponent(seg),
    )
    .join('/')
}

function mergePersonalApps(marketApps, activeWorkshop, staticVersions = {}) {
  const seen = new Set((marketApps || []).map((a) => a && a.item).filter(Boolean))
  const out = [...(marketApps || [])]
  for (const ws of activeWorkshop || []) {
    if (!ws || ws.category !== 'app' || ws.status === 'banned') continue
    const sp = ws.spec && typeof ws.spec === 'object' ? ws.spec : {}
    if (sp.has_service || !sp.package_name || !sp.tarball_rel) continue
    const pkg = String(sp.package_name).trim()
    if (!pkg || seen.has(pkg)) continue
    seen.add(pkg)
    out.push(
      normalizeAppEntry(
        {
          item: pkg,
          category: 'app',
          kind: 'plugin',
          title: ws.title || pkg,
          description: ws.description || '',
          version: sp.version || '0.1.0',
          hasHostService: Boolean(sp.has_host_service),
          requiresHostBoot: Boolean(sp.requires_host_boot),
          spec: {
            ...sp,
            appKind: 'business-app',
            personal: true,
            workshopId: ws.id,
            tarballSha256: sp.tarball_sha256 || '',
            tarballUrl: sp.tarball_url || `/api/instance/workshop-bundles/${ws.id}/tarball`,
          },
        },
        staticVersions,
      ),
    )
  }
  return out
}

async function fetchPersonalAppClient(appMeta) {
  const sp = (appMeta && appMeta.spec) || {}
  const wsId = sp.workshopId
  const sha = String(sp.tarballSha256 || sp.tarball_sha256 || appMeta.version || '1').slice(0, 16)
  const exactKey = `personal-${wsId}-${sha}`
  if (appClientBundleCache.has(exactKey)) {
    return { ok: true, ...appClientBundleCache.get(exactKey) }
  }
  const tarballPath = sp.tarballUrl || `/api/instance/workshop-bundles/${wsId}/tarball`
  const fullUrl = tarballPath.startsWith('http') ? tarballPath : `${PLATFORM}${tarballPath}`
  let tgzBytes
  try {
    const r = await fetch(fullUrl, {
      headers: TOKEN ? { Authorization: `token ${TOKEN}` } : {},
      signal: AbortSignal.timeout(20_000),
    })
    if (!r.ok) {
      return { ok: false, status: r.status, error: `拉取个人扩展包失败（HTTP ${r.status}）` }
    }
    tgzBytes = Buffer.from(await r.arrayBuffer())
  } catch (err) {
    return { ok: false, status: 502, error: `连接平台拉取个人扩展包失败：${String(err?.message || err)}` }
  }
  const dir = mkdtempSync(join(tmpdir(), 'dsh-personal-app-'))
  try {
    const tgzPath = join(dir, 'pkg.tgz')
    writeFileSync(tgzPath, tgzBytes)
    const un = spawnSync('tar', ['-xzf', tgzPath, '-C', dir], { timeout: 15_000 })
    if (un.status !== 0) {
      return { ok: false, status: 502, error: '解包个人应用制品失败' }
    }
    const resolved = resolveClientBundleFromDir(join(dir, 'package'), sp)
    if (!resolved || resolved.error) {
      return {
        ok: false,
        status: (resolved && resolved.status) || 404,
        error: (resolved && resolved.error) || '个人应用包不含前端客户端模块（package/lib/client.js）',
      }
    }
    const cached = {
      code: resolved.code,
      manifest: resolved.manifest,
      requiresHostBoot: Boolean(resolved.requiresHostBoot),
    }
    cacheBundleInMemory(exactKey, cached)
    return { ok: true, ...cached }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

async function fetchAppClientFromRegistry(appMeta) {
  if (appMeta && appMeta.spec && appMeta.spec.personal && appMeta.spec.workshopId) {
    return fetchPersonalAppClient(appMeta)
  }
  const pkg = appMeta.item
  const version = appMeta.version || '1.0.0'
  const exactKey = `${pkg}@${version}`

  // 1. 进程内存缓存直接命中（零网络请求）
  if (appClientBundleCache.has(exactKey)) {
    return { ok: true, ...appClientBundleCache.get(exactKey) }
  }

  // 2. 持久卷已安装的 web profile node_modules 直接命中（零网络请求）
  const profilePkgRoot = join(DSH_HOME, 'profiles', 'web', 'node_modules', ...pkg.split('/'))
  const localProfileBundle = resolveClientBundleFromDir(profilePkgRoot, appMeta.spec || {})
  if (
    localProfileBundle &&
    !localProfileBundle.error &&
    localProfileBundle.manifest &&
    String(localProfileBundle.manifest.version || '').trim() === String(version).trim()
  ) {
    cacheBundleInMemory(exactKey, localProfileBundle)
    return { ok: true, ...localProfileBundle }
  }

  // 3. 持久卷动态客户端落盘缓存命中（跨容器销毁冷重启同样零网络请求）
  const safeDiskKey = exactKey.replace(/[^a-zA-Z0-9._@-]/g, '_')
  const diskCacheFile = join(APP_CLIENT_CACHE_DIR, `${safeDiskKey}.json`)
  if (existsSync(diskCacheFile)) {
    try {
      const diskCached = JSON.parse(readFileSync(diskCacheFile, 'utf8'))
      if (
        diskCached &&
        diskCached.version === version &&
        typeof diskCached.code === 'string' &&
        diskCached.code.trim()
      ) {
        const cachedManifest = diskCached.manifest || {}
        const inferredRequiresHostBoot =
          typeof diskCached.requiresHostBoot === 'boolean'
            ? diskCached.requiresHostBoot
            : detectRequiresHostBoot('', cachedManifest, appMeta.spec || {})
        const cached = {
          code: diskCached.code,
          manifest: cachedManifest,
          requiresHostBoot: inferredRequiresHostBoot,
        }
        cacheBundleInMemory(exactKey, cached)
        return { ok: true, ...cached }
      }
    } catch {}
  }

  const registry = String(
    (appMeta.spec && appMeta.spec.registry) || process.env.DSH_NPM_REGISTRY || 'http://verdaccio:4873',
  ).replace(/\/$/, '')
  const quotedPkg = encodeNpmPackagePath(pkg)

  let tarballUrl = ''
  try {
    const metaResp = await fetch(`${registry}/${quotedPkg}`, {
      signal: AbortSignal.timeout(10_000),
    })
    if (metaResp.ok) {
      const metaJson = await metaResp.json()
      const versions = (metaJson && metaJson.versions) || {}
      const latestTag = metaJson && metaJson['dist-tags'] && metaJson['dist-tags'].latest
      const verObj = versions[version] || (latestTag ? versions[latestTag] : null)
      if (verObj && verObj.dist) {
        tarballUrl = String(verObj.dist.tarball || '').trim()
      }
    }
  } catch {}

  if (tarballUrl) {
    try {
      const regOrigin = new URL(registry).origin
      const tb = new URL(tarballUrl)
      if (tb.origin !== regOrigin) {
        tarballUrl = `${regOrigin}${tb.pathname}${tb.search}`
      }
    } catch {}
  } else {
    const unscoped = pkg.split('/').pop()
    tarballUrl = `${registry}/${quotedPkg}/-/${unscoped}-${version}.tgz`
  }

  let tgzBytes
  try {
    const tbResp = await fetch(tarballUrl, { signal: AbortSignal.timeout(20_000) })
    if (!tbResp.ok) {
      return { ok: false, status: 502, error: `从制品库拉取应用包失败（HTTP ${tbResp.status}）` }
    }
    tgzBytes = Buffer.from(await tbResp.arrayBuffer())
  } catch (err) {
    return { ok: false, status: 502, error: `连接内部制品库失败：${String(err?.message || err)}` }
  }

  const dir = mkdtempSync(join(tmpdir(), 'dsh-app-client-'))
  try {
    const tgzPath = join(dir, 'pkg.tgz')
    writeFileSync(tgzPath, tgzBytes)
    const un = spawnSync('tar', ['-xzf', tgzPath, '-C', dir], { timeout: 15_000 })
    if (un.status !== 0) {
      return { ok: false, status: 502, error: '解包应用制品失败' }
    }
    const resolved = resolveClientBundleFromDir(join(dir, 'package'), appMeta.spec || {})
    if (!resolved || resolved.error) {
      return {
        ok: false,
        status: (resolved && resolved.status) || 404,
        error: (resolved && resolved.error) || '该应用包不含前端客户端模块（package/lib/client.js）',
      }
    }
    const cached = {
      code: resolved.code,
      manifest: resolved.manifest,
      requiresHostBoot: Boolean(resolved.requiresHostBoot),
    }
    cacheBundleInMemory(exactKey, cached)
    try {
      mkdirSync(APP_CLIENT_CACHE_DIR, { recursive: true })
      writeFileSync(
        diskCacheFile,
        JSON.stringify({
          version,
          code: cached.code,
          manifest: cached.manifest,
          requiresHostBoot: cached.requiresHostBoot,
        }),
        'utf8',
      )
    } catch {}
    return { ok: true, ...cached }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

export async function apply(ctx) {
  const bootProfilePluginVersions = profilePluginVersions()
  const booted = new Set()
  const mcpHandles = new Map() // name -> { dispose, sig }
  const presetManager = new PresetHotManager(ctx, DSH_HOME)
  const sessionEquipment = new Map() // sessionId -> { skills: [], mcps: [], citations: [] }
  const equipSeqBySession = new Map()
  const stagedDocOwnerByFilename = new Map()
  let availableSkills = []
  let availableMcps = []
  let availableApps = []
  let availablePlugins = []
  let lastBaseDesiredPresets = []

  async function reconcilePresetsAndEmployeeFolders(
    basePresets,
    apps,
    shouldEnsureDiskDirs = false,
  ) {
    const seenPids = new Set(basePresets.map((p) => p.presetId))
    const appEmployees = resolveAuthorizedAppDigitalEmployees(
      apps,
      ctx,
      RETIRED_BUILTIN_IDS,
    ).filter((p) => !seenPids.has(p.presetId))
    const mergedPresets = [...basePresets, ...appEmployees]
    await presetManager.sync(mergedPresets)
    const activeEmployeeFolders = buildActiveEmployeeFolders(mergedPresets)
    globalThis[ENABLED_EMPLOYEE_FOLDERS_SYM] = activeEmployeeFolders
    try {
      mkdirSync(dirname(ENABLED_EMPLOYEE_FOLDERS_FILE), { recursive: true })
      writeFileSync(
        ENABLED_EMPLOYEE_FOLDERS_FILE,
        JSON.stringify(activeEmployeeFolders, null, 2) + '\n',
        'utf8',
      )
      // 累记历史上出现过的数字员工目录名，便于 dsh-web-library 自动清理已退役 0 文件空系统目录
      const seenSet = new Set()
      try {
        if (existsSync(SEEN_EMPLOYEE_FOLDERS_FILE)) {
          const prevSeen = JSON.parse(readFileSync(SEEN_EMPLOYEE_FOLDERS_FILE, 'utf8') || '[]')
          if (Array.isArray(prevSeen)) {
            for (const item of prevSeen) {
              const s = String(item || '').trim()
              if (s) seenSet.add(s)
            }
          }
        }
      } catch {}
      for (const folderName of activeEmployeeFolders) {
        const s = String(folderName || '').trim()
        if (s) seenSet.add(s)
      }
      writeFileSync(
        SEEN_EMPLOYEE_FOLDERS_FILE,
        JSON.stringify([...seenSet].sort(), null, 2) + '\n',
        'utf8',
      )
      // 按需懒创建：仅确保工作空间根目录存在，不再在同步阶段预建空数字员工目录
      if (shouldEnsureDiskDirs) {
        mkdirSync(WS_ROOT, { recursive: true })
      }
    } catch {}
    return activeEmployeeFolders
  }

  let browserCatalogEnabled = true
  let activeEquipSessionKey = 'draft'
  const sessionPresetPlaywright = new Map()
  const isBrowserArmedForKey = (key) => {
    const k = String(key || activeEquipSessionKey || 'draft')
    const eq = sessionEquipment.get(k)
    if (eq && Array.isArray(eq.mcps) && eq.mcps.includes('browser')) return true
    if (sessionPresetPlaywright.get(k) === true) return true
    return false
  }
  const hasAnyRunningBrowserTurn = () => {
    const turnsMap = globalThis[RECENT_TURNS_SYM]
    if (!(turnsMap instanceof Map)) return false
    for (const entry of turnsMap.values()) {
      if (entry && entry.running && isBrowserArmedForKey(entry.sessionId)) return true
    }
    return false
  }
  const waitForBrowserMcpConnected = async (timeoutMs = 8000) => {
    if (!ctx.mcpManager || typeof ctx.mcpManager.watch !== 'function') return
    const ac = new AbortController()
    const timer = setTimeout(() => ac.abort(), timeoutMs)
    try {
      for await (const list of ctx.mcpManager.watch(ac.signal)) {
        const status = list.find((e) => e && e.name === 'browser')?.status
        if (status?.state === 'connected' || status?.state === 'failed') return
      }
    } catch {
      // timeout or aborted
    } finally {
      clearTimeout(timer)
    }
  }
  const syncBrowserMcp = (forceWant = null) => {
    const wantBrowser =
      process.env.DSH_GLOBAL_BROWSER_MCP !== '0' &&
      browserCatalogEnabled &&
      (forceWant === true ||
        (forceWant !== false &&
          (isBrowserArmedForKey(activeEquipSessionKey) || hasAnyRunningBrowserTurn())))
    if (wantBrowser && !mcpHandles.has('browser')) {
      try {
        const dispose = ctx.mcpManager.register('browser', {
          transport: 'streamable-http',
          url: 'http://127.0.0.1:8931/mcp',
        })
        mcpHandles.set('browser', { dispose, sig: 'browser' })
        return true
      } catch {}
    } else if (!wantBrowser && mcpHandles.has('browser')) {
      const entry = mcpHandles.get('browser')
      mcpHandles.delete('browser')
      try {
        entry?.dispose?.()
      } catch {}
    }
    return false
  }

  const hotSyncAll = async () => {
    const [rawMarketItems, wsResp] = await Promise.all([
      fetchInstanceFulfillment(),
      fetchMyWorkshop(),
    ])
    const marketItems = (rawMarketItems || []).filter(
      (r) => r && r.item && !RETIRED_BUILTIN_IDS.has(String(r.item).trim()),
    )
    const workshopItems = wsResp.items || []
    const activeWorkshop = workshopItems.filter((w) => w.status !== 'banned')
    const bannedSlugs = new Set(
      workshopItems.filter((w) => w.status === 'banned' && w.category === 'preset').map((w) => w.slug),
    )

    // 1. 技能对账（目录启用技能［含全员默认内置 skill-platform-help］+ 个人工坊未封禁技能，自动清退退役空壳技能目录）
    const wantedSkills = new Set()
    const nextSkillsMeta = []
    for (const row of marketItems) {
      if (row.kind !== 'skill') continue
      const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
      if (installCatalogSkill(ctx, row.item, spec, row)) {
        wantedSkills.add(row.item)
        booted.add(row.item)
        nextSkillsMeta.push({
          id: row.item,
          title: row.title || row.item,
          source: 'catalog',
          enabled: row.enabled !== false,
        })
      }
    }
    for (const ws of activeWorkshop) {
      if (ws.category !== 'skill') continue
      const key = `custom-${ws.slug}`
      if (installPersonalWorkshopSkill(ws)) {
        wantedSkills.add(key)
        booted.add(key)
        nextSkillsMeta.push({
          id: key,
          title: ws.title,
          source: 'workshop',
          enabled: true,
        })
      }
    }
    reconcileSkills(ctx, wantedSkills)
    availableSkills = nextSkillsMeta

    // 2. 连接器对账（目录启用连接器［含 browser 受控浏览器显性目录项］+ 个人工坊白名单远程连接器）
    const wantedMcps = new Map()
    const nextMcpsMeta = [
      { id: 'platform', title: '个人资料库检索', source: 'builtin', enabled: true },
    ]
    const hasCatalogBrowserRow = marketItems.some((r) => r && r.kind === 'mcp' && r.item === 'browser')
    if (rawMarketItems.length > 0) {
      browserCatalogEnabled = hasCatalogBrowserRow
    }
    if (!hasCatalogBrowserRow && rawMarketItems.length === 0 && process.env.DSH_GLOBAL_BROWSER_MCP !== '0') {
      nextMcpsMeta.push({ id: 'browser', title: '网页操作（受控浏览器）', source: 'builtin', enabled: true })
    }
    for (const row of marketItems) {
      if (row.kind !== 'mcp') continue
      if (row.item === 'browser') {
        if (process.env.DSH_GLOBAL_BROWSER_MCP !== '0') {
          nextMcpsMeta.push({
            id: 'browser',
            title: row.title || '网页操作（受控浏览器）',
            source: 'catalog',
            enabled: row.enabled !== false,
          })
        }
        continue
      }
      const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
      if (spec.mcp) {
        const rawTr = String(spec.mcp.transport || '').trim().toLowerCase()
        let conf
        if (rawTr === 'stdio' || (!spec.mcp.url && spec.mcp.command)) {
          conf = {
            transport: 'stdio',
            command: String(spec.mcp.command || '').trim(),
            args: Array.isArray(spec.mcp.args) ? spec.mcp.args.map(String) : [],
            env: buildSafeStdioEnv(spec.mcp.env),
            cwd: String(spec.mcp.cwd || WS_ROOT).trim() || WS_ROOT,
          }
        } else {
          const resolvedUrl = String(spec.mcp.url || '').replaceAll('${DSH_PLATFORM_URL}', PLATFORM)
          const trusted = isTrustedTokenOrigin(resolvedUrl)
          const rawConf = JSON.parse(
            JSON.stringify(spec.mcp).replaceAll('${DSH_PLATFORM_URL}', PLATFORM),
          )
          if (trusted && TOKEN && rawConf.headers && typeof rawConf.headers === 'object') {
            for (const [hk, hv] of Object.entries(rawConf.headers)) {
              rawConf.headers[hk] = String(hv || '').replaceAll('${JUPYTERHUB_API_TOKEN}', TOKEN)
            }
          }
          conf = { ...rawConf, url: resolvedUrl }
        }
        wantedMcps.set(row.item, conf)
        nextMcpsMeta.push({
          id: row.item,
          title: row.title || row.item,
          source: 'catalog',
          enabled: row.enabled !== false,
        })
      }
    }
    for (const ws of activeWorkshop) {
      if (ws.category !== 'mcp') continue
      const key = `custom-${ws.slug}`
      const spec = ws.spec || {}
      const wsTransport = String(spec.transport || 'streamable-http').trim().toLowerCase()
      if (wsTransport === 'stdio' && spec.command) {
        wantedMcps.set(key, {
          transport: 'stdio',
          command: String(spec.command).trim(),
          args: Array.isArray(spec.args) ? spec.args.map(String) : [],
          env: buildSafeStdioEnv(spec.env),
          cwd: String(spec.cwd || WS_ROOT).trim() || WS_ROOT,
        })
        nextMcpsMeta.push({ id: key, title: ws.title, source: 'workshop', enabled: true })
      } else if (spec.url) {
        const resolvedUrl = String(spec.url).replaceAll('${DSH_PLATFORM_URL}', PLATFORM)
        const trusted = isTrustedTokenOrigin(resolvedUrl)
        let resolvedHeaders
        if (spec.headers && Object.keys(spec.headers).length) {
          resolvedHeaders = {}
          for (const [hk, hv] of Object.entries(spec.headers)) {
            if (!hk || hk.toLowerCase().startsWith('x-dsh-')) continue
            let val = String(hv || '').replaceAll('${DSH_PLATFORM_URL}', PLATFORM)
            if (trusted && TOKEN) val = val.replaceAll('${JUPYTERHUB_API_TOKEN}', TOKEN)
            resolvedHeaders[hk] = val
          }
        }
        wantedMcps.set(key, {
          transport: wsTransport === 'sse' ? 'sse' : 'streamable-http',
          url: resolvedUrl,
          ...(resolvedHeaders ? { headers: resolvedHeaders } : {}),
        })
        nextMcpsMeta.push({ id: key, title: ws.title, source: 'workshop', enabled: true })
      }
    }

    for (const [mName, entry] of [...mcpHandles.entries()]) {
      if (mName === 'browser') continue
      if (!wantedMcps.has(mName)) {
        mcpHandles.delete(mName)
        booted.delete(mName)
        try {
          entry?.dispose?.()
        } catch {}
      }
    }
    for (const [mName, conf] of wantedMcps.entries()) {
      const nextSig = JSON.stringify(conf)
      const prev = mcpHandles.get(mName)
      if (prev && prev.sig === nextSig) {
        booted.add(mName)
        continue
      }
      if (prev) {
        mcpHandles.delete(mName)
        try {
          prev.dispose?.()
        } catch {}
      }
      try {
        const dispose = ctx.mcpManager.register(mName, conf)
        mcpHandles.set(mName, { dispose, sig: nextSig })
        booted.add(mName)
      } catch (e) {
        ctx.logger.warn(`dsh-web-market: MCP ${mName} 注册失败: ${e}`)
      }
    }
    availableMcps = nextMcpsMeta

    // 3. 数字员工（Preset）对账：目录已启用预设 + 个人工坊自建预设（同步写入 ~/.dsh/custom-presets/）
    const filterActiveCapIds = (arr) =>
      Array.isArray(arr)
        ? arr.map((x) => String(x).trim()).filter((x) => x && !RETIRED_BUILTIN_IDS.has(x))
        : []
    const filterInstalledSkillIds = (arr) =>
      filterActiveCapIds(arr).filter((sid) => {
        if (marketItems.length === 0) return true
        return sid === 'skill-platform-help' || wantedSkills.has(sid)
      })

    const regDefs = (ctx.agentPresets || ctx.get?.('agentPresets'))?.definitions
    const desiredPresets = []
    let standardCatalogOverride = null
    let orderIdx = 10
    for (const row of marketItems) {
      if (row.kind !== 'preset') continue
      const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
      const p = spec && spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec
      const pid = p.presetId || row.item
      if (
        pid === 'platform-guide' ||
        RETIRED_BUILTIN_IDS.has(pid) ||
        RETIRED_BUILTIN_IDS.has(row.item) ||
        RETIRED_BUILTIN_IDS.has(`preset-${pid}`)
      ) {
        continue
      }
      if (row.item === 'preset-standard' || pid === 'standard') {
        const rawPrompt =
          typeof p.systemPrompt === 'string' && p.systemPrompt.trim()
            ? p.systemPrompt.trim()
            : typeof p.prompt === 'string' && p.prompt.trim()
              ? p.prompt.trim()
              : undefined
        standardCatalogOverride = {
          item: row.item || 'preset-standard',
          title: String(row.title || p.title || '').trim() || undefined,
          description: String(row.description || p.description || '').trim() || undefined,
          welcomePrompt: String(p.welcomePrompt || row.description || '').trim() || undefined,
          roleTitle: String(p.roleTitle || '').trim() || undefined,
          avatarChar: String(p.avatarChar || p.avatar || '').trim().slice(0, 1) || undefined,
          avatar: String(p.avatar || p.avatarChar || '').trim().slice(0, 1) || undefined,
          starterPrompts: Array.isArray(p.starterPrompts)
            ? p.starterPrompts.map((s) => String(s || '').trim()).filter(Boolean)
            : undefined,
          systemPrompt: rawPrompt,
          skills: Array.isArray(p.skills) ? filterInstalledSkillIds(p.skills) : undefined,
          mcps: Array.isArray(p.mcps) ? filterActiveCapIds(p.mcps) : undefined,
          kbSpaceIds: Array.isArray(p.kb_space_ids) ? p.kb_space_ids.map(String).filter(Boolean) : undefined,
          playwright: typeof p.playwright === 'boolean' ? p.playwright : undefined,
          ptcEnabled: Boolean(p.ptcEnabled ?? p.ptc_enabled ?? row.ptc_enabled),
          order: typeof p.order === 'number' && Number.isFinite(p.order) ? p.order : 1,
        }
        booted.add(row.item)
        continue
      }
      const isNative = Boolean(p.nativePreset)
      if (isNative && regDefs && typeof regDefs.has === 'function' && !regDefs.has(pid)) {
        continue
      }
      const glyph = p.avatarChar || p.avatar || (row.title || '专').slice(0, 1)
      booted.add(row.item)
      const cleanedMcps = filterActiveCapIds(p.mcps)
      desiredPresets.push({
        presetId: pid,
        item: row.item,
        nativePreset: isNative,
        ...(p.sourceApp ? { appItem: p.sourceApp } : {}),
        title: p.title || row.title || pid,
        avatar: glyph,
        avatarChar: glyph,
        roleTitle: p.roleTitle || '数字员工',
        description: row.description || p.welcomePrompt || '',
        welcomePrompt: p.welcomePrompt || row.description || '',
        starterPrompts: Array.isArray(p.starterPrompts) ? p.starterPrompts : [],
        systemPrompt: isNative ? '' : p.systemPrompt || '',
        skills: filterInstalledSkillIds(p.skills),
        mcps: isNative ? cleanedMcps : cleanedMcps.length > 0 ? cleanedMcps : ['platform'],
        kbSpaceIds: Array.isArray(p.kb_space_ids) ? p.kb_space_ids.map(String).filter(Boolean) : [],
        playwright: Boolean(p.playwright),
        ptcEnabled: Boolean(p.ptcEnabled ?? p.ptc_enabled ?? row.ptc_enabled),
        source: isNative && p.sourceApp ? 'app' : 'catalog',
        order: p.order ?? orderIdx++,
      })
    }

    // 将平台工坊中未封禁的自建数字员工落盘至 ~/.dsh/custom-presets/，并清理已删除或被封禁的残留文件
    for (const bSlug of bannedSlugs) {
      removeCustomPresetFile(DSH_HOME, bSlug)
    }
    const activePresetSlugs = new Set()
    const wsPresetIds = new Set()
    for (const ws of activeWorkshop) {
      if (ws.category !== 'preset') continue
      const p = ws.spec || {}
      const pid = p.presetId || `custom-${ws.slug}`
      const glyph = p.avatarChar || p.avatar || (ws.title || '员').slice(0, 1)
      const cleanedMcps = filterActiveCapIds(p.mcps)
      const meta = {
        presetId: pid,
        slug: ws.slug,
        workshopId: ws.id,
        title: ws.title || p.title || ws.slug,
        avatar: glyph,
        avatarChar: glyph,
        roleTitle: p.roleTitle || '个人自建数字员工',
        description: ws.description || p.welcomePrompt || '',
        welcomePrompt: p.welcomePrompt || ws.description || '',
        starterPrompts: Array.isArray(p.starterPrompts) ? p.starterPrompts : [],
        systemPrompt: p.systemPrompt || '',
        skills: filterInstalledSkillIds(p.skills),
        mcps: cleanedMcps.length > 0 ? cleanedMcps : ['platform'],
        kbSpaceIds: Array.isArray(p.kb_space_ids) ? p.kb_space_ids.map(String).filter(Boolean) : [],
        playwright: Boolean(p.playwright),
        ptcEnabled: Boolean(p.ptcEnabled ?? p.ptc_enabled ?? ws.ptc_enabled),
        source: 'workshop',
        order: 50 + orderIdx++,
      }
      writeCustomPresetFile(DSH_HOME, ws.slug, meta)
      activePresetSlugs.add(ws.slug)
      wsPresetIds.add(pid)
      desiredPresets.push(meta)
    }

    // 对账本地 ~/.dsh/custom-presets/*.json：若平台可达，立即清理已删除或不在存活名录中的本地残留文件；仅离线失联时兜底恢复
    for (const diskMeta of loadCustomPresetFiles(DSH_HOME)) {
      const dSlug = diskMeta.slug || String(diskMeta.presetId || '').replace(/^custom-/, '')
      if (dSlug && bannedSlugs.has(dSlug)) {
        removeCustomPresetFile(DSH_HOME, dSlug)
        continue
      }
      if (wsResp.ok) {
        if (dSlug && !activePresetSlugs.has(dSlug)) {
          removeCustomPresetFile(DSH_HOME, dSlug)
        }
        continue
      }
      if (!wsPresetIds.has(diskMeta.presetId)) {
        desiredPresets.push({ ...diskMeta, source: 'workshop', order: 90 + orderIdx++ })
      }
    }

    availableApps = mergePersonalApps(
      marketItems.filter(isBusinessAppRow).map((r) => normalizeAppEntry(r, bootProfilePluginVersions)),
      activeWorkshop,
      bootProfilePluginVersions,
    )
    availablePlugins = marketItems
      .filter((r) => r && r.category === 'plugin' && r.item)
      .map((r) => r.item)

    const workshopSkillIds = activeWorkshop
      .filter((w) => w && w.category === 'skill' && w.slug)
      .map((w) => `custom-${w.slug}`)
    const workshopMcpIds = activeWorkshop
      .filter((w) => w && w.category === 'mcp' && w.slug && w.spec && (w.spec.url || w.spec.command))
      .map((w) => `custom-${w.slug}`)

    let effectiveStandardSkills
    let effectiveStandardMcps
    const stdOverrideSkills =
      standardCatalogOverride &&
      Array.isArray(standardCatalogOverride.skills) &&
      standardCatalogOverride.skills.length > 0
        ? standardCatalogOverride.skills
        : null
    const stdOverrideMcps =
      standardCatalogOverride &&
      Array.isArray(standardCatalogOverride.mcps) &&
      standardCatalogOverride.mcps.length > 0
        ? standardCatalogOverride.mcps
        : null
    if (marketItems.length > 0) {
      const enabledCatalogSkills = marketItems
        .filter((r) => r && r.kind === 'skill' && r.enabled !== false && r.item)
        .map((r) => String(r.item).trim())
      const enabledCatalogSkillSet = new Set(enabledCatalogSkills)
      const baseSkills = stdOverrideSkills || [...DEFAULT_STANDARD_SKILLS, ...enabledCatalogSkills]
      effectiveStandardSkills = Array.from(
        new Set([
          'skill-platform-help',
          ...baseSkills.filter(
            (sid) => sid === 'skill-platform-help' || enabledCatalogSkillSet.has(sid),
          ),
          ...workshopSkillIds,
        ]),
      )
      const enabledCatalogMcps = marketItems
        .filter((r) => r && r.kind === 'mcp' && r.enabled !== false && r.item)
        .map((r) => String(r.item).trim())
      const enabledCatalogMcpSet = new Set(enabledCatalogMcps)
      const openSvcMcps = enabledCatalogMcps.filter((mid) => mid.startsWith('open-svc-'))
      const baseMcps =
        stdOverrideMcps || [
          ...DEFAULT_STANDARD_MCPS,
          ...enabledCatalogMcps.filter((mid) => mid !== 'browser'),
        ]
      effectiveStandardMcps = Array.from(
        new Set([
          'platform',
          ...baseMcps.filter((mid) => mid === 'platform' || enabledCatalogMcpSet.has(mid)),
          ...openSvcMcps,
          ...workshopMcpIds,
        ]),
      )
    } else {
      effectiveStandardSkills = Array.from(
        new Set([...(stdOverrideSkills || DEFAULT_STANDARD_SKILLS), ...workshopSkillIds]),
      )
      effectiveStandardMcps = Array.from(
        new Set([...(stdOverrideMcps || DEFAULT_STANDARD_MCPS), ...workshopMcpIds]),
      )
    }
    presetManager.setStandardCapabilities({
      ...(standardCatalogOverride || {}),
      skills: effectiveStandardSkills,
      mcps: effectiveStandardMcps,
    })

    await resolveLiveModelTiers(true).catch(() => {})

    lastBaseDesiredPresets = desiredPresets
    await reconcilePresetsAndEmployeeFolders(
      desiredPresets,
      availableApps,
      rawMarketItems.length > 0 || activeWorkshop.length > 0 || availableApps.length > 0,
    )
    syncBrowserMcp()
    return {
      roster: presetManager.getRoster(),
      profilePlugins: Object.keys(bootProfilePluginVersions),
      profilePluginVersions: bootProfilePluginVersions,
      skills: availableSkills,
      mcps: availableMcps,
      apps: availableApps,
      plugins: availablePlugins,
    }
  }

  function persistActiveBrowserSession(sid) {
    if (!sid || sid === 'draft') return
    try {
      mkdirSync('/tmp/dsh-browser', { recursive: true })
      writeFileSync(
        '/tmp/dsh-browser/active-session.json',
        JSON.stringify({ sessionId: String(sid), updatedAt: Date.now() }),
        'utf8',
      )
    } catch {}
  }

  function resolveAgentFolderName(agentObj) {
    let presetId = 'standard'
    try {
      const sess = agentObj?.session || agentObj
      const projVal =
        (typeof sess?.projection === 'function' && sess.projection('agentPreset')) ||
        sess?.projections?.get?.('agentPreset') ||
        sess?.projectionValues?.agentPreset ||
        sess?.header?.agentPreset ||
        ''
      if (projVal && typeof projVal === 'string') presetId = projVal
    } catch {}
    const basePresetId = String(presetId || 'standard').replace(/--ptc$/, '') || 'standard'
    if (!basePresetId || basePresetId === 'standard') {
      return { presetId: 'standard', folderName: '办公助手' }
    }
    const rosterHit = presetManager.getRoster().find((m) => m.presetId === basePresetId)
    if (!rosterHit) {
      return { presetId: 'standard', folderName: '办公助手' }
    }
    const rawTitle = rosterHit.title || '办公助手'
    return {
      presetId: basePresetId,
      folderName: sanitizeEmployeeFolderName(rawTitle),
    }
  }

  function recordAgentTurnActivity(sid, agentObj, status = 'running') {
    if (!sid || sid === 'draft') return
    const turnsMap = globalThis[RECENT_TURNS_SYM]
    const prev = turnsMap.get(sid)
    const resolved = agentObj ? resolveAgentFolderName(agentObj) : null
    const now = Date.now()
    const next = {
      sessionId: sid,
      presetId: resolved?.presetId || prev?.presetId || 'standard',
      folderName: resolved?.folderName || prev?.folderName || '办公助手',
      startedAt: status === 'running' ? (prev?.running ? prev.startedAt : now) : (prev?.startedAt || now),
      endedAt: status === 'idle' ? now : null,
      running: status === 'running',
    }
    turnsMap.set(sid, next)
    if (turnsMap.size > 64) {
      const oldestKey = turnsMap.keys().next().value
      if (oldestKey && oldestKey !== sid) turnsMap.delete(oldestKey)
    }
    try {
      mkdirSync(dirname(RECENT_TURNS_FILE), { recursive: true })
      writeFileSync(
        RECENT_TURNS_FILE,
        JSON.stringify([...turnsMap.values()].slice(-32), null, 2) + '\n',
        'utf8',
      )
    } catch {}
  }

  if (typeof ctx.on === 'function') {
    ctx.on('agent/status', (payload) => {
      const ag = payload?.agent
      const st = payload?.status
      if (ag?.id && (st === 'running' || st === 'idle')) {
        recordAgentTurnActivity(String(ag.id), ag, st)
        if (st === 'idle') {
          syncBrowserMcp()
        }
      }
    })
  }

  // 单轮装备与 @个人资料库引用动态注入系统提示词（严格按会话 ID 隔离，杜绝跨会话串装备）
  const seenAgentSessions = new Set()
  if (ctx.systemPrompt && typeof ctx.systemPrompt.context === 'function') {
    ctx.effect(
      () =>
        ctx.systemPrompt.context({
          name: 'dsh-turn-equipment',
          order: 85,
          required: false,
          text: (assemblyCtx) => {
            const sid = String(
              assemblyCtx?.agent?.session?.id ||
                assemblyCtx?.session?.id ||
                assemblyCtx?.sessionId ||
                assemblyCtx?.agent?.id ||
                '',
            )
            let eq = sid ? sessionEquipment.get(sid) : null
            if (!eq && sid && !seenAgentSessions.has(sid)) {
              // 空白新会话首轮发出瞬间：把草稿态（draft）预挂的胶囊与专员网页权限迁移至该新建会话并清空草稿态
              const draftEq = sessionEquipment.get('draft')
              if (
                draftEq &&
                ((draftEq.skills && draftEq.skills.length) ||
                  (draftEq.mcps && draftEq.mcps.length) ||
                  (draftEq.citations && draftEq.citations.length))
              ) {
                eq = draftEq
                sessionEquipment.set(sid, draftEq)
                sessionEquipment.delete('draft')
              }
              if (sessionPresetPlaywright.has('draft') && !sessionPresetPlaywright.has(sid)) {
                sessionPresetPlaywright.set(sid, sessionPresetPlaywright.get('draft'))
                sessionPresetPlaywright.delete('draft')
              }
              if (activeEquipSessionKey === 'draft') {
                activeEquipSessionKey = sid
              }
            }
            const resolvedTurnRole = resolveAgentFolderName(assemblyCtx?.agent || assemblyCtx)
            if (sid) {
              const turnBasePresetId = String(resolvedTurnRole?.presetId || '').replace(/--ptc$/, '')
              const rosterHit = presetManager
                .getRoster()
                .find((p) => p && (p.presetId || p.id) === turnBasePresetId)
              if (rosterHit?.playwright === true && !sessionPresetPlaywright.has(sid)) {
                sessionPresetPlaywright.set(sid, true)
              }
              seenAgentSessions.add(sid)
              persistActiveBrowserSession(sid)
              recordAgentTurnActivity(sid, assemblyCtx?.agent || assemblyCtx, 'running')
            }
            const activeLines = []
            if (eq) {
              if (Array.isArray(eq.skills) && eq.skills.length) {
                const liveSkillSet = new Set(availableSkills.map((s) => s && s.id).filter(Boolean))
                const allowedEqSkills =
                  liveSkillSet.size > 0 ? eq.skills.filter((sid) => liveSkillSet.has(sid)) : eq.skills
                if (allowedEqSkills.length) {
                  activeLines.push(
                    `[本轮用户显式点亮的技能]：${allowedEqSkills.join('、')}。请立即按该技能规范执行本轮任务。`,
                  )
                }
              }
              if (Array.isArray(eq.mcps) && eq.mcps.length) {
                activeLines.push(
                  `[本轮用户显式启用的工具通道]：${eq.mcps.join('、')}。`,
                )
              }
              if (Array.isArray(eq.citations) && eq.citations.length) {
                const hasAllLib = eq.citations.some(
                  (c) => c && (c.scope === 'all' || c.id === '__library_all__'),
                )
                const folderCites = eq.citations.filter(
                  (c) =>
                    c &&
                    (c.scope === 'folder' || String(c.id || '').startsWith('__folder__:')),
                )
                const publicKbCites = eq.citations.filter(
                  (c) =>
                    c &&
                    (c.scope === 'public_kb' || String(c.id || '').startsWith('__public_kb__:')),
                )
                const docCites = eq.citations.filter(
                  (c) =>
                    c &&
                    (c.id || c.relPath) &&
                    c.scope !== 'all' &&
                    c.scope !== 'folder' &&
                    c.scope !== 'public_kb' &&
                    c.id !== '__library_all__' &&
                    !String(c.id || '').startsWith('__folder__:') &&
                    !String(c.id || '').startsWith('__public_kb__:'),
                )

                if (publicKbCites.length) {
                  const pubIds = publicKbCites
                    .map((c) => String(c.spaceId || String(c.id || '').replace(/^__public_kb__:/, '')).trim())
                    .filter(Boolean)
                  const pubTitles = publicKbCites.map((c) => c.title || c.spaceId).join('、')
                  if (pubIds.length) {
                    activeLines.push(
                      `[本轮已勾选公司公共知识库]：${pubTitles}（public_space_ids=${JSON.stringify(pubIds)}）。请直接调用 \`mcp__platform__library_hybrid_search\` 并传入 \`public_space_ids: ${JSON.stringify(pubIds)}\` 检索公司制度规范，回答时务必标注 \`[公司公共知识库：《文档名》第 X 页]\`，严禁编造未检索到的条款。`,
                    )
                  }
                }

                if (hasAllLib) {
                  const summaryPaths = listWorkspaceRelativeFiles(WS_ROOT, '', 30)
                  const indexHint = summaryPaths.length
                    ? `当前个人资料库已有文件概览：${summaryPaths.join('、')}`
                    : '当前个人资料库暂无文件或正待同步'
                  activeLines.push(
                    `[本轮问答范围：全量个人与共享资料库]：用户已开启全库检索问答（${indexHint}）。请严格遵循「先看地图 → 双路精排 → 按章深读」三步法：先调用 \`mcp__platform__library_browse_index\` 浏览 L0 目录导览与 L1 文档大纲，再调用 \`mcp__platform__library_hybrid_search\` 混合精排召回命中段落，最后对命中的核心章节调用 \`mcp__platform__library_read_section\`（避免整篇倒灌）；每项关键结论须标注 \`[出处：《文档标题》（所属路径）· 章节]\`；严禁编造或暴露 \`/home/dsh\` 等底层路径。`,
                  )
                }

                for (const fc of folderCites) {
                  const folderRel = String(
                    fc.relPath || String(fc.id || '').replace(/^__folder__:/, ''),
                  ).trim()
                  if (!folderRel) continue
                  const inFolder = listWorkspaceRelativeFiles(WS_ROOT, folderRel, 25)
                  const folderFilesHint = inFolder.length
                    ? `目录下文件：${inFolder.join('、')}`
                    : '该目录当前为空'
                  activeLines.push(
                    `[本轮限定检索的资料库文件夹]：「${folderRel}」（${folderFilesHint}）。请优先调用 \`mcp__platform__library_browse_index\`（\`path_prefix="${folderRel}"\`）与 \`mcp__platform__library_hybrid_search\`（\`path_prefix="${folderRel}"\`）并按需 \`mcp__platform__library_read_section\` 精准深读；若该文件夹刚刚上传或需直接读取原始表格/Word/PDF 执行脚本分析，可直接读取工作空间 \`/home/dsh/工作空间/${folderRel}/\` 下的对应文件；回复时统一表述为「资料库 → ${folderRel}」并附上 \`[出处：《文档标题》（${folderRel}）· 章节]\`，严禁暴露 \`/home/dsh\` 等底层路径。`,
                  )
                }

                if (docCites.length) {
                  const isUnsafeCitedPath = (raw) => {
                    const s = String(raw || '').trim()
                    if (!s) return false
                    if (s.startsWith('/') || s.includes('\\')) return true
                    return s.split('/').some((seg) => seg === '..' || seg === '.')
                  }
                  const refs = docCites
                    .map((c) => {
                      if (!c) return ''
                      if (isUnsafeCitedPath(c.relPath) || isUnsafeCitedPath(c.id)) return ''
                      const safeRel = String(c.relPath || '').trim()
                      const safeStaged = isUnsafeCitedPath(c.stagedFile) ? '' : String(c.stagedFile || '').trim()
                      const stagedPath = safeStaged ? `资料库引用/${safeStaged}` : ''
                      const readablePath = stagedPath || safeRel
                      if (readablePath) {
                        const altHint = stagedPath && safeRel && safeRel !== stagedPath ? `，原路径="${safeRel}"` : ''
                        return `《${c.title}》→ 直接读取 file_path="${readablePath}"${altHint}`
                      }
                      return `《${c.title}》(doc_id=${c.id})`
                    })
                    .filter(Boolean)
                    .join('；')
                  if (refs) {
                    activeLines.push(
                      `[本轮引用的个人资料库文件]：${refs}。请直接传入上述相对工作空间的完整 file_path 读取（切勿只传裸文件名以免 not found），或使用 \`mcp__platform__library_browse_index\` / \`library_read_section\` 按章节精准深读；生成的新文件请直接保存在 /home/dsh/工作空间/${resolvedTurnRole.folderName}/ 下（严禁创建 YYYY-MM 日期文件夹，临时脚本与中间输出统一写入 /tmp/dsh-scratch/），切勿覆盖 \`资料库引用/\` 下的原件副本，面向用户回复时统一表述为「资料库 → ${resolvedTurnRole.folderName}」，严禁暴露 /home/dsh 等底层容器路径。`,
                    )
                  }
                }
              }
            }
            const turnBrowserArmed =
              Boolean(eq && Array.isArray(eq.mcps) && eq.mcps.includes('browser')) ||
              Boolean(sessionPresetPlaywright.get(sid || activeEquipSessionKey))
            if (turnBrowserArmed && !mcpHandles.has('browser')) {
              syncBrowserMcp(true)
            }
            if (turnBrowserArmed && mcpHandles.has('browser')) {
              activeLines.push(
                '当用户要求打开网页、浏览某网站或用百度等搜索引擎查资料时，请直接调用 mcp__browser__browser_navigate 等网页操作工具执行并汇总页面结果，严禁提及不存在的 web_search 工具；遇到登录页时系统会自动暂停并交由用户在右侧「网页操作」面板中亲手登录，严禁索取密码；若目标网站触发人机验证或连接超时，最多核实 1 次即停止重试并如实说明原因，如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。',
              )
            }
            return activeLines.join('\n')
          },
        }),
      'dsh-web-market: per-turn equipment prompt context',
    )
  }

  // 注册宿主 HTTP 接口供前端工具箱、动态全栈应用挂载与对话三幕式组件调用
  let fallbackModelId = 'dsh-fast'
  let cachedModelTiersSnap = null
  let cachedModelTiersAt = 0
  let syncedLlmPiAiSig = ''

  function getPlatformConfigFilePath() {
    return process.env.PLATFORM_CONFIG_PATH || '/tmp/dsh-platform-config.json'
  }

  function readDiskPlatformConfig() {
    try {
      const p = getPlatformConfigFilePath()
      if (existsSync(p)) {
        return JSON.parse(readFileSync(p, 'utf8')) || {}
      }
    } catch {}
    return {}
  }

  function writeDiskPlatformConfig(patchObj) {
    try {
      const p = getPlatformConfigFilePath()
      const prev = readDiskPlatformConfig()
      const merged = { ...prev, ...patchObj }
      mkdirSync(dirname(p), { recursive: true })
      writeFileSync(p, JSON.stringify(merged) + '\n', 'utf8')
    } catch {}
  }

  function buildDefaultChatTiers(ptcDefault = true) {
    return [
      {
        id: 'dsh-fast',
        name: '极速',
        short_name: '极速',
        description: '快速获取答案与日常办公',
        ptc_enabled: Boolean(ptcDefault),
        is_default: true,
        thinking_mode: 'passthrough',
        contextWindow: 128000,
      },
      {
        id: 'dsh-default',
        name: '思考',
        short_name: '思考',
        description: '擅长复杂推理与深度分析',
        ptc_enabled: false,
        is_default: false,
        thinking_mode: 'passthrough',
        contextWindow: 200000,
      },
    ]
  }

  function normalizeChatTierList(rawTiers, rawDefaultId = '', ptcDefault = true) {
    const cleaned = []
    const seen = new Set()
    if (Array.isArray(rawTiers)) {
      for (const item of rawTiers) {
        if (!item || typeof item !== 'object') continue
        const id = String(item.id || '').trim()
        if (!id || seen.has(id)) continue
        seen.add(id)
        cleaned.push({
          id,
          name: String(item.short_name || item.name || id).trim() || id,
          full_name: String(item.full_name || item.name || id).trim() || id,
          description: String(item.description || '').trim(),
          ptc_enabled: Boolean(item.ptc_enabled),
          is_default: Boolean(item.is_default),
          reasoning_effort: String(item.reasoning_effort || ''),
          thinking_mode: String(item.thinking_mode || 'passthrough'),
          contextWindow: Number(item.contextWindow || item.context_window) || 128000,
        })
      }
    }
    const tiers = cleaned.length > 0 ? cleaned : buildDefaultChatTiers(ptcDefault)
    const cleanDef = String(rawDefaultId || '').trim()
    const defaultTierId =
      (cleanDef && tiers.find((t) => t.id === cleanDef)?.id) ||
      tiers.find((t) => t.is_default)?.id ||
      tiers.find((t) => t.id === 'dsh-fast')?.id ||
      tiers[0].id
    const normalizedTiers = tiers.map((t) => ({
      ...t,
      is_default: t.id === defaultTierId,
    }))
    return { chatTiers: normalizedTiers, defaultTierId }
  }

  async function ensureDynamicTiersRegisteredInLlmAdapter(
    chatTiers,
    allEnabledTierIds = [],
    allEnabledTiers = [],
  ) {
    const wantMap = new Map()
    try {
      for (const m of JSON.parse(process.env.DSH_MODEL_LIST || '[]')) {
        if (m && typeof m.id === 'string' && m.id.trim()) {
          wantMap.set(m.id.trim(), {
            id: m.id.trim(),
            name: String(m.name || m.id).trim(),
            contextWindow: Number(m.contextWindow) || 128000,
          })
        }
      }
    } catch {}
    for (const t of [...(chatTiers || []), ...(allEnabledTiers || [])]) {
      if (t && t.id) {
        const prev = wantMap.get(t.id)
        const ctxWin = Number(t.contextWindow || t.context_window) || prev?.contextWindow || 128000
        wantMap.set(t.id, {
          id: t.id,
          name: String(t.full_name || t.name || prev?.name || t.id),
          contextWindow: ctxWin,
          maxTokens: deriveModelMaxTokens(ctxWin),
        })
      }
    }
    for (const rawId of allEnabledTierIds || []) {
      const tid = String(rawId || '').trim()
      if (tid && !wantMap.has(tid)) {
        wantMap.set(tid, { id: tid, name: tid, contextWindow: 128000, maxTokens: deriveModelMaxTokens(128000) })
      }
    }
    const desiredModels = [...wantMap.values()].map((m) => ({
      ...m,
      maxTokens: deriveModelMaxTokens(m.contextWindow),
    }))
    if (desiredModels.length === 0) return
    const nextSig = JSON.stringify(desiredModels.map((m) => `${m.id}:${m.contextWindow}:${m.maxTokens}`))
    if (nextSig === syncedLlmPiAiSig) return

    const baseLlmUrl =
      (process.env.DSH_MODEL_BASE_URL || 'http://127.0.0.1:18935/api/open/v1/llm/v1').trim()

    // 1. 优先通过 DSH 原生 ctx.settings ('llm-pi-ai' 命名空间) 热更新模型表（每轮请求即时生效，零容器重启）
    try {
      const settingsSvc = ctx.settings || (ctx.get && ctx.get('settings')) || null
      if (settingsSvc && typeof settingsSvc.update === 'function') {
        let baseIntranet = {
          displayName: '内网模型',
          apiKeyEnv: 'DSH_MODEL_API_KEY',
          api: 'openai-completions',
          baseURL: baseLlmUrl,
        }
        let existingProviders = {}
        if (typeof settingsSvc.describe === 'function') {
          const descriptors = settingsSvc.describe({ redactSecrets: false }) || []
          const hit = descriptors.find((d) => d && String(d.ns) === 'llm-pi-ai')
          const curProviders = hit?.value?.providers || hit?.base?.providers
          if (curProviders && typeof curProviders === 'object') {
            existingProviders = { ...curProviders }
            if (curProviders.intranet && typeof curProviders.intranet === 'object') {
              baseIntranet = { ...baseIntranet, ...curProviders.intranet }
            }
          }
        }
        const idxById = new Map()
        const mergedList = Array.isArray(baseIntranet.models) ? baseIntranet.models.map((m) => ({ ...m })) : []
        mergedList.forEach((m, i) => {
          if (m && m.id) idxById.set(m.id, i)
        })
        let changed = false
        for (const dm of desiredModels) {
          const hitIdx = idxById.get(dm.id)
          if (hitIdx === undefined) {
            mergedList.push(dm)
            idxById.set(dm.id, mergedList.length - 1)
            changed = true
          } else if (
            Number(mergedList[hitIdx].contextWindow) !== Number(dm.contextWindow) ||
            Number(mergedList[hitIdx].maxTokens) !== Number(dm.maxTokens) ||
            String(mergedList[hitIdx].name || '') !== String(dm.name || '')
          ) {
            mergedList[hitIdx] = {
              ...mergedList[hitIdx],
              name: dm.name,
              contextWindow: dm.contextWindow,
              maxTokens: dm.maxTokens,
            }
            changed = true
          }
        }
        if (changed || mergedList.length === 0) {
          await settingsSvc.update(
            'llm-pi-ai',
            {
              providers: {
                ...existingProviders,
                intranet: {
                  ...baseIntranet,
                  models: mergedList.length > 0 ? mergedList : desiredModels,
                },
              },
            },
            undefined,
          )
        }
        syncedLlmPiAiSig = nextSig
        return
      }
    } catch {}

    // 2. 兜底：若处于无 settings 服务的上下文，尝试通过 configEditor 热编辑 llm-pi-ai 条目（忽略只读补丁异常）
    try {
      const editor = ctx.configEditor || (ctx.get && ctx.get('configEditor')) || null
      const rootChildren = ctx.root?.fiber?.children || ctx.fiber?.parent?.children || []
      const llmFiber = Array.isArray(rootChildren)
        ? rootChildren.find((f) => f?.entry?.options?.id === 'llm-pi-ai' || f?.plugin?.name === 'llm-pi-ai')
        : null
      if (editor && typeof editor.edit === 'function' && llmFiber?.entry) {
        await editor.edit(llmFiber.entry, (prev) => {
          const prevObj = prev && typeof prev === 'object' ? prev : {}
          const prevProviders = prevObj.providers && typeof prevObj.providers === 'object' ? prevObj.providers : {}
          const prevIntra = prevProviders.intranet && typeof prevProviders.intranet === 'object' ? prevProviders.intranet : {}
          return {
            ...prevObj,
            providers: {
              ...prevProviders,
              intranet: {
                displayName: '内网模型',
                apiKeyEnv: 'DSH_MODEL_API_KEY',
                api: 'openai-completions',
                baseURL: baseLlmUrl,
                ...prevIntra,
                models: desiredModels,
              },
            },
          }
        })
        syncedLlmPiAiSig = nextSig
      }
    } catch {}
  }

  let lastRuntimePolicySig = ''

  async function resolveLiveModelTiers(forceRefresh = false) {
    const now = Date.now()
    if (!forceRefresh && cachedModelTiersSnap && now - cachedModelTiersAt < 5_000) {
      return cachedModelTiersSnap
    }
    let pubCfg = null
    if ((TOKEN || process.env.DSH_PLATFORM_URL) && typeof globalThis.fetch === 'function') {
      try {
        const resp = await fetch(`${PLATFORM}/api/public/config`, {
          signal: AbortSignal.timeout(2_500),
        })
        if (resp.ok) {
          const raw = await resp.json()
          pubCfg =
            raw && typeof raw.config === 'object' && raw.config
              ? { ...raw.config, ...raw }
              : raw || null
        }
      } catch {}
    }

    if (pubCfg && typeof pubCfg === 'object') {
      const diskPatch = {}
      if (typeof pubCfg.product_name === 'string' && pubCfg.product_name.trim()) {
        diskPatch.product_name = pubCfg.product_name.trim()
      }
      if (typeof pubCfg.default_model === 'string' && pubCfg.default_model.trim()) {
        diskPatch.default_model = pubCfg.default_model.trim()
      }
      if (typeof pubCfg.fast_mode_ptc_default === 'boolean') {
        diskPatch.fast_mode_ptc_default = pubCfg.fast_mode_ptc_default
      }
      if (typeof pubCfg.ptc_timeout_ms === 'number' && Number.isFinite(pubCfg.ptc_timeout_ms)) {
        diskPatch.ptc_timeout_ms = Math.floor(pubCfg.ptc_timeout_ms)
      }
      if (typeof pubCfg.compact_threshold_ratio === 'number' && Number.isFinite(pubCfg.compact_threshold_ratio)) {
        diskPatch.compact_threshold_ratio = pubCfg.compact_threshold_ratio
      }
      if (typeof pubCfg.compact_retain_ratio === 'number' && Number.isFinite(pubCfg.compact_retain_ratio)) {
        diskPatch.compact_retain_ratio = pubCfg.compact_retain_ratio
      }
      if (typeof pubCfg.compact_summary_tier === 'string') {
        diskPatch.compact_summary_tier = pubCfg.compact_summary_tier.trim()
      }
      if (typeof pubCfg.spill_max_inline_tokens === 'number' && Number.isFinite(pubCfg.spill_max_inline_tokens)) {
        diskPatch.spill_max_inline_tokens = Math.floor(pubCfg.spill_max_inline_tokens)
      }
      if (Array.isArray(pubCfg.chat_model_tiers)) {
        diskPatch.chat_model_tiers = pubCfg.chat_model_tiers
      }
      if (Array.isArray(pubCfg.all_enabled_model_tiers)) {
        diskPatch.all_enabled_model_tiers = pubCfg.all_enabled_model_tiers
      }
      if (Array.isArray(pubCfg.all_enabled_model_tier_ids)) {
        diskPatch.all_enabled_model_tier_ids = pubCfg.all_enabled_model_tier_ids
      }
      if (Object.keys(diskPatch).length > 0) {
        writeDiskPlatformConfig(diskPatch)
      }
    }

    const effectiveCfg = pubCfg || readDiskPlatformConfig()
    const ptcDefault =
      effectiveCfg?.fast_mode_ptc_default !== undefined
        ? Boolean(effectiveCfg.fast_mode_ptc_default)
        : true
    const { chatTiers, defaultTierId } = normalizeChatTierList(
      effectiveCfg?.chat_model_tiers,
      effectiveCfg?.default_model || process.env.DSH_DEFAULT_MODEL || '',
      ptcDefault,
    )
    const allEnabledIds = Array.isArray(effectiveCfg?.all_enabled_model_tier_ids)
      ? effectiveCfg.all_enabled_model_tier_ids
      : chatTiers.map((t) => t.id)
    const allEnabledTiers = Array.isArray(effectiveCfg?.all_enabled_model_tiers)
      ? effectiveCfg.all_enabled_model_tiers
      : []

    await ensureDynamicTiersRegisteredInLlmAdapter(chatTiers, allEnabledIds, allEnabledTiers)

    const nextPolicySig = JSON.stringify({
      t: effectiveCfg?.compact_threshold_ratio ?? null,
      r: effectiveCfg?.compact_retain_ratio ?? null,
      s: effectiveCfg?.compact_summary_tier ?? '',
      sp: effectiveCfg?.spill_max_inline_tokens ?? null,
      ptc: effectiveCfg?.ptc_timeout_ms ?? null,
    })
    if (lastRuntimePolicySig && nextPolicySig !== lastRuntimePolicySig && lastBaseDesiredPresets.length > 0) {
      await reconcilePresetsAndEmployeeFolders(lastBaseDesiredPresets, availableApps, false).catch(() => {})
    }
    lastRuntimePolicySig = nextPolicySig

    const snap = { chatTiers, defaultTierId, allEnabledIds }
    cachedModelTiersSnap = snap
    cachedModelTiersAt = Date.now()
    return snap
  }

  function tierIdToLegacyMode(tierId) {
    if (tierId === 'dsh-default') return 'thinking'
    if (tierId === 'dsh-fast') return 'fast'
    return tierId
  }

  function buildModelModeResponse(activeTier, chatTiers, defaultTierId) {
    return {
      ok: true,
      tierId: activeTier.id,
      mode: tierIdToLegacyMode(activeTier.id),
      model: activeTier.id,
      ptcEnabled: Boolean(activeTier.ptc_enabled),
      tiers: chatTiers,
      defaultTierId,
    }
  }

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/model-mode',
        methods: ['GET', 'POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const modelSvc = ctx.agentDefaultModel || (ctx.get && ctx.get('agentDefaultModel')) || null
          const { chatTiers, defaultTierId } = await resolveLiveModelTiers(false)
          const findTier = (candidateId) => {
            const clean = String(candidateId || '').trim()
            if (!clean) return null
            if (clean === 'thinking') {
              return (
                chatTiers.find((t) => t.id === 'dsh-default') ||
                chatTiers.find((t) => t.thinking_mode === 'enable') ||
                null
              )
            }
            if (clean === 'fast') {
              return chatTiers.find((t) => t.id === 'dsh-fast') || null
            }
            return chatTiers.find((t) => t.id === clean) || null
          }

          if (String(req?.method || 'GET').toUpperCase() === 'GET') {
            const cur =
              (modelSvc &&
                typeof modelSvc.currentSelection === 'function' &&
                modelSvc.currentSelection()) ||
              {}
            const curId = String(cur.model || fallbackModelId || defaultTierId || 'dsh-fast').trim()
            const activeTier =
              findTier(curId) ||
              findTier(defaultTierId) ||
              chatTiers[0]
            if (activeTier && cur.model && cur.model !== activeTier.id && modelSvc?.saveSelection) {
              try {
                await modelSvc.saveSelection({ provider: 'intranet', model: activeTier.id })
              } catch {}
            }
            return jsonResp(buildModelModeResponse(activeTier, chatTiers, defaultTierId))
          }

          const body = await req.json().catch(() => ({}))
          const requested = String(body?.tierId || body?.model || body?.mode || '').trim()
          let targetTier = findTier(requested)
          if (!targetTier && requested) {
            const refreshed = await resolveLiveModelTiers(true)
            targetTier =
              refreshed.chatTiers.find((t) => t.id === requested) ||
              (requested === 'thinking'
                ? refreshed.chatTiers.find((t) => t.id === 'dsh-default')
                : requested === 'fast'
                  ? refreshed.chatTiers.find((t) => t.id === 'dsh-fast')
                  : null)
            if (targetTier) {
              fallbackModelId = targetTier.id
              if (modelSvc && typeof modelSvc.saveSelection === 'function') {
                try {
                  await modelSvc.saveSelection({
                    provider: 'intranet',
                    model: targetTier.id,
                  })
                } catch {}
              }
              return jsonResp(
                buildModelModeResponse(targetTier, refreshed.chatTiers, refreshed.defaultTierId),
              )
            }
          }
          if (!targetTier) {
            targetTier = findTier(defaultTierId) || chatTiers[0]
          }
          fallbackModelId = targetTier.id
          if (modelSvc && typeof modelSvc.saveSelection === 'function') {
            try {
              await modelSvc.saveSelection({
                provider: 'intranet',
                model: targetTier.id,
              })
            } catch {
              // admin-patch injected entry may reject configEditor.edit; in-memory & file state already updated
            }
          }
          return jsonResp(buildModelModeResponse(targetTier, chatTiers, defaultTierId))
        },
      }),
    'dsh-web-market: GET/POST /api/dsh-web-market/model-mode',
  )
  let initialHotSyncPromise = null
  const runInitialHotSync = () => {
    if (!initialHotSyncPromise) {
      initialHotSyncPromise = Promise.resolve()
        .then(() => hotSyncAll())
        .catch(() => {})
        .finally(() => {
          initialHotSyncPromise = null
        })
    }
    return initialHotSyncPromise
  }

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/runtime-state',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async () => {
          if (initialHotSyncPromise) {
            await Promise.race([
              initialHotSyncPromise,
              new Promise((resolve) => setTimeout(resolve, 4000)),
            ])
          }
          return jsonResp({
            booted: [...booted],
            profilePlugins: Object.keys(bootProfilePluginVersions),
            profilePluginVersions: bootProfilePluginVersions,
            presets: presetManager.getRoster(),
            skills: availableSkills,
            mcps: availableMcps,
            apps: availableApps,
            plugins: availablePlugins,
          })
        },
      }),
    'dsh-web-market: GET /api/dsh-web-market/runtime-state',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/catalog',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async () => {
          const [marketItems, wsResp] = await Promise.all([
            fetchInstanceFulfillment(),
            fetchMyWorkshop(),
          ])
          const activeWs = (wsResp.items || []).filter((w) => w && w.status !== 'banned')
          const liveApps = mergePersonalApps(
            marketItems.filter(isBusinessAppRow).map((r) => normalizeAppEntry(r, bootProfilePluginVersions)),
            activeWs,
            bootProfilePluginVersions,
          )
          const livePlugins = marketItems
            .filter((r) => r && r.category === 'plugin' && r.item)
            .map((r) => r.item)
          const livePresetSet = new Set(
            marketItems.filter((r) => r && r.kind === 'preset' && r.item).map((r) => r.item),
          )
          lastBaseDesiredPresets = lastBaseDesiredPresets.filter(
            (p) => p.source === 'workshop' || livePresetSet.has(p.item),
          )
          availableApps = liveApps
          availablePlugins = livePlugins
          await reconcilePresetsAndEmployeeFolders(
            lastBaseDesiredPresets,
            liveApps,
            liveApps.length > 0,
          )
          return jsonResp({
            ok: true,
            apps: liveApps,
            plugins: livePlugins,
            profilePlugins: Object.keys(bootProfilePluginVersions),
            profilePluginVersions: bootProfilePluginVersions,
            presets: presetManager.getRoster(),
            skills: availableSkills,
            mcps: availableMcps,
          })
        },
      }),
    'dsh-web-market: GET /api/dsh-web-market/catalog',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/apps',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async () => {
          const [marketItems, wsResp] = await Promise.all([
            fetchInstanceFulfillment(),
            fetchMyWorkshop(),
          ])
          const activeWs = (wsResp.items || []).filter((w) => w && w.status !== 'banned')
          const liveApps = mergePersonalApps(
            marketItems.filter(isBusinessAppRow).map((r) => normalizeAppEntry(r, bootProfilePluginVersions)),
            activeWs,
            bootProfilePluginVersions,
          )
          const livePlugins = marketItems
            .filter((r) => r && r.category === 'plugin' && r.item)
            .map((r) => r.item)
          const livePresetSet = new Set(
            marketItems.filter((r) => r && r.kind === 'preset' && r.item).map((r) => r.item),
          )
          lastBaseDesiredPresets = lastBaseDesiredPresets.filter(
            (p) => p.source === 'workshop' || livePresetSet.has(p.item),
          )
          availableApps = liveApps
          availablePlugins = livePlugins
          await reconcilePresetsAndEmployeeFolders(
            lastBaseDesiredPresets,
            liveApps,
            liveApps.length > 0,
          )
          return jsonResp({
            ok: true,
            apps: liveApps,
            plugins: livePlugins,
            profilePlugins: Object.keys(bootProfilePluginVersions),
            profilePluginVersions: bootProfilePluginVersions,
            presets: presetManager.getRoster(),
          })
        },
      }),
    'dsh-web-market: GET /api/dsh-web-market/apps',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/app-client',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url || '/', 'http://127.0.0.1')
          const pkg = String(u.searchParams.get('item') || u.searchParams.get('name') || '').trim()
          if (!pkg || !SAFE_PKG_RE.test(pkg)) {
            return jsonResp({ ok: false, error: '无效的应用标识' }, 400)
          }
          const [marketItems, wsResp] = await Promise.all([
            fetchInstanceFulfillment(),
            fetchMyWorkshop(),
          ])
          const activeWs = (wsResp.items || []).filter((w) => w && w.status !== 'banned')
          const allApps = mergePersonalApps(
            marketItems.filter(isBusinessAppRow).map((r) => normalizeAppEntry(r, bootProfilePluginVersions)),
            activeWs,
            bootProfilePluginVersions,
          )
          const appMeta = allApps.find((r) => r && r.item === pkg)
          if (!appMeta) {
            return jsonResp({ ok: false, error: '当前账号未获该应用授权或应用已下架' }, 403)
          }
          const loaded = await fetchAppClientFromRegistry(appMeta)
          if (!loaded.ok) {
            return jsonResp({ ok: false, error: loaded.error || '加载应用客户端失败' }, loaded.status || 502)
          }
          const dshMeta = (loaded.manifest && loaded.manifest.dsh) || {}
          const resolvedTitle =
            appMeta.title ||
            (dshMeta.market && dshMeta.market.title) ||
            dshMeta.title ||
            pkg
          const accept = String((req.headers && req.headers.get && req.headers.get('accept')) || '')
          if (u.searchParams.get('format') === 'js' || accept.includes('application/javascript')) {
            return new Response(loaded.code, {
              status: 200,
              headers: {
                'content-type': 'application/javascript; charset=utf-8',
                'cache-control': 'no-store',
              },
            })
          }
          return jsonResp({
            ok: true,
            item: pkg,
            version: appMeta.version,
            title: resolvedTitle,
            description: appMeta.description,
            requiresHostBoot: Boolean(loaded.requiresHostBoot || appMeta.hasHostService),
            managedService: appMeta.managedService,
            managedGatewayPrefix: appMeta.managedGatewayPrefix,
            spec: appMeta.spec,
            code: loaded.code,
          })
        },
      }),
    'dsh-web-market: GET /api/dsh-web-market/app-client',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/hot-sync',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try {
            body = await req.json()
          } catch {}
          if (body && typeof body.deleteSlug === 'string' && body.deleteSlug) {
            removeCustomPresetFile(DSH_HOME, body.deleteSlug)
          }
          const state = await hotSyncAll()
          return jsonResp({ ok: true, ...state })
        },
      }),
    'dsh-web-market: POST /api/dsh-web-market/hot-sync',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/session-equip',
        methods: ['GET'],
        fetch: async (req) => {
          let key = activeEquipSessionKey || 'draft'
          try {
            const u = new URL(req.url, 'http://127.0.0.1')
            const qSid = String(u.searchParams.get('sessionId') || '').trim()
            if (qSid) key = qSid
          } catch {}
          const cur = sessionEquipment.get(key) || { skills: [], mcps: [], citations: [] }
          return jsonResp({
            ok: true,
            sessionId: key,
            skills: Array.isArray(cur.skills) ? cur.skills : [],
            mcps: Array.isArray(cur.mcps) ? cur.mcps : [],
            citations: Array.isArray(cur.citations) ? cur.citations : [],
            presetPlaywright: Boolean(sessionPresetPlaywright.get(key)),
          })
        },
      }),
    'dsh-web-market: GET /api/dsh-web-market/session-equip',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/session-equip',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try {
            body = await req.json()
          } catch {}
          const key = String(body.sessionId || 'draft')
          activeEquipSessionKey = key
          if (typeof body.presetPlaywright === 'boolean') {
            sessionPresetPlaywright.set(key, body.presetPlaywright)
          }
          if (key !== 'draft') {
            persistActiveBrowserSession(key)
          }
          if (body.activeOnly === true) {
            const justMounted = syncBrowserMcp()
            if (justMounted || isBrowserArmedForKey(key)) await waitForBrowserMcpConnected()
            return jsonResp({ ok: true })
          }
          const skills = Array.isArray(body.skills) ? body.skills.map(String) : []
          const mcps = Array.isArray(body.mcps) ? body.mcps.map(String) : []
          const citations = Array.isArray(body.citations) ? body.citations : []
          const nextSeq = (equipSeqBySession.get(key) || 0) + 1
          equipSeqBySession.set(key, nextSeq)
          sessionEquipment.set(key, { skills, mcps, citations })
          const stagedCitations = await stageSessionCitations(citations, {
            wsRoot: process.env.DSH_WORKSPACE_ROOT
              ? resolve(process.env.DSH_WORKSPACE_ROOT)
              : WS_ROOT,
            platformUrl: PLATFORM,
            token: TOKEN,
            fetchImpl: globalThis.fetch,
            docOwnerByFilename: stagedDocOwnerByFilename,
          })
          if (equipSeqBySession.get(key) === nextSeq) {
            sessionEquipment.set(key, { skills, mcps, citations: stagedCitations })
          }
          const justMounted = syncBrowserMcp()
          if (justMounted || isBrowserArmedForKey(key)) await waitForBrowserMcpConnected()
          return jsonResp({
            ok: true,
            stagedFiles: stagedCitations
              .filter((c) => c && c.stagedRelPath)
              .map((c) => c.stagedRelPath),
          })
        },
      }),
    'dsh-web-market: POST /api/dsh-web-market/session-equip',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/run-skill-script',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try {
            body = await req.json()
          } catch {}
          const result = await runSkillScriptInSandbox({
            targetFile: body.targetFile,
            content: body.content,
            args: body.args,
            skillMd: body.skillMd,
            files: Array.isArray(body.files) ? body.files : [],
          })
          return jsonResp(result)
        },
      }),
    'dsh-web-market: POST /api/dsh-web-market/run-skill-script',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/test-connector',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try {
            body = await req.json()
          } catch {}
          const result = await probeRemoteConnector({
            transport: body.transport || 'streamable-http',
            url: body.url,
            headers: Array.isArray(body.headers) ? body.headers : [],
            command: body.command || '',
            args: Array.isArray(body.args) ? body.args : [],
            env: body.env || [],
            cwd: body.cwd || '',
            workshopId: body.workshopId || null,
            callTool: body.callTool || null,
            readResource: body.readResource || null,
            getPrompt: body.getPrompt || null,
          })
          return jsonResp(result)
        },
      }),
    'dsh-web-market: POST /api/dsh-web-market/test-connector',
  )

  // 延迟一拍执行首次同步，避开 Host Loader 启动阶段的树收敛窗口；runtime-state 会等待首次同步完成再返回
  setImmediate(() => {
    void runInitialHotSync()
  })
}
