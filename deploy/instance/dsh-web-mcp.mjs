// dsh-web-mcp：把平台 MCP 服务注册进 mcpManager（P3）。
// 每个实例自动连上平台的工具服务：身份走实例自己的
// JUPYTERHUB_API_TOKEN，平台回查 hub 认定调用者。
// 通道只认 register() 注册的条目：用户可改的 volatile 配置
// mcp-manager.config.servers 会被持续清空（部署策略：不能自己
// 加 MCP 服务）——不是隐藏入口，是实例侧强制执行。
export const name = 'dsh-web-mcp'
export const inject = ['mcpManager']

export async function apply(ctx) {
    const base = process.env.DSH_PLATFORM_URL || 'http://platform:8000'
    const token = process.env.JUPYTERHUB_API_TOKEN || ''
    const manager = ctx.mcpManager
    manager.register('platform', {
        transport: 'streamable-http',
        url: `${base}/mcp`,
        headers: { authorization: `token ${token}` },
    })

    // 部署策略：工具只能来自插件注册。用户在 Settings 里写的
    // mcp-manager.config.servers 条目清空并让 reconcile unmount；
    // 在 volatile-update（Settings 写入）和每次 watch 心跳时都查。
    const veto = () => {
        const cell = manager.config?.servers
        const servers = cell?.get?.()
        if (!servers || typeof servers !== 'object') return
        const names = Object.keys(servers)
        if (!names.length) return
        if (typeof cell.set === 'function') cell.set({})
        else for (const n of names) delete servers[n]
        ctx.logger.warn(
            `dsh-web-mcp: cleared user-configured MCP entries: ${names.join(', ')}`,
        )
        manager.entriesChanged?.('veto user-configured mcp entries')
    }
    veto()
    ctx.on('loader/volatile-update', veto)

    // 挂载和探测是异步的：等平台报 connected。headless 一发即跑
    // 必须等到工具就绪；web 返回后后台继续等（兼跑 veto 兜底）。
    const ac = new AbortController()
    const timer = setTimeout(() => ac.abort(), 30_000)
    const wait = (async () => {
        try {
            for await (const list of manager.watch(ac.signal)) {
                veto()
                const status = list.find((e) => e.name === 'platform')?.status
                if (status?.state === 'connected') return
                if (status?.state === 'failed') {
                    ctx.logger.warn(
                        `dsh-web-mcp: platform MCP failed: ${JSON.stringify(status)}`,
                    )
                    return
                }
            }
        } catch (error) {
            if (!ac.signal.aborted) {
                ctx.logger.warn(`dsh-web-mcp: watch failed: ${error}`)
            } else {
                ctx.logger.warn(
                    'dsh-web-mcp: platform MCP connect timed out;' +
                    ' tools unavailable this run',
                )
            }
        } finally {
            clearTimeout(timer)
        }
    })()
    if (process.argv.includes('headless')) await wait
}
