// 零模型开销步前压力门控批量微压缩模块（dsh-web-microcompact.mjs）：
// 借鉴 Claude Code microcompact 与 Manus KV-Cache 友好型上下文工程最佳实践：
// 1. 不在每步机械改写旧工具输出（避免破坏大模型前缀 KV 缓存命中率）；
// 2. 仅当上下文真实占用率 >= triggerRatio（默认 55%）或可回收旧工具文本总量 >= minReclaimChars（默认 20,000 字符）时，
//    一次性批量瘦身全部早于最近 keepRecent（默认 6）条的冗长 tool/result 节点，随后多个连续步重新享受稳定前缀 KV 缓存；
// 3. 严格排除 skill / memory_* / present / todo_* 等须长驻上下文的指令与记忆工具，所有替换走 DSH 原生 durable 协议。

export const name = 'dsh-web-microcompact'
export const inject = {
  tokenMeter: { required: false },
  llm: { required: false },
}

export const MICROCOMPACT_MARKER_PREFIX = '[已微压缩旧工具输出'
export const DEFAULT_KEEP_RECENT_TOOL_RESULTS = 6
export const DEFAULT_MICROCOMPACT_THRESHOLD_CHARS = 2400
export const DEFAULT_MICROCOMPACT_HEAD_CHARS = 600
export const DEFAULT_MICROCOMPACT_TAIL_CHARS = 300
export const DEFAULT_MICROCOMPACT_TRIGGER_RATIO = 0.55
export const DEFAULT_MICROCOMPACT_CRITICAL_RATIO = 0.75
export const DEFAULT_MICROCOMPACT_MODERATE_BATCH_CHARS = 8000
export const DEFAULT_MICROCOMPACT_MIN_RECLAIM_CHARS = 20000
export const DEFAULT_MICROCOMPACT_CONTEXT_WINDOW = 128000

// 绝对禁止微压缩的工具白名单：已加载的技能规范、长期记忆、交付卡片确认与任务清单须保持完整
export const MICROCOMPACT_EXCLUDED_TOOLS = new Set([
  'skill',
  'memory_search',
  'memory_read_scene',
  'memory_write',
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

function parseRatioEnv(envName, fallback, minVal = 0.05, maxVal = 0.95) {
  const raw = process.env[envName]
  if (raw === undefined || raw === '') return fallback
  const n = Number.parseFloat(String(raw))
  return Number.isFinite(n) && n >= minVal && n <= maxVal ? n : fallback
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
  const triggerRatio =
    typeof opts.triggerRatio === 'number' && Number.isFinite(opts.triggerRatio) && opts.triggerRatio >= 0.05 && opts.triggerRatio <= 0.95
      ? opts.triggerRatio
      : parseRatioEnv('DSH_MICROCOMPACT_TRIGGER_RATIO', DEFAULT_MICROCOMPACT_TRIGGER_RATIO)
  const criticalRatio =
    typeof opts.criticalRatio === 'number' && Number.isFinite(opts.criticalRatio) && opts.criticalRatio >= triggerRatio && opts.criticalRatio <= 0.98
      ? opts.criticalRatio
      : Math.max(triggerRatio, parseRatioEnv('DSH_MICROCOMPACT_CRITICAL_RATIO', DEFAULT_MICROCOMPACT_CRITICAL_RATIO, 0.1, 0.98))
  const moderateBatchChars =
    Number.isInteger(opts.moderateBatchChars) && opts.moderateBatchChars >= 0
      ? opts.moderateBatchChars
      : parsePositiveIntEnv('DSH_MICROCOMPACT_MODERATE_BATCH_CHARS', DEFAULT_MICROCOMPACT_MODERATE_BATCH_CHARS, 0)
  const minReclaimChars =
    Number.isInteger(opts.minReclaimChars) && opts.minReclaimChars >= 0
      ? opts.minReclaimChars
      : parsePositiveIntEnv('DSH_MICROCOMPACT_MIN_RECLAIM_CHARS', DEFAULT_MICROCOMPACT_MIN_RECLAIM_CHARS, 0)
  const contextWindow =
    Number.isInteger(opts.contextWindow) && opts.contextWindow >= 4096
      ? opts.contextWindow
      : parsePositiveIntEnv('DSH_MICROCOMPACT_CONTEXT_WINDOW', DEFAULT_MICROCOMPACT_CONTEXT_WINDOW, 4096)
  return {
    keepRecent,
    thresholdChars,
    headChars,
    tailChars,
    triggerRatio,
    criticalRatio,
    moderateBatchChars,
    minReclaimChars,
    contextWindow,
  }
}

export async function resolveRuntimeContextWindow({ session, agent, meter, llm, modelSelection, signal } = {}) {
  try {
    const pWin = Number(meter?.contextPressure?.(session)?.contextWindow || 0)
    if (Number.isFinite(pWin) && pWin >= 4096) return Math.round(pWin)
  } catch {
    // 忽略尚未采样 contextPressure 时的回退
  }
  try {
    const st = typeof agent?.model?.readState === 'function' ? agent.model.readState() : null
    const sel =
      modelSelection ||
      (typeof agent?.model?.current === 'function' ? agent.model.current() : null) ||
      st?.pending ||
      st?.lastUsed ||
      null
    if (sel?.provider && sel?.model && typeof llm?.resolveModelInfo === 'function') {
      const info = await llm.resolveModelInfo(sel.provider, sel.model, signal)
      const infoWin = Number(info?.context?.contextWindow || info?.contextWindow || 0)
      if (Number.isFinite(infoWin) && infoWin >= 4096) return Math.round(infoWin)
    }
  } catch {
    // 模型元数据解析失败时回落默认窗口
  }
  const directWin = Number(agent?.model?.contextWindow || agent?.contextWindow || session?.contextWindow || 0)
  if (Number.isFinite(directWin) && directWin >= 4096) return Math.round(directWin)
  return 0
}

function measureSessionOccupancyRatio(session, tokenMeter, contextWindow) {
  if (!tokenMeter || typeof tokenMeter.measure !== 'function' || !contextWindow || contextWindow <= 0) {
    return null
  }
  try {
    const measured = tokenMeter.measure(session)
    const total = Number(measured?.totalTokens)
    if (Number.isFinite(total) && total >= 0) {
      return total / contextWindow
    }
  } catch (err) {
    console.warn(`[dsh-web-microcompact] tokenMeter.measure failed: ${err instanceof Error ? err.message : String(err)}`)
  }
  return null
}

export function microcompactSession(session, tokenMeter = null, opts = {}) {
  const {
    keepRecent,
    thresholdChars,
    headChars,
    tailChars,
    triggerRatio,
    criticalRatio,
    moderateBatchChars,
    minReclaimChars,
    contextWindow,
  } = resolveMicrocompactConfig(opts)

  if (
    !session ||
    !session.surface ||
    !Array.isArray(session.surface.nodes) ||
    typeof session.eventAt !== 'function' ||
    typeof session.append !== 'function'
  ) {
    return { prunedCount: 0, charsSaved: 0, skippedByGate: false, reclaimableChars: 0, occupancyRatio: null }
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
    return { prunedCount: 0, charsSaved: 0, skippedByGate: false, reclaimableChars: 0, occupancyRatio: null }
  }

  const callIdMap = buildCallIdToToolNameMap(session)
  const candidates = toolResults.slice(0, toolResults.length - keepRecent)
  const eligible = []
  let reclaimableChars = 0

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
    const saved = Math.max(0, beforeChars - afterChars)
    if (saved <= 0) continue
    eligible.push({ seq, event, original, nextContent, beforeChars, saved })
    reclaimableChars += saved
  }

  if (eligible.length === 0) {
    return { prunedCount: 0, charsSaved: 0, skippedByGate: false, reclaimableChars: 0, occupancyRatio: null }
  }

  const occupancyRatio = measureSessionOccupancyRatio(session, tokenMeter, contextWindow)
  const forceRun = Boolean(opts.force)
  const hitCriticalGate = occupancyRatio !== null && occupancyRatio >= criticalRatio
  const hitModerateBatchGate =
    occupancyRatio !== null &&
    occupancyRatio >= triggerRatio &&
    (reclaimableChars >= moderateBatchChars || eligible.length >= 3)
  const hitBatchGate = reclaimableChars >= minReclaimChars
  if (!forceRun && !hitCriticalGate && !hitModerateBatchGate && !hitBatchGate) {
    return {
      prunedCount: 0,
      charsSaved: 0,
      skippedByGate: true,
      reclaimableChars,
      occupancyRatio,
    }
  }

  let prunedCount = 0
  let charsSaved = 0

  for (const { seq, event, original, nextContent, beforeChars, saved } of eligible) {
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
    charsSaved += saved
  }

  return { prunedCount, charsSaved, skippedByGate: false, reclaimableChars, occupancyRatio }
}

export function apply(ctx) {
  if (!ctx || typeof ctx.on !== 'function') return
  const log = typeof ctx.logger === 'function' ? ctx.logger(name) : ctx.logger
  const register = () =>
    ctx.on(
      'agent/pre-step',
      async ({ agent, signal, modelSelection } = {}, next) => {
        if (!signal?.aborted && agent && agent.session) {
          try {
            const meter = ctx.tokenMeter || (typeof ctx.get === 'function' ? ctx.get('tokenMeter') : null)
            const llm = ctx.llm || (typeof ctx.get === 'function' ? ctx.get('llm') : null)
            const modelWindow = await resolveRuntimeContextWindow({
              session: agent.session,
              agent,
              meter,
              llm,
              modelSelection,
              signal,
            })
            const res = microcompactSession(
              agent.session,
              meter,
              modelWindow >= 4096 ? { contextWindow: modelWindow } : {},
            )
            if (res.prunedCount > 0) {
              const occ = res.occupancyRatio !== null ? `, occ=${(res.occupancyRatio * 100).toFixed(1)}%` : ''
              log?.info?.(
                `dsh-web-microcompact: batch-pruned ${res.prunedCount} stale tool results (~${res.charsSaved} chars saved${occ})`,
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
    ctx.effect(register, 'dsh-web: pressure-gated batch pre-step microcompact')
  } else {
    register()
  }
}
