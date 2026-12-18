// 原生会话诊断轨迹一键脱敏导出模块（trace-export.mjs）：
// 1. 直接读取 DSH 原生 durable 会话日志（session.v4.jsonl.zstd / .jsonl），严禁复制/伪造状态；
// 2. 出网安全强脱敏：确定性剔除密码、Cookie、TGC、JSESSIONID、EMPHPSID、gZid、Bearer/API Token、
//    modifyTicket 以及超大 base64 二进制载荷，附带脱敏统计清单，放心拷出内网用于深度排障；
// 3. 同时支持面向人工/AI 快速排障的结构化 Markdown（.md）与面向回放分析的结构化事件 JSON（.json）。
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

const SAFE_SESSION_ID_RE = /^[a-zA-Z0-9._-]{1,128}$/
const MAX_JSONL_BYTES = 64 * 1024 * 1024
const DATA_URI_B64_RE = /data:([a-zA-Z0-9.+/-]+);base64,([A-Za-z0-9+/=\r\n]{120,})/g
const LONG_B64_BLOB_RE = /(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{1024,}={0,2}(?![A-Za-z0-9+/=])/g

const SECRET_PATTERNS = [
  // PEM private keys
  { re: /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----/g, rep: '[REDACTED_PRIVATE_KEY]' },
  // HTTP headers & cookies
  { re: /(Authorization\s*[:=]\s*(?:Bearer|Token|Basic)\s+)([^\s"',;\r\n]+)/gi, rep: '$1[REDACTED]' },
  { re: /((?:Set-Cookie|Cookie)\s*[:=]\s*)([^\r\n"']+)/gi, rep: '$1[REDACTED_COOKIE]' },
  { re: /((?:X-Api-Key|TSAK-Authorization|X-Kb-Token|x-auth-token)\s*[:=]\s*)([^\s"',;\r\n]+)/gi, rep: '$1[REDACTED]' },
  // SGCC / CAS / eYou / JupyterHub / Platform session identifiers
  {
    re: /\b(TGC|JSESSIONID|EMPHPSID|SESSION|gZid|zid|modifyTicket|userTicket|_xsrf|dsh-platform-session|jupyterhub-[a-zA-Z0-9_-]+)\s*[:=]\s*["']?([^"',;&\s}\r\n]{4,})["']?/gi,
    rep: '$1=[REDACTED]',
  },
  // JSON string secret fields ("password": "...", "pass": "...", "cookies": "...", "zid": "...", etc.)
  {
    re: /("(?:password|passwd|pass|pwd|ssu_pass|secret|api_key|apikey|access_token|refresh_token|client_secret|private_key|authorization|cookie|cookies|set-cookie|tgc|gzid|zid|modifyticket|userticket|smscode|sms_code|st_ticket|_xsrf|token)"\s*:\s*")([^"\\]*(?:\\.[^"\\]*)*)(")/gi,
    rep: '$1[REDACTED]$3',
  },
  // Shell env assignments & URL query params for secrets
  {
    re: /\b(SSU_PASS|LITELLM_MASTER_KEY|DSH_PLATFORM_API_TOKEN|DSH_PLATFORM_SECRET|JUPYTERHUB_API_TOKEN|DSH_MODEL_API_KEY|SGCC_SMS_CODE|password|passwd|pwd|secret|smsCode|sms_code|access_token|api_key|token)\s*=\s*("[^"]*"|'[^']*'|[^\s&;,\]\r\n]+)/gi,
    rep: '$1=[REDACTED]',
  },
  // Standalone JWTs (e.g., ISC TGC JWT inside JSON arrays)
  { re: /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b/g, rep: '[REDACTED_JWT]' },
  // Platform automation keys & OpenAI/CAS ticket prefixes
  { re: /\b(ak-[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{16,}|TGT-[A-Za-z0-9._-]{8,}|ST-[A-Za-z0-9._-]{8,}|AT-[A-Za-z0-9._-]{8,})\b/g, rep: '[REDACTED_TOKEN]' },
]

const SECRET_KEY_RE = /^(?:password|passwd|pass|pwd|ssu_pass|secret|api_key|apikey|access_token|refresh_token|client_secret|private_key|authorization|cookie|cookies|set-cookie|tgc|gzid|zid|modifyticket|userticket|smscode|sms_code|st_ticket|_xsrf|x-api-key|x-kb-token|tsak-authorization)$/i

export function createRedactionStats() {
  return { secretsRedacted: 0, binariesStripped: 0 }
}

export function redactTraceText(input, stats = createRedactionStats()) {
  if (typeof input !== 'string' || !input) return ''
  let out = input

  out = out.replace(DATA_URI_B64_RE, (_m, mime, b64) => {
    stats.binariesStripped += 1
    const kb = Math.max(1, Math.round((b64.length * 3) / 4 / 1024))
    return `[已脱敏二进制载荷: ${mime}, 约 ${kb} KB]`
  })

  for (const { re, rep } of SECRET_PATTERNS) {
    re.lastIndex = 0
    out = out.replace(re, (...args) => {
      stats.secretsRedacted += 1
      return rep.replace(/\$(\d)/g, (_, idx) => args[Number(idx)] ?? '')
    })
  }

  out = out.replace(LONG_B64_BLOB_RE, (m) => {
    stats.binariesStripped += 1
    const kb = Math.max(1, Math.round((m.length * 3) / 4 / 1024))
    return `[已脱敏长 Base64 载荷, 约 ${kb} KB]`
  })

  return out
}

export function redactTraceValue(value, stats = createRedactionStats(), { maxStringLen = 12000, depth = 0 } = {}) {
  if (value === null || value === undefined) return value
  if (depth > 16) return '[深度截断]'
  if (typeof value === 'string') {
    const clean = redactTraceText(value, stats)
    if (clean.length > maxStringLen) {
      return `${clean.slice(0, maxStringLen)}\n...[已截断，原长 ${clean.length} 字符]`
    }
    return clean
  }
  if (typeof value !== 'object') return value
  if (Array.isArray(value)) {
    return value.map((item) => redactTraceValue(item, stats, { maxStringLen, depth: depth + 1 }))
  }
  const out = {}
  for (const [k, v] of Object.entries(value)) {
    if (SECRET_KEY_RE.test(String(k))) {
      stats.secretsRedacted += 1
      out[k] = '[REDACTED]'
      continue
    }
    if (k === 'data' && typeof v === 'string' && v.length > 512 && value.type === 'image') {
      stats.binariesStripped += 1
      const kb = Math.max(1, Math.round((v.length * 3) / 4 / 1024))
      out[k] = `[已脱敏图片 Base64, 约 ${kb} KB]`
      continue
    }
    out[k] = redactTraceValue(v, stats, { maxStringLen, depth: depth + 1 })
  }
  return out
}

function resolveTraceFilenameInDir(dirPath) {
  for (const name of ['session.v4.jsonl.zstd', 'session.v4.jsonl', 'session.jsonl']) {
    const full = path.join(dirPath, name)
    if (fs.existsSync(full) && fs.statSync(full).isFile()) return full
  }
  return ''
}

export function findSessionTraceFile(sessionId, dshHome = process.env.DSH_HOME || '/home/dsh/.dsh') {
  const rawSid = String(sessionId || '').trim()
  if (!rawSid || rawSid === '.' || !SAFE_SESSION_ID_RE.test(rawSid) || rawSid.includes('..')) {
    return ''
  }
  const sessionsRoot = path.resolve(dshHome, 'sessions')
  if (!fs.existsSync(sessionsRoot)) return ''
  let realRoot = ''
  try {
    realRoot = fs.realpathSync(sessionsRoot)
  } catch {
    return ''
  }

  const candidateDirNames = new Set([rawSid])
  if (!rawSid.startsWith('session-')) candidateDirNames.add(`session-${rawSid}`)
  else candidateDirNames.add(rawSid.slice('session-'.length))

  const verifyInside = (fp) => {
    try {
      const rp = fs.realpathSync(fp)
      return rp === realRoot || rp.startsWith(`${realRoot}${path.sep}`) ? rp : ''
    } catch {
      return ''
    }
  }

  // 1) 直查 sessions/<sessionId>/
  for (const cand of candidateDirNames) {
    const directDir = path.join(realRoot, cand)
    if (fs.existsSync(directDir) && fs.statSync(directDir).isDirectory()) {
      const f = resolveTraceFilenameInDir(directDir)
      if (f) return verifyInside(f)
    }
  }

  // 2) 扫描 DSH 原生两层目录 sessions/<workspace-encoded>/<sessionId>/session.v4.jsonl.zstd
  let wsDirs = []
  try {
    wsDirs = fs.readdirSync(realRoot, { withFileTypes: true })
  } catch {
    return ''
  }
  for (const entry of wsDirs) {
    if (!entry.isDirectory()) continue
    const wsPath = path.join(realRoot, entry.name)
    for (const cand of candidateDirNames) {
      const targetDir = path.join(wsPath, cand)
      if (fs.existsSync(targetDir) && fs.statSync(targetDir).isDirectory()) {
        const f = resolveTraceFilenameInDir(targetDir)
        if (f) return verifyInside(f)
      }
    }
  }
  return ''
}

export function readSessionEvents(filePath) {
  let rawText = ''
  if (filePath.endsWith('.zstd') || filePath.endsWith('.zst')) {
    const res = spawnSync('zstd', ['-dc', '--', filePath], {
      encoding: 'utf8',
      maxBuffer: 64 * 1024 * 1024,
      timeout: 15000,
    })
    if (res.status !== 0) {
      throw new Error(`解压原生会话轨迹失败: ${(res.stderr || res.error?.message || 'zstd error').slice(0, 200)}`)
    }
    rawText = res.stdout || ''
  } else {
    const fsize = fs.statSync(filePath).size
    if (fsize > MAX_JSONL_BYTES) {
      throw new Error(`会话轨迹文件体积超限（${Math.round(fsize / (1024 * 1024))} MB > 64 MB）`)
    }
    rawText = fs.readFileSync(filePath, 'utf8')
  }

  const events = []
  for (const line of rawText.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed) continue
    try {
      const obj = JSON.parse(trimmed)
      if (obj && typeof obj === 'object') events.push(obj)
    } catch {
      // 忽略写入中的半行残帧
    }
  }
  return events
}

function isoTime(ts) {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return ''
  try {
    return new Date(ts).toISOString()
  } catch {
    return ''
  }
}

function clipText(text, limit) {
  const s = String(text || '')
  if (s.length <= limit) return s
  return `${s.slice(0, limit)}\n...[已截断，原长 ${s.length} 字符]`
}

function extractBlocksSummary(content, stats, { textLimit = 4000 } = {}) {
  if (typeof content === 'string') {
    return { text: clipText(redactTraceText(content, stats), textLimit), reasoning: '', toolCalls: [], images: 0 }
  }
  if (!Array.isArray(content)) {
    return { text: '', reasoning: '', toolCalls: [], images: 0 }
  }
  const texts = []
  const reasonings = []
  const toolCalls = []
  let images = 0
  for (const b of content) {
    if (!b || typeof b !== 'object') continue
    if (b.type === 'text' && typeof b.text === 'string') {
      texts.push(redactTraceText(b.text, stats))
    } else if ((b.type === 'reasoning' || b.type === 'thinking') && typeof (b.text || b.thinking) === 'string') {
      reasonings.push(redactTraceText(b.text || b.thinking, stats))
    } else if (b.type === 'tool-call' || b.type === 'tool_use' || b.type === 'tool_call') {
      toolCalls.push({
        id: String(b.id || b.callId || ''),
        name: String(b.name || 'tool'),
        arguments: redactTraceValue(b.arguments ?? b.input ?? {}, stats, { maxStringLen: 5000 }),
      })
    } else if (b.type === 'image' || b.type === 'image_url') {
      images += 1
      stats.binariesStripped += 1
    }
  }
  return {
    text: clipText(texts.join('\n').trim(), textLimit),
    reasoning: clipText(reasonings.join('\n').trim(), 2000),
    toolCalls,
    images,
  }
}

function isErrorResult(ev, text) {
  const data = ev?.data || {}
  const msg = data.message || {}
  if (data.isError === true || data.error || msg.isError === true) return true
  if (typeof data.exitCode === 'number' && data.exitCode !== 0) return true
  if (/^\s*(?:Error:|ToolCallError:|TypeError:|SyntaxError:|exit:\s*[1-9]|{"ok":\s*false)/m.test(text)) return true
  return false
}

export function buildRedactedTraceExport({
  sessionId,
  dshHome = process.env.DSH_HOME || '/home/dsh/.dsh',
  format = 'md',
  platformVersion = process.env.DSH_PLATFORM_VERSION || '',
} = {}) {
  const normFmt = String(format || 'md').trim().toLowerCase() === 'json' ? 'json' : 'md'
  const traceFile = findSessionTraceFile(sessionId, dshHome)
  if (!traceFile) {
    return { ok: false, status: 404, error: '未找到该会话的原生轨迹文件（可能尚未产生对话事件）' }
  }

  const rawEvents = readSessionEvents(traceFile)
  const stats = createRedactionStats()

  let header = {}
  const modelsUsed = new Set()
  const errors = []
  const compactions = []
  const timeline = []
  const callIndex = new Map()
  let userTurns = 0
  let assistantSteps = 0
  let toolCallCount = 0
  let firstEventMs = 0
  let lastEventMs = 0
  let lastStepAnchorMs = 0
  let llmTotalMs = 0
  let llmTimedSteps = 0
  let toolTotalMs = 0
  let toolTimedCount = 0
  let toolErrorCount = 0
  let totalInputTokens = 0
  let totalCachedInputTokens = 0
  let totalOutputTokens = 0
  let totalReasoningTokens = 0
  let microcompactCount = 0
  let fullCompactionCount = 0
  const stepTimings = []
  const toolTimings = []

  const nonNeg = (v) => {
    const n = Number(v)
    return Number.isFinite(n) && n > 0 ? n : 0
  }

  const extractUsageNumbers = (usage) => {
    if (!usage || typeof usage !== 'object') return null
    const hasDisjointCacheBuckets =
      usage.cacheReadTokens !== undefined || usage.cacheWriteTokens !== undefined
    let input = 0
    let cached = 0
    if (hasDisjointCacheBuckets) {
      // DSH v4 原生 usage：inputTokens、cacheReadTokens、cacheWriteTokens 为互斥分桶
      const uncachedIn = nonNeg(usage.inputTokens)
      const cacheRead = nonNeg(usage.cacheReadTokens)
      const cacheWrite = nonNeg(usage.cacheWriteTokens)
      input = uncachedIn + cacheRead + cacheWrite
      cached = cacheRead
    } else {
      input = nonNeg(usage.inputTokens ?? usage.prompt_tokens ?? usage.input_tokens)
      cached = Math.min(
        input,
        nonNeg(
          usage.cachedInputTokens ??
            usage.cacheReadInputTokens ??
            usage.cached_tokens ??
            usage.prompt_tokens_details?.cached_tokens,
        ),
      )
    }
    const rawOutput = nonNeg(usage.outputTokens ?? usage.completion_tokens ?? usage.output_tokens)
    const reasoning = nonNeg(
      usage.reasoningTokens ??
        usage.reasoning_tokens ??
        usage.completion_tokens_details?.reasoning_tokens,
    )
    const output = rawOutput > 0 ? rawOutput : reasoning
    return { input, cached, output, reasoning: Math.min(output, reasoning) }
  }

  const parseExplicitDurationMs = (...cands) => {
    for (const raw of cands) {
      if (typeof raw === 'number' && Number.isFinite(raw) && raw >= 0) {
        return Math.round(raw)
      }
    }
    return null
  }

  const assistantEmittedCallIds = new Set()
  const pendingUserMatches = []

  const pushUserTurn = ({ seq, at, evTime, sourceType, text, images }) => {
    const normKey = `${String(text || '').trim()}|${Number(images) || 0}`
    // DSH v4 日志会在同一用户轮次（含一次 splice 批量插多条消息）同时落盘 agent/inbox/spliced 与 user/message，
    // 使用有界队列按 10s 窗口严格去重保留首条
    const matchIdx = pendingUserMatches.findIndex(
      (rec) =>
        rec.sourceType !== sourceType &&
        rec.normKey === normKey &&
        (evTime === 0 || rec.evTime === 0 || Math.abs(evTime - rec.evTime) <= 10_000),
    )
    if (matchIdx >= 0) {
      pendingUserMatches.splice(matchIdx, 1)
      return
    }
    userTurns += 1
    timeline.push({ kind: 'user', seq, at, turn: userTurns, text, images })
    pendingUserMatches.push({ sourceType, normKey, evTime })
    if (pendingUserMatches.length > 8) {
      pendingUserMatches.shift()
    }
  }

  for (const ev of rawEvents) {
    const type = String(ev.type || '')
    const seq = ev.seq ?? null
    const evTime = typeof ev.time === 'number' && Number.isFinite(ev.time) && ev.time > 0
      ? ev.time
      : (typeof ev.createdAt === 'number' && Number.isFinite(ev.createdAt) && ev.createdAt > 0 ? ev.createdAt : 0)
    if (evTime > 0) {
      if (!firstEventMs || evTime < firstEventMs) firstEventMs = evTime
      if (evTime > lastEventMs) lastEventMs = evTime
    }
    const at = isoTime(ev.time || ev.createdAt)

    if (type === 'session') {
      header = {
        id: String(ev.id || sessionId),
        version: ev.version ?? 4,
        createdAt: isoTime(ev.createdAt),
        agentPreset: String(ev.agentPreset || ''),
      }
      continue
    }

    if (type === 'request/header' || type === 'step/start') {
      if (evTime > 0) lastStepAnchorMs = evTime
      continue
    }

    if (type === 'request/context') {
      const m = String(ev.data?.model || '')
      if (m) modelsUsed.add(m)
      continue
    }

    if (type === 'agent/inbox/spliced') {
      const splicedItems = Array.isArray(ev.data?.inserted)
        ? ev.data.inserted
        : ev.data?.message && typeof ev.data.message === 'object'
          ? [ev.data.message]
          : []
      if (splicedItems.length > 0 && evTime > 0) lastStepAnchorMs = evTime
      for (const item of splicedItems) {
        if (!item || typeof item !== 'object') continue
        const isUser = item.role === 'user' || item.source?.kind === 'user'
        if (!isUser) continue
        const parts = extractBlocksSummary(item.content ?? item.text ?? '', stats, { textLimit: 4000 })
        if (!parts.text && parts.images === 0) continue
        pushUserTurn({ seq, at, evTime, sourceType: 'spliced', text: parts.text, images: parts.images })
      }
      continue
    }

    if (type === 'user/message') {
      if (evTime > 0) lastStepAnchorMs = evTime
      const msg = ev.data?.message || ev.data || {}
      const parts = extractBlocksSummary(msg.content ?? msg.text ?? '', stats, { textLimit: 4000 })
      pushUserTurn({ seq, at, evTime, sourceType: 'user_message', text: parts.text, images: parts.images })
      continue
    }

    if (type === 'assistant/message') {
      assistantSteps += 1
      const msg = ev.data?.message || ev.data || {}
      const model = String(
        ev.data?.model ||
          msg.source?.model ||
          msg.source?.replayState?.response?.model ||
          msg.model ||
          '',
      )
      if (model) modelsUsed.add(model)
      const finishReason = String(ev.data?.finishReason || msg.finishReason || ev.data?.finish_reason || '')
      const usage = ev.data?.usage || msg.usage || null
      const usageNums = extractUsageNumbers(usage)
      if (usageNums) {
        totalInputTokens += usageNums.input
        totalCachedInputTokens += usageNums.cached
        totalOutputTokens += usageNums.output
        totalReasoningTokens += usageNums.reasoning
      }
      let stepDurationMs = parseExplicitDurationMs(ev.data?.durationMs, ev.data?.latencyMs, msg.durationMs)
      if (stepDurationMs === null && evTime > 0 && lastStepAnchorMs > 0 && evTime >= lastStepAnchorMs) {
        const diff = evTime - lastStepAnchorMs
        if (diff <= 15 * 60 * 1000) stepDurationMs = diff
      }
      if (stepDurationMs !== null) {
        llmTotalMs += stepDurationMs
        llmTimedSteps += 1
        stepTimings.push({
          seq,
          model: model || 'llm',
          duration_ms: stepDurationMs,
          input_tokens: usageNums ? usageNums.input : 0,
          output_tokens: usageNums ? usageNums.output : 0,
          reasoning_tokens: usageNums ? usageNums.reasoning : 0,
        })
      }
      if (evTime > 0) lastStepAnchorMs = evTime
      const parts = extractBlocksSummary(msg.content ?? '', stats, { textLimit: 5000 })
      for (const tc of parts.toolCalls) {
        toolCallCount += 1
        if (tc.id) {
          callIndex.set(tc.id, { name: tc.name, seq, time: evTime, arguments: tc.arguments })
          assistantEmittedCallIds.add(tc.id)
        }
      }
      const emptyFinishLength =
        finishReason.toLowerCase() === 'length' && !parts.text && parts.toolCalls.length === 0
      if (emptyFinishLength) {
        errors.push({
          seq,
          at,
          kind: 'empty_content_finish_length',
          tool: model || 'llm',
          summary: '模型思考耗尽输出预算导致正文为空（finish_reason=length）',
        })
      }
      timeline.push({
        kind: 'assistant',
        seq,
        at,
        model,
        finishReason,
        durationMs: stepDurationMs,
        usage: usage ? redactTraceValue(usage, stats, { maxStringLen: 500 }) : null,
        reasoning: parts.reasoning,
        text: parts.text,
        toolCalls: parts.toolCalls,
      })
      continue
    }

    if (type === 'tool/call') {
      const data = ev.data || {}
      const callId = String(data.callId || data.id || '')
      const prev = callId ? callIndex.get(callId) : null
      const toolName = String(data.name || data.toolName || data.tool || prev?.name || 'tool')
      const hasRawArgs = data.arguments !== undefined || data.input !== undefined || data.args !== undefined
      const args = hasRawArgs
        ? redactTraceValue(data.arguments ?? data.input ?? data.args ?? {}, stats, { maxStringLen: 5000 })
        : (prev?.arguments ?? {})
      const alreadyInAssistant = Boolean(callId && assistantEmittedCallIds.has(callId))
      if (!callId || !prev) {
        toolCallCount += 1
      }
      if (callId) {
        callIndex.set(callId, {
          name: toolName,
          seq,
          time: evTime || prev?.time || 0,
          arguments: args,
        })
      }
      if (!alreadyInAssistant) {
        timeline.push({ kind: 'tool_call', seq, at, callId, toolName, arguments: args, ptc: false })
      }
      continue
    }

    if (type === 'tool/ptc-dispatch') {
      const data = ev.data || {}
      const callId = String(data.subCallId || data.parentCallId || '')
      const toolName = String(data.name || 'ptc_tool')
      const args = redactTraceValue(data.arguments ?? {}, stats, { maxStringLen: 5000 })
      const errFlag = Boolean(data.isError || data.error)
      toolCallCount += 1
      if (errFlag) {
        toolErrorCount += 1
        errors.push({
          seq,
          at,
          kind: 'ptc_dispatch_error',
          tool: toolName,
          summary: clipText(
            typeof data.error === 'string'
              ? redactTraceText(data.error, stats)
              : JSON.stringify(redactTraceValue(data.error || {}, stats)),
            600,
          ),
        })
      }
      timeline.push({ kind: 'tool_call', seq, at, callId, toolName, arguments: args, ptc: true, isError: errFlag })
      continue
    }

    if (type === 'tool/result') {
      if (evTime > 0) lastStepAnchorMs = evTime
      const msg = ev.data?.message || ev.data || {}
      const src = msg.source || {}
      const callId = String(msg.toolCallId || src.callId || ev.data?.callId || '')
      const matchedCall = callId ? callIndex.get(callId) : null
      const toolName = String(msg.toolName || src.toolName || src.name || ev.data?.toolName || matchedCall?.name || 'tool')
      let durationMs = parseExplicitDurationMs(ev.data?.durationMs, msg.durationMs)
      if (durationMs === null && matchedCall && matchedCall.time > 0 && evTime > 0 && evTime >= matchedCall.time) {
        const diff = evTime - matchedCall.time
        if (diff <= 30 * 60 * 1000) durationMs = diff
      }
      const rawParts = extractBlocksSummary(msg.content ?? '', stats, { textLimit: 8000 })
      const errFlag = isErrorResult(ev, rawParts.text)
      const outText = errFlag ? rawParts.text : clipText(rawParts.text, 3500)
      if (durationMs !== null) {
        toolTotalMs += durationMs
        toolTimedCount += 1
        toolTimings.push({ seq, tool: toolName, duration_ms: durationMs, is_error: errFlag })
      }
      if (errFlag) {
        toolErrorCount += 1
        errors.push({
          seq,
          at,
          kind: 'tool_error',
          tool: toolName,
          durationMs,
          summary: clipText(outText.split(/\r?\n/).slice(0, 6).join(' | '), 600),
        })
      }
      timeline.push({
        kind: 'tool_result',
        seq,
        at,
        toolName,
        callId,
        durationMs,
        isError: errFlag,
        text: outText,
        images: rawParts.images,
      })
      continue
    }

    if (type === 'turn/end') {
      const reasonKind = String(ev.data?.reason?.kind || '')
      if (reasonKind === 'error' || reasonKind === 'aborted') {
        const detail = redactTraceValue(ev.data?.reason || {}, stats, { maxStringLen: 1500 })
        errors.push({
          seq,
          at,
          kind: `turn_${reasonKind}`,
          tool: 'runtime',
          summary: clipText(typeof detail === 'string' ? detail : JSON.stringify(detail), 600),
        })
        timeline.push({ kind: 'error', seq, at, type: `turn/end:${reasonKind}`, detail })
      }
      continue
    }

    if (type.startsWith('compaction/')) {
      const detail = redactTraceValue(ev.data || {}, stats, { maxStringLen: 1500 })
      const isMicro =
        type === 'compaction/prune' ||
        ev.data?.stage === 1 ||
        ev.data?.tier === 'micro' ||
        ev.data?.mode === 'snip'
      if (isMicro) microcompactCount += 1
      else if (type !== 'compaction/start') fullCompactionCount += 1
      compactions.push({ seq, at, type, detail })
      timeline.push({ kind: 'compaction', seq, at, type, detail })
      continue
    }

    if (type.includes('error') || type.includes('fail')) {
      const detail = redactTraceValue(ev.data || {}, stats, { maxStringLen: 3000 })
      errors.push({
        seq,
        at,
        kind: type,
        tool: 'runtime',
        summary: clipText(typeof detail === 'string' ? detail : JSON.stringify(detail), 600),
      })
      timeline.push({ kind: 'error', seq, at, type, detail })
    }
  }

  const totalWallMs = firstEventMs > 0 && lastEventMs >= firstEventMs ? lastEventMs - firstEventMs : 0
  const kvCacheHitRatio =
    totalInputTokens > 0 ? Number((totalCachedInputTokens / totalInputTokens).toFixed(4)) : null
  const reasoningRatio =
    totalOutputTokens > 0 ? Number((totalReasoningTokens / totalOutputTokens).toFixed(4)) : null
  const slowestSteps = [...stepTimings]
    .sort((a, b) => b.duration_ms - a.duration_ms)
    .slice(0, 3)
  const slowestTools = [...toolTimings]
    .sort((a, b) => b.duration_ms - a.duration_ms)
    .slice(0, 3)

  const perfHints = []
  if (kvCacheHitRatio !== null && kvCacheHitRatio < 0.25 && assistantSteps >= 3) {
    perfHints.push(
      `KV 缓存命中率偏低（${(kvCacheHitRatio * 100).toFixed(1)}%），建议排查是否频繁改写历史消息前缀或上游网关未透传缓存统计`,
    )
  }
  if (reasoningRatio !== null && reasoningRatio > 0.7 && totalOutputTokens >= 1500) {
    perfHints.push(
      `思考 Token 占比偏高（${(reasoningRatio * 100).toFixed(1)}%），极速/日常场景建议核查 reasoning_effort 档位配置`,
    )
  }
  if (slowestSteps.length > 0 && slowestSteps[0].duration_ms >= 30000) {
    perfHints.push(
      `存在慢推理步骤（seq ${slowestSteps[0].seq ?? '-'} · ${slowestSteps[0].model} 耗时 ${(slowestSteps[0].duration_ms / 1000).toFixed(1)}s），建议核查模型首字延迟与输入上下文规模`,
    )
  }
  if (slowestTools.length > 0 && slowestTools[0].duration_ms >= 20000) {
    perfHints.push(
      `存在慢工具调用（seq ${slowestTools[0].seq ?? '-'} · ${slowestTools[0].tool} 耗时 ${(slowestTools[0].duration_ms / 1000).toFixed(1)}s），建议检查外部依赖响应或脚本超时`,
    )
  }
  if (toolErrorCount >= 2) {
    perfHints.push(`工具调用累计报错 ${toolErrorCount} 次，建议优先排查下方「报错与异常速览」中的重复失败步骤`)
  }
  if (fullCompactionCount > 0 && microcompactCount === 0) {
    perfHints.push('会话触发了整段摘要压缩但未见微压缩，建议核对工具输出大小或受保护工具白名单')
  }
  if (perfHints.length === 0) {
    perfHints.push('未发现明显性能瓶颈，推理与工具耗时分布正常。')
  }

  const perfSummary = {
    total_wall_ms: totalWallMs,
    llm_total_ms: llmTotalMs,
    llm_timed_steps: llmTimedSteps,
    tool_total_ms: toolTotalMs,
    tool_timed_count: toolTimedCount,
    tool_error_count: toolErrorCount,
    input_tokens: totalInputTokens,
    cached_input_tokens: totalCachedInputTokens,
    output_tokens: totalOutputTokens,
    reasoning_tokens: totalReasoningTokens,
    kv_cache_hit_ratio: kvCacheHitRatio,
    reasoning_ratio: reasoningRatio,
    microcompact_count: microcompactCount,
    full_compaction_count: fullCompactionCount,
    slowest_steps: slowestSteps,
    slowest_tools: slowestTools,
    hints: perfHints,
  }

  const exportedAt = new Date().toISOString()
  const safeShortId =
    String(header.id || sessionId)
      .replace(/^session-/, '')
      .replace(/[^a-zA-Z0-9._-]/g, '')
      .slice(0, 12) || 'session'
  const stamp = exportedAt.replace(/[-:]/g, '').replace(/\..+$/, '').replace('T', '-')
  const summary = {
    session_id: header.id || sessionId,
    agent_preset: header.agentPreset || 'standard',
    models: Array.from(modelsUsed),
    platform_version: platformVersion || undefined,
    created_at: header.createdAt || '',
    exported_at: exportedAt,
    total_events: rawEvents.length,
    user_turns: userTurns,
    assistant_steps: assistantSteps,
    tool_calls: toolCallCount,
    error_count: errors.length,
    compaction_count: compactions.length,
    perf: perfSummary,
    redaction: {
      secrets_redacted: stats.secretsRedacted,
      binaries_stripped: stats.binariesStripped,
    },
  }

  if (normFmt === 'json') {
    const jsonStats = createRedactionStats()
    const redactedEvents = rawEvents.map((ev) => redactTraceValue(ev, jsonStats, { maxStringLen: 12000 }))
    summary.redaction = {
      secrets_redacted: jsonStats.secretsRedacted,
      binaries_stripped: jsonStats.binariesStripped,
    }
    const payload = {
      format: 'dsh-trace-export/v1',
      summary,
      errors,
      compactions,
      events: redactedEvents,
    }
    return {
      ok: true,
      status: 200,
      format: 'json',
      filename: `trace-${safeShortId}-${stamp}.json`,
      contentType: 'application/json; charset=utf-8',
      body: JSON.stringify(payload, null, 2),
      summary,
    }
  }

  // Markdown 诊断报告
  const productName = (process.env.DSH_PRODUCT_NAME || '渝电小信').trim() || '渝电小信'
  const lines = [
    `# ${productName} · 会话诊断轨迹报告（已自动脱敏）`,
    '',
    '| 字段 | 值 |',
    '| --- | --- |',
    `| 会话 ID | \`${summary.session_id}\` |`,
    `| 助手 / 预设 | \`${summary.agent_preset}\` |`,
    `| 模型 | ${summary.models.length ? summary.models.map((m) => `\`${m}\``).join('、') : '未记录'} |`,
    `| 统计 | ${summary.user_turns} 轮对话 · ${summary.assistant_steps} 步推理 · ${summary.tool_calls} 次工具调用 · **${summary.error_count} 处异常** · ${summary.compaction_count} 次压缩（总事件 ${summary.total_events}） |`,
    `| 创建 / 导出时间 | ${summary.created_at || '-'} / ${summary.exported_at} |`,
    `| 自动脱敏清单 | 已抹除敏感凭据/令牌 **${stats.secretsRedacted}** 处，剥离二进制/图片载荷 **${stats.binariesStripped}** 处 |`,
    '',
  ]

  const fmtSec = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${ms}ms`)
  const cachePct =
    perfSummary.kv_cache_hit_ratio !== null
      ? `${(perfSummary.kv_cache_hit_ratio * 100).toFixed(1)}%（${perfSummary.cached_input_tokens}/${perfSummary.input_tokens} tokens）`
      : '未上报'
  const reasonPct =
    perfSummary.reasoning_ratio !== null
      ? `${(perfSummary.reasoning_ratio * 100).toFixed(1)}%（${perfSummary.reasoning_tokens}/${perfSummary.output_tokens} tokens）`
      : '未上报'
  lines.push(
    '## 性能与排错体检摘要',
    '',
    '| 指标 | 数值 |',
    '| --- | --- |',
    `| 会话跨度 / 推理耗时 / 工具耗时 | ${fmtSec(perfSummary.total_wall_ms)} / ${fmtSec(perfSummary.llm_total_ms)}（${perfSummary.llm_timed_steps} 步） / ${fmtSec(perfSummary.tool_total_ms)}（${perfSummary.tool_timed_count} 次） |`,
    `| KV 缓存命中率 | ${cachePct} |`,
    `| 思考 Token 占比 | ${reasonPct} |`,
    `| 上下文压缩拆分 | 零模型微压缩 **${perfSummary.microcompact_count}** 次 · 整段摘要压缩 **${perfSummary.full_compaction_count}** 次 |`,
    '',
  )
  if (perfSummary.slowest_steps.length > 0) {
    lines.push(
      `- **最慢推理 Top-${perfSummary.slowest_steps.length}**：${perfSummary.slowest_steps
        .map((s) => `seq ${s.seq ?? '-'} (${s.model}, ${fmtSec(s.duration_ms)}, in=${s.input_tokens}/out=${s.output_tokens})`)
        .join('；')}`,
    )
  }
  if (perfSummary.slowest_tools.length > 0) {
    lines.push(
      `- **最慢工具 Top-${perfSummary.slowest_tools.length}**：${perfSummary.slowest_tools
        .map((t) => `seq ${t.seq ?? '-'} (${t.tool}, ${fmtSec(t.duration_ms)}${t.is_error ? ', ERROR' : ''})`)
        .join('；')}`,
    )
  }
  for (const hint of perfSummary.hints) {
    lines.push(`- **诊断建议**：${hint}`)
  }
  lines.push('')

  if (errors.length > 0) {
    lines.push(`## 报错与异常速览（共 ${errors.length} 处）`, '')
    for (const e of errors) {
      const dur = typeof e.durationMs === 'number' ? ` · ${e.durationMs}ms` : ''
      lines.push(`- **[seq ${e.seq ?? '-'} · ${e.tool}${dur}]** \`${e.kind}\`: ${e.summary}`)
    }
    lines.push('')
  } else {
    lines.push('## 报错与异常速览', '', '- 本会话未检测到工具报错或模型异常事件。', '')
  }

  if (compactions.length > 0) {
    lines.push(`## 上下文压缩与微压缩记录（共 ${compactions.length} 次）`, '')
    for (const c of compactions) {
      lines.push(`- **[seq ${c.seq ?? '-'} · ${c.at || '-'}]** \`${c.type}\`: \`${clipText(JSON.stringify(c.detail), 400)}\``)
    }
    lines.push('')
  }

  lines.push('## 完整执行时间线', '')
  for (const item of timeline) {
    if (item.kind === 'user') {
      lines.push(`### 第 ${item.turn} 轮 · 用户输入（seq ${item.seq ?? '-'} · ${item.at || '-'}）`, '')
      if (item.images > 0) lines.push(`> 附带 ${item.images} 张图片（二进制载荷已脱敏剥离）`, '')
      lines.push(item.text || '（空消息）', '')
    } else if (item.kind === 'assistant') {
      const meta = [
        item.model ? `model=${item.model}` : '',
        item.finishReason ? `finish=${item.finishReason}` : '',
        item.usage ? `usage=${JSON.stringify(item.usage)}` : '',
      ]
        .filter(Boolean)
        .join(' · ')
      lines.push(`#### 助手步骤（seq ${item.seq ?? '-'}${meta ? ` · ${meta}` : ''}）`, '')
      if (item.reasoning) {
        lines.push('<details><summary>思考过程摘要</summary>', '', '```text', item.reasoning, '```', '', '</details>', '')
      }
      if (item.toolCalls && item.toolCalls.length > 0) {
        for (const tc of item.toolCalls) {
          lines.push(`- **调用工具 \`${tc.name}\`**${tc.id ? ` (\`${tc.id}\`)` : ''}:`)
          const argStr = typeof tc.arguments === 'string' ? tc.arguments : JSON.stringify(tc.arguments, null, 2)
          lines.push('```json', clipText(argStr, 4500), '```')
        }
        lines.push('')
      }
      if (item.text) {
        lines.push(item.text, '')
      }
    } else if (item.kind === 'tool_call') {
      const prefix = item.ptc ? 'PTC 子调用' : '调用工具'
      lines.push(`- **${prefix} \`${item.toolName}\`**${item.callId ? ` (\`${item.callId}\`)` : ''}（seq ${item.seq ?? '-'}）:`)
      const argStr = typeof item.arguments === 'string' ? item.arguments : JSON.stringify(item.arguments, null, 2)
      lines.push('```json', clipText(argStr, 4500), '```', '')
    } else if (item.kind === 'tool_result') {
      const badge = item.isError ? 'ERROR 报错' : 'OK 返回'
      const dur = typeof item.durationMs === 'number' ? ` · ${item.durationMs}ms` : ''
      lines.push(`- **工具结果 \`${item.toolName}\` [${badge}${dur}]**（seq ${item.seq ?? '-'}）:`)
      lines.push('```text', item.text || '（空输出）', '```', '')
    } else if (item.kind === 'compaction') {
      lines.push(`- **上下文事件 \`${item.type}\`**（seq ${item.seq ?? '-'}）: \`${clipText(JSON.stringify(item.detail), 500)}\``, '')
    } else if (item.kind === 'error') {
      lines.push(`- **运行时异常 \`${item.type}\`**（seq ${item.seq ?? '-'}）: \`${clipText(JSON.stringify(item.detail), 600)}\``, '')
    }
  }

  return {
    ok: true,
    status: 200,
    format: 'md',
    filename: `trace-${safeShortId}-${stamp}.md`,
    contentType: 'text/markdown; charset=utf-8',
    body: lines.join('\n'),
    summary,
  }
}
