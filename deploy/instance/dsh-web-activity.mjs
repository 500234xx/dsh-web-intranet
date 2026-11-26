// 平台活动上报插件：实例里有智能体在跑时，向 hub 上报"还在忙"，
// 防止 jupyterhub-idle-culler 把还有任务的实例当空闲回收。
// 判断依据：ctx.agents 里是否有 status === 'running' 的 agent
// （DSH 的 bash 工具在 agent 任务内执行，长命令天然算忙）。
// 终端页里手动开的前台进程不算（terminals 服务在隔离子上下文，
// 插件层不可达）——这个取舍写在 docs/deployment.md。
import fs from 'node:fs'

export const name = 'dsh-web-activity'
export const inject = ['agents']

const REPORT_INTERVAL_MS = 30_000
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

export function apply(ctx) {
    const url = process.env.JUPYTERHUB_ACTIVITY_URL
    const token = readHostHubToken()
    if (!url || !token) {
        console.warn(
            '[dsh-web-activity] JUPYTERHUB_ACTIVITY_URL / JUPYTERHUB_API_TOKEN 未注入，'
            + '活动上报停用（hub 拉起的环境才有这两个变量）',
        )
        return
    }

    let inflight = false
    async function reportIfBusy() {
        if (inflight) return
        const busy = ctx.agents.list().some((a) => a.status === 'running')
        if (!busy) return
        inflight = true
        try {
            const now = new Date().toISOString()
            const resp = await fetch(url, {
                method: 'POST',
                headers: {
                    Authorization: `token ${token}`,
                    'Content-Type': 'application/json',
                },
                // 默认实例名是空串：同时刷新用户级和默认 server 的 last_activity
                body: JSON.stringify({
                    last_activity: now,
                    servers: { '': { last_activity: now } },
                }),
            })
            if (!resp.ok) {
                console.warn(`[dsh-web-activity] 上报被拒: HTTP ${resp.status}`)
            }
        } catch (e) {
            console.warn(`[dsh-web-activity] 上报失败: ${e.message}`)
        } finally {
            inflight = false
        }
    }

    // 定时器托管给 cordis effect：插件卸载时自动清掉
    ctx.effect(() => {
        const timer = setInterval(() => void reportIfBusy(), REPORT_INTERVAL_MS)
        void reportIfBusy() // 起跑即报一次：任务在实例刚拉起时就开始了
        return () => clearInterval(timer)
    })
}
