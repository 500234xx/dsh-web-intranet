// dsh-web-market 宿主侧（Platform 2.0）：
// 1. 履约平台已授权且启用的官方/组织共享数字员工（Preset）、技能（Skill）与受控 MCP；
// 2. 同步员工「我的工坊」个人自建技能（落 ~/.dsh/skills/custom-*）、白名单远程 HTTP MCP 与个人自建数字员工（落 ~/.dsh/custom-presets/），
//    严格过滤被管理员封禁（status === 'banned'）的条目，支持免重启即时组装生效；
// 3. 通过 ctx.systemPrompt.context 动态注入会话单轮临时挂载的「技能 / MCP / @资料库母版」上下文。
import { spawn, spawnSync } from 'node:child_process'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, extname, join, relative, resolve } from 'node:path'
import {
  PresetHotManager,
  loadCustomPresetFiles,
  removeCustomPresetFile,
  writeCustomPresetFile,
} from './presets.mjs'

export const name = 'dsh-web-market'
export const inject = {
  mcpManager: { required: true },
  pluginManager: { required: true },
  connection: { required: true },
  agentPresets: { required: false },
  systemPrompt: { required: false },
}

const { readHostHubToken } = await import(
  existsSync('/opt/dsh-web/host-token.mjs')
    ? '/opt/dsh-web/host-token.mjs'
    : new URL('../../host-token.mjs', import.meta.url).href
)

const PLATFORM = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/$/, '')
const TOKEN = readHostHubToken()
const DSH_HOME = process.env.DSH_HOME || '/home/dsh/.dsh'
const WS_ROOT = resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const SKILLS_DIR = join(DSH_HOME, 'skills')
const PROFILE_PKG = join(DSH_HOME, 'profiles', 'web', 'package.json')
const STATE_FILE = join(SKILLS_DIR, '.dsh-web-market.json')

export const STAGED_CITATION_EXTS = new Set([
  '.docx',
  '.xlsx',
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
    if (!c || typeof c !== 'object' || !c.id) {
      out.push(c)
      continue
    }
    const docId = String(c.id).trim()
    if (c.ext === '.kb' || c.ext === 'KB' || docId.startsWith('sp-')) {
      out.push(c)
      continue
    }
    const initialExt = normalizeExt(c.ext) || extname(String(c.title || '')).toLowerCase()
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
      if (!destPath.startsWith(`${citeDir}/`)) {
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
    return (await r.json()).items || []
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

const skillDir = (item) =>
  join(
    SKILLS_DIR,
    String(item || '')
      .replace(/^@[^/]+\//, '')
      .replace(/[^a-zA-Z0-9._-]/g, '-'),
  )

function writeSkillExtraFiles(dest, files) {
  for (const f of files || []) {
    const rel = String(f.path || '').replace(/\\/g, '/').replace(/^\/+/, '')
    if (!rel || rel.split('/').includes('..') || rel.toLowerCase() === 'skill.md') continue
    const target = join(dest, rel)
    if (!target.startsWith(dest)) continue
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
    out = out.replace(new RegExp(escapeRegExp(sandboxWorkspace), 'g'), '我的空间')
  }
  if (runDir) {
    out = out.replace(new RegExp(escapeRegExp(runDir), 'g'), '<技能目录>')
  }
  out = out.replace(/\/tmp\/dsh-skill-sandbox-[a-zA-Z0-9_-]+\/workspace/g, '我的空间')
  out = out.replace(/\/tmp\/dsh-skill-sandbox-[a-zA-Z0-9_-]+/g, '<技能目录>')
  if (wsDir) {
    out = out.replace(new RegExp(escapeRegExp(wsDir), 'g'), '我的空间')
  }
  out = out.replace(/\/home\/dsh\/工作空间/g, '我的空间')
  out = out.replace(/\/home\/dsh\/\.dsh\/skills/g, '<技能目录>')
  out = out.replace(/\/home\/dsh\/\.dsh/g, '<个人配置>')
  out = out.replace(/\/home\/dsh/g, '我的空间')
  return out
}

function collectSandboxGeneratedFiles(rootDir, curDir = rootDir, depth = 0, out = []) {
  if (depth > 2 || out.length >= 12) return out
  let entries = []
  try {
    entries = readdirSync(curDir, { withFileTypes: true })
  } catch {
    return out
  }
  for (const ent of entries) {
    if (ent.name.startsWith('.')) continue
    const full = join(curDir, ent.name)
    if (ent.isDirectory()) {
      collectSandboxGeneratedFiles(rootDir, full, depth + 1, out)
    } else if (ent.isFile()) {
      try {
        const st = statSync(full)
        if (st.size > 0) {
          out.push({
            name: relative(rootDir, full).replace(/\\/g, '/'),
            sizeBytes: st.size,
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

      const child = spawn(cmd, cliArgs, {
        cwd: sandboxWorkspace,
        env: {
          ...process.env,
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
        const generatedFiles = collectSandboxGeneratedFiles(sandboxWorkspace)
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

const CONNECTOR_PROBE_PY = `
import json, sys, time, urllib.error, urllib.request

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
            if not payload:
                continue
            try:
                last_obj = json.loads(payload)
            except Exception:
                pass
    return last_obj

def main():
    cfg = json.loads(sys.stdin.read() or "{}")
    url = str(cfg.get("url") or "").strip()
    extra_headers = cfg.get("headers") or {}
    base_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    for k, v in extra_headers.items():
        if k and v:
            base_headers[str(k)] = str(v)
    init_body = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "dsh-connector-probe", "version": "1.0.0"},
        },
    }).encode("utf-8")
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url, data=init_body, headers=base_headers, method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            status = resp.status
            sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id") or ""
            raw = resp.read(131072).decode("utf-8", errors="replace")
        ms = int((time.monotonic() - t0) * 1000)
        parsed = parse_mcp_body(raw)
        tools = []
        if isinstance(parsed, dict) and ("result" in parsed or "jsonrpc" in parsed):
            h2 = dict(base_headers)
            if sid:
                h2["Mcp-Session-Id"] = sid
            try:
                notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}).encode("utf-8")
                urllib.request.urlopen(urllib.request.Request(url, data=notif, headers=h2, method="POST"), timeout=4).read(4096)
            except Exception:
                pass
            try:
                t_body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).encode("utf-8")
                with urllib.request.urlopen(urllib.request.Request(url, data=t_body, headers=h2, method="POST"), timeout=6) as r2:
                    p2 = parse_mcp_body(r2.read(131072).decode("utf-8", errors="replace"))
                if isinstance(p2, dict):
                    raw_tools = (p2.get("result") or {}).get("tools") or []
                    tools = [str(t.get("name")) for t in raw_tools if isinstance(t, dict) and t.get("name")][:12]
            except Exception:
                pass
            print(json.dumps({
                "ok": True,
                "status": status,
                "latencyMs": ms,
                "tools": tools,
                "message": f"连接成功（耗时 {ms} ms" + (f"，发现 {len(tools)} 项可用工具）" if tools else "，握手响应正常）"),
            }, ensure_ascii=False))
            return
        print(json.dumps({
            "ok": False,
            "status": status,
            "latencyMs": ms,
            "message": f"目标地址已连通（HTTP {status}），但未返回标准工具服务握手响应，请核对接口路径",
        }, ensure_ascii=False))
    except urllib.error.HTTPError as e:
        ms = int((time.monotonic() - t0) * 1000)
        code = int(getattr(e, "code", 0) or 0)
        err_txt = ""
        try:
            err_txt = e.read(2048).decode("utf-8", errors="replace")
        except Exception:
            pass
        if code in (401, 403) and ("egress" in err_txt.lower() or "白名单" in err_txt or "forbidden" in err_txt.lower() and not extra_headers):
            msg = "该地址未在平台联网访问允许范围内，请联系管理员核对联网访问策略"
        elif code in (401, 403):
            msg = f"目标服务拒绝访问（HTTP {code}），请检查认证请求头或联网访问白名单"
        else:
            msg = f"目标服务返回异常状态（HTTP {code}），请检查接口地址是否正确"
        print(json.dumps({"ok": False, "status": code, "latencyMs": ms, "message": msg}, ensure_ascii=False))
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        reason = str(e)
        if "403" in reason or "Tunnel connection failed" in reason:
            msg = "连接被平台联网访问策略拦截，请联系管理员将该地址加入允许名单"
        elif "timed out" in reason.lower():
            msg = "连接目标服务超时（超过 8 秒），请检查地址与端口是否可达"
        else:
            msg = "无法连接目标服务地址，请检查网络连通性、端口号或联网访问策略"
        print(json.dumps({"ok": False, "status": 0, "latencyMs": ms, "message": msg}, ensure_ascii=False))

main()
`

async function probeRemoteConnector({ url, headers, workshopId }) {
  const cleanUrl = String(url || '').trim()
  if (!/^https?:\/\/[^\s/$.?#].[^\s]*$/i.test(cleanUrl)) {
    return { ok: false, status: 0, latencyMs: 0, message: '请输入以 http:// 或 https:// 开头的完整服务地址' }
  }
  const mergedHeaders = {}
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
    if (!k) continue
    if (r.value) {
      mergedHeaders[k] = String(r.value)
    } else if (r.useStoredSecret && storedHeaders[k]) {
      mergedHeaders[k] = String(storedHeaders[k])
    }
  }
  return new Promise((resolve) => {
    let stdout = ''
    const child = spawn('python3', ['-c', CONNECTOR_PROBE_PY], {
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
      stdio: ['pipe', 'pipe', 'pipe'],
    })
    const timer = setTimeout(() => {
      try {
        child.kill('SIGKILL')
      } catch {}
    }, 10_000)
    child.stdout.on('data', (chunk) => {
      if (stdout.length < 65536) stdout += chunk.toString('utf8')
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
        resolve({ ok: false, status: 0, latencyMs: 0, message: '连接测试未收到有效响应，请核对目标地址' })
      }
    })
    try {
      child.stdin.write(JSON.stringify({ url: cleanUrl, headers: mergedHeaders }))
      child.stdin.end()
    } catch {
      clearTimeout(timer)
      resolve({ ok: false, status: 0, latencyMs: 0, message: '发送连接测试请求失败' })
    }
  })
}

function resolveClientBundleFromDir(pkgRoot) {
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
    './lib/client.js'
  const cleanRel = String(rawRel).replace(/^\.\//, '').replace(/^\/+/, '')
  if (!cleanRel || cleanRel.split('/').includes('..')) {
    return { error: '应用客户端入口声明非法', status: 400 }
  }
  const clientPath = join(pkgRoot, cleanRel)
  if (!clientPath.startsWith(pkgRoot) || !existsSync(clientPath)) {
    return { error: '该应用包不含前端客户端模块（package/lib/client.js）', status: 404 }
  }
  return { code: readFileSync(clientPath, 'utf8'), manifest }
}

function installCatalogSkill(ctx, item, spec) {
  const registry = String((spec && spec.registry) || '').replace(/\/$/, '')
  const version = spec && spec.version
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
            writeSkillExtraFiles(dest, [])
            if (existsSync(join(dest, 'SKILL.md'))) return true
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
    rmSync(dest, { recursive: true, force: true })
    mkdirSync(dest, { recursive: true })
    writeFileSync(join(dest, 'SKILL.md'), spec.skill_md, 'utf8')
    writeSkillExtraFiles(dest, spec.files)
    return true
  }
  return false
}

function installPersonalWorkshopSkill(wsRow) {
  const dest = skillDir(`custom-${wsRow.slug}`)
  rmSync(dest, { recursive: true, force: true })
  mkdirSync(dest, { recursive: true })
  const spec = wsRow.spec || {}
  let md = String(spec.skill_md || '').trim()
  if (!md) return false
  if (!md.startsWith('---')) {
    md = `---\nname: custom-${wsRow.slug}\ndescription: ${wsRow.description || wsRow.title}\n---\n\n${md}\n`
  }
  writeFileSync(join(dest, 'SKILL.md'), md, 'utf8')
  writeSkillExtraFiles(dest, spec.files)
  return true
}

function reconcileSkills(ctx, wantedKeys) {
  let prev = []
  try {
    prev = JSON.parse(readFileSync(STATE_FILE, 'utf8'))
  } catch {}
  for (const key of prev) {
    if (wantedKeys.has(key)) continue
    const dest = skillDir(key)
    if (dest.startsWith(SKILLS_DIR)) {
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
    if (!vStr || vStr.startsWith('file:')) continue
    let resolved = vStr.replace(/^[\^~]/, '')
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
  return {
    item: row.item,
    category: 'app',
    kind: row.kind || 'plugin',
    title: row.title || (spec.market && spec.market.title) || row.item,
    description: row.description || (spec.market && spec.market.description) || '',
    version,
    staticBootVersion,
    managedService,
    managedGatewayPrefix,
    spec: {
      ...spec,
      version,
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

async function fetchAppClientFromRegistry(appMeta) {
  const pkg = appMeta.item
  const version = appMeta.version || '1.0.0'
  const exactKey = `${pkg}@${version}`

  // 1. 进程内存缓存直接命中（零网络请求）
  if (appClientBundleCache.has(exactKey)) {
    return { ok: true, ...appClientBundleCache.get(exactKey) }
  }

  // 2. 持久卷已安装的 web profile node_modules 直接命中（零网络请求）
  const profilePkgRoot = join(DSH_HOME, 'profiles', 'web', 'node_modules', ...pkg.split('/'))
  const localProfileBundle = resolveClientBundleFromDir(profilePkgRoot)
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
        const cached = { code: diskCached.code, manifest: diskCached.manifest || {} }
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
    const resolved = resolveClientBundleFromDir(join(dir, 'package'))
    if (!resolved || resolved.error) {
      return {
        ok: false,
        status: (resolved && resolved.status) || 404,
        error: (resolved && resolved.error) || '该应用包不含前端客户端模块（package/lib/client.js）',
      }
    }
    const cached = { code: resolved.code, manifest: resolved.manifest }
    cacheBundleInMemory(exactKey, cached)
    try {
      mkdirSync(APP_CLIENT_CACHE_DIR, { recursive: true })
      writeFileSync(
        diskCacheFile,
        JSON.stringify({ version, code: cached.code, manifest: cached.manifest }),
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

  const syncBrowserMcp = () => {
    const wantBrowser = process.env.DSH_GLOBAL_BROWSER_MCP !== '0'
    if (wantBrowser && !mcpHandles.has('browser')) {
      try {
        const dispose = ctx.mcpManager.register('browser', {
          transport: 'streamable-http',
          url: 'http://127.0.0.1:8931/mcp',
        })
        mcpHandles.set('browser', { dispose, sig: 'browser' })
      } catch {}
    } else if (!wantBrowser && mcpHandles.has('browser')) {
      const entry = mcpHandles.get('browser')
      mcpHandles.delete('browser')
      try {
        entry?.dispose?.()
      } catch {}
    }
  }

  const hotSyncAll = async () => {
    const [marketItems, wsResp] = await Promise.all([
      fetchInstanceFulfillment(),
      fetchMyWorkshop(),
    ])
    const workshopItems = wsResp.items || []
    const activeWorkshop = workshopItems.filter((w) => w.status !== 'banned')
    const bannedSlugs = new Set(
      workshopItems.filter((w) => w.status === 'banned' && w.category === 'preset').map((w) => w.slug),
    )

    // 1. 技能对账（目录启用技能 + 个人工坊未封禁技能）
    const wantedSkills = new Set()
    const nextSkillsMeta = []
    for (const row of marketItems) {
      if (row.kind !== 'skill') continue
      const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
      if (installCatalogSkill(ctx, row.item, spec)) {
        wantedSkills.add(row.item)
        booted.add(row.item)
        nextSkillsMeta.push({
          id: row.item,
          title: row.title || row.item,
          source: 'catalog',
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
        })
      }
    }
    reconcileSkills(ctx, wantedSkills)
    availableSkills = nextSkillsMeta

    // 2. 连接器对账（目录启用连接器 + 个人工坊白名单远程连接器）
    const wantedMcps = new Map()
    const nextMcpsMeta = [
      { id: 'platform', title: '资料库检索与标准模板', source: 'builtin' },
      { id: 'browser', title: '网页自动操作', source: 'builtin' },
    ]
    for (const row of marketItems) {
      if (row.kind !== 'mcp') continue
      const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
      if (spec.mcp) {
        const conf = JSON.parse(
          JSON.stringify(spec.mcp).replaceAll('${JUPYTERHUB_API_TOKEN}', TOKEN),
        )
        wantedMcps.set(row.item, conf)
        nextMcpsMeta.push({ id: row.item, title: row.title || row.item, source: 'catalog' })
      }
    }
    for (const ws of activeWorkshop) {
      if (ws.category !== 'mcp') continue
      const key = `custom-${ws.slug}`
      const spec = ws.spec || {}
      if (spec.url) {
        wantedMcps.set(key, {
          transport: 'streamable-http',
          url: spec.url,
          ...(spec.headers && Object.keys(spec.headers).length ? { headers: spec.headers } : {}),
        })
        nextMcpsMeta.push({ id: key, title: ws.title, source: 'workshop' })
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
    const desiredPresets = []
    let orderIdx = 10
    for (const row of marketItems) {
      if (row.kind !== 'preset') continue
      const spec = typeof row.spec === 'string' ? JSON.parse(row.spec || '{}') : row.spec || {}
      const p = spec && spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec
      const pid = p.presetId || row.item
      const glyph = p.avatarChar || p.avatar || (row.title || '专').slice(0, 1)
      booted.add(row.item)
      desiredPresets.push({
        presetId: pid,
        item: row.item,
        title: p.title || row.title || pid,
        avatar: glyph,
        avatarChar: glyph,
        roleTitle: p.roleTitle || '数字员工',
        description: row.description || p.welcomePrompt || '',
        welcomePrompt: p.welcomePrompt || row.description || '',
        starterPrompts: Array.isArray(p.starterPrompts) ? p.starterPrompts : [],
        systemPrompt: p.systemPrompt || '',
        skills: Array.isArray(p.skills) ? p.skills : [],
        mcps: Array.isArray(p.mcps) ? p.mcps : ['platform'],
        playwright: Boolean(p.playwright),
        source: 'catalog',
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
        skills: Array.isArray(p.skills) ? p.skills : [],
        mcps: Array.isArray(p.mcps) ? p.mcps : ['platform'],
        playwright: Boolean(p.playwright),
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

    availableApps = marketItems
      .filter(isBusinessAppRow)
      .map((r) => normalizeAppEntry(r, bootProfilePluginVersions))
    availablePlugins = marketItems
      .filter((r) => r && r.category === 'plugin' && r.item)
      .map((r) => r.item)

    await presetManager.sync(desiredPresets)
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

  // 单轮装备与 @资料库 引用动态注入系统提示词（严格按会话 ID 隔离，杜绝跨会话串装备）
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
              // 空白新会话首轮发出瞬间：把草稿态（draft）预挂的胶囊迁移至该新建会话并清空草稿态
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
            }
            if (sid) {
              seenAgentSessions.add(sid)
              persistActiveBrowserSession(sid)
            }
            const activeLines = []
            if (eq) {
              if (Array.isArray(eq.skills) && eq.skills.length) {
                activeLines.push(
                  `[本轮用户显式点亮的技能]：${eq.skills.join('、')}。请立即按该技能规范执行本轮任务。`,
                )
              }
              if (Array.isArray(eq.mcps) && eq.mcps.length) {
                activeLines.push(
                  `[本轮用户显式启用的工具通道]：${eq.mcps.join('、')}。`,
                )
              }
              if (Array.isArray(eq.citations) && eq.citations.length) {
                const spaceCites = eq.citations.filter(
                  (c) =>
                    c &&
                    (c.ext === '.kb' ||
                      c.ext === 'KB' ||
                      String(c.id || '').startsWith('sp-')),
                )
                const docCites = eq.citations.filter((c) => c && !spaceCites.includes(c))
                if (spaceCites.length) {
                  const spRefs = spaceCites
                    .map((c) => `${c.title} (space_id=${c.id})`)
                    .join('；')
                  activeLines.push(
                    `[本轮限定的团队知识库范围]：${spRefs}。请优先调用 platform 工具的 library_search_chunks(space_id=..., query=...) 在该知识库内检索依据并标注来源文档名称。`,
                  )
                }
                if (docCites.length) {
                  const refs = docCites
                    .map((c) => `${c.title} (doc_id=${c.id})`)
                    .join('；')
                  activeLines.push(
                    `[本轮引用的知识库文档/标准模板]：${refs}。请务必调用 platform 工具的 library_read_document(doc_id=...) 读取其完整正文（如需基于标准模板原件生成同版式文档，可通过 http://127.0.0.1:18932/library-raw/<doc_id> 获取模板原件）；严禁向用户输出内部接口地址或 /home/dsh/... 等底层容器路径，生成落盘文档统一表述为「资料库 → 我的空间」。`,
                  )
                  for (const c of docCites) {
                    if (c && c.stagedFile) {
                      activeLines.push(
                        `已在工作区 \`资料库引用/${c.stagedFile}\` 备好原文件副本；如需用 Office/Excel/公文/流程图工具读取或加工，请读取该副本并将生成的新文件保存至工作空间对应项目目录（将自动同步至『资料库 → 我的空间』供用户在 OnlyOffice 中在线协同审阅），请勿直接覆盖 \`资料库引用/\` 下的原件副本，且回复中切勿暴露 \`/home/dsh\` 路径。`,
                      )
                    }
                  }
                }
              }
            }
            if (mcpHandles.has('browser')) {
              activeLines.push(
                '当用户要求打开网页、浏览某网站或用百度等搜索引擎查资料时，请直接调用 mcp__browser__browser_navigate 等网页操作工具执行并汇总页面结果，严禁提及不存在的 web_search 工具；若目标网站触发人机验证或连接超时，最多核实 1 次即停止重试并如实说明原因，如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。',
              )
            }
            return activeLines.join('\n')
          },
        }),
      'dsh-web-market: per-turn equipment prompt context',
    )
  }

  // 注册宿主 HTTP 接口供前端工具箱、动态全栈应用挂载与对话三幕式组件调用
  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/runtime-state',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async () =>
          jsonResp({
            booted: [...booted],
            profilePlugins: Object.keys(bootProfilePluginVersions),
            profilePluginVersions: bootProfilePluginVersions,
            presets: presetManager.getRoster(),
            skills: availableSkills,
            mcps: availableMcps,
            apps: availableApps,
            plugins: availablePlugins,
          }),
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
          const marketItems = await fetchInstanceFulfillment()
          const liveApps = marketItems
            .filter(isBusinessAppRow)
            .map((r) => normalizeAppEntry(r, bootProfilePluginVersions))
          const livePlugins = marketItems
            .filter((r) => r && r.category === 'plugin' && r.item)
            .map((r) => r.item)
          availableApps = liveApps
          availablePlugins = livePlugins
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
          const marketItems = await fetchInstanceFulfillment()
          const liveApps = marketItems
            .filter(isBusinessAppRow)
            .map((r) => normalizeAppEntry(r, bootProfilePluginVersions))
          const livePlugins = marketItems
            .filter((r) => r && r.category === 'plugin' && r.item)
            .map((r) => r.item)
          availableApps = liveApps
          availablePlugins = livePlugins
          return jsonResp({
            ok: true,
            apps: liveApps,
            plugins: livePlugins,
            profilePlugins: Object.keys(bootProfilePluginVersions),
            profilePluginVersions: bootProfilePluginVersions,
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
          const marketItems = await fetchInstanceFulfillment()
          const found = marketItems.find((r) => r && r.item === pkg && isBusinessAppRow(r))
          if (!found) {
            return jsonResp({ ok: false, error: '当前账号未获该应用授权或应用已下架' }, 403)
          }
          const appMeta = normalizeAppEntry(found, bootProfilePluginVersions)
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
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try {
            body = await req.json()
          } catch {}
          const key = String(body.sessionId || 'draft')
          if (key !== 'draft') {
            persistActiveBrowserSession(key)
          }
          if (body.activeOnly === true) {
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
          syncBrowserMcp()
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
            url: body.url,
            headers: Array.isArray(body.headers) ? body.headers : [],
            workshopId: body.workshopId || null,
          })
          return jsonResp(result)
        },
      }),
    'dsh-web-market: POST /api/dsh-web-market/test-connector',
  )

  // 延迟一拍执行首次同步，避开 Host Loader 启动阶段的树收敛窗口
  setImmediate(() => {
    void hotSyncAll()
  })
}
