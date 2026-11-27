// dsh-web-market 宿主侧（Platform 2.0）：
// 1. 履约平台已授权且启用的官方/组织共享数字员工（Preset）、技能（Skill）与受控 MCP；
// 2. 同步员工「我的工坊」个人自建技能（落 ~/.dsh/skills/custom-*）、白名单远程 HTTP MCP 与个人自建数字员工（落 ~/.dsh/custom-presets/），
//    严格过滤被管理员封禁（status === 'banned'）的条目，支持 0 秒热组装与即时生效；
// 3. 通过 ctx.systemPrompt.context 动态注入会话单轮临时挂载的「技能 / MCP / @资料库母版」上下文。
import { spawn, spawnSync } from 'node:child_process'
import {
  chmodSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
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

const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken')
function readHostHubToken() {
  if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
    return globalThis[HOST_TOK_SYM]
  }
  let tok = ''
  const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok'
  try {
    if (existsSync(tokFile)) {
      tok = readFileSync(tokFile, 'utf8').trim()
      try { unlinkSync(tokFile) } catch {}
    }
  } catch {}
  if (!tok && process.env.JUPYTERHUB_API_TOKEN) {
    tok = String(process.env.JUPYTERHUB_API_TOKEN).trim()
    delete process.env.JUPYTERHUB_API_TOKEN
  }
  if (tok) {
    Object.defineProperty(globalThis, HOST_TOK_SYM, {
      value: tok,
      writable: false,
      enumerable: false,
      configurable: false,
    })
  }
  return tok
}

const PLATFORM = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/$/, '')
const TOKEN = readHostHubToken()
const DSH_HOME = process.env.DSH_HOME || '/home/dsh/.dsh'
const SKILLS_DIR = join(DSH_HOME, 'skills')
const PROFILE_PKG = join(DSH_HOME, 'profiles', 'web', 'package.json')
const STATE_FILE = join(SKILLS_DIR, '.dsh-web-market.json')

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
      })
      return
    }
    const runDir = mkdtempSync(join(tmpdir(), 'dsh-skill-sandbox-'))
    const wsDir = process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间'
    try {
      mkdirSync(wsDir, { recursive: true })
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
        cwd: wsDir,
        env: {
          ...process.env,
          SKILL_DIR: runDir,
          WORKSPACE_DIR: wsDir,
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
          stdout,
          stderr: `${stderr}\n${err.message}`.trim(),
          durationMs: Date.now() - started,
        })
      })
      child.on('close', (code) => {
        clearTimeout(timer)
        rmSync(runDir, { recursive: true, force: true })
        const finalErr = killedByTimeout
          ? `${stderr}\n[沙箱保护] 脚本执行超过 35 秒已自动终止`.trim()
          : stderr
        resolve({
          ok: !killedByTimeout && code === 0,
          exitCode: killedByTimeout ? 124 : (code ?? 1),
          stdout,
          stderr: finalErr,
          durationMs: Date.now() - started,
        })
      })
    } catch (err) {
      rmSync(runDir, { recursive: true, force: true })
      resolve({
        ok: false,
        exitCode: 1,
        stdout: '',
        stderr: String(err?.message || err),
        durationMs: 0,
      })
    }
  })
}

function installCatalogSkill(ctx, item, spec) {
  const registry = String((spec && spec.registry) || '').replace(/\/$/, '')
  const version = spec && spec.version
  if (registry && version) {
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
            const dest = skillDir(item)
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

export async function apply(ctx) {
  const booted = new Set()
  const mcpHandles = new Map() // name -> { dispose, sig }
  const presetManager = new PresetHotManager(ctx, DSH_HOME)
  const sessionEquipment = new Map() // sessionId -> { skills: [], mcps: [], citations: [], browserArmed: false }
  let availableSkills = []
  let availableMcps = []
  let browserArmedByComposer = false

  const syncBrowserMcp = () => {
    const wantBrowser =
      process.env.DSH_GLOBAL_BROWSER_MCP !== '0' &&
      (process.env.DSH_GLOBAL_BROWSER_MCP === '1' ||
        presetManager.hasPlaywrightPresetEnabled() ||
        browserArmedByComposer ||
        true)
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
      { id: 'platform', title: '资料库检索与母版', source: 'builtin' },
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

    await presetManager.sync(desiredPresets)
    syncBrowserMcp()
    return {
      roster: presetManager.getRoster(),
      skills: availableSkills,
      mcps: availableMcps,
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
                const refs = eq.citations
                  .map((c) => `${c.title} (doc_id=${c.id})`)
                  .join('；')
                activeLines.push(
                  `[本轮引用的企业知识库文档/标准模板]：${refs}。请务必调用 platform 工具的 library_read_document(doc_id=...) 读取其完整正文或通过 /api/instance/library/docs/<doc_id>/raw 下载模板原件后再作答或生成交付物。`,
                )
              }
            }
            if (mcpHandles.has('browser')) {
              activeLines.push(
                '当用户要求打开网页、浏览某网站或用百度等搜索引擎查资料时，请直接调用 mcp__browser__browser_navigate 等网页操作工具执行并汇总页面结果，严禁提及不存在的 web_search 工具。',
              )
            }
            return activeLines.join('\n')
          },
        }),
      'dsh-web-market: per-turn equipment prompt context',
    )
  }

  // 注册宿主 HTTP 接口供前端工具箱与对话三幕式组件调用
  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-market/runtime-state',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async () =>
          jsonResp({
            booted: [...booted],
            profilePlugins: Object.keys(profileDeps()).filter(
              (k) => !String(profileDeps()[k]).startsWith('file:'),
            ),
            presets: presetManager.getRoster(),
            skills: availableSkills,
            mcps: availableMcps,
          }),
      }),
    'dsh-web-market: GET /api/dsh-web-market/runtime-state',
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
          sessionEquipment.set(key, { skills, mcps, citations })
          browserArmedByComposer = [...sessionEquipment.values()].some(
            (v) => Array.isArray(v.mcps) && v.mcps.includes('browser'),
          )
          syncBrowserMcp()
          return jsonResp({ ok: true })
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

  // 延迟一拍执行首次同步，避开 Host Loader 启动阶段的树收敛窗口
  setImmediate(() => {
    void hotSyncAll()
  })
}
