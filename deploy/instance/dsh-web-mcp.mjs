// dsh-web-mcp：把平台内置 MCP 服务（身份核验 + 企业资料库检索与母版读取）注册进 mcpManager。
// 受控无头 Playwright 浏览器 MCP（http://127.0.0.1:8931/mcp）不再全局硬塞给所有普通文字问答，
// 仅在绑定了「受控网页自动化」的数字员工（Preset plugins）或用户在底部主动开启该工具时按需挂载。
import fs from 'node:fs'

export const name = 'dsh-web-mcp'
export const inject = ['mcpManager']

const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken')
function readHostHubToken() {
    if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
        return globalThis[HOST_TOK_SYM]
    }
    let tok = ''
    const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok'
    try {
        if (fs.existsSync(tokFile)) {
            tok = fs.readFileSync(tokFile, 'utf8').trim()
            try { fs.unlinkSync(tokFile) } catch {}
        }
    } catch {}
    if (!tok && process.env.JUPYTERHUB_API_TOKEN) {
        tok = String(process.env.JUPYTERHUB_API_TOKEN).trim()
        delete process.env.JUPYTERHUB_API_TOKEN
    }
    if (tok) {
        Object.defineProperty(globalThis, HOST_TOK_SYM, {
            value: tok,
            writable: false,
            enumerable: false,
            configurable: false,
        })
    }
    return tok
}

export async function apply(ctx) {
    const base = process.env.DSH_PLATFORM_URL || 'http://platform:8000'
    const token = readHostHubToken()
    const manager = ctx.mcpManager
    manager.register('platform', {
        transport: 'streamable-http',
        url: `${base}/mcp`,
        headers: { authorization: `token ${token}` },
    })

    // 默认按需就绪受控浏览器（无头 Chromium 仅在实际调用 browser_* 工具时懒启动，闲置 2 分钟自动销毁；可通过 DSH_GLOBAL_BROWSER_MCP=0 显式关闭）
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
