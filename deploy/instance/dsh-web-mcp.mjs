// dsh-web-mcp：把平台内置 MCP 服务（whoami 身份核验 + 个人层级资料库全文检索 library_search_chunks 与读取 library_read_document）
// 注册进 mcpManager，按需就绪受控浏览器通道（http://127.0.0.1:8931/mcp），
// 同时在本机回环 127.0.0.1:18935 启动开放公共能力网关安全转发器（仅放行 /api/open/v1/*，内存注入实例令牌，零环境变量泄露）。
import http from 'node:http'
import https from 'node:https'
import { readHostHubToken } from './host-token.mjs'

export const name = 'dsh-web-mcp'
export const inject = ['mcpManager']

const OPEN_GATEWAY_PORT = Number(process.env.DSH_OPEN_LOOPBACK_PORT || 18935)

function startOpenGatewayLoopback(baseUrl, token, logger) {
    if (globalThis.__dshOpenGatewayLoopbackServer) return
    const targetOrigin = new URL(baseUrl)
    const client = targetOrigin.protocol === 'https:' ? https : http

    const server = http.createServer((req, res) => {
        const rawUrl = req.url || '/'
        if (!rawUrl.startsWith('/api/open/v1/') && rawUrl !== '/api/open/v1') {
            res.writeHead(403, { 'content-type': 'application/json; charset=utf-8' })
            res.end(JSON.stringify({ error: 'loopback proxy only permits /api/open/v1/*' }))
            return
        }
        const fwdHeaders = { ...req.headers }
        delete fwdHeaders.cookie
        delete fwdHeaders['x-api-key']
        fwdHeaders.host = targetOrigin.host
        fwdHeaders.authorization = `token ${token}`

        const upstreamReq = client.request(
            {
                protocol: targetOrigin.protocol,
                hostname: targetOrigin.hostname,
                port: targetOrigin.port || (targetOrigin.protocol === 'https:' ? 443 : 80),
                method: req.method,
                path: rawUrl,
                headers: fwdHeaders,
                timeout: 120_000,
            },
            (upstreamRes) => {
                res.writeHead(upstreamRes.statusCode || 502, upstreamRes.headers)
                upstreamRes.pipe(res)
            },
        )
        upstreamReq.on('timeout', () => {
            upstreamReq.destroy(new Error('upstream open gateway timeout'))
        })
        upstreamReq.on('error', (err) => {
            if (!res.headersSent) {
                res.writeHead(502, { 'content-type': 'application/json; charset=utf-8' })
                res.end(JSON.stringify({ error: `open gateway unreachable: ${err.message}` }))
            } else {
                res.destroy()
            }
        })
        req.pipe(upstreamReq)
    })

    server.on('error', (err) => {
        logger?.warn?.(`dsh-web-mcp: open gateway loopback port ${OPEN_GATEWAY_PORT} skipped: ${err.message}`)
    })
    server.listen(OPEN_GATEWAY_PORT, '127.0.0.1', () => {
        globalThis.__dshOpenGatewayLoopbackServer = server
    })
    server.unref()
}

export async function apply(ctx) {
    const base = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/+$/, '')
    const token = readHostHubToken()
    startOpenGatewayLoopback(base, token, ctx.logger)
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
