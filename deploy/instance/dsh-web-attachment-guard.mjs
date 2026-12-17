// 跨节点/损坏图片附件自愈保护模块（基于 DSH 官方 Cordis 接缝，零修改 node_modules）：
// 1. 当会话历史（user/message 或 tool/result）引用了磁盘上已缺失或 0 字节的图片附件对象时，
//    在 LLM 发起请求前（agent/request）以及兜底错误回调（agent/request-error、compaction/summary-error）中
//    自动追加官方标准的 `image/offload` 事件，将缺失图片降级为占位文本，避免单张附件缺失永久拖死整段对话；
// 2. 配合 start.sh 将 `attachments` 一并软链进 DSH_PERSIST_STATE_DIR，消除跨节点漂移引发的 ATTACHMENT_NOT_FOUND。

import fs from 'node:fs'

export const name = 'dsh-web-attachment-guard'
export const inject = {
  agents: { required: false },
  sessions: { required: false },
  attachments: { required: false },
}

const MISSING_ATTACHMENT_CODES = new Set([
  'ATTACHMENT_NOT_FOUND',
  'ATTACHMENT_CORRUPT',
  'ATTACHMENT_READ_FAILED',
  'INVALID_ATTACHMENT_REF',
])

export function isMissingAttachmentFailure(errOrFailure) {
  if (!errOrFailure || typeof errOrFailure !== 'object') return false
  const candidates = [
    errOrFailure.code,
    errOrFailure.failure && errOrFailure.failure.code,
    errOrFailure.cause && errOrFailure.cause.code,
  ]
  for (const c of candidates) {
    if (typeof c === 'string' && MISSING_ATTACHMENT_CODES.has(c.trim().toUpperCase())) {
      return true
    }
  }
  const msg = String(
    errOrFailure.message ||
      (errOrFailure.failure && errOrFailure.failure.message) ||
      (errOrFailure.cause && errOrFailure.cause.message) ||
      '',
  )
  return /Attachment object is missing|File attachment object is missing|ATTACHMENT_NOT_FOUND/i.test(msg)
}

function defaultAttachmentExists(attachments, ref) {
  if (!ref || typeof ref !== 'object' || typeof ref.attachmentId !== 'string' || !ref.attachmentId.trim()) {
    return false
  }
  if (!attachments || typeof attachments.imageHostPath !== 'function') {
    return true
  }
  try {
    const hostPath = attachments.imageHostPath(ref)
    if (!hostPath || typeof hostPath !== 'string') return false
    const st = fs.statSync(hostPath)
    return st.isFile() && st.size > 0
  } catch (err) {
    const code = err && typeof err.code === 'string' ? err.code.toUpperCase() : ''
    if (code === 'ENOENT' || code === 'ENOTDIR') {
      return false
    }
    // 仅对明确缺失（ENOENT/ENOTDIR）触发永久卸载；NFS 瞬态抖动（ESTALE/EAGAIN/EIO）或权限异常仅记告警不误删历史图
    console.warn(
      `[dsh-web-attachment-guard] 检查图片附件状态遇非缺失异常，暂保留原引用 (attachmentId=${ref.attachmentId}, code=${code || 'UNKNOWN'}):`,
      err && err.message ? err.message : String(err),
    )
    return true
  }
}

function isInlineImageWithoutAttachment(block) {
  if (!block || typeof block !== 'object') return false
  if (block.attachment && typeof block.attachment === 'object') return false
  return Boolean(block.data || block.source || block.url || block.base64)
}

export function findMissingImageTargets(session, attachments, { sourceEventSeqs = null, existsCheck = null } = {}) {
  if (!session || !attachments) return []
  const seqs = Array.isArray(sourceEventSeqs)
    ? sourceEventSeqs
    : Array.isArray(session.surface && session.surface.nodes)
      ? session.surface.nodes
      : []
  if (seqs.length === 0) return []

  const checkExists = typeof existsCheck === 'function' ? existsCheck : (ref) => defaultAttachmentExists(attachments, ref)
  const targets = []
  const seenSeqs = new Set()

  for (const seq of seqs) {
    if (typeof seq !== 'number' || !Number.isSafeInteger(seq) || seq < 0 || seenSeqs.has(seq)) continue
    seenSeqs.add(seq)
    const event = typeof session.eventAt === 'function' ? session.eventAt(seq) : null
    if (!event || (event.type !== 'user/message' && event.type !== 'tool/result')) continue
    let message = null
    try {
      message =
        typeof session.deriveEventMessage === 'function'
          ? session.deriveEventMessage(event)
          : event.type === 'user/message'
            ? event.data
            : event.data && event.data.message
    } catch {
      continue
    }
    if (!message || !Array.isArray(message.content)) continue

    const imageIndexes = []
    let imageIndex = 0
    for (const block of message.content) {
      if (block && block.type === 'image') {
        if (block.offloaded !== true && !isInlineImageWithoutAttachment(block) && !checkExists(block.attachment)) {
          imageIndexes.push(imageIndex)
        }
        imageIndex += 1
      }
    }
    if (imageIndexes.length > 0) {
      targets.push({ seq, imageIndexes })
    }
  }
  return targets
}

export function offloadMissingSessionImages(
  session,
  attachments,
  { sourceEventSeqs = null, existsCheck = null, reason = 'pre-request' } = {},
) {
  if (!session || typeof session.append !== 'function') return 0
  const targets = findMissingImageTargets(session, attachments, { sourceEventSeqs, existsCheck })
  if (targets.length === 0) return 0
  const count = targets.reduce((acc, item) => acc + item.imageIndexes.length, 0)
  session.append('image/offload', { targets })
  console.warn(
    `[dsh-web-attachment-guard] 已自动跳过 ${count} 个磁盘缺失图片附件以防会话阻断 (session=${session.id || 'unknown'}, reason=${reason})`,
  )
  return count
}

export function apply(ctx) {
  if (!ctx || typeof ctx.on !== 'function') return

  const resolveAttachments = () => {
    const direct = ctx.attachments
    if (direct && typeof direct.imageHostPath === 'function') return direct
    const fromGet = typeof ctx.get === 'function' ? ctx.get('attachments') : null
    if (fromGet && typeof fromGet.imageHostPath === 'function') return fromGet
    return null
  }

  const inFlightSessions = new WeakSet()
  const safeOffload = (session, opts) => {
    if (!session || inFlightSessions.has(session)) return 0
    const att = resolveAttachments()
    if (!att) return 0
    inFlightSessions.add(session)
    try {
      return offloadMissingSessionImages(session, att, opts)
    } catch (error) {
      console.warn(
        `[dsh-web-attachment-guard] 跳过缺失图片附件失败 (${opts && opts.reason ? opts.reason : 'unknown'}):`,
        error && error.message ? error.message : String(error),
      )
      return 0
    } finally {
      inFlightSessions.delete(session)
    }
  }

  const disposers = []

  // 1. 请求前预检（覆盖全部历史 surface 节点，在 llm.stream() 读盘前就地剥离缺失图片，零报错中断）
  const offRequest = ctx.on(
    'agent/request',
    (payload, next) => {
      if (payload && !payload.signal?.aborted && payload.agent && payload.agent.session) {
        safeOffload(payload.agent.session, { reason: 'pre-request' })
      }
      return typeof next === 'function' ? next() : undefined
    },
    { prepend: true },
  )
  if (typeof offRequest === 'function') disposers.push(offRequest)

  // 2. 新消息/工具结果落盘即时校验（覆盖本轮刚通过 deferContext/read_image 写入但文件异常丢失的场景）
  const offSessionEvent = ctx.on('session/event', (session, event) => {
    if (!session || !event || (event.type !== 'user/message' && event.type !== 'tool/result')) return
    const nodes = session.surface && session.surface.nodes
    if (!Array.isArray(nodes) || !nodes.includes(event.seq)) return
    safeOffload(session, { sourceEventSeqs: [event.seq], reason: 'session-event' })
  })
  if (typeof offSessionEvent === 'function') disposers.push(offSessionEvent)

  // 3. 请求错误兜底重试（若底层 provider 以 finish.failure 上报 ATTACHMENT_NOT_FOUND/CORRUPT）
  const offRequestError = ctx.on('agent/request-error', (payload, next) => {
    if (
      payload &&
      !payload.signal?.aborted &&
      payload.agent &&
      payload.agent.session &&
      isMissingAttachmentFailure(payload.failure)
    ) {
      const count = safeOffload(payload.agent.session, { reason: 'request-error' })
      if (count > 0) return Promise.resolve({ kind: 'retry' })
    }
    return typeof next === 'function' ? next() : undefined
  })
  if (typeof offRequestError === 'function') disposers.push(offRequestError)

  // 4. 上下文压缩摘要错误兜底
  const offSummaryError = ctx.on('compaction/summary-error', (payload, next) => {
    if (
      payload &&
      !payload.signal?.aborted &&
      payload.session &&
      isMissingAttachmentFailure(payload.error)
    ) {
      const count = safeOffload(payload.session, {
        sourceEventSeqs: payload.sourceEventSeqs || null,
        reason: 'compaction-summary-error',
      })
      if (count > 0) return true
    }
    return typeof next === 'function' ? next() : undefined
  })
  if (typeof offSummaryError === 'function') disposers.push(offSummaryError)

  if (typeof ctx.effect === 'function' && disposers.length > 0) {
    ctx.effect(
      () => () => {
        for (const dispose of disposers) {
          try {
            dispose()
          } catch {}
        }
      },
      'dsh-web-attachment-guard: missing image offload self-healing',
    )
  }
}
