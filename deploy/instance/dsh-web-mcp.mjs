// dsh-web-mcp：把平台内置 MCP 服务（身份核验 + 企业资料库检索与母版读取）注册进 mcpManager。
// 受控无头 Playwright 浏览器 MCP（http://127.0.0.1:8931/mcp）不再全局硬塞给所有普通文字问答，
// 仅在绑定了「受控网页自动化」的数字员工（Preset plugins）或用户在底部主动开启该工具时按需挂载。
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

    // 若环境变量显式声明全局挂载受控浏览器（如自动化测试或管理诊断），则一并注册
    if (process.env.DSH_GLOBAL_BROWSER_MCP === '1') {
        manager.register('browser', {
            transport: 'streamable-http',
            url: 'http://127.0.0.1:8931/mcp',
        })
    }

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
