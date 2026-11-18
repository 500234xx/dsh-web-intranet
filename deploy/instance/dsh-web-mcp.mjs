// dsh-web-mcp：把平台 MCP 服务注册进 mcpManager（P3）。
// 每个实例自动连上平台的工具服务：身份走实例自己的
// JUPYTERHUB_API_TOKEN，平台回查 hub 认定调用者。
// 通道只认 register() 注册的条目：mcp-manager.config.servers 由
// admin --patch 在最高配置层钉成 {}（见 start.sh adminPatch）——
// 用户在任何更低层（profile cordis.patch.yml、Settings 写入）
// 配置的条目都在解析时被整体遮蔽，`dsh --dump-config` 里
// 生效的 servers 恒为 {}，永远不会进到 mcp-manager。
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

    // 挂载和探测是异步的：等平台报 connected。headless 一发即跑
    // 必须等到工具就绪；web 返回后后台继续等。
    const ac = new AbortController()
    const timer = setTimeout(() => ac.abort(), 30_000)
    const wait = (async () => {
        try {
            for await (const list of manager.watch(ac.signal)) {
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
