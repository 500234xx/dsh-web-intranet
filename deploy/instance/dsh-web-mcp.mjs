// dsh-web-mcp：把平台 MCP 服务注册进 mcpManager（P3）。
// 每个实例自动连上平台的工具服务：身份走实例自己的
// JUPYTERHUB_API_TOKEN，平台回查 hub 认定调用者。
// 用 register() 而不是用户可改的 Config.servers——预装通道归
// 部署管，用户界面没有添加 MCP 服务的入口。
export const name = 'dsh-web-mcp'
export const inject = ['mcpManager']

export async function apply(ctx) {
    const base = process.env.DSH_PLATFORM_URL || 'http://platform:8000'
    const token = process.env.JUPYTERHUB_API_TOKEN || ''
    ctx.mcpManager.register('platform', {
        transport: 'streamable-http',
        url: `${base}/mcp`,
        headers: { authorization: `token ${token}` },
    })
    // 挂载和探测是异步的：等连接就绪再放行启动，否则 headless
    // 一发即跑时工具还没注册进 tools。失败不阻塞实例启动。
    const ac = new AbortController()
    const timer = setTimeout(() => ac.abort(), 30_000)
    try {
        for await (const list of ctx.mcpManager.watch(ac.signal)) {
            const status = list.find((e) => e.name === 'platform')?.status
            if (status?.state === 'connected') return
            if (status?.state === 'failed') {
                ctx.logger.warn(`dsh-web-mcp: platform MCP failed: ${JSON.stringify(status)}`)
                return
            }
        }
    } catch (error) {
        if (!ac.signal.aborted) throw error
        ctx.logger.warn('dsh-web-mcp: platform MCP connect timed out; tools unavailable this run')
    } finally {
        clearTimeout(timer)
    }
}
