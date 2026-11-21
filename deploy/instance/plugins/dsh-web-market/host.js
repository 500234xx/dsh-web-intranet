// dsh-web-market 宿主侧：工具箱履约。
// 实例启动时向平台取本用户的非插件类安装记录（skill/mcp），
// 技能解包进 $DSH_HOME/skills/（user-dsh 技能根，自动可见），
// MCP 服务经 ctx.mcpManager.register() 挂载。平台不可达不挡启动。
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync,
         writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export const name = 'dsh-web-market'
export const inject = ['mcpManager']

// 上传落盘上限与目录：浏览器拖来的 tgz 先进 /tmp，
// 装完由实例容器生命周期回收，不额外清理。
const UPLOAD_MAX = 100 * 1024 * 1024
const UPLOAD_DIR = '/tmp/dsh-web-uploads'

// 上传端点：POST /api/dsh-web-market/upload?name=x.tgz，body 是包内容。
// 装「自己的插件」唯一的形态——目录/名字/git 都不走，只收 tarball。
async function serveUpload(request) {
    const name = new URL(request.url).searchParams.get('name') || 'plugin.tgz'
    const safe = name.replace(/[^\w.@-]+/g, '-').replace(/^-+/, '') || 'plugin.tgz'
    if (!/\.(?:tgz|tar\.gz)$/i.test(safe))
        return Response.json({ error: '只接受 .tgz/.tar.gz 包' }, { status: 400 })
    const len = Number(request.headers.get('content-length') || 0)
    if (len > UPLOAD_MAX)
        return Response.json({ error: '包太大' }, { status: 413 })
    const buf = Buffer.from(await request.arrayBuffer())
    if (buf.length === 0 || buf.length > UPLOAD_MAX)
        return Response.json({ error: '包太大或为空' }, { status: 413 })
    // npm tarball 都是 gzip：魔数 1f 8b，挡住改名伪装。
    if (buf[0] !== 0x1f || buf[1] !== 0x8b)
        return Response.json({ error: '不是有效的 npm tarball' }, { status: 400 })
    const dir = mkdtempSync(join(UPLOAD_DIR, 'pkg-'))
    const path = join(dir, safe)
    writeFileSync(path, buf)
    return Response.json({ path, spec: `file:${path}` })
}

const PLATFORM = process.env.DSH_PLATFORM_URL || 'http://platform:8000'
const TOKEN = process.env.JUPYTERHUB_API_TOKEN || ''
const SKILLS_DIR = join(process.env.DSH_HOME || '/home/dsh/.dsh', 'skills')

async function installedItems() {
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

// 技能包 = npm tarball 内含 SKILL.md；解到 user-dsh 技能根即生效。
function installSkill(ctx, item, spec) {
    const registry = (spec.registry || '').replace(/\/$/, '')
    const version = spec.version
    if (!registry || !version) return
    const meta = spawnSync(
        'npm', ['view', `${item}@${version}`, 'dist.tarball',
                '--registry', registry],
        { encoding: 'utf8', timeout: 30_000 })
    const url = (meta.stdout || '').trim().split('\n').pop()
    if (meta.status !== 0 || !url || !url.startsWith('http')) {
        ctx.logger.warn(`dsh-web-market: ${item} tarball 地址取不到`)
        return
    }
    const dir = mkdtempSync(join(tmpdir(), 'dsh-skill-'))
    try {
        const tgz = join(dir, 'pkg.tgz')
        const got = spawnSync('curl', ['-fsSL', '-o', tgz, url],
            { timeout: 60_000 })
        if (got.status !== 0) {
            ctx.logger.warn(`dsh-web-market: ${item} 下载失败`)
            return
        }
        const un = spawnSync('tar', ['-xzf', tgz, '-C', dir],
            { timeout: 30_000 })
        if (un.status !== 0) {
            ctx.logger.warn(`dsh-web-market: ${item} 解包失败`)
            return
        }
        const dest = skillDir(item)
        mkdirSync(SKILLS_DIR, { recursive: true })
        // npm tarball 顶层是 package/，整包拷成技能目录
        rmSync(dest, { recursive: true, force: true })
        spawnSync('cp', ['-Rf', join(dir, 'package'), dest])
        if (existsSync(join(dest, 'SKILL.md'))) {
            ctx.logger.info(`dsh-web-market: 技能 ${item} 已装到 ${dest}`)
        } else {
            ctx.logger.warn(`dsh-web-market: ${item} 里没有 SKILL.md`)
        }
    } finally {
        rmSync(dir, { recursive: true, force: true })
    }
}

const skillDir = (item) => join(SKILLS_DIR, item.replace(/^@[^/]+\//, ''))
// 工具箱装过的技能记在这个文件里；对账只删名单内的目录，
// 预装/手工放进 skills/ 的目录不受影响。
const STATE_FILE = join(SKILLS_DIR, '.dsh-web-market.json')

function reconcileSkills(ctx, wanted) {
    let prev = []
    try { prev = JSON.parse(readFileSync(STATE_FILE, 'utf8')) }
    catch { /* 第一次跑没有状态文件 */ }
    for (const item of prev) {
        if (wanted.has(item)) continue
        const dest = skillDir(item)
        if (!dest.startsWith(SKILLS_DIR)) continue
        rmSync(dest, { recursive: true, force: true })
        ctx.logger.info(`dsh-web-market: 技能 ${item} 已清理`)
    }
    try {
        mkdirSync(SKILLS_DIR, { recursive: true })
        writeFileSync(STATE_FILE, JSON.stringify([...wanted]) + '\n')
    } catch (e) {
        ctx.logger.warn(`dsh-web-market: 状态文件写失败: ${e}`)
    }
}

export async function apply(ctx) {
    // connection 在 headless profile 不一定有，可选注入不挡激活
    ctx.inject(['connection'], (scope) => {
        mkdirSync(UPLOAD_DIR, { recursive: true })
        scope.effect(() => scope.connection.fetch.register({
            path: '/api/dsh-web-market/upload',
            methods: ['POST'],
            requestBody: 'buffered',
            fetch: serveUpload,
        }), 'dsh-web-market: upload')
    })

    const items = await installedItems()
    const wantedSkills = new Set(
        items.filter((r) => r.kind === 'skill').map((r) => r.item))
    reconcileSkills(ctx, wantedSkills)
    for (const row of items) {
        const spec = typeof row.spec === 'string'
            ? JSON.parse(row.spec || '{}') : (row.spec || {})
        if (row.kind === 'mcp' && spec.mcp) {
            try {
                // 规格里的 ${JUPYTERHUB_API_TOKEN} 换成实例自己的令牌——
                // mcp 包作者不知道每用户凭据，只能写占位符
                const conf = JSON.parse(JSON.stringify(spec.mcp)
                    .replaceAll('${JUPYTERHUB_API_TOKEN}', TOKEN))
                ctx.mcpManager.register(row.item, conf)
                ctx.logger.info(`dsh-web-market: MCP ${row.item} 已注册`)
            } catch (e) {
                ctx.logger.warn(`dsh-web-market: MCP ${row.item} 注册失败: ${e}`)
            }
        }
        if (row.kind === 'skill') installSkill(ctx, row.item, spec)
    }
}
