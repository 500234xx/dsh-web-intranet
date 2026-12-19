// 实例级模型最大输出与上下文压缩纯比例策略单点模块（compaction-policy.mjs）：
// 以单一「上下文窗口 W」为唯一输入源，全比例自动推导单次最大输出与上下文压缩参数，彻底消灭一切固定 token 硬编码：
// 1. 单次最大输出（llm-pi-ai model.maxTokens）：
//      maxTokens = max(512, floor(W * DSH_MODEL_MAX_OUTPUT_RATIO))（默认比例 0.125 = 12.5%）
//      - 32K -> 4K；128K -> 16K；256K -> 32K
//      - 即便长对话中文分词在触发压缩前达到 ~0.85W，0.85W + 0.125W = 0.975W < W，杜绝 CONTEXT_WINDOW_EXCEEDED
// 2. 上下文压缩（@deepseek-ai/dsh-compaction-basic 与 dsh-compaction-weave/engine）：
//      thresholdTokens = floor(min(W * thresholdRatio, W - O - headroomTokens))
//      retainTokens    = floor((W - O) * retainRatio)
//      摘要最大输出 O   = max(512, floor(deriveModelMaxTokens(refW) * 0.5))（默认 headroomTokens=0、thresholdRatio=0.82、retainRatio=0.08）
//      摘要模型档位     = 空串跟随当前会话（复用前缀 KV 缓存），或由 /ops / env 指定逻辑模型档位（provider='intranet'）
// 3. 参数来源优先级：环境变量 > /tmp/dsh-platform-config.json（/ops 在线可配热同步）> 合理缺省值，杜绝硬编码。
import fs from 'node:fs'

export const DEFAULT_MODEL_MAX_OUTPUT_RATIO = 0.125
export const DEFAULT_COMPACT_THRESHOLD_RATIO = 0.82
export const DEFAULT_COMPACT_RETAIN_RATIO = 0.08
export const DEFAULT_PTC_TIMEOUT_MS = 300000
export const DEFAULT_SPILL_MAX_INLINE_RATIO = 0.02
export const MIN_SPILL_MAX_INLINE_TOKENS = 1500
export const MAX_SPILL_MAX_INLINE_TOKENS = 6000
const COMPACT_SUMMARY_TIER_RE = /^[a-zA-Z0-9._-]{1,64}$/

function readRuntimePlatformConfig() {
  const cfgPath = process.env.PLATFORM_CONFIG_PATH || '/tmp/dsh-platform-config.json'
  try {
    const parsed = JSON.parse(fs.readFileSync(cfgPath, 'utf8'))
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

export function resolvePtcTimeoutMs() {
  const envRaw = Number.parseInt(process.env.DSH_PTC_TIMEOUT_MS || '', 10)
  if (Number.isInteger(envRaw) && envRaw >= 30000 && envRaw <= 600000) {
    return envRaw
  }
  const cfg = readRuntimePlatformConfig()
  const cfgRaw = Number.parseInt(String(cfg.ptc_timeout_ms ?? ''), 10)
  if (Number.isInteger(cfgRaw) && cfgRaw >= 30000 && cfgRaw <= 600000) {
    return cfgRaw
  }
  return DEFAULT_PTC_TIMEOUT_MS
}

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

export function resolveCompactSummaryTier() {
  const envRaw = String(process.env.DSH_COMPACT_SUMMARY_TIER || '').trim()
  if (envRaw && COMPACT_SUMMARY_TIER_RE.test(envRaw)) {
    return envRaw
  }
  const runtimeCfg = readRuntimePlatformConfig()
  const cfgRaw = String(runtimeCfg.compact_summary_tier || '').trim()
  return cfgRaw && COMPACT_SUMMARY_TIER_RE.test(cfgRaw) ? cfgRaw : ''
}

export function resolvePercentageCompactionConfig(contextWindow = null) {
  const runtimeCfg = readRuntimePlatformConfig()
  const thresholdEnv = Number(process.env.DSH_COMPACT_THRESHOLD_RATIO)
  const thresholdCfg = Number(runtimeCfg.compact_threshold_ratio)
  const thresholdRatio =
    Number.isFinite(thresholdEnv) && thresholdEnv > 0.2 && thresholdEnv <= 0.95
      ? thresholdEnv
      : Number.isFinite(thresholdCfg) && thresholdCfg > 0.2 && thresholdCfg <= 0.95
        ? thresholdCfg
        : DEFAULT_COMPACT_THRESHOLD_RATIO
  const retainEnv = Number(process.env.DSH_COMPACT_RETAIN_RATIO)
  const retainCfg = Number(runtimeCfg.compact_retain_ratio)
  const retainRatio =
    Number.isFinite(retainEnv) && retainEnv > 0 && retainEnv < thresholdRatio
      ? retainEnv
      : Number.isFinite(retainCfg) && retainCfg > 0 && retainCfg < thresholdRatio
        ? retainCfg
        : Math.min(DEFAULT_COMPACT_RETAIN_RATIO, thresholdRatio * 0.5)
  const headroomRaw = Number.parseInt(process.env.DSH_COMPACT_HEADROOM_TOKENS || '', 10)
  const headroomTokens = Number.isInteger(headroomRaw) && headroomRaw >= 0 ? headroomRaw : 0
  const maxRaw = Number.parseInt(process.env.DSH_COMPACT_SUMMARY_MAX_TOKENS || '', 10)
  const refWindow = resolveReferenceContextWindow(contextWindow)
  const derivedSummaryMax = Math.max(512, Math.floor(deriveModelMaxTokens(refWindow) * 0.5))
  const maxTokens = Number.isInteger(maxRaw) && maxRaw > 0 ? maxRaw : derivedSummaryMax
  const summaryTier = resolveCompactSummaryTier()

  return {
    thresholdRatio,
    headroomTokens,
    retainRatio,
    maxTokens,
    ...(summaryTier
      ? { summarizationProvider: 'intranet', summarizationModel: summaryTier }
      : {}),
  }
}

export function resolveSpillMaxInlineTokens(contextWindow = null) {
  const envRaw = Number.parseInt(process.env.DSH_SPILL_MAX_INLINE_TOKENS || '', 10)
  if (Number.isInteger(envRaw) && envRaw >= 500 && envRaw <= 25000) {
    return envRaw
  }
  const cfg = readRuntimePlatformConfig()
  const cfgRaw = Number.parseInt(String(cfg.spill_max_inline_tokens ?? ''), 10)
  if (Number.isInteger(cfgRaw) && cfgRaw >= 500 && cfgRaw <= 25000) {
    return cfgRaw
  }
  const refWindow = resolveReferenceContextWindow(contextWindow)
  return Math.max(
    MIN_SPILL_MAX_INLINE_TOKENS,
    Math.min(MAX_SPILL_MAX_INLINE_TOKENS, Math.floor(refWindow * DEFAULT_SPILL_MAX_INLINE_RATIO)),
  )
}

export function mergeCompactionBasicConfig(rawConfig, contextWindow = null) {
  const pct = resolvePercentageCompactionConfig(contextWindow)
  if (!rawConfig || typeof rawConfig !== 'object') return pct
  const hasCustomNonZeroHeadroom =
    typeof rawConfig.headroomTokens === 'number' &&
    Number.isInteger(rawConfig.headroomTokens) &&
    rawConfig.headroomTokens > 0 &&
    rawConfig.headroomTokens < 65536
  const rest = { ...rawConfig }
  delete rest.thresholdRatio
  delete rest.retainRatio
  delete rest.maxTokens
  delete rest.summarizationProvider
  delete rest.summarizationModel
  if (!hasCustomNonZeroHeadroom) {
    delete rest.headroomTokens
  }
  return {
    ...rest,
    ...pct,
    ...(hasCustomNonZeroHeadroom ? { headroomTokens: rawConfig.headroomTokens } : {}),
  }
}
