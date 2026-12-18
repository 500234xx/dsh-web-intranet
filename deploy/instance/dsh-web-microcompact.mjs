// 零模型开销步前确定性微压缩模块（dsh-web-microcompact.mjs）：
// 借鉴 Claude Code microcompact 与 Manus 上下文工程最佳实践：
// 在每步 agent/pre-step 钩子中（先于 compaction-basic 触发 LLM 摘要前），对距离当前较远的旧 tool/result
// 节点执行零 LLM 开销的确定性瘦身（保留首尾关键上下文 + 明确存根提示），同时严格排除
// skill / memory_* / present / todo_* 等需要长驻上下文的指令与记忆工具，避免无谓消耗 128K 窗口。
// 所有替换严格复用 DSH 原生 durable session 协议（compaction/prune + surfaceOp: replace），可回放可审计。

export const name = 'dsh-web-microcompact'
export const inject = {
  tokenMeter: { required: false },
}

export const MICROCOMPACT_MARKER_PREFIX = '[已微压缩旧工具输出'
export const DEFAULT_KEEP_RECENT_TOOL_RESULTS = 6
export const DEFAULT_MICROCOMPACT_THRESHOLD_CHARS = 2400
export const DEFAULT_MICROCOMPACT_HEAD_CHARS = 600
export const DEFAULT_MICROCOMPACT_TAIL_CHARS = 300

// 绝对禁止微压缩的工具白名单：已加载的技能规范、长期记忆、交付卡片确认与任务清单须保持完整
export const MICROCOMPACT_EXCLUDED_TOOLS = new Set([
  'skill',
  'memory_remember',
  'memory_recall',
  'memory_list',
  'memory_forget',
  'memory_search',
  'present',
  'todo_write',
  'todo_read',
])

function codePointLen(text) {
  return Array.from(String(text || '')).length
}

function measureTextChars(blocks) {
  if (!Array.isArray(blocks)) return 0
  let total = 0
  for (const b of blocks) {
    if (b && b.type === 'text' && typeof b.text === 'string') {
      total += codePointLen(b.text)
    }
  }
  return total
}

function alreadyMicrocompacted(blocks) {
  if (!Array.isArray(blocks)) return false
  return blocks.some((b) => b && b.type === 'text' && typeof b.text === 'string' && b.text.includes(MICROCOMPACT_MARKER_PREFIX))
}

export function buildCallIdToToolNameMap(session) {
  const map = new Map()
  if (!session || !session.surface || !Array.isArray(session.surface.nodes) || typeof session.eventAt !== 'function') {
    return map
  }
  for (const seq of session.surface.nodes) {
    let ev
    try {
      ev = session.eventAt(seq)
    } catch {
      continue
    }
    if (!ev || ev.type !== 'assistant/message') continue
    let msg = null
    try {
      msg = typeof session.deriveEventMessage === 'function' ? session.deriveEventMessage(ev) : ev.data?.message
    } catch {
      msg = ev.data?.message
    }
    const blocks = Array.isArray(msg?.content) ? msg.content : []
    for (const block of blocks) {
      if (block && block.type === 'tool-call' && block.id && block.name) {
        map.set(String(block.id), String(block.name))
      }
    }
  }
  return map
}

export function resolveToolNameForResult(event, callIdToToolName) {
  const src = event?.data?.message?.source || {}
  const direct = String(src.toolName || src.name || event?.data?.toolName || '').trim()
  if (direct) return direct
  const callId = String(src.callId || event?.data?.callId || '').trim()
  if (callId && callIdToToolName && callIdToToolName.has(callId)) {
    return callIdToToolName.get(callId)
  }
  return ''
}

export function isExcludedFromMicrocompact(toolName, blocks) {
  const norm = String(toolName || '').trim().toLowerCase()
  if (norm && (MICROCOMPACT_EXCLUDED_TOOLS.has(norm) || norm.startsWith('memory_'))) {
    return true
  }
  // 双重兜底：即便上游未写 toolName，识别 skill_content XML 标签也不予裁剪
  if (Array.isArray(blocks)) {
    for (const b of blocks) {
      if (b && b.type === 'text' && typeof b.text === 'string' && b.text.includes('<skill_content')) {
        return true
      }
    }
  }
  return false
}

export function pruneOldToolResultBlocks(
  blocks,
  {
    thresholdChars = DEFAULT_MICROCOMPACT_THRESHOLD_CHARS,
    headChars = DEFAULT_MICROCOMPACT_HEAD_CHARS,
    tailChars = DEFAULT_MICROCOMPACT_TAIL_CHARS,
    toolName = '',
  } = {},
) {
  if (!Array.isArray(blocks) || blocks.length === 0) return null
  if (alreadyMicrocompacted(blocks)) return null
  const totalChars = measureTextChars(blocks)
  if (totalChars <= thresholdChars) return null

  const label = toolName ? `工具 ${toolName}，` : ''
  const marker = `\n\n${MICROCOMPACT_MARKER_PREFIX}（${label}原约 ${totalChars} 字符，已释放上下文；如需全文请重读对应文件或重跑命令）]\n\n`
  const markerLen = codePointLen(marker)
  if (headChars + markerLen + tailChars >= totalChars) return null

  const removedStart = headChars
  const removedEnd = totalChars - tailChars
  const pruned = []
  let consumed = 0
  let inserted = false

  for (const block of blocks) {
    if (!block || block.type !== 'text' || typeof block.text !== 'string') {
      pruned.push(block)
      continue
    }
    const pts = Array.from(block.text)
    const start = consumed
    const end = start + pts.length
    const headEnd = Math.min(pts.length, Math.max(0, removedStart - start))
    const tailStart = Math.min(pts.length, Math.max(0, removedEnd - start))
    const mid = start < removedEnd && end > removedStart && !inserted ? marker : ''
    if (mid) inserted = true
    const text = pts.slice(0, headEnd).join('') + mid + pts.slice(tailStart).join('')
    if (text.length > 0) {
      pruned.push({ ...block, text })
    }
    consumed = end
  }

  if (!inserted) return null
  if (measureTextChars(pruned) >= totalChars) return null
  return pruned
}

function parsePositiveIntEnv(envName, fallback, minVal = 0) {
  const raw = process.env[envName]
  if (raw === undefined || raw === '') return fallback
  const n = Number.parseInt(String(raw), 10)
  return Number.isInteger(n) && n >= minVal ? n : fallback
}

export function resolveMicrocompactConfig(opts = {}) {
  const keepRecent = Number.isInteger(opts.keepRecent) && opts.keepRecent >= 0
    ? opts.keepRecent
    : parsePositiveIntEnv('DSH_MICROCOMPACT_KEEP_RECENT', DEFAULT_KEEP_RECENT_TOOL_RESULTS, 0)
  const thresholdChars = Number.isInteger(opts.thresholdChars) && opts.thresholdChars > 200
    ? opts.thresholdChars
    : parsePositiveIntEnv('DSH_MICROCOMPACT_THRESHOLD_CHARS', DEFAULT_MICROCOMPACT_THRESHOLD_CHARS, 201)
  const headChars = Number.isInteger(opts.headChars) && opts.headChars >= 0
    ? opts.headChars
    : parsePositiveIntEnv('DSH_MICROCOMPACT_HEAD_CHARS', DEFAULT_MICROCOMPACT_HEAD_CHARS, 0)
  const tailChars = Number.isInteger(opts.tailChars) && opts.tailChars >= 0
    ? opts.tailChars
    : parsePositiveIntEnv('DSH_MICROCOMPACT_TAIL_CHARS', DEFAULT_MICROCOMPACT_TAIL_CHARS, 0)
  return { keepRecent, thresholdChars, headChars, tailChars }
}

export function microcompactSession(session, tokenMeter = null, opts = {}) {
  const { keepRecent, thresholdChars, headChars, tailChars } = resolveMicrocompactConfig(opts)

  if (
    !session ||
    !session.surface ||
    !Array.isArray(session.surface.nodes) ||
    typeof session.eventAt !== 'function' ||
    typeof session.append !== 'function'
  ) {
    return { prunedCount: 0, charsSaved: 0 }
  }

  const toolResults = []
  for (const seq of [...session.surface.nodes]) {
    let ev
    try {
      ev = session.eventAt(seq)
    } catch {
      continue
    }
    if (ev && ev.type === 'tool/result') {
      toolResults.push({ seq, event: ev })
    }
  }

  if (toolResults.length <= keepRecent) {
    return { prunedCount: 0, charsSaved: 0 }
  }

  const callIdMap = buildCallIdToToolNameMap(session)
  const candidates = toolResults.slice(0, toolResults.length - keepRecent)
  let prunedCount = 0
  let charsSaved = 0

  for (const { seq, event } of candidates) {
    let original
    try {
      original = typeof session.deriveEventMessage === 'function'
        ? session.deriveEventMessage(event)
        : event.data?.message
    } catch {
      continue
    }
    if (!original || !Array.isArray(original.content)) continue
    const toolName = resolveToolNameForResult(event, callIdMap)
    if (isExcludedFromMicrocompact(toolName, original.content)) continue

    const nextContent = pruneOldToolResultBlocks(original.content, {
      thresholdChars,
      headChars,
      tailChars,
      toolName,
    })
    if (!nextContent) continue

    const beforeChars = measureTextChars(original.content)
    const afterChars = measureTextChars(nextContent)
    // 严格对齐上游 foldSurfaceProjection 的 CHARS_PER_TOKEN=4 单位，绝不令 shadowedTokenCount 超过表面累计量触发负值投影
    let shadowedTokens = Math.max(1, Math.ceil(beforeChars / 4) + 8)
    try {
      if (tokenMeter && typeof tokenMeter.estimateMessage === 'function') {
        const est = Number(tokenMeter.estimateMessage(original))
        if (Number.isFinite(est) && est > 0) shadowedTokens = est
      }
    } catch {}

    const replacementMsg = Object.freeze({
      ...original,
      content: Object.freeze(nextContent.map((b) => (b && typeof b === 'object' ? Object.freeze({ ...b }) : b))),
    })

    session.append('compaction/prune', {
      shadowedRange: { start: seq, end: seq },
      shadowedSeqs: [seq],
      shadowedTokenCount: shadowedTokens,
    })
    session.append(
      'tool/result',
      {
        ...(event.data || {}),
        message: replacementMsg,
      },
      {
        surfaceOp: { op: 'replace', startSeq: seq, endSeq: seq },
        sourceEventSeqs: [seq],
      },
    )
    prunedCount += 1
    charsSaved += Math.max(0, beforeChars - afterChars)
  }

  return { prunedCount, charsSaved }
}

export function apply(ctx) {
  if (!ctx || typeof ctx.on !== 'function') return
  const log = typeof ctx.logger === 'function' ? ctx.logger(name) : ctx.logger
  const register = () =>
    ctx.on(
      'agent/pre-step',
      async ({ agent, signal } = {}, next) => {
        if (!signal?.aborted && agent && agent.session) {
          try {
            const meter = ctx.tokenMeter || (typeof ctx.get === 'function' ? ctx.get('tokenMeter') : null)
            const res = microcompactSession(agent.session, meter)
            if (res.prunedCount > 0) {
              log?.info?.(
                `dsh-web-microcompact: pruned ${res.prunedCount} stale tool results (~${res.charsSaved} chars saved)`,
              )
            }
          } catch (err) {
            log?.warn?.(`dsh-web-microcompact skipped: ${err instanceof Error ? err.message : String(err)}`)
          }
        }
        return typeof next === 'function' ? next() : undefined
      },
      { prepend: true },
    )
  if (typeof ctx.effect === 'function') {
    ctx.effect(register, 'dsh-web: deterministic pre-step microcompact')
  } else {
    register()
  }
}
