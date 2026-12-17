// 实例级模型最大输出与上下文压缩纯比例策略单点模块（compaction-policy.mjs）：
// 以单一「上下文窗口 W」为唯一输入源，全比例自动推导单次最大输出与上下文压缩参数，彻底消灭一切固定 token 硬编码：
// 1. 单次最大输出（llm-pi-ai model.maxTokens）：
//      maxTokens = max(512, floor(W * DSH_MODEL_MAX_OUTPUT_RATIO))（默认比例 0.125 = 12.5%）
//      - 32K -> 4K；128K -> 16K；256K -> 32K
//      - 即便长对话中文分词在触发压缩前达到 ~0.85W，0.85W + 0.125W = 0.975W < W，杜绝 CONTEXT_WINDOW_EXCEEDED
// 2. 上下文压缩（@deepseek-ai/dsh-compaction-basic）：
//      thresholdTokens = floor(min(W * thresholdRatio, W - O - headroomTokens))
//      retainTokens    = floor((W - O) * retainRatio)
//      摘要最大输出 O   = max(512, floor(deriveModelMaxTokens(refW) * 0.5))（默认 headroomTokens=0、thresholdRatio=0.72、retainRatio=0.12）

export const DEFAULT_MODEL_MAX_OUTPUT_RATIO = 0.125

export function resolveModelMaxOutputRatio() {
  const raw = Number(process.env.DSH_MODEL_MAX_OUTPUT_RATIO)
  return Number.isFinite(raw) && raw > 0.02 && raw <= 0.5
    ? raw
    : DEFAULT_MODEL_MAX_OUTPUT_RATIO
}

export function deriveModelMaxTokens(contextWindow) {
  const w = Math.floor(Number(contextWindow))
  const effW = Number.isFinite(w) && w >= 4096 ? w : 128000
  const ratio = resolveModelMaxOutputRatio()
  return Math.max(512, Math.floor(effW * ratio))
}

function resolveReferenceContextWindow(explicitWindow = null) {
  const w = Math.floor(Number(explicitWindow))
  if (Number.isFinite(w) && w >= 4096) return w
  try {
    const list = JSON.parse(process.env.DSH_MODEL_LIST || '[]')
    if (Array.isArray(list)) {
      const wins = list
        .map((m) => Math.floor(Number(m && m.contextWindow)))
        .filter((n) => Number.isFinite(n) && n >= 4096)
      if (wins.length > 0) return Math.min(...wins)
    }
  } catch {}
  return 128000
}

export function resolvePercentageCompactionConfig(contextWindow = null) {
  const thresholdRatioRaw = Number(process.env.DSH_COMPACT_THRESHOLD_RATIO)
  const thresholdRatio =
    Number.isFinite(thresholdRatioRaw) && thresholdRatioRaw > 0.2 && thresholdRatioRaw <= 0.95
      ? thresholdRatioRaw
      : 0.72
  const retainRatioRaw = Number(process.env.DSH_COMPACT_RETAIN_RATIO)
  const retainRatio =
    Number.isFinite(retainRatioRaw) && retainRatioRaw > 0 && retainRatioRaw < thresholdRatio
      ? retainRatioRaw
      : Math.min(0.12, thresholdRatio * 0.5)
  const headroomRaw = Number.parseInt(process.env.DSH_COMPACT_HEADROOM_TOKENS || '', 10)
  const headroomTokens = Number.isInteger(headroomRaw) && headroomRaw >= 0 ? headroomRaw : 0
  const maxRaw = Number.parseInt(process.env.DSH_COMPACT_SUMMARY_MAX_TOKENS || '', 10)
  const refWindow = resolveReferenceContextWindow(contextWindow)
  const derivedSummaryMax = Math.max(512, Math.floor(deriveModelMaxTokens(refWindow) * 0.5))
  const maxTokens = Number.isInteger(maxRaw) && maxRaw > 0 ? maxRaw : derivedSummaryMax

  return {
    thresholdRatio,
    headroomTokens,
    retainRatio,
    maxTokens,
  }
}

export function mergeCompactionBasicConfig(rawConfig, contextWindow = null) {
  const pct = resolvePercentageCompactionConfig(contextWindow)
  if (!rawConfig || typeof rawConfig !== 'object') return pct
  const hasCustomHeadroom =
    typeof rawConfig.headroomTokens === 'number' &&
    Number.isInteger(rawConfig.headroomTokens) &&
    rawConfig.headroomTokens >= 0 &&
    rawConfig.headroomTokens < 65536
  const rest = { ...rawConfig }
  if (!hasCustomHeadroom) {
    delete rest.headroomTokens
    delete rest.retainRatio
    delete rest.maxTokens
  }
  return {
    ...pct,
    ...rest,
  }
}
