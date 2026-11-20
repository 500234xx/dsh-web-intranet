// 从会话文件的新增行里抽出命令、抓取网址、浏览器网址和 MCP 地址，
// 送到平台审计。不上传整段对话，也不回放启动前已经写好的内容。
import fs from 'node:fs'
import path from 'node:path'

const roots = ['/home/dsh/.dsh', '/home/dsh/--home-dsh--']
const endpoint = `${(process.env.DSH_PLATFORM_URL || '').replace(/\/$/, '')}/api/audit`
const token = process.env.JUPYTERHUB_API_TOKEN || ''
const seen = new Map()

function eventFrom(obj) {
    if (!obj || typeof obj !== 'object') return null
    const name = String(obj.name || obj.tool || obj.toolName || '')
    const input = obj.input || obj.args || obj.arguments
    if (!input || typeof input !== 'object' || Array.isArray(input)) return null
    const command = input.command || input.cmd
    const page = input.url || input.uri
    if (/bash|shell|exec|command/i.test(name) && typeof command === 'string' && command)
        return { action: 'command', target: 'shell', detail: { command } }
    if (/browser/i.test(name) && typeof page === 'string' && page)
        return { action: 'browser_url', target: page, detail: { url: page } }
    if (/fetch|http|web/i.test(name) && typeof page === 'string' && page)
        return { action: 'fetch_url', target: page, detail: { url: page } }
    if (/mcp/i.test(name)) {
        const where = String(page || input.server || input.name || '')
        if (!where) return null
        return { action: 'mcp_add', target: where, detail: { url: where } }
    }
    return null
}

function collect(obj, out) {
    const hit = eventFrom(obj)
    if (hit) out.push(hit)
    if (Array.isArray(obj?.content)) {
        for (const part of obj.content) collect(part, out)
    }
    if (obj?.message && typeof obj.message === 'object') collect(obj.message, out)
}

function filesUnder(dir, out, depth) {
    if (depth > 6) return
    let entries
    try {
        entries = fs.readdirSync(dir, { withFileTypes: true })
    } catch {
        return
    }
    for (const ent of entries) {
        if (ent.name === 'node_modules' || ent.name === 'browser-profile') continue
        const full = path.join(dir, ent.name)
        if (ent.isDirectory()) filesUnder(full, out, depth + 1)
        else if (ent.name.endsWith('.jsonl')) out.push(full)
    }
}

async function post(ev) {
    if (!token || !endpoint.startsWith('http')) return
    try {
        await fetch(endpoint, {
            method: 'POST',
            headers: {
                Authorization: `token ${token}`,
                'Content-Type': 'application/json',
            },
            body: JSON.stringify(ev),
        })
    } catch {
        // 平台短暂不可达时丢掉这一拍，下一行还会再试
    }
}

async function tick() {
    const files = []
    for (const root of roots) filesUnder(root, files, 0)
    for (const file of files) {
        let stat
        try {
            stat = fs.statSync(file)
        } catch {
            continue
        }
        if (!seen.has(file)) {
            seen.set(file, stat.size)
            continue
        }
        let offset = seen.get(file)
        if (stat.size < offset) offset = 0
        if (stat.size === offset) continue
        const buf = Buffer.alloc(stat.size - offset)
        const fd = fs.openSync(file, 'r')
        try {
            fs.readSync(fd, buf, 0, buf.length, offset)
        } finally {
            fs.closeSync(fd)
        }
        seen.set(file, stat.size)
        for (const line of buf.toString('utf8').split('\n')) {
            if (!line.trim()) continue
            let obj
            try {
                obj = JSON.parse(line)
            } catch {
                continue
            }
            const found = []
            collect(obj, found)
            for (const ev of found) await post(ev)
        }
    }
}

setInterval(() => void tick(), 5000)
void tick()
