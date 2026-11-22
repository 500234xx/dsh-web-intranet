// dsh-web-market 宿主侧：工具箱全员履约。
// 实例启动时向平台取全员下发清单（插件/技能/MCP 三类）：
// 插件经 pluginManager.installBundle 从内网源直装，技能解包进
// $DSH_HOME/skills/（user-dsh 技能根，自动可见），MCP 服务经
// ctx.mcpManager.register() 挂载。平台不可达不挡启动。
// 用户无自装通道（O3 统一下发）：本插件不再提供上传端点。
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync,
         writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export const name = 'dsh-web-market'
export const inject = ['mcpManager', 'pluginManager']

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

async function installPlugin(ctx, item, spec) {
    const registry = (spec.registry || '').replace(/\/$/, '')
    const version = spec.version
    if (!registry || !version) return
    try {
        // 与客户端直装同形：Result<ChangeResult>，done/restart-required
        // 都算装上（重启类在下次容器启动自然生效）
        const r = await ctx.pluginManager.installBundle(
            `${item}@${version}`, { registry })
        const cr = r && r.value
        const app = cr && cr.application
        if (!r || r.ok !== true || !['done', 'restart-required'].includes(app)) {
            const why = cr && cr.error && (cr.error.message || cr.error.code)
            ctx.logger.warn(
                `dsh-web-market: 插件 ${item} 下发失败: ${why || '未知'}`)
            return
        }
        ctx.logger.info(`dsh-web-market: 插件 ${item} 已下发`)
    } catch (e) {
        ctx.logger.warn(`dsh-web-market: 插件 ${item} 下发异常: ${e}`)
    }
}

// 下架即回收：清单是实例的真相，每次启动按清单重放——工具箱曾下发、
// 现在不在清单里的插件卸掉（预装 DSH_PLUGINS 与用户侧无涉，不碰）。
const PLUGIN_STATE = join(SKILLS_DIR, '.dsh-web-market-plugins.json')

function reconcilePlugins(ctx, wanted) {
    let prev = []
    try { prev = JSON.parse(readFileSync(PLUGIN_STATE, 'utf8')) }
    catch { /* 第一次跑没有状态文件 */ }
    for (const item of prev) {
        if (wanted.has(item)) continue
        try {
            const r = ctx.pluginManager.removeBundle(item)
            if (!r || r.ok !== true) throw new Error('removeBundle 未成功')
            ctx.logger.info(`dsh-web-market: 插件 ${item} 已随下架回收`)
        } catch (e) {
            ctx.logger.warn(`dsh-web-market: 插件 ${item} 回收失败: ${e}`)
        }
    }
    try {
        mkdirSync(SKILLS_DIR, { recursive: true })
        writeFileSync(PLUGIN_STATE, JSON.stringify([...wanted]) + '\n')
    } catch (e) {
        ctx.logger.warn(`dsh-web-market: 插件状态写失败: ${e}`)
    }
}

export async function apply(ctx) {
    const items = await installedItems()
    const wantedSkills = new Set(
        items.filter((r) => r.kind === 'skill').map((r) => r.item))
    reconcileSkills(ctx, wantedSkills)
    const wantedPlugins = new Set(
        items.filter((r) => r.kind === 'plugin').map((r) => r.item))
    reconcilePlugins(ctx, wantedPlugins)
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
        if (row.kind === 'plugin') await installPlugin(ctx, row.item, spec)
    }
}
