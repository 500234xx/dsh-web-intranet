/**
 * 开源 Univer Sheets 1.6.3（Apache-2.0）+ Yjs CRDT 实时多人协同电子表格客户端。
 * 零 @univerjs-pro/*、零商业授权锁、零水印、100% 离线打包、Chrome 88 兼容。
 */
import {
  ICommandService,
  IPermissionService,
  IUniverInstanceService,
  LocaleType,
  UniverInstanceType,
  createUniver,
  mergeLocales,
} from '@univerjs/presets'
import {
  SetRangeValuesMutation,
  UniverSheetsCorePreset,
  WorkbookEditablePermission,
  WorksheetEditPermission,
} from '@univerjs/preset-sheets-core'
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN'
import { UniverSheetsFilterPreset } from '@univerjs/preset-sheets-filter'
import UniverPresetSheetsFilterZhCN from '@univerjs/preset-sheets-filter/locales/zh-CN'
import '@univerjs/preset-sheets-core/lib/index.css'
import '@univerjs/preset-sheets-filter/lib/index.css'
import * as Y from 'yjs'
import { extractWorkbookFromYDoc, indexToColLetters } from '../../shared/doc-schema.mjs'
import { b64ToU8, createCollabShell, u8ToB64 } from './common.mjs'

const READ_ONLY_SHEET_BLOCKED = [
  'sheet.command.set-range-values',
  'sheet.command.clear-selection',
  'sheet.command.insert-',
  'sheet.command.remove-',
  'sheet.command.delete-',
  'sheet.command.add-worksheet-merge',
  'sheet.command.remove-worksheet-merge',
  'sheet.command.set-style',
  'sheet.command.set-border',
  'sheet.command.set-worksheet-',
  'sheet.command.move-',
  'sheet.command.paste',
  'sheet.command.cut',
  'sheet.command.sort-',
  'sheet.command.set-sheet-filter',
]

const STRUCTURAL_MUTATION_IDS = new Set([
  'sheet.mutation.add-worksheet-merge',
  'sheet.mutation.remove-worksheet-merge',
  'sheet.mutation.set-worksheet-col-width',
  'sheet.mutation.set-worksheet-row-height',
  'sheet.mutation.insert-row',
  'sheet.mutation.remove-rows',
  'sheet.mutation.insert-col',
  'sheet.mutation.remove-col',
  'sheet.mutation.insert-sheet',
  'sheet.mutation.remove-sheet',
  'sheet.mutation.set-worksheet-name',
  'sheet.mutation.set-worksheet-order',
  'sheet.mutation.set-col-hidden',
  'sheet.mutation.set-col-visible',
  'sheet.mutation.set-row-hidden',
  'sheet.mutation.set-row-visible',
  'sheet.mutation.move-rows',
  'sheet.mutation.move-columns',
  'sheet.mutation.move-range',
  'sheet.mutation.remove-filter',
  'sheet.mutation.re-calc-filter',
  'sheet.mutation.reorder-range',
  'sheet.mutation.set-frozen',
  'sheet.mutation.set-tab-color',
  'sheet.mutation.set-row-data',
  'sheet.mutation.set-col-data',
])

const shell = createCollabShell({ locale: LocaleType.ZH_CN })

let univer = null
let univerAPI = null
let cmdSvc = null
let permSvc = null
let instSvc = null
let unitId = shell.state.boot.unitId || `wb_${shell.state.boot.collabId || 'room'}`
let ydoc = new Y.Doc()
let applyingRemoteDepth = 0

function isMutatingSheetCommand(id) {
  const s = String(id || '')
  return READ_ONLY_SHEET_BLOCKED.some((p) => s.startsWith(p))
}

function applyReadOnlyPermissions() {
  if (!permSvc || !instSvc || !unitId) return
  const editable = shell.canEdit()
  try {
    const wbPerm = new WorkbookEditablePermission(unitId)
    if (!permSvc.getPermissionPoint(wbPerm.id)) permSvc.addPermissionPoint(wbPerm)
    permSvc.updatePermissionPoint(wbPerm.id, editable)

    const wb = instSvc.getUnit(unitId, UniverInstanceType.UNIVER_SHEET)
    if (wb && typeof wb.getSheets === 'function') {
      for (const sh of wb.getSheets()) {
        const sid = sh.getSheetId()
        const wsPerm = new WorksheetEditPermission(unitId, sid)
        if (!permSvc.getPermissionPoint(wsPerm.id)) permSvc.addPermissionPoint(wsPerm)
        permSvc.updatePermissionPoint(wsPerm.id, editable)
      }
    }
  } catch {}
}

function bindYDocUpdateSender() {
  ydoc.on('update', (update, origin) => {
    if (origin === 'remote' || applyingRemoteDepth > 0) return
    if (!shell.canEdit()) return
    shell.postParent('collab-dirty', { dirty: true })
    shell.sendJson({
      type: 'yjs_update',
      update_b64: u8ToB64(update),
    })
  })
}

function syncStylesAndResourcesToYDoc(wbSnap) {
  const stylesMap = ydoc.getMap('styles')
  const curStyles = (wbSnap && wbSnap.styles) || {}
  for (const [sk, sv] of Object.entries(curStyles)) {
    if (!sv || typeof sv !== 'object') continue
    const enc = JSON.stringify(sv)
    if (stylesMap.get(sk) !== enc) stylesMap.set(sk, enc)
  }
  const resMap = ydoc.getMap('resources')
  for (const res of Array.isArray(wbSnap && wbSnap.resources) ? wbSnap.resources : []) {
    if (!res || !res.name) continue
    const val = String(res.data || '')
    if (resMap.get(res.name) !== val) resMap.set(res.name, val)
  }
}

function syncSingleRangeMutationToYDoc(params) {
  const wb = instSvc && instSvc.getUnit(unitId, UniverInstanceType.UNIVER_SHEET)
  if (!wb) return
  const wbSnap = wb.save()
  const subUnitId = String(params.subUnitId || '')
  const cellValue = params.cellValue
  if (!subUnitId || !cellValue || typeof cellValue !== 'object') return

  const sheetsMap = ydoc.getMap('sheets')
  const sm = sheetsMap.get(subUnitId)
  if (!sm) {
    syncFullWorkbookToYDoc(wbSnap)
    return
  }
  const cells = sm.get('cells')
  if (!cells) {
    syncFullWorkbookToYDoc(wbSnap)
    return
  }

  const sheetSnap = wbSnap.sheets && wbSnap.sheets[subUnitId]
  const liveCellData = (sheetSnap && sheetSnap.cellData) || {}

  ydoc.transact(() => {
    syncStylesAndResourcesToYDoc(wbSnap)
    for (const [rk, rowObj] of Object.entries(cellValue)) {
      if (!rowObj || typeof rowObj !== 'object') continue
      for (const ck of Object.keys(rowObj)) {
        const liveCell = liveCellData[rk] && liveCellData[rk][ck]
        const key = `${rk}:${ck}`
        if (
          !liveCell ||
          (liveCell.f === undefined &&
            (liveCell.v === undefined || liveCell.v === null || liveCell.v === '') &&
            liveCell.s === undefined &&
            liveCell.p === undefined)
        ) {
          if (cells.has(key)) cells.delete(key)
        } else {
          const enc = JSON.stringify(liveCell)
          if (cells.get(key) !== enc) cells.set(key, enc)
        }
      }
    }
  }, 'local')
}

function syncFullWorkbookToYDoc(wbSnap) {
  if (!wbSnap || !wbSnap.sheets) return
  ydoc.transact(() => {
    syncStylesAndResourcesToYDoc(wbSnap)
    const sheetOrder = ydoc.getArray('sheetOrder')
    const sheetsMap = ydoc.getMap('sheets')
    const nextOrder = Array.isArray(wbSnap.sheetOrder) ? wbSnap.sheetOrder : Object.keys(wbSnap.sheets)
    const prevOrder = sheetOrder.toArray()
    if (JSON.stringify(prevOrder) !== JSON.stringify(nextOrder)) {
      if (sheetOrder.length > 0) sheetOrder.delete(0, sheetOrder.length)
      if (nextOrder.length > 0) sheetOrder.push(nextOrder)
    }
    const nextSet = new Set(nextOrder)
    for (const oldSid of Array.from(sheetsMap.keys())) {
      if (!nextSet.has(oldSid)) sheetsMap.delete(oldSid)
    }
    for (const sid of nextOrder) {
      const sh = wbSnap.sheets[sid]
      if (!sh) continue
      let sm = sheetsMap.get(sid)
      if (!sm) {
        sm = new Y.Map()
        sm.set('cells', new Y.Map())
        sheetsMap.set(sid, sm)
      }
      if (sm.get('name') !== String(sh.name || sid)) sm.set('name', String(sh.name || sid))
      const rc = Math.max(20, Number(sh.rowCount || 100))
      const cc = Math.max(8, Number(sh.columnCount || 26))
      if (sm.get('rowCount') !== rc) sm.set('rowCount', rc)
      if (sm.get('columnCount') !== cc) sm.set('columnCount', cc)
      const mergesJson = JSON.stringify(Array.isArray(sh.mergeData) ? sh.mergeData : [])
      if (sm.get('mergeData') !== mergesJson) sm.set('mergeData', mergesJson)
      const colJson = JSON.stringify(sh.columnData || {})
      if (sm.get('columnData') !== colJson) sm.set('columnData', colJson)
      const rowJson = JSON.stringify(sh.rowData || {})
      if (sm.get('rowData') !== rowJson) sm.set('rowData', rowJson)
      if (sh.freeze) {
        const freezeJson = JSON.stringify(sh.freeze)
        if (sm.get('freeze') !== freezeJson) sm.set('freeze', freezeJson)
      } else if (sm.has('freeze')) {
        sm.delete('freeze')
      }
      if (sh.tabColor) {
        if (sm.get('tabColor') !== String(sh.tabColor)) sm.set('tabColor', String(sh.tabColor))
      } else if (sm.has('tabColor')) {
        sm.delete('tabColor')
      }
      if (sh.hidden !== undefined) {
        if (sm.get('hidden') !== Number(sh.hidden)) sm.set('hidden', Number(sh.hidden))
      } else if (sm.has('hidden')) {
        sm.delete('hidden')
      }

      const cells = sm.get('cells')
      const liveCd = sh.cellData || {}
      const seenKeys = new Set()
      for (const [rk, rowObj] of Object.entries(liveCd)) {
        if (!rowObj || typeof rowObj !== 'object') continue
        for (const [ck, cell] of Object.entries(rowObj)) {
          if (!cell || typeof cell !== 'object') continue
          const hasData =
            cell.f !== undefined ||
            (cell.v !== undefined && cell.v !== null && cell.v !== '') ||
            cell.s !== undefined ||
            cell.p !== undefined
          if (!hasData) continue
          const key = `${rk}:${ck}`
          seenKeys.add(key)
          const enc = JSON.stringify(cell)
          if (cells.get(key) !== enc) cells.set(key, enc)
        }
      }
      for (const existingKey of Array.from(cells.keys())) {
        if (!seenKeys.has(existingKey)) cells.delete(existingKey)
      }
    }
  }, 'local')
}

function mountOrReloadWorkbook(wbSnap) {
  const safeSnap = wbSnap && wbSnap.sheets ? { ...wbSnap, id: unitId } : null
  if (!safeSnap) return

  if (!univer) {
    const created = createUniver({
      locale: LocaleType.ZH_CN,
      locales: {
        [LocaleType.ZH_CN]: mergeLocales(UniverPresetSheetsCoreZhCN, UniverPresetSheetsFilterZhCN),
      },
      presets: [
        UniverSheetsCorePreset({ container: 'univer-root' }),
        UniverSheetsFilterPreset(),
      ],
    })
    univer = created.univer
    univerAPI = created.univerAPI
    const injector = univer.__getInjector()
    cmdSvc = injector.get(ICommandService)
    permSvc = injector.get(IPermissionService)
    instSvc = injector.get(IUniverInstanceService)

    if (typeof cmdSvc.beforeCommandExecuted === 'function') {
      cmdSvc.beforeCommandExecuted((cmd, opts) => {
        if (opts && opts.fromCollab) return
        if (!shell.canEdit() && isMutatingSheetCommand(cmd.id)) {
          throw new Error('电子表格当前处于只读模式')
        }
      })
    }

    cmdSvc.onCommandExecuted((cmd, opts) => {
      if (
        applyingRemoteDepth > 0 ||
        (opts && (opts.fromCollab || opts.applyFormulaCalculationResult))
      ) {
        return
      }

      if (cmd.id === SetRangeValuesMutation.id) {
        const params = cmd.params || {}
        if (params.unitId && params.unitId !== unitId) return
        if (!shell.canEdit()) return
        syncSingleRangeMutationToYDoc(params)
        return
      }

      if (STRUCTURAL_MUTATION_IDS.has(cmd.id) || String(cmd.id || '').includes('-filter')) {
        const params = cmd.params || {}
        if (params.unitId && params.unitId !== unitId) return
        if (!shell.canEdit()) return
        const wb = instSvc.getUnit(unitId, UniverInstanceType.UNIVER_SHEET)
        if (wb) syncFullWorkbookToYDoc(wb.save())
        return
      }

      if (cmd.id === 'sheet.operation.set-selections') {
        const params = cmd.params || {}
        const sels = params.selections || []
        const first = Array.isArray(sels) ? sels[0] : null
        const rng = first && first.range
        if (rng && Number.isFinite(rng.startRow) && Number.isFinite(rng.startColumn)) {
          shell.scheduleCursor({
            kind: 'sheet',
            sheetId: String(params.subUnitId || ''),
            row: Number(rng.startRow),
            col: Number(rng.startColumn),
            endRow: Number(rng.endRow ?? rng.startRow),
            endCol: Number(rng.endColumn ?? rng.startColumn),
          })
        }
      }
    })

    applyingRemoteDepth += 1
    try {
      univer.createUnit(UniverInstanceType.UNIVER_SHEET, safeSnap)
    } finally {
      applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
    }
    applyReadOnlyPermissions()
    window.__DSH_UNIVER_COLLAB__ = {
      docType: 'xlsx',
      unitId,
      getSnapshot: () => instSvc.getUnit(unitId, UniverInstanceType.UNIVER_SHEET)?.save() || null,
      setCell: (sheetName, a1, val) => {
        const wb = univerAPI.getActiveWorkbook()
        const sh = sheetName ? wb.getSheetByName(sheetName) : wb.getActiveSheet()
        return sh.getRange(a1).setValue(val)
      },
      getCellValue: (sheetName, a1) => {
        const wb = univerAPI.getActiveWorkbook()
        const sh = sheetName ? wb.getSheetByName(sheetName) : wb.getActiveSheet()
        return sh.getRange(a1).getValue()
      },
      canEdit: () => shell.canEdit(),
    }
    return
  }

  applyingRemoteDepth += 1
  try {
    if (instSvc.getUnit(unitId, UniverInstanceType.UNIVER_SHEET)) {
      instSvc.disposeUnit(unitId)
    }
    univer.createUnit(UniverInstanceType.UNIVER_SHEET, safeSnap)
  } finally {
    applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
  }
  applyReadOnlyPermissions()
}

function applyRemoteYDocDiffToUniver() {
  if (!instSvc || !cmdSvc) return
  const wb = instSvc.getUnit(unitId, UniverInstanceType.UNIVER_SHEET)
  const targetWb = extractWorkbookFromYDoc(ydoc, unitId, shell.state.boot.title)
  if (!wb) {
    mountOrReloadWorkbook(targetWb)
    return
  }
  const curWb = wb.save()

  // 若工作表顺序、名称、合并、列宽、行高或筛选结构变化，刷新整个工作簿以保持 100% 一致
  const structSig = (w) =>
    JSON.stringify({
      order: w.sheetOrder || [],
      meta: (w.sheetOrder || []).map((sid) => {
        const sh = (w.sheets && w.sheets[sid]) || {}
        return {
          id: sid,
          name: sh.name,
          rc: sh.rowCount,
          cc: sh.columnCount,
          merges: sh.mergeData || [],
          cols: sh.columnData || {},
          rows: sh.rowData || {},
          freeze: sh.freeze || null,
          tabColor: sh.tabColor || '',
          hidden: sh.hidden || 0,
        }
      }),
      resources: w.resources || [],
    })

  if (structSig(curWb) !== structSig(targetWb)) {
    mountOrReloadWorkbook(targetWb)
    return
  }

  // 仅单元格内容或样式变化：先按原 styleId 注入远端自定义样式，再增量落盘并允许触发公式引擎重算（不传 onlyLocal:true）
  let needsFullReload = false
  applyingRemoteDepth += 1
  try {
    const stylesObj = wb.getStyles && wb.getStyles()
    if (stylesObj && targetWb.styles) {
      for (const [sk, sv] of Object.entries(targetWb.styles)) {
        if (!sv || stylesObj.get(sk)) continue
        if (typeof stylesObj.addCustomStyle === 'function') {
          stylesObj.addCustomStyle(sk, sv)
        } else {
          needsFullReload = true
          break
        }
      }
    }
    if (!needsFullReload) {
      for (const sid of targetWb.sheetOrder || []) {
        const nextCd = (targetWb.sheets[sid] && targetWb.sheets[sid].cellData) || {}
        const prevCd = (curWb.sheets[sid] && curWb.sheets[sid].cellData) || {}
        const diffMatrix = {}
        let hasDiff = false

        const allRows = new Set([...Object.keys(nextCd), ...Object.keys(prevCd)])
        for (const rk of allRows) {
          const nr = nextCd[rk] || {}
          const pr = prevCd[rk] || {}
          const allCols = new Set([...Object.keys(nr), ...Object.keys(pr)])
          for (const ck of allCols) {
            const nc = nr[ck] || null
            const pc = pr[ck] || null
            if (JSON.stringify(nc) !== JSON.stringify(pc)) {
              if (!diffMatrix[rk]) diffMatrix[rk] = {}
              diffMatrix[rk][ck] = nc === null ? { v: null, f: null, s: null, p: null } : nc
              hasDiff = true
            }
          }
        }

        if (hasDiff) {
          cmdSvc.syncExecuteCommand(
            SetRangeValuesMutation.id,
            {
              unitId,
              subUnitId: sid,
              cellValue: diffMatrix,
            },
            { fromCollab: true },
          )
        }
      }
    }
  } finally {
    applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
  }
  if (needsFullReload) {
    mountOrReloadWorkbook(targetWb)
  }
}

function renderRemoteCursors(users, selfInfo) {
  shell.cursorOverlay.innerHTML = ''
  shell.remoteDock.innerHTML = ''

  const remotes = (users || []).filter((u) => u && u.clientId && u.clientId !== selfInfo.clientId)
  if (remotes.length === 0) return

  for (const ru of remotes) {
    if (!ru.cursor || ru.cursor.kind !== 'sheet') continue
    const color = ru.color || '#00695c'
    const name = ru.realName || ru.username || '协作者'
    const cellRef = `${indexToColLetters(ru.cursor.col)}${Number(ru.cursor.row) + 1}`

    const pill = document.createElement('div')
    pill.className = 'collab-remote-dock__pill'
    const dot = document.createElement('span')
    dot.className = 'presence-dot'
    dot.style.background = color
    const txt = document.createElement('span')
    txt.textContent = `${name} · 单元格 ${cellRef}`
    pill.append(dot, txt)
    shell.remoteDock.appendChild(pill)
  }
}

shell.connectWs({
  onInit(msg) {
    if (msg.unit_id) unitId = msg.unit_id
    applyingRemoteDepth += 1
    try {
      ydoc?.destroy?.()
      ydoc = new Y.Doc()
      bindYDocUpdateSender()
      if (msg.yjs_state_b64) {
        Y.applyUpdate(ydoc, b64ToU8(msg.yjs_state_b64), 'remote')
      }
    } finally {
      applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
    }
    const wbSnap = extractWorkbookFromYDoc(ydoc, unitId, shell.state.boot.title)
    mountOrReloadWorkbook(wbSnap)
  },
  onRoomControl() {
    applyReadOnlyPermissions()
  },
  onRevoked() {
    applyReadOnlyPermissions()
  },
  onRenderCursors: renderRemoteCursors,
  onMessage(msg) {
    if (msg.type === 'yjs_update') {
      shell.state.rev = Number(msg.rev || shell.state.rev)
      if (msg.update_b64) {
        applyingRemoteDepth += 1
        try {
          Y.applyUpdate(ydoc, b64ToU8(msg.update_b64), 'remote')
        } finally {
          applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
        }
        applyRemoteYDocDiffToUniver()
      }
      shell.renderPresence(renderRemoteCursors)
      return
    }
    if (msg.type === 'room_reset') {
      shell.state.rev = Number(msg.rev || shell.state.rev)
      applyingRemoteDepth += 1
      try {
        ydoc?.destroy?.()
        ydoc = new Y.Doc()
        bindYDocUpdateSender()
        if (msg.yjs_state_b64) {
          Y.applyUpdate(ydoc, b64ToU8(msg.yjs_state_b64), 'remote')
        }
      } finally {
        applyingRemoteDepth = Math.max(0, applyingRemoteDepth - 1)
      }
      mountOrReloadWorkbook(extractWorkbookFromYDoc(ydoc, unitId, shell.state.boot.title))
      shell.renderPresence(renderRemoteCursors)
    }
  },
})
