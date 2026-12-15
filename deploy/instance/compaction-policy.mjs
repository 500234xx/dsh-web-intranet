// 实例级上下文压缩纯比例策略单点模块（compaction-policy.mjs）：
// 统一为 Web 各预设（standard / cordis / 数字员工 / 原生预设）与 headless 会话生成零硬编码余量的纯百分比压缩配置。
// 核心公式（@deepseek-ai/dsh-compaction-basic）：
//   thresholdTokens = floor(min(W * thresholdRatio, W - O - headroomTokens))
//   retainTokens    = floor((W - O) * retainRatio)
// 将 headroomTokens 默认置为 0（配合显式正整数 maxTokens），消除上游 65536 固定值在 32K~200K 模型上压垮触发线的问题，
// 使任意上下文窗口（8K / 32K / 128K / 256K / 1M）均 100% 按模型实际 contextWindow 比例动态缩放，且考虑 Qwen 等中文分词
// 相对字符启发式约 1.25x~1.30x 的密度预留安全生成空间（默认 0.72 启发式对应真实分词约 88%~92% 触发）。

export function resolvePercentageCompactionConfig() {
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
  const maxTokens = Number.isInteger(maxRaw) && maxRaw > 0 ? maxRaw : 8192

  return {
    thresholdRatio,
    headroomTokens,
    retainRatio,
    maxTokens,
  }
}

export function mergeCompactionBasicConfig(rawConfig) {
  const pct = resolvePercentageCompactionConfig()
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
