// 中文/全角精准 Token 计量与压缩后按比例重锚模块（dsh-web-token-meter.mjs）：
// 1. 解决上游 @deepseek-ai/dsh-token-meter 固定 CHARS_PER_TOKEN=4 导致中文低估 2.5x~4x 的根因：
//    - 压缩切分时 retainTokens 实际保留了 3x~4x 真实中文历史，导致压完仍占 55%~65%；
//    - 压缩后 linear subtraction（real_usage - heuristic_delta）因单位失配产生幽灵残值，
//      令压缩后上下文进度条仍卡在 60%~70% 无法回落。
// 2. 严格遵循上游零修改与 durable session 投影不变量：
//    - 保持 meter.estimateMessage 与上游 foldSurfaceProjection 共享同一 CHARS_PER_TOKEN=4 坐标，
//      绝不令 compaction/prune.shadowedTokenCount 越界导致 surfaceTokens < 0；
//    - 仅在标准 Cordis `tokenMeter` 服务的 measure / contextPressure 接缝内执行 CJK 节点重估与按比例重锚，
//      卸载时完整还原，绝不修改 node_modules。

const METER_PATCHED_SYM = Symbol.for('dsh.cjkTokenMeterInstalled')
const PROJECTION_PATCHED_SYM = Symbol.for('dsh.cjkContextPressureWirePatched')
const CORDIS_ORIGINAL_SYM = Symbol.for('cordis.original')

export const name = 'dsh-web-token-meter'
export const inject = {
  tokenMeter: { required: false },
  sessionProjections: { required: false },
}

export const CJK_TOKEN_WEIGHT = 0.9
export const NON_CJK_TOKEN_WEIGHT = 0.28
export const BLOCK_OVERHEAD = 4
export const ROLE_OVERHEAD = 4

// 覆盖常用 CJK 统一表意文字、扩展 A、标点、全角字符与韩日假名
const CJK_CHAR_RE = /[\u2E80-\u33FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFFEF]/g

export function estimateCjkAwareText(text) {
  const s = typeof text === 'string' ? text : ''
  if (!s) return 0
  const matches = s.match(CJK_CHAR_RE)
  const cjkCount = matches ? matches.length : 0
  const otherCount = Math.max(0, s.length - cjkCount)
  return Math.ceil(cjkCount * CJK_TOKEN_WEIGHT + otherCount * NON_CJK_TOKEN_WEIGHT)
}

export function estimateCjkAwareBlocks(blocks) {
  if (!Array.isArray(blocks) || blocks.length === 0) return 0
  let tokens = 0
  for (const block of blocks) {
    if (!block || typeof block !== 'object') continue
    if (block.type === 'text' || block.type === 'reasoning') {
      tokens += estimateCjkAwareText(block.text) + BLOCK_OVERHEAD
    } else if (block.type === 'tool-call') {
      tokens +=
        estimateCjkAwareText(block.name) +
        estimateCjkAwareText(typeof block.arguments === 'string' ? block.arguments : JSON.stringify(block.arguments ?? '')) +
        BLOCK_OVERHEAD
    } else if (block.type === 'image') {
      const { offloaded: _offloaded, ...ref } = block
      tokens += estimateCjkAwareText(JSON.stringify(ref)) + BLOCK_OVERHEAD
    } else {
      try {
        tokens += estimateCjkAwareText(JSON.stringify(block)) + BLOCK_OVERHEAD
      } catch {
        tokens += BLOCK_OVERHEAD
      }
    }
  }
  return tokens
}

export function estimateCjkAwareMessage(message) {
  if (!message || typeof message !== 'object') return 0
  const content = Array.isArray(message.content) ? message.content : []
  if (message.role === 'system') {
    if (content.length === 0) return 0
    let textTokens = 0
    for (const block of content) {
      if (block && block.type === 'text') {
        textTokens += estimateCjkAwareText(block.text)
      } else {
        try {
          textTokens += estimateCjkAwareText(JSON.stringify(block))
        } catch {}
      }
    }
    return textTokens + ROLE_OVERHEAD
  }
  return estimateCjkAwareBlocks(content) + ROLE_OVERHEAD
}

export function reanchorMeasuredPressure({ raw, cjkNodes, cjkSurfaceTokens }) {
  if (!raw || typeof raw !== 'object') return raw
  const baseline = raw.baseline || { kind: 'none', tokens: 0 }
  const origSurface = Number(raw.surfaceTokens) || 0
  const origDelta = Number(raw.surfaceDeltaTokens) || 0
  const effectiveCjkSurface = Math.max(0, origSurface, Number(cjkSurfaceTokens) || 0)

  let nextBaseline = baseline
  let nextDelta = origDelta
  let nextTotal = Number(raw.totalTokens) || 0

  if (baseline.kind === 'usage') {
    const usageTotal = Number(baseline.tokens) || 0
    const anchorSurface = origSurface - origDelta
    if (origDelta < 0 && anchorSurface > 0) {
      // 压缩或微压缩导致表面缩水：用真实 usage 与锚点表面比值做按比例重锚，杜绝中文密度失配造成残值虚高
      const densityScale = Math.min(4.0, Math.max(1.0, (usageTotal * 0.85) / anchorSurface))
      nextDelta = Math.round(origDelta * densityScale)
      const scaledTotal = Math.max(0, usageTotal + nextDelta)
      // 至少保留当前 CJK 表面估算值，既不会虚高卡死在 65%，也不会低估到 0
      nextTotal = Math.max(effectiveCjkSurface, scaledTotal)
      nextDelta = nextTotal - usageTotal
    } else if (origDelta > 0) {
      // 压缩后/响应后新增了消息：按当前表面 CJK 密度放大量纲一致的增量
      const cjkRatio = origSurface > 0 ? Math.min(3.8, Math.max(1.0, effectiveCjkSurface / origSurface)) : 1.0
      nextDelta = Math.round(origDelta * cjkRatio)
      nextTotal = Math.max(effectiveCjkSurface, usageTotal + nextDelta)
    } else {
      nextTotal = Math.max(usageTotal, effectiveCjkSurface)
    }
  } else if (baseline.kind === 'estimated') {
    const anchorSurface = Math.max(0, origSurface - origDelta)
    const toolsOverhead = Math.max(0, (Number(baseline.tokens) || 0) - anchorSurface)
    nextTotal = toolsOverhead + effectiveCjkSurface
    nextBaseline = { ...baseline, tokens: nextTotal }
    nextDelta = 0
  }

  return Object.freeze({
    ...raw,
    baseline: nextBaseline,
    surfaceDeltaTokens: nextDelta,
    totalTokens: nextTotal,
    surfaceTokens: effectiveCjkSurface,
    nodes: cjkNodes,
  })
}

/**
 * 修正前端底部百分比环所依赖的 contextPressure 投影（wire.view）：
 * 上游公式 `pressureTokens + (surfaceTokens - sampledSurfaceTokens)` 在中文会话压缩后会把
 * 真实 LLM tokens 与 CHARS_PER_TOKEN=4 的启发式差值直接相减，导致压缩完进度条仍卡在 55%~70%。
 * 此处用锚点密度比 `densityScale = clamp(1.0, 4.0, (pressureTokens * 0.85) / sampledSurfaceTokens)`
 * 对 surfaceDelta 做同量纲放缩，令压完后的 UI 百分比立即回落至真实占用（~15%~30%）。
 */
export function computeReanchoredProjectedTokens(state, baseProjected = null) {
  if (!state || typeof state !== 'object') return baseProjected
  const pressure = Number(state.pressureTokens)
  const sampled = Number(state.sampledSurfaceTokens)
  const surface = Number(state.surfaceTokens)
  if (!Number.isFinite(pressure) || pressure <= 0 || !Number.isFinite(sampled) || sampled <= 0 || !Number.isFinite(surface)) {
    return baseProjected
  }
  const delta = surface - sampled
  if (delta === 0) {
    return baseProjected !== null ? baseProjected : Math.max(0, Math.round(pressure))
  }
  if (delta < 0) {
    const densityScale = Math.min(4.0, Math.max(1.0, (pressure * 0.85) / sampled))
    const scaledDelta = Math.round(delta * densityScale)
    const floorTokens = Math.max(0, Math.round(surface * densityScale))
    const nextTokens = Math.max(floorTokens, Math.max(0, Math.round(pressure + scaledDelta)))
    return Math.min(Math.round(pressure), nextTokens)
  }
  // 新增表面消息时仅在已有足够表面样本（>=2000 启发式 token）下做受控密度放缩，避免首轮工具 Schema 主导时高估纯英文粘贴
  const densityScale =
    sampled >= 2000 ? Math.min(2.6, Math.max(1.0, (pressure * 0.85) / sampled)) : 1.0
  return Math.max(0, Math.round(pressure + delta * densityScale))
}

export function patchContextPressureProjection(sessionProjections) {
  if (!sessionProjections || !sessionProjections.registrations || typeof sessionProjections.registrations.get !== 'function') {
    return () => {}
  }
  const reg = sessionProjections.registrations.get('contextPressure')
  const wire = reg && reg.def && reg.def.wire
  if (!wire || typeof wire.view !== 'function') {
    return () => {}
  }
  if (wire[PROJECTION_PATCHED_SYM]) {
    return () => {}
  }
  const origView = wire.view
  const hasOwnView = Object.prototype.hasOwnProperty.call(wire, 'view')
  const wrappedView = function patchedContextPressureWireView(state) {
    const baseView = origView.call(this, state)
    if (baseView && typeof baseView === 'object') {
      const baseProj = typeof baseView.projectedTokens === 'number' ? baseView.projectedTokens : null
      const nextProj = computeReanchoredProjectedTokens(state, baseProj)
      if (typeof nextProj === 'number' && Number.isFinite(nextProj) && nextProj !== baseProj) {
        return {
          ...baseView,
          projectedTokens: nextProj,
        }
      }
      return baseView
    }
    if (typeof baseView === 'number') {
      const nextProj = computeReanchoredProjectedTokens(state, baseView)
      return typeof nextProj === 'number' && Number.isFinite(nextProj) ? nextProj : baseView
    }
    return baseView
  }
  wire[PROJECTION_PATCHED_SYM] = true
  wire.view = wrappedView
  return () => {
    if (wire.view === wrappedView) {
      if (hasOwnView) wire.view = origView
      else delete wire.view
    }
    delete wire[PROJECTION_PATCHED_SYM]
  }
}

export function unwrapCordisService(service, cordisOriginalSym = null) {
  if (!service || (typeof service !== 'object' && typeof service !== 'function')) {
    return null
  }
  let cur = service
  const seen = new Set()
  for (let hop = 0; hop < 8; hop += 1) {
    if (!cur || seen.has(cur)) break
    if (typeof cur === 'function' && (typeof cur.measure === 'function' || typeof cur.registrations === 'function')) {
      // 跳过 js-check 无状态 Callable Proxy 桩
      return null
    }
    seen.add(cur)
    const syms = [
      ...(cordisOriginalSym ? [cordisOriginalSym] : []),
      CORDIS_ORIGINAL_SYM,
      ...Object.getOwnPropertySymbols(cur).filter((s) => String(s).includes('original')),
    ]
    let next = undefined
    for (const sym of syms) {
      const val = cur[sym]
      if (val !== undefined && val !== cur && !(typeof val === 'function' && typeof val.measure === 'function')) {
        next = val
        break
      }
    }
    if (next === undefined) break
    cur = next
  }
  if (!cur || typeof cur !== 'object') {
    return null
  }
  return cur
}

export function patchTokenMeterInstance(meter) {
  if (!meter || typeof meter !== 'object' || typeof meter.measure !== 'function' || typeof meter.estimateMessage !== 'function') {
    return () => {}
  }
  if (meter[METER_PATCHED_SYM]) {
    return () => {}
  }

  const origMeasure = meter.measure
  const origContextPressure = typeof meter.contextPressure === 'function' ? meter.contextPressure : null
  const hasOwnMeasure = Object.prototype.hasOwnProperty.call(meter, 'measure')
  const hasOwnPressure = Object.prototype.hasOwnProperty.call(meter, 'contextPressure')

  const wrappedMeasure = function patchedMeasure(session, requestHeader) {
    const raw = origMeasure.call(meter, session, requestHeader)
    if (!raw || !Array.isArray(raw.nodes)) return raw
    let cjkSurfaceTokens = 0
    const cjkNodes = raw.nodes.map((node) => {
      let nodeTokens = Number(node && node.tokens) || 0
      try {
        if (session && typeof session.eventAt === 'function' && typeof session.deriveEventMessage === 'function') {
          const ev = session.eventAt(node.seq)
          if (ev) {
            const msg = session.deriveEventMessage(ev)
            if (msg) {
              // 保留视觉图片的高估路由定价，同时修正纯中文/全角低估
              nodeTokens = Math.max(nodeTokens, estimateCjkAwareMessage(msg))
            }
          }
        }
      } catch {
        // 极端回放态回退原节点估算
      }
      cjkSurfaceTokens += nodeTokens
      return nodeTokens === node.tokens ? node : Object.freeze({ ...node, tokens: nodeTokens })
    })
    return reanchorMeasuredPressure({ raw, cjkNodes: Object.freeze(cjkNodes), cjkSurfaceTokens })
  }

  const wrappedContextPressure = origContextPressure
    ? function patchedContextPressure(session) {
        const base = origContextPressure.call(meter, session)
        if (!base || typeof base.pressureTokens !== 'number') return base
        try {
          const measured = wrappedMeasure.call(meter, session)
          if (measured && measured.surfaceDeltaTokens < 0 && typeof measured.totalTokens === 'number') {
            return {
              ...base,
              pressureTokens: Math.min(base.pressureTokens, measured.totalTokens),
            }
          }
        } catch {}
        return base
      }
    : null

  meter[METER_PATCHED_SYM] = true
  meter.measure = wrappedMeasure
  if (wrappedContextPressure) {
    meter.contextPressure = wrappedContextPressure
  }

  return () => {
    if (meter.measure === wrappedMeasure) {
      if (hasOwnMeasure) meter.measure = origMeasure
      else delete meter.measure
    }
    if (wrappedContextPressure && meter.contextPressure === wrappedContextPressure) {
      if (hasOwnPressure) meter.contextPressure = origContextPressure
      else delete meter.contextPressure
    }
    delete meter[METER_PATCHED_SYM]
  }
}

export function apply(ctx) {
  if (!ctx || typeof ctx.inject !== 'function') return
  const log = typeof ctx.logger === 'function' ? ctx.logger(name) : ctx.logger
  // 联合注入 tokenMeter + sessionProjections，确保 TokenMeter[Service.init]() 的异步注册完成后再包装 contextPressure wire.view（彻底消除启动竞态）
  ctx.inject(['tokenMeter', 'sessionProjections'], (scopeCtx) => {
    const svc =
      scopeCtx.tokenMeter ||
      (typeof scopeCtx.get === 'function' ? scopeCtx.get('tokenMeter') : null)
    const meter = unwrapCordisService(svc)
    const cleanups = []
    if (meter && typeof meter.measure === 'function' && typeof meter.estimateMessage === 'function') {
      cleanups.push(patchTokenMeterInstance(meter))
    }
    const rawProj =
      scopeCtx.sessionProjections ||
      (typeof scopeCtx.get === 'function' ? scopeCtx.get('sessionProjections') : null)
    const proj = unwrapCordisService(rawProj)
    if (proj && proj.registrations && typeof proj.registrations.get === 'function') {
      if (!proj.registrations.get('contextPressure')) {
        log?.warn?.('dsh-web-token-meter: contextPressure projection not registered after tokenMeter init')
      } else {
        cleanups.push(patchContextPressureProjection(proj))
      }
    }
    if (cleanups.length > 0 && typeof scopeCtx.effect === 'function') {
      scopeCtx.effect(
        () => () => {
          for (const fn of cleanups) fn()
        },
        'dsh-web: cjk-aware token meter & contextPressure wire.view re-anchor',
      )
    }
  })
}
