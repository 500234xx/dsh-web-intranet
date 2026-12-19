// 轨迹级会话全留痕监听器（session.v4.jsonl.zstd & .jsonl）：
// 100% 复用 DSH 原生轨迹文件，采集游标持久化至 /home/dsh/.dsh/.audit-cursor.json，
// 容器重启或历史存量会话均不漏采、不重复上报。
// 对齐 DSH「轨迹」视图颗粒度，完整同步：
//   - user_input（用户提问正文）
//   - assistant_step（模型思考摘要、助手回复正文、模型档位、输入/输出 Token、推理耗时）
//   - tool/call + tool/result 配对（command / file_read / file_write / fetch_url / browser_url /
//     mcp_call / ptc_call / tool_call，含完整参数 JSON、返回结果摘要、耗时 ms、是否报错）
//   - approval（人工授权决策）、subagent（子智能体派生）、turn_end（轮次完成汇总）
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { readHostHubToken } from './host-token.mjs'

const roots = ['/home/dsh/.dsh/sessions']
const cursorFile = process.env.DSH_AUDIT_CURSOR || path.join(process.env.DSH_PERSIST_STATE_DIR || '/home/dsh/.dsh', '.audit-cursor.json')
const endpoint = `${(process.env.DSH_PLATFORM_URL || '').replace(/\/$/, '')}/api/audit`
const token = readHostHubToken()

const seen = new Map()
const sessionIds = new Map()
const sessionPresets = new Map()
// 跨轮询切片缓存尚未收到 tool/result 的调用，保证入参与输出合并成同一条完整轨迹记录
const pendingCalls = new Map()
const sessionCtx = new Map()

function loadCursor() {
    try {
        if (!fs.existsSync(cursorFile)) return
        const raw = JSON.parse(fs.readFileSync(cursorFile, 'utf8'))
        if (raw && typeof raw === 'object') {
            for (const [k, v] of Object.entries(raw.files || {})) {
                seen.set(k, v)
            }
            for (const [k, v] of Object.entries(raw.sessions || {})) {
                if (typeof v === 'string' && v) sessionIds.set(k, v)
            }
            for (const [k, v] of Object.entries(raw.presets || {})) {
                if (typeof v === 'string' && v) sessionPresets.set(k, v)
            }
        }
    } catch {}
}

function saveCursor() {
    try {
        const files = {}
        for (const [k, v] of seen.entries()) files[k] = v
        const sessions = {}
        for (const [k, v] of sessionIds.entries()) sessions[k] = v
        const presets = {}
        for (const [k, v] of sessionPresets.entries()) presets[k] = v
        const dir = path.dirname(cursorFile)
        if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true })
        const tmp = `${cursorFile}.tmp`
        fs.writeFileSync(tmp, JSON.stringify({ version: 3, files, sessions, presets }), 'utf8')
        fs.renameSync(tmp, cursorFile)
    } catch {}
}

function isoAt(ts) {
    if (typeof ts === 'number' && ts > 1_000_000_000_000) {
        try {
            return new Date(ts).toISOString()
        } catch {}
    }
    return ''
}

function parseArgs(raw) {
    if (raw && typeof raw === 'object' && !Array.isArray(raw)) return raw
    if (typeof raw === 'string') {
        try {
            const p = JSON.parse(raw)
            if (p && typeof p === 'object' && !Array.isArray(p)) return p
        } catch {}
    }
    return {}
}

function stringifyArgs(raw, parsed) {
    if (typeof raw === 'string' && raw.trim()) return raw.trim().slice(0, 2200)
    try {
        const s = JSON.stringify(parsed || {})
        return s === '{}' ? '' : s.slice(0, 2200)
    } catch {
        return ''
    }
}

function extractTextParts(content, includeReasoning = false) {
    if (typeof content === 'string') return { text: content.trim(), reasoning: '' }
    if (!Array.isArray(content)) return { text: '', reasoning: '' }
    const texts = []
    const thoughts = []
    for (const part of content) {
        if (!part || typeof part !== 'object') continue
        if (part.type === 'text' && typeof part.text === 'string') {
            const t = part.text.trim()
            if (t && !t.startsWith('<system-reminder>')) texts.push(t)
        } else if (includeReasoning && part.type === 'reasoning' && typeof part.text === 'string') {
            const r = part.text.trim()
            if (r) thoughts.push(r)
        }
    }
    return {
        text: texts.join('\n').trim(),
        reasoning: thoughts.join('\n').trim(),
    }
}

function extractToolOutput(msg, data) {
    const content = msg?.content
    let out = ''
    if (typeof content === 'string') {
        out = content
    } else if (Array.isArray(content)) {
        out = content
            .map((c) => (c && typeof c.text === 'string' ? c.text : ''))
            .filter(Boolean)
            .join('\n')
    }
    if (!out && data?.error?.message) {
        out = String(data.error.message)
    }
    return out.replace(/\r\n/g, '\n').trim().slice(0, 2200)
}

function classifyTool(name, input, rawArgs = '', viaPtc = false) {
    const n = String(name || '')
    const command = input.command || input.cmd || input.input
    const desc = typeof input.description === 'string' ? input.description.slice(0, 200) : ''
    const page = input.url || input.uri
    const filePath = input.file_path || input.path || input.target_file || input.filename || ''
    const argsJson = stringifyArgs(rawArgs, input)
    const baseDetail = {
        tool: n,
        ...(desc ? { description: desc } : {}),
        ...(argsJson ? { args_json: argsJson } : {}),
        ...(viaPtc ? { via: 'ptc' } : {}),
    }

    if (/^mcp__browser__|browser/i.test(n)) {
        const tgt = typeof page === 'string' && page ? page : n
        return {
            action: 'browser_url',
            target: tgt.slice(0, 400),
            tool_name: n,
            detail: { url: typeof page === 'string' ? page : '', ...baseDetail },
        }
    }
    if (/^mcp__/i.test(n)) {
        const parts = n.split('__')
        const server = parts[1] || ''
        const tool = parts.slice(2).join('__') || n
        return {
            action: 'mcp_call',
            target: (server ? `${server}/${tool}` : n).slice(0, 400),
            tool_name: n,
            detail: { server, mcp_tool: tool, ...baseDetail },
        }
    }
    if (/^(bash|shell|exec|command|pwsh|terminal_open|terminal_send)/i.test(n) || /bash|shell|exec|command/i.test(n)) {
        const cmd = typeof command === 'string' ? command.slice(0, 450) : n
        return {
            action: 'command',
            target: cmd || 'shell',
            tool_name: n,
            detail: { command: cmd, ...baseDetail },
        }
    }
    if (/^(write|edit|apply_patch|str_replace|create_file|delete_file|office_convert|office_recalculate|replace_file)/i.test(n)) {
        return {
            action: 'file_write',
            target: String(filePath || n).slice(0, 400),
            tool_name: n,
            detail: { path: String(filePath || ''), ...baseDetail },
        }
    }
    if (/^(read|view_file|grep|glob|ls|find|list_dir)/i.test(n)) {
        return {
            action: 'file_read',
            target: String(filePath || input.pattern || n).slice(0, 400),
            tool_name: n,
            detail: { path: String(filePath || input.pattern || ''), ...baseDetail },
        }
    }
    if (/fetch|http|web/i.test(n) && typeof page === 'string' && page) {
        return {
            action: 'fetch_url',
            target: page.slice(0, 400),
            tool_name: n,
            detail: { url: page, ...baseDetail },
        }
    }
    if (/^(present|tool[-_]?present)$/i.test(n)) {
        const wsRootNorm = String(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
            .replace(/\\/g, '/')
            .replace(/\/+$/, '')
        const toWorkspaceRelPath = (rawItem) => {
            const rawStr =
                typeof rawItem === 'string'
                    ? rawItem
                    : (rawItem &&
                          typeof rawItem === 'object' &&
                          (rawItem.path ||
                              rawItem.file ||
                              rawItem.file_path ||
                              rawItem.rel_path ||
                              rawItem.target ||
                              rawItem.uri)) ||
                      ''
            let clean = String(rawStr || '').trim().replace(/\\/g, '/')
            if (!clean) return ''
            clean = clean.replace(/^file:\/\//i, '')
            if (wsRootNorm && clean.startsWith(`${wsRootNorm}/`)) {
                clean = clean.slice(wsRootNorm.length + 1)
            }
            clean = clean.replace(/^\/home\/dsh\/工作空间\/+/, '')
            return clean.replace(/^\.\//, '').replace(/^\/+/, '')
        }

        const relFiles = []
        const arrayCandidates = [input.files, input.paths, input.artifacts, input.items]
        for (const arr of arrayCandidates) {
            if (!Array.isArray(arr)) continue
            for (const entry of arr) {
                const rel = toWorkspaceRelPath(entry)
                if (rel && !relFiles.includes(rel)) relFiles.push(rel)
            }
        }
        const singleRel = toWorkspaceRelPath(
            filePath || input.file || input.rel_path || input.target || input.uri,
        )
        if (singleRel && !relFiles.includes(singleRel)) relFiles.push(singleRel)

        const primaryTarget = relFiles.length > 0 ? relFiles.join(', ') : (desc ? `present: ${desc}` : 'present')
        return {
            action: 'tool_call',
            target: primaryTarget.slice(0, 400),
            tool_name: 'present',
            detail: {
                ...(relFiles[0] ? { path: relFiles[0], rel_path: relFiles[0] } : {}),
                ...(relFiles.length > 0 ? { files: relFiles, paths: relFiles } : {}),
                ...baseDetail,
            },
        }
    }

    if (/^run_code$/i.test(n)) {
        return {
            action: 'ptc_call',
            target: String(input.description || 'run_code').slice(0, 200),
            tool_name: n,
            detail: baseDetail,
        }
    }
    if (viaPtc) {
        return {
            action: 'ptc_call',
            target: n.slice(0, 300),
            tool_name: n,
            detail: baseDetail,
        }
    }
    if (/mcp/i.test(n)) {
        return {
            action: 'mcp_call',
            target: n.slice(0, 300),
            tool_name: n,
            detail: baseDetail,
        }
    }
    return {
        action: 'tool_call',
        target: (desc ? `${n}: ${desc}` : n || 'unknown').slice(0, 300),
        tool_name: n,
        detail: baseDetail,
    }
}

function deriveSessionId(file) {
    const cached = sessionIds.get(file)
    if (cached) return cached
    const dir = path.basename(path.dirname(file))
    if (dir && dir !== '.dsh' && dir !== 'sessions') return dir
    return path.basename(file).replace(/\.jsonl(\.zstd)?$/, '')
}

function getSessionState(sid) {
    let st = sessionCtx.get(sid)
    if (!st) {
        st = {
            currentTurn: 1,
            latestModel: '',
            presetId: sessionPresets.get(sid) || 'standard',
            turnStartTs: new Map(),
            stepStartTs: new Map(),
            turnModel: new Map(),
            turnTokens: new Map(),
        }
        sessionCtx.set(sid, st)
    }
    return st
}

export function collectBatch(lines, file) {
    const out = []
    let sid = deriveSessionId(file)
    let st = getSessionState(sid)

    const flushPendingForSession = (targetTurn = null) => {
        for (const [key, item] of pendingCalls.entries()) {
            if (item.sid !== sid) continue
            if (targetTurn != null && item.ev.turn != null && item.ev.turn !== targetTurn) continue
            pendingCalls.delete(key)
            const { _ts, ...clean } = item.ev
            out.push(clean)
        }
    }

    for (const rawLine of lines) {
        if (!rawLine || !rawLine.trim()) continue
        let obj
        try {
            obj = JSON.parse(rawLine)
        } catch {
            continue
        }
        if (!obj || typeof obj !== 'object') continue

        if (obj.type === 'session' && typeof obj.id === 'string' && obj.id) {
            sid = obj.id
            sessionIds.set(file, sid)
            st = getSessionState(sid)
            if (typeof obj.agentPreset === 'string' && obj.agentPreset.trim()) {
                st.presetId = obj.agentPreset.trim()
                sessionPresets.set(sid, st.presetId)
            }
            continue
        }

        if (typeof obj.type === 'string') {
            const data = obj.data || {}
            const ts = typeof obj.time === 'number' ? obj.time : 0
            const atStr = isoAt(ts)

            if (obj.type === 'agent-preset/selected') {
                const pid = String(data.agentPreset || data.presetId || data.id || data.preset || 'standard').trim() || 'standard'
                st.presetId = pid
                sessionPresets.set(sid, pid)
                out.push({
                    action: 'preset_select',
                    target: pid,
                    session_id: sid,
                    preset_id: pid,
                    at: atStr,
                    detail: { preset_id: pid },
                })
                continue
            }

            if (obj.type === 'agent/inbox/spliced' && Array.isArray(data.inserted) && data.inserted.length > 0) {
                for (const item of data.inserted) {
                    if (!item || typeof item !== 'object') continue
                    const isUser = item.role === 'user' || item.source?.kind === 'user'
                    if (!isUser) continue
                    const { text } = extractTextParts(item.content, false)
                    if (!text) continue
                    out.push({
                        action: 'user_input',
                        target: text.replace(/\s+/g, ' ').slice(0, 240),
                        session_id: sid,
                        turn: st.currentTurn,
                        at: atStr,
                        detail: {
                            user_text: text.slice(0, 2200),
                            source_kind: String(item.source?.kind || 'user'),
                        },
                    })
                }
                continue
            }

            if (obj.type === 'turn/start' && data.turn != null) {
                st.currentTurn = Number(data.turn) || st.currentTurn
                if (ts) st.turnStartTs.set(data.turn, ts)
                // 回填刚入队尚未绑定轮次的 user_input
                for (let i = out.length - 1; i >= 0; i--) {
                    if (out[i].session_id === sid && out[i].action === 'user_input') {
                        out[i].turn = data.turn
                        break
                    }
                }
                continue
            }

            if (obj.type === 'step/start' && data.turn != null && data.step != null && ts) {
                st.stepStartTs.set(`${data.turn}:${data.step}`, ts)
                continue
            }

            if (obj.type === 'request/context' && data.model) {
                st.latestModel = String(data.model)
                if (data.turn != null) st.turnModel.set(data.turn, st.latestModel)
                continue
            }

            if (obj.type === 'assistant/message') {
                const msg = data.message || {}
                const srcModel = msg.source?.model || msg.source?.replayState?.response?.model || ''
                if (srcModel) {
                    st.latestModel = String(srcModel)
                    if (data.turn != null) st.turnModel.set(data.turn, st.latestModel)
                }
                const mdl = st.turnModel.get(data.turn) || st.latestModel || ''
                let stepIn = 0
                let stepOut = 0
                let stepTotal = 0
                if (data.usage && typeof data.usage === 'object') {
                    const u = data.usage
                    const tno = data.turn ?? st.currentTurn ?? 0
                    stepIn = Number(u.inputTokens ?? u.prompt_tokens ?? u.input_tokens ?? 0) || 0
                    stepOut = Number(u.outputTokens ?? u.completion_tokens ?? u.output_tokens ?? 0) || 0
                    stepTotal = Number(u.totalTokens ?? u.total_tokens ?? 0) || (stepIn + stepOut)
                    const acc = st.turnTokens.get(tno) || { prompt: 0, completion: 0, total: 0 }
                    acc.prompt += stepIn
                    acc.completion += stepOut
                    acc.total += stepTotal
                    st.turnTokens.set(tno, acc)
                }
                const { text, reasoning } = extractTextParts(msg.content, true)
                if (text || reasoning) {
                    const stepStart = st.stepStartTs.get(`${data.turn}:${data.step}`)
                    const dur = stepStart && ts ? Math.max(0, ts - stepStart) : undefined
                    const summary = (text || reasoning).replace(/\s+/g, ' ').slice(0, 240)
                    const det = {}
                    if (mdl) det.model = mdl
                    if (reasoning) det.thinking = reasoning.slice(0, 2200)
                    if (text) det.reply = text.slice(0, 2200)
                    if (stepTotal > 0) {
                        det.prompt_tokens = stepIn
                        det.completion_tokens = stepOut
                        det.tokens = stepTotal
                    }
                    out.push({
                        action: 'assistant_step',
                        target: summary,
                        tool_name: mdl,
                        session_id: sid,
                        turn: data.turn ?? st.currentTurn,
                        step: data.step,
                        duration_ms: dur,
                        at: atStr,
                        detail: det,
                    })
                }
                continue
            }

            if (obj.type === 'tool/call') {
                const name = String(data.name || data.tool || '')
                const rawArgs = data.arguments ?? data.input ?? data.args
                const input = parseArgs(rawArgs)
                const ev = classifyTool(name, input, rawArgs, false)
                ev.session_id = sid
                ev.turn = data.turn ?? st.currentTurn
                ev.step = data.step
                ev.call_id = String(data.callId || '')
                ev.at = atStr
                ev._ts = ts
                if (ev.call_id) {
                    pendingCalls.set(`${sid}:${ev.call_id}`, {
                        sid,
                        ev,
                        seenAt: Date.now(),
                    })
                } else {
                    const { _ts, ...clean } = ev
                    out.push(clean)
                }
            } else if (obj.type === 'tool/result') {
                const msg = data.message || {}
                const cid = String(msg.toolCallId || data.callId || '')
                const isErr = Boolean(msg.isError || data.error)
                const outText = extractToolOutput(msg, data)
                const pKey = cid ? `${sid}:${cid}` : ''
                const pending = pKey ? pendingCalls.get(pKey) : null
                if (pending) {
                    pendingCalls.delete(pKey)
                    const matched = pending.ev
                    if (ts && matched._ts) matched.duration_ms = Math.max(0, ts - matched._ts)
                    matched.is_error = isErr
                    if (outText) matched.detail.output_text = outText
                    if (data.error?.code) matched.detail.error_code = String(data.error.code)
                    const { _ts, ...clean } = matched
                    out.push(clean)
                } else {
                    out.push({
                        action: 'tool_call',
                        target: String(msg.toolName || cid || 'tool_result').slice(0, 300),
                        tool_name: String(msg.toolName || ''),
                        session_id: sid,
                        turn: data.turn ?? st.currentTurn,
                        step: data.step,
                        call_id: cid,
                        is_error: isErr,
                        at: atStr,
                        detail: {
                            ...(outText ? { output_text: outText } : {}),
                            ...(data.error?.code ? { error_code: String(data.error.code) } : {}),
                        },
                    })
                }
            } else if (obj.type === 'tool/ptc-dispatch') {
                const name = String(data.name || '')
                const input = parseArgs(data.arguments)
                const ev = classifyTool(name, input, data.arguments, true)
                ev.session_id = sid
                ev.turn = data.turn ?? st.currentTurn
                ev.call_id = String(data.subCallId || data.parentCallId || '')
                ev.is_error = Boolean(data.isError || data.error)
                ev.at = atStr
                out.push(ev)
            } else if (obj.type === 'turn/end') {
                flushPendingForSession(data.turn)
                const kind = String(data.reason?.kind || 'completed')
                const tno = data.turn ?? st.currentTurn
                const startT = st.turnStartTs.get(tno)
                const mdl = st.turnModel.get(tno) || st.latestModel || ''
                const tok = st.turnTokens.get(tno) || st.turnTokens.get(0) || null
                const det = { reason: kind }
                if (mdl) det.model = mdl
                if (tok && tok.total > 0) {
                    det.prompt_tokens = tok.prompt
                    det.completion_tokens = tok.completion
                    det.tokens = tok.total
                }
                out.push({
                    action: 'turn_end',
                    target: mdl ? `${mdl} · ${kind}` : kind,
                    tool_name: mdl,
                    session_id: sid,
                    turn: tno,
                    duration_ms: startT && ts ? Math.max(0, ts - startT) : undefined,
                    is_error: kind === 'error' || kind === 'aborted',
                    at: atStr,
                    detail: det,
                })
                st.currentTurn = Number(tno) + 1
            } else if (obj.type === 'approval/decided') {
                const dec = String(data.decision || data.approved || 'decided')
                out.push({
                    action: 'approval',
                    target: dec,
                    session_id: sid,
                    turn: data.turn ?? st.currentTurn,
                    step: data.step,
                    at: atStr,
                    detail: { decision: dec },
                })
            } else if (obj.type === 'subagent/catalog') {
                const label = String(data.label || data.childId || 'subagent')
                out.push({
                    action: 'subagent',
                    target: label,
                    session_id: sid,
                    at: atStr,
                    detail: { child_id: String(data.childId || ''), mode: String(data.mode || '') },
                })
            }
            continue
        }

        // 兼容旧扁平夹具格式
        const flat = (node) => {
            if (!node || typeof node !== 'object') return
            const nm = String(node.name || node.tool || node.toolName || '')
            const rawA = node.input ?? node.args ?? node.arguments
            const inp = parseArgs(rawA)
            if (nm) {
                const ev = classifyTool(nm, inp, rawA, false)
                ev.session_id = sid
                out.push(ev)
            }
            if (Array.isArray(node.content)) {
                for (const part of node.content) flat(part)
            }
            if (node.message && typeof node.message === 'object') flat(node.message)
        }
        flat(obj)
    }

    // 超时超过 20 秒仍未等到 tool/result 的调用（例如长时阻塞命令）先行刷出，不丢调用记录
    const now = Date.now()
    for (const [key, item] of pendingCalls.entries()) {
        if (now - item.seenAt >= 20_000) {
            pendingCalls.delete(key)
            const { _ts, ...clean } = item.ev
            out.push(clean)
        }
    }

    return out.map(({ _ts, ...rest }) => ({
        ...rest,
        preset_id: rest.preset_id || (rest.session_id ? (sessionCtx.get(rest.session_id)?.presetId || sessionPresets.get(rest.session_id) || 'standard') : ''),
    }))
}

const SKIP_DIRS = new Set([
    'node_modules',
    'browser-profile',
    'storages',
    'memory',
    'profiles',
    'attachments',
    'skills',
    '.cache',
])

function filesUnder(dir, out, depth, visited) {
    if (depth > 6) return
    let entries
    try {
        entries = fs.readdirSync(dir, { withFileTypes: true })
    } catch {
        return
    }
    for (const ent of entries) {
        if (SKIP_DIRS.has(ent.name)) continue
        const full = path.join(dir, ent.name)
        if (visited.has(full)) continue
        visited.add(full)
        if (ent.isDirectory()) filesUnder(full, out, depth + 1, visited)
        else if (ent.name.endsWith('.jsonl') || ent.name.endsWith('.jsonl.zstd'))
            out.push(full)
    }
}

async function post(ev) {
    if (!token || !endpoint.startsWith('http')) return true
    try {
        const r = await fetch(endpoint, {
            method: 'POST',
            headers: {
                Authorization: `token ${token}`,
                'Content-Type': 'application/json',
            },
            body: JSON.stringify(ev),
            signal: AbortSignal.timeout(8000),
        })
        return r.ok || r.status === 400
    } catch {
        return false
    }
}

let running = false

async function tailZstd(file, stat) {
    let prev = seen.get(file)
    if (!prev || typeof prev !== 'object') {
        prev = { lines: 0, size: 0 }
    }
    if (stat.size === prev.size && prev.lines > 0) return false
    const r = spawnSync('zstd', ['-dc', file], {
        encoding: 'utf8',
        maxBuffer: 256 * 1024 * 1024,
    })
    if (r.error || r.status !== 0) {
        return false
    }
    const lines = (r.stdout || '').split('\n').filter((l) => l.trim())
    if (lines.length) {
        try {
            const h = JSON.parse(lines[0])
            if (h?.type === 'session' && h.id) sessionIds.set(file, h.id)
        } catch {}
    }
    const start = lines.length < prev.lines ? 0 : Math.max(prev.lines, 0)
    const slice = lines.slice(start)
    let processedLines = start
    for (let i = 0; i < slice.length; i++) {
        const events = collectBatch([slice[i]], file)
        for (const ev of events) {
            const ok = await post(ev)
            if (!ok) {
                if (processedLines > prev.lines) {
                    seen.set(file, { lines: processedLines, size: prev.size })
                    return true
                }
                return false
            }
        }
        processedLines = start + i + 1
    }
    seen.set(file, { lines: lines.length, size: stat.size })
    return true
}

async function tick() {
    if (running) return
    running = true
    let dirty = false
    try {
        const files = []
        const visited = new Set()
        for (const root of roots) filesUnder(root, files, 0, visited)
        for (const file of files) {
            let stat
            try {
                stat = fs.statSync(file)
            } catch {
                continue
            }
            if (file.endsWith('.zstd')) {
                if (await tailZstd(file, stat)) dirty = true
                continue
            }
            let offset = typeof seen.get(file) === 'number' ? seen.get(file) : 0
            if (stat.size < offset) offset = 0
            if (stat.size === offset) continue
            const buf = Buffer.alloc(stat.size - offset)
            const fd = fs.openSync(file, 'r')
            try {
                fs.readSync(fd, buf, 0, buf.length, offset)
            } finally {
                fs.closeSync(fd)
            }
            const lastNl = buf.lastIndexOf(0x0a)
            if (lastNl === -1) {
                continue
            }
            const lines = buf.subarray(0, lastNl + 1).toString('utf8').split('\n')
            const events = collectBatch(lines, file)
            let ok = true
            for (const ev of events) {
                if (!(await post(ev))) {
                    ok = false
                    break
                }
            }
            if (ok) {
                seen.set(file, offset + lastNl + 1)
                dirty = true
            }
        }
        // 超时悬空调用刷出
        const stale = collectBatch([], '')
        for (const ev of stale) {
            await post(ev)
        }
    } finally {
        if (dirty) saveCursor()
        running = false
    }
}

if (import.meta.url === `file://${process.argv[1]}`) {
    loadCursor()
    setInterval(() => void tick(), 4000)
    void tick()
}
