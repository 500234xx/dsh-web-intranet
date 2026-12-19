// dsh-web-mcp：把平台内置 MCP 服务（whoami + 正交三步资料库检索 library_browse_index / library_hybrid_search / library_read_section）
// 注册进 mcpManager（受控浏览器 browser MCP 由 dsh-web-market 按会话「网页操作」开关按需挂载，日常对话零上下文占用），
// 同时在本机回环 127.0.0.1:18935 启动开放公共能力网关安全转发器（仅放行 /api/open/v1/*，内存注入实例令牌，零环境变量泄露）。
import http from 'node:http'
import https from 'node:https'
import path from 'node:path'
import { readHostHubToken } from './host-token.mjs'

export const name = 'dsh-web-mcp'
export const inject = ['mcpManager']

const OPEN_GATEWAY_PORT = Number(process.env.DSH_OPEN_LOOPBACK_PORT || 18935)
const OPEN_GATEWAY_TIMEOUT_MS = Number(
    process.env.DSH_OPEN_LOOPBACK_TIMEOUT_MS || process.env.DSH_OPEN_GATEWAY_TIMEOUT_MS || 660_000,
)

export function normalizeOpenGatewayPath(rawUrl) {
    const full = String(rawUrl || '/')
    if (/[\x00-\x1f\x7f\\]/.test(full)) {
        return null
    }
    const qIdx = full.indexOf('?')
    const rawPathname = qIdx >= 0 ? full.slice(0, qIdx) : full
    const rawQuery = qIdx >= 0 ? full.slice(qIdx) : ''
    if (!rawPathname.startsWith('/')) {
        return null
    }
    if (/(?:^|\/)\.\.(?:\/|$)|%2e|%2f|%5c/i.test(rawPathname)) {
        return null
    }
    const normPathname = path.posix.normalize(rawPathname)
    if (normPathname !== '/api/open/v1' && !normPathname.startsWith('/api/open/v1/')) {
        return null
    }
    return `${normPathname}${rawQuery}`
}

function startOpenGatewayLoopback(baseUrl, token, logger) {
    if (globalThis.__dshOpenGatewayLoopbackServer) {
        return Promise.resolve(globalThis.__dshOpenGatewayLoopbackServer)
    }
    if (globalThis.__dshOpenGatewayLoopbackPromise) {
        return globalThis.__dshOpenGatewayLoopbackPromise
    }
    const targetOrigin = new URL(baseUrl)
    const client = targetOrigin.protocol === 'https:' ? https : http

    const server = http.createServer((req, res) => {
        const safePath = normalizeOpenGatewayPath(req.url || '/')
        if (!safePath) {
            res.writeHead(403, { 'content-type': 'application/json; charset=utf-8' })
            res.end(JSON.stringify({ error: 'loopback proxy only permits /api/open/v1/*' }))
            return
        }
        req.socket?.setNoDelay?.(true)
        res.socket?.setNoDelay?.(true)

        const fwdHeaders = { ...req.headers }
        delete fwdHeaders.cookie
        delete fwdHeaders['x-api-key']
        delete fwdHeaders.connection
        fwdHeaders.host = targetOrigin.host
        fwdHeaders.authorization = `token ${token}`

        const upstreamReq = client.request(
            {
                protocol: targetOrigin.protocol,
                hostname: targetOrigin.hostname,
                port: targetOrigin.port || (targetOrigin.protocol === 'https:' ? 443 : 80),
                method: req.method,
                path: safePath,
                headers: fwdHeaders,
                timeout: OPEN_GATEWAY_TIMEOUT_MS,
            },
            (upstreamRes) => {
                upstreamRes.socket?.setNoDelay?.(true)
                const outHeaders = {}
                for (const [k, v] of Object.entries(upstreamRes.headers || {})) {
                    if (v === undefined) continue
                    const lk = k.toLowerCase()
                    if (lk === 'connection' || lk === 'transfer-encoding' || lk === 'keep-alive') {
                        continue
                    }
                    outHeaders[k] = v
                }
                const ct = String(outHeaders['content-type'] || '').toLowerCase()
                if (ct.includes('text/event-stream')) {
                    outHeaders['cache-control'] = outHeaders['cache-control'] || 'no-cache, no-transform'
                    outHeaders['x-accel-buffering'] = 'no'
                    delete outHeaders['content-length']
                }
                res.writeHead(upstreamRes.statusCode || 502, outHeaders)
                res.flushHeaders?.()
                upstreamRes.on('data', (chunk) => {
                    if (!res.writableEnded && !res.destroyed) {
                        res.write(chunk)
                    }
                })
                upstreamRes.on('end', () => {
                    if (!res.writableEnded && !res.destroyed) {
                        res.end()
                    }
                })
                upstreamRes.on('error', () => {
                    if (!res.destroyed) res.destroy()
                })
            },
        )
        upstreamReq.on('socket', (sock) => {
            sock.setNoDelay?.(true)
        })
        upstreamReq.on('timeout', () => {
            upstreamReq.destroy(new Error('upstream open gateway timeout'))
        })
        upstreamReq.on('error', (err) => {
            if (!res.headersSent) {
                res.writeHead(502, { 'content-type': 'application/json; charset=utf-8' })
                res.end(JSON.stringify({ error: `open gateway unreachable: ${err.message}` }))
            } else if (!res.destroyed) {
                res.destroy()
            }
        })
        res.on('close', () => {
            if (!res.writableEnded && !upstreamReq.destroyed) {
                upstreamReq.destroy()
            }
        })
        req.on('error', () => {
            if (!upstreamReq.destroyed) upstreamReq.destroy()
        })
        req.pipe(upstreamReq)
    })

    server.requestTimeout = 0
    server.headersTimeout = Math.max(OPEN_GATEWAY_TIMEOUT_MS + 5_000, 305_000)
    server.keepAliveTimeout = 65_000

    const ready = new Promise((resolveReady) => {
        const onListenError = (err) => {
            globalThis.__dshOpenGatewayLoopbackPromise = null
            if (err && err.code === 'EADDRINUSE') {
                logger?.info?.(`dsh-web-mcp: open gateway loopback port ${OPEN_GATEWAY_PORT} already bound`)
            } else {
                logger?.warn?.(`dsh-web-mcp: open gateway loopback port ${OPEN_GATEWAY_PORT} skipped: ${err?.message || err}`)
            }
            resolveReady(null)
        }
        server.once('error', onListenError)
        server.listen(OPEN_GATEWAY_PORT, '127.0.0.1', () => {
            server.off('error', onListenError)
            server.on('error', (runtimeErr) => {
                logger?.warn?.(`dsh-web-mcp: open gateway loopback error: ${runtimeErr?.message || runtimeErr}`)
            })
            globalThis.__dshOpenGatewayLoopbackServer = server
            resolveReady(server)
        })
        server.unref()
    })
    globalThis.__dshOpenGatewayLoopbackPromise = ready
    return ready
}

export async function apply(ctx) {
    const base = (process.env.DSH_PLATFORM_URL || 'http://platform:8000').replace(/\/+$/, '')
    const token = readHostHubToken()
    await startOpenGatewayLoopback(base, token, ctx.logger)
    const manager = ctx.mcpManager
    manager.register('platform', {
        transport: 'streamable-http',
        url: `${base}/mcp`,
        headers: { authorization: `token ${token}` },
    })

    // 受控浏览器 browser MCP 不再在容器启动时全局常驻注册，交由 dsh-web-market 按会话底栏「网页操作」开关或专员 playwright 声明按需挂载，避免日常对话无谓注入 25 个浏览器工具 Schema。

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
