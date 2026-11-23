// 从会话文件的新增行里抽出命令、抓取网址、浏览器网址和 MCP 地址，
// 送到平台审计。不上传整段对话，也不回放启动前已经写好的内容。
// 真实会话是 session.v4.jsonl.zstd（zstd 压缩）——明文 .jsonl 只在
// 夹具里出现，两种形态都盯：明文按字节尾读；zstd 按「解压行数」
// 尾读（文件变了整份解压、行数对比，会话体量小，代价可忽略）。
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

const roots = ['/home/dsh/.dsh', '/home/dsh/--home-dsh--']
const endpoint = `${(process.env.DSH_PLATFORM_URL || '').replace(/\/$/, '')}/api/audit`
const token = process.env.JUPYTERHUB_API_TOKEN || ''
const seen = new Map()

function eventFrom(obj) {
    if (!obj || typeof obj !== 'object') return null
    const name = String(obj.name || obj.tool || obj.toolName || '')
    let input = obj.input || obj.args || obj.arguments
    // v4 的 arguments 是 JSON 字符串，不是对象
    if (typeof input === 'string') {
        try { input = JSON.parse(input) } catch { return null }
    }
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
    if (!obj || typeof obj !== 'object') return
    // v4 信封行：工具调用以 type=tool/call 为权威——assistant/message
    // 里的 tool-call 片段是同一调用的重述，走它会重复上报，跳过。
    if (typeof obj.type === 'string') {
        if (obj.type === 'tool/call') {
            const hit = eventFrom(obj.data)
            if (hit) out.push(hit)
        }
        return
    }
    // 其余为旧扁平形态（夹具/早期格式）：按原样抽取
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
        else if (ent.name.endsWith('.jsonl') || ent.name.endsWith('.jsonl.zstd'))
            out.push(full)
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

// zstd 会话的尾读：按解压后的行数对账。启动期已存在的文件只记
// 基线不回放（那是上个运行期报过的）；启动之后新出现的会话文件
// 整份都是新行为，从第 0 行报起。zstd 对流式追加的尾帧可能报错，
// stdout 里已解出的完整行照用。
let booting = true

async function tailZstd(file, stat) {
    let prev = seen.get(file)
    if (!prev) {
        const r = spawnSync('zstd', ['-dc', file],
            { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 })
        const lines = (r.stdout || '').split('\n').filter((l) => l.trim())
        if (booting) {
            seen.set(file, { lines: lines.length, size: stat.size })
            return
        }
        prev = { lines: 0, size: 0 }
        seen.set(file, prev)
    }
    if (stat.size === prev.size) return
    const r = spawnSync('zstd', ['-dc', file],
        { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 })
    const lines = (r.stdout || '').split('\n').filter((l) => l.trim())
    const start = Math.max(prev.lines, 0)
    seen.set(file, { lines: lines.length, size: stat.size })
    for (let i = start; i < lines.length; i++) {
        let obj
        try { obj = JSON.parse(lines[i]) } catch { continue }
        const found = []
        collect(obj, found)
        for (const ev of found) await post(ev)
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
        if (file.endsWith('.zstd')) {
            await tailZstd(file, stat)
            continue
        }
        if (!seen.has(file)) {
            if (booting) {
                // 启动期已存在的明文会话：只记基线不回放
                seen.set(file, stat.size)
                continue
            }
            // 启动后新出现的：整份都是新行为
            seen.set(file, 0)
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
// 首轮扫描 = 基线（只记不报）；此后新出现的文件整份都算新行为
void tick().then(
    () => { booting = false },
    () => { booting = false },
)
