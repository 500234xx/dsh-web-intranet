// dsh-web-supervision/mcp.mjs：headless 通道的督办 MCP 注册。
// host.js 还带 fetch 代理路由，依赖 connection 服务（web 专属），
// headless 会话没有它——完整插件在 headless 永远 pending，
// 督办工具就断了。本文件只做一件事：注册 supervision MCP，
// 与 host.js 注册的同名同址（web 会话由 host.js 负责本服务，
// headless 会话由本文件补位）。
export const name = 'dsh-web-supervision-mcp'

// 服务地址来自底座实例环境里的通用服务表（hub 按服务接入注册表
// 下发 DSH_SERVICE_URLS）；底座不提供任何场景专属 env。
function serviceUrl() {
    try {
        return (JSON.parse(process.env.DSH_SERVICE_URLS || '{}')
            .supervision) || 'http://supervision:8000'
    } catch {
        return 'http://supervision:8000'
    }
}
export const inject = ['mcpManager']

export async function apply(ctx) {
    const base = serviceUrl()
    const manager = ctx.mcpManager
    manager.register('supervision', {
        transport: 'streamable-http',
        url: `${base}/mcp`,
        headers: {
            authorization: `token ${process.env.JUPYTERHUB_API_TOKEN || ''}`,
        },
    })
    // 与 dsh-web-mcp 同款：headless 一发即跑，必须等到 connected，
    // 不然提示词先到、工具还没在注册表里
    const ac = new AbortController()
    const timer = setTimeout(() => ac.abort(), 30_000)
    const wait = (async () => {
        try {
            for await (const list of manager.watch(ac.signal)) {
                const status = list.find((e) => e.name === 'supervision')?.status
                if (status?.state === 'connected') return
                if (status?.state === 'failed') {
                    ctx.logger.warn(
                        `dsh-web-supervision-mcp: supervision MCP failed: ` +
                        JSON.stringify(status))
                    return
                }
            }
        } catch (error) {
            if (!ac.signal.aborted) {
                ctx.logger.warn(`dsh-web-supervision-mcp: watch failed: ${error}`)
            } else {
                ctx.logger.warn(
                    'dsh-web-supervision-mcp: supervision MCP connect ' +
                    'timed out; sup tools unavailable this run')
            }
        } finally {
            clearTimeout(timer)
        }
    })()
    if (process.argv.includes('headless')) await wait
}
