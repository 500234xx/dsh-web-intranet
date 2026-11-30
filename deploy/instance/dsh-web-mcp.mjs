// dsh-web-mcp：把平台内置 MCP 服务（whoami 身份核验 + 个人层级资料库全文检索 library_search_chunks 与读取 library_read_document）
// 注册进 mcpManager（已随共享模板中心收敛移除 library_list_templates，公文/汇报参考规范随镜像内置于 /opt/dsh-web/templates/），
// 并默认按需就绪受控浏览器通道（http://127.0.0.1:8931/mcp）。
import { readHostHubToken } from './host-token.mjs'

export const name = 'dsh-web-mcp'
export const inject = ['mcpManager']

export async function apply(ctx) {
    const base = process.env.DSH_PLATFORM_URL || 'http://platform:8000'
    const token = readHostHubToken()
    const manager = ctx.mcpManager
    manager.register('platform', {
        transport: 'streamable-http',
        url: `${base}/mcp`,
        headers: { authorization: `token ${token}` },
    })

    // 默认按需就绪受控浏览器（Chromium 仅在实际调用 browser_* 工具时懒启动，闲置 2 分钟自动销毁；可通过 DSH_GLOBAL_BROWSER_MCP=0 显式关闭）
    if (process.env.DSH_GLOBAL_BROWSER_MCP !== '0') {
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
