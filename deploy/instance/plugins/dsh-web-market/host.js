// dsh-web-market 宿主侧：按本人安装声明履约技能与 MCP，并向前端工具箱整页报告
// 本次容器启动已实际装载的技能/MCP 集合（用于精确计算「已安装 vs 待重启生效」）。
// 插件类由 start.sh 的 fulfill-plugins.sh 在应用启动前装齐与对账卸载。
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync,
         writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export const name = 'dsh-web-market'
export const inject = ['mcpManager', 'pluginManager', 'connection']

const PLATFORM = process.env.DSH_PLATFORM_URL || 'http://platform:8000'
const TOKEN = process.env.JUPYTERHUB_API_TOKEN || ''
const DSH_HOME = process.env.DSH_HOME || '/home/dsh/.dsh'
const SKILLS_DIR = join(DSH_HOME, 'skills')
const PROFILE_PKG = join(DSH_HOME, 'profiles', 'web', 'package.json')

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
    if (!registry || !version) return false
    const meta = spawnSync(
        'npm', ['view', `${item}@${version}`, 'dist.tarball',
                '--registry', registry],
        { encoding: 'utf8', timeout: 30_000 })
    const url = (meta.stdout || '').trim().split('\n').pop()
    if (meta.status !== 0 || !url || !url.startsWith('http')) {
        ctx.logger.warn(`dsh-web-market: ${item} tarball 地址取不到`)
        return false
    }
    const dir = mkdtempSync(join(tmpdir(), 'dsh-skill-'))
    try {
        const tgz = join(dir, 'pkg.tgz')
        const got = spawnSync('curl', ['-fsSL', '-o', tgz, url],
            { timeout: 60_000 })
        if (got.status !== 0) {
            ctx.logger.warn(`dsh-web-market: ${item} 下载失败`)
            return false
        }
        const un = spawnSync('tar', ['-xzf', tgz, '-C', dir],
            { timeout: 30_000 })
        if (un.status !== 0) {
            ctx.logger.warn(`dsh-web-market: ${item} 解包失败`)
            return false
        }
        const dest = skillDir(item)
        mkdirSync(SKILLS_DIR, { recursive: true })
        rmSync(dest, { recursive: true, force: true })
        spawnSync('cp', ['-Rf', join(dir, 'package'), dest])
        if (existsSync(join(dest, 'SKILL.md'))) {
            ctx.logger.info(`dsh-web-market: 技能 ${item} 已装到 ${dest}`)
            return true
        }
        ctx.logger.warn(`dsh-web-market: ${item} 里没有 SKILL.md`)
        return false
    } finally {
        rmSync(dir, { recursive: true, force: true })
    }
}

const skillDir = (item) => join(SKILLS_DIR, item.replace(/^@[^/]+\//, ''))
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

function profileDeps() {
    try {
        return JSON.parse(readFileSync(PROFILE_PKG, 'utf8')).dependencies || {}
    } catch {
        return {}
    }
}

export async function apply(ctx) {
    const booted = new Set()
    ctx.effect(() =>
        ctx.connection.fetch.register({
            path: '/api/dsh-web-market/runtime-state',
            methods: ['GET'],
            requestBody: 'buffered',
            fetch: async () =>
                new Response(
                    JSON.stringify({
                        booted: [...booted],
                        profilePlugins: Object.keys(profileDeps()).filter(
                            (k) => !String(profileDeps()[k]).startsWith('file:'),
                        ),
                    }),
                    {
                        status: 200,
                        headers: { 'content-type': 'application/json' },
                    },
                ),
        }),
        'dsh-web-market: GET /api/dsh-web-market/runtime-state',
    )

    const items = await installedItems()
    const deps = profileDeps()
    const wantedSkills = new Set(
        items.filter((r) => r.kind === 'skill').map((r) => r.item))
    reconcileSkills(ctx, wantedSkills)

    for (const row of items) {
        const spec = typeof row.spec === 'string'
            ? JSON.parse(row.spec || '{}') : (row.spec || {})
        if (row.kind === 'mcp' && spec.mcp) {
            try {
                const conf = JSON.parse(JSON.stringify(spec.mcp)
                    .replaceAll('${JUPYTERHUB_API_TOKEN}', TOKEN))
                // 场景插件本体（如 dsh-web-supervision）已装入时自带同源 supervision MCP，
                // 跳过同名同址重复注册以避免智能体侧出现双份重复工具，同时记为已履约。
                if (
                    row.item === 'sup-mcp' &&
                    'dsh-web-supervision' in deps &&
                    String(conf.url || '').includes('/mcp')
                ) {
                    booted.add(row.item)
                    ctx.logger.info(
                        `dsh-web-market: MCP ${row.item} 与已加载督办插件同源，复用连接`,
                    )
                    continue
                }
                ctx.mcpManager.register(row.item, conf)
                booted.add(row.item)
                ctx.logger.info(`dsh-web-market: MCP ${row.item} 已注册`)
            } catch (e) {
                ctx.logger.warn(`dsh-web-market: MCP ${row.item} 注册失败: ${e}`)
            }
        }
        if (row.kind === 'skill') {
            if (installSkill(ctx, row.item, spec)) booted.add(row.item)
        }
    }
}
