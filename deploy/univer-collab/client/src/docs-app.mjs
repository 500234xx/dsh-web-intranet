/**
 * 开源 Univer Docs 1.6.3（Apache-2.0）+ JSONX.transform 字符级实时多人协同客户端。
 * 零 @univerjs-pro/*、零商业授权锁、零水印、100% 离线打包、Chrome 88 兼容。
 */
import {
  ICommandService,
  IPermissionService,
  IUniverInstanceService,
  JSONX,
  LocaleType,
  UniverInstanceType,
  createUniver,
  mergeLocales,
} from '@univerjs/presets'
import {
  RichTextEditingMutation,
  UniverDocsCorePreset,
  setDocumentPermissionValue,
} from '@univerjs/preset-docs-core'
import UniverPresetDocsCoreZhCN from '@univerjs/preset-docs-core/locales/zh-CN'
import '@univerjs/preset-docs-core/lib/index.css'
import { createCollabShell } from './common.mjs'

const UNIT_ACTION_EDIT = 1
const READ_ONLY_BLOCKED_PREFIXES = [
  'doc.command.insert',
  'doc.command.delete',
  'doc.command.replace',
  'doc.command.break',
  'doc.command.enter',
  'doc.command.tab',
  'doc.command.ime-input',
  'doc.command.paste',
  'doc.command.cut',
  'doc.command.set-inline-format',
  'doc.command.reset-inline-format',
  'doc.command.align-',
  'doc.command.bullet-list',
  'doc.command.order-list',
  'doc.command.check-list',
  'doc.command.change-list',
  'doc.command.h1-heading',
  'doc.command.h2-heading',
  'doc.command.h3-heading',
  'doc.command.h4-heading',
  'doc.command.h5-heading',
  'doc.command.title',
  'doc.command.subtitle-heading',
  'doc.command.normal-text-heading',
  'doc.command.set-paragraph-',
  'doc.command.create-table',
  'doc.command.table-',
  'doc.command.update-',
  'doc.command.merge-',
  'doc.command.move-block',
  'doc.command.horizontal-line',
  'doc.command.remove-',
]

const shell = createCollabShell({ locale: LocaleType.ZH_CN })

let univer = null
let cmdSvc = null
let permSvc = null
let instSvc = null
let unitId = shell.state.boot.unitId || `doc_${shell.state.boot.collabId || 'room'}`
let applyingRemoteDepth = 0
let opSeq = 0

// Jupiter OT 客户端状态机：最多 1 条在途操作（inflightOp）+ 本地缓冲合并队列（pendingOp）
let inflightOp = null // { opId, baseRev, actions, segmentId }
let pendingOp = null // { actions, segmentId }

function isMutatingDocCommand(id) {
  const s = String(id || '')
  return READ_ONLY_BLOCKED_PREFIXES.some((p) => s.startsWith(p))
}

function applyReadOnlyPermission() {
  if (!permSvc || !unitId) return
  try {
    setDocumentPermissionValue(permSvc, unitId, unitId, UNIT_ACTION_EDIT, shell.canEdit())
  } catch {}
}

function sendNextOpIfReady() {
  if (inflightOp || !pendingOp || !shell.canEdit()) return
  opSeq += 1
  const opId = `${shell.state.selfInfo.clientId || 'c'}_${opSeq}`
  inflightOp = {
    opId,
    baseRev: shell.state.rev,
    actions: pendingOp.actions,
    segmentId: pendingOp.segmentId || '',
  }
  pendingOp = null
  shell.postParent('collab-dirty', { dirty: true })
  const sent = shell.sendJson({
    type: 'doc_op',
    op_id: inflightOp.opId,
    base_rev: inflightOp.baseRev,
    segment_id: inflightOp.segmentId,
    actions: inflightOp.actions,
  })
  if (!sent) {
    // 连接暂断：保留在 pendingOp 等重连后同步
    pendingOp = { actions: inflightOp.actions, segmentId: inflightOp.segmentId }
    inflightOp = null
  }
}

function enqueueLocalDocOp(actions, segmentId = '') {
  if (!actions || !shell.canEdit()) return
  if (pendingOp && pendingOp.segmentId === segmentId) {
    try {
      pendingOp.actions = JSONX.compose(pendingOp.actions, actions)
    } catch {
      // 无法直接合并时发整份快照兜底
      sendFullSnapshotFallback()
      return
    }
  } else if (pendingOp) {
    sendFullSnapshotFallback()
    return
  } else {
    pendingOp = { actions, segmentId }
  }
  sendNextOpIfReady()
}

function sendFullSnapshotFallback() {
  if (!instSvc || !shell.canEdit()) return
  const model = instSvc.getUnit(unitId, UniverInstanceType.UNIVER_DOC)
  if (!model) return
  const snap = model.getSnapshot()
  inflightOp = null
  pendingOp = null
  opSeq += 1
  shell.postParent('collab-dirty', { dirty: true })
  shell.sendJson({
    type: 'doc_snapshot_sync',
    op_id: `snap_${opSeq}`,
    base_rev: shell.state.rev,
    doc_snapshot: snap,
  })
}

function requestDocResync() {
  inflightOp = null
  pendingOp = null
  shell.sendJson({ type: 'doc_resync_request' })
}

function applyRemoteDocOp(msg) {
  if (!cmdSvc || !msg.actions) return true
  let remoteActions = msg.actions
  const seg = String(msg.segment_id || '')

  // 与本地在途/排队操作执行双侧 OT 变换，保障最终一致且不丢本地键入
  try {
    if (inflightOp && inflightOp.segmentId === seg) {
      const nextRemote = JSONX.transform(remoteActions, inflightOp.actions, 'left')
      const nextInflight = JSONX.transform(inflightOp.actions, remoteActions, 'right')
      remoteActions = nextRemote
      inflightOp = { ...inflightOp, actions: nextInflight }
    }
    if (pendingOp && pendingOp.segmentId === seg) {
      const nextRemote = JSONX.transform(remoteActions, pendingOp.actions, 'left')
      const nextPending = JSONX.transform(pendingOp.actions, remoteActions, 'right')
      remoteActions = nextRemote
      pendingOp = { ...pendingOp, actions: nextPending }
    }
  } catch (err) {
    // 极端并发冲突兜底：主动向服务端请求权威快照重同步
    console.warn('[univer-collab/docs] OT transform failed, requesting resync:', err)
    requestDocResync()
    return false
  }

  if (!remoteActions || (typeof JSONX.isNoop === 'function' && JSONX.isNoop(remoteActions))) {
    return true
  }

  applyingRemoteDepth += 1
  try {
    cmdSvc.syncExecuteCommand(
      RichTextEditingMutation.id,
      {
        unitId,
        actions: remoteActions,
        segmentId: seg,
        isSync: true,
        noHistory: true,
      },
      { fromCollab: true, onlyLocal: true },
    )
    return true
  } catch (err) {
    console.warn('[univer-collab/docs] remote mutation replay failed, requesting resync:', err)
    requestDocResync()
    return false
  } finally {
    applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
  }
}

function mountOrReloadDoc(docSnapshot) {
  const safeSnap = docSnapshot && docSnapshot.body ? { ...docSnapshot, id: unitId } : null
  if (!safeSnap) return

  if (!univer) {
    const created = createUniver({
      locale: LocaleType.ZH_CN,
      locales: {
        [LocaleType.ZH_CN]: mergeLocales(UniverPresetDocsCoreZhCN),
      },
      presets: [
        UniverDocsCorePreset({
          container: 'univer-root',
          header: true,
          toolbar: true,
          footer: true,
        }),
      ],
    })
    univer = created.univer
    const injector = univer.__getInjector()
    cmdSvc = injector.get(ICommandService)
    permSvc = injector.get(IPermissionService)
    instSvc = injector.get(IUniverInstanceService)

    if (typeof cmdSvc.beforeCommandExecuted === 'function') {
      cmdSvc.beforeCommandExecuted((cmd, opts) => {
        if (opts && opts.fromCollab) return
        if (!shell.canEdit() && isMutatingDocCommand(cmd.id)) {
          throw new Error('文档当前处于只读模式')
        }
      })
    }

    cmdSvc.onCommandExecuted((cmd, opts) => {
      if (applyingRemoteDepth > 0 || (opts && opts.fromCollab)) return

      if (cmd.id === RichTextEditingMutation.id) {
        const params = cmd.params || {}
        if (params.unitId && params.unitId !== unitId) return
        if (!shell.canEdit()) return
        if (params.actions) {
          enqueueLocalDocOp(params.actions, String(params.segmentId || ''))
        }
        return
      }

      if (cmd.id === 'doc.operation.set-selections' || cmd.id === 'doc.operation.move-cursor') {
        const params = cmd.params || {}
        const ranges = params.ranges || params.textRanges || []
        const first = Array.isArray(ranges) ? ranges[0] : null
        if (first && Number.isFinite(first.startOffset)) {
          shell.scheduleCursor({
            kind: 'doc',
            offset: Number(first.startOffset),
            endOffset: Number(first.endOffset ?? first.startOffset),
          })
        }
      }
    })

    applyingRemoteDepth += 1
    try {
      univer.createUnit(UniverInstanceType.UNIVER_DOC, safeSnap)
    } finally {
      applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
    }
    applyReadOnlyPermission()
    // 暴露受控调试与自动化验收句柄（仅限同源页内访问）
    window.__DSH_UNIVER_COLLAB__ = {
      docType: 'docx',
      unitId,
      getSnapshot: () => instSvc.getUnit(unitId, UniverInstanceType.UNIVER_DOC)?.getSnapshot() || null,
      insertTextAt: (text, offset) =>
        cmdSvc.executeCommand('doc.command.insert-text', {
          unitId,
          body: { dataStream: String(text || '') },
          range: { startOffset: Number(offset), endOffset: Number(offset), collapsed: true },
          segmentId: '',
        }),
      canEdit: () => shell.canEdit(),
    }
    return
  }

  applyingRemoteDepth += 1
  try {
    inflightOp = null
    pendingOp = null
    if (instSvc.getUnit(unitId, UniverInstanceType.UNIVER_DOC)) {
      instSvc.disposeUnit(unitId)
    }
    univer.createUnit(UniverInstanceType.UNIVER_DOC, safeSnap)
  } finally {
    applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
  }
  applyReadOnlyPermission()
}

function renderRemoteCursors(users, selfInfo) {
  shell.cursorOverlay.innerHTML = ''
  shell.remoteDock.innerHTML = ''

  const remotes = (users || []).filter((u) => u && u.clientId && u.clientId !== selfInfo.clientId)
  if (remotes.length === 0) return

  for (const ru of remotes) {
    if (!ru.cursor || ru.cursor.kind !== 'doc') continue
    const color = ru.color || '#00695c'
    const name = ru.realName || ru.username || '协作者'
    const pill = document.createElement('div')
    pill.className = 'collab-remote-dock__pill'
    const dot = document.createElement('span')
    dot.className = 'presence-dot'
    dot.style.background = color
    const txt = document.createElement('span')
    txt.textContent = `${name} 正在编辑（位置 ${ru.cursor.offset}）`
    pill.append(dot, txt)
    shell.remoteDock.appendChild(pill)
  }
}

shell.connectWs({
  onInit(msg) {
    if (msg.unit_id) unitId = msg.unit_id
    inflightOp = null
    pendingOp = null
    mountOrReloadDoc(msg.doc_snapshot)
  },
  onAck(msg) {
    if (inflightOp && (!msg.op_id || msg.op_id === inflightOp.opId)) {
      inflightOp = null
      sendNextOpIfReady()
    }
  },
  onRoomControl() {
    applyReadOnlyPermission()
  },
  onRevoked() {
    applyReadOnlyPermission()
  },
  onRenderCursors: renderRemoteCursors,
  onMessage(msg) {
    if (msg.type === 'doc_op') {
      if (applyRemoteDocOp(msg)) {
        shell.state.rev = Number(msg.rev || shell.state.rev)
      }
      shell.renderPresence(renderRemoteCursors)
      return
    }
    if (msg.type === 'doc_resync' || msg.type === 'room_reset') {
      shell.state.rev = Number(msg.rev || shell.state.rev)
      if (msg.doc_snapshot) {
        mountOrReloadDoc(msg.doc_snapshot)
      }
      shell.renderPresence(renderRemoteCursors)
    }
  },
})
