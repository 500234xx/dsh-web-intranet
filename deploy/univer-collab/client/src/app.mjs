import { LocaleType } from '@univerjs/core'
import * as Y from 'yjs'

const BOOT = window.__DSH_COLLAB_BOOT__ || {}
const ROOT = document.getElementById('app')

// 校验开源 @univerjs/core 本地化常量已就绪（零商业授权、零水印）
const UNIVER_LOCALE = LocaleType ? LocaleType.ZH_CN : 'zhCN'

let ydoc = new Y.Doc()
let ws = null
let selfInfo = {
  clientId: '',
  username: BOOT.username || '',
  realName: BOOT.realName || BOOT.username || '',
  color: '#00695c',
}
let currentRole = BOOT.role || 'viewer'
let isLocked = Boolean(BOOT.locked)
let currentRev = 1
let onlineUsers = []
let activeSheetIdx = 0
let activeCell = { r: 0, c: 0 }
let isApplyingRemote = false
let bannerMsg = ''
let bannerType = 'warn'
let dirtyState = false
let reconnectTimer = null
let closedByRevoke = false

function b64ToU8(b64) {
  const bin = atob(b64)
  const arr = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i += 1) arr[i] = bin.charCodeAt(i)
  return arr
}

function u8ToB64(u8) {
  let s = ''
  const chunkSize = 0x8000
  for (let i = 0; i < u8.length; i += chunkSize) {
    s += String.fromCharCode.apply(null, u8.subarray(i, i + chunkSize))
  }
  return btoa(s)
}

function postParent(type, payload) {
  try {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage({ source: 'dsh-univer-collab', type, collabId: BOOT.collabId, ...payload }, '*')
    }
  } catch {}
}

function canEdit() {
  return !isLocked && currentRole === 'editor' && !closedByRevoke
}

function showBanner(msg, type = 'warn') {
  bannerMsg = msg || ''
  bannerType = type
  const el = document.getElementById('collab-banner')
  if (!el) return
  el.textContent = bannerMsg
  el.className = 'collab-banner' + (bannerMsg ? ' visible' : '') + (type === 'error' ? ' error' : '')
}

function colIndexToLetter(idx) {
  let n = idx + 1
  let s = ''
  while (n > 0) {
    const r = (n - 1) % 26
    s = String.fromCharCode(65 + r) + s
    n = Math.floor((n - 1) / 26)
  }
  return s
}

function applyStringDiffToYText(ytext, nextVal) {
  const prev = ytext.toString()
  if (prev === nextVal) return
  let start = 0
  while (start < prev.length && start < nextVal.length && prev[start] === nextVal[start]) {
    start += 1
  }
  let endPrev = prev.length
  let endNext = nextVal.length
  while (endPrev > start && endNext > start && prev[endPrev - 1] === nextVal[endNext - 1]) {
    endPrev -= 1
    endNext -= 1
  }
  ydoc.transact(() => {
    if (endPrev > start) ytext.delete(start, endPrev - start)
    if (endNext > start) ytext.insert(start, nextVal.slice(start, endNext))
  }, 'local')
}

function sendCursor(cursor) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'cursor', cursor }))
  }
}

function attachYDocListener() {
  ydoc.on('update', (update, origin) => {
    if (origin === 'remote' || isApplyingRemote) {
      syncDomFromYDoc()
      return
    }
    if (!canEdit()) return
    dirtyState = true
    postParent('collab-dirty', { dirty: true })
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'yjs_update', update_b64: u8ToB64(update) }))
    }
  })
}

function renderPresence() {
  const box = document.getElementById('collab-presence')
  if (box) {
    box.innerHTML = ''
    for (const u of onlineUsers) {
      const chip = document.createElement('span')
      chip.className = 'presence-chip'
      chip.setAttribute('data-user', u.username)
      const dot = document.createElement('span')
      dot.className = 'presence-dot'
      dot.style.background = u.color || '#00695c'
      const label = document.createElement('span')
      const isMe = u.clientId && u.clientId === selfInfo.clientId
      label.textContent = `${u.realName || u.username}${isMe ? '（我）' : ''}`
      chip.appendChild(dot)
      chip.appendChild(label)
      box.appendChild(chip)
    }
  }
  const revEl = document.getElementById('collab-rev')
  if (revEl) {
    revEl.textContent = `版本 v${currentRev} · ${onlineUsers.length || 1} 人在线`
  }
  const badge = document.getElementById('collab-mode-badge')
  if (badge) {
    if (isLocked) {
      badge.textContent = '已锁定只读'
      badge.className = 'collab-badge locked'
    } else if (currentRole === 'editor') {
      badge.textContent = '多人实时协同'
      badge.className = 'collab-badge'
    } else {
      badge.textContent = '仅查看'
      badge.className = 'collab-badge locked'
    }
  }
  updateRemoteCursorDecorations()
  postParent('collab-presence', {
    users: onlineUsers.map((u) => ({
      username: u.username,
      realName: u.realName,
      color: u.color,
      role: u.role,
    })),
    rev: currentRev,
    locked: isLocked,
    locale: UNIVER_LOCALE,
  })
}

function updateRemoteCursorDecorations() {
  const wraps = document.querySelectorAll('[data-cursor-key]')
  const mapByKey = new Map()
  for (const u of onlineUsers) {
    if (!u.cursor || u.clientId === selfInfo.clientId) continue
    const key = u.cursor.key
    if (!key) continue
    if (!mapByKey.has(key)) mapByKey.set(key, [])
    mapByKey.get(key).push(u)
  }
  for (const el of wraps) {
    const key = el.getAttribute('data-cursor-key')
    const remoteList = mapByKey.get(key) || []
    let tagHolder = el.querySelector(':scope > .remote-cursor-tags')
    if (remoteList.length > 0) {
      el.classList.add('has-remote-cursor')
      el.style.setProperty('--cursor-color', remoteList[0].color || '#00695c')
      if (!tagHolder) {
        tagHolder = document.createElement('div')
        tagHolder.className = 'remote-cursor-tags'
        el.appendChild(tagHolder)
      }
      tagHolder.innerHTML = ''
      for (const ru of remoteList) {
        const tag = document.createElement('span')
        tag.className = 'remote-cursor-tag'
        tag.style.background = ru.color || '#00695c'
        tag.textContent = ru.realName || ru.username
        tagHolder.appendChild(tag)
      }
    } else {
      el.classList.remove('has-remote-cursor')
      if (tagHolder) tagHolder.remove()
    }
  }
}

function autoSizeTextarea(ta) {
  if (!ta) return
  ta.style.height = 'auto'
  ta.style.height = `${Math.max(26, ta.scrollHeight)}px`
}

// ---- DOCX 协同画布渲染 ----

function addDocxBlock(type, level = 1) {
  if (!canEdit()) return
  const bid = `b_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`
  ydoc.transact(() => {
    const order = ydoc.getArray('blockOrder')
    const blocks = ydoc.getMap('blocks')
    const bm = new Y.Map()
    bm.set('type', type)
    if (type === 'heading') {
      bm.set('level', level)
      const yt = new Y.Text()
      yt.insert(0, `新标题 ${level}`)
      bm.set('text', yt)
    } else if (type === 'table') {
      const yRows = new Y.Array()
      const initRows = [
        ['序号', '事项内容', '完成情况', '备注'],
        ['1', '', '', ''],
      ]
      for (const r of initRows) {
        const yRow = new Y.Array()
        for (const c of r) {
          const yt = new Y.Text()
          yt.insert(0, c)
          yRow.push([yt])
        }
        yRows.push([yRow])
      }
      bm.set('rows', yRows)
    } else {
      const yt = new Y.Text()
      bm.set('text', yt)
    }
    blocks.set(bid, bm)
    order.push([bid])
  }, 'local')
  renderCanvas(true)
}

function addTableRow(blockId) {
  if (!canEdit()) return
  const bm = ydoc.getMap('blocks').get(blockId)
  if (!bm) return
  const yRows = bm.get('rows')
  if (!yRows) return
  const cols = yRows.length > 0 ? yRows.get(0).length : 3
  ydoc.transact(() => {
    const yRow = new Y.Array()
    for (let c = 0; c < cols; c += 1) {
      yRow.push([new Y.Text()])
    }
    yRows.push([yRow])
  }, 'local')
  renderCanvas(true)
}

function addTableCol(blockId) {
  if (!canEdit()) return
  const bm = ydoc.getMap('blocks').get(blockId)
  if (!bm) return
  const yRows = bm.get('rows')
  if (!yRows) return
  ydoc.transact(() => {
    for (let r = 0; r < yRows.length; r += 1) {
      yRows.get(r).push([new Y.Text()])
    }
  }, 'local')
  renderCanvas(true)
}

function renderDocxCanvas(canvasEl) {
  const editable = canEdit()
  let page = canvasEl.querySelector('.doc-page')
  if (!page) {
    canvasEl.innerHTML = ''
    page = document.createElement('div')
    page.className = 'doc-page'
    canvasEl.appendChild(page)
  }

  const order = ydoc.getArray('blockOrder').toArray()
  const blocks = ydoc.getMap('blocks')

  // 结构对齐：仅当块序列或表格维数变化时重建，尽量保活焦点与中文输入法组合态
  const sig = order
    .map((bid) => {
      const bm = blocks.get(bid)
      if (!bm) return `${bid}:none`
      const t = bm.get('type')
      if (t === 'table') {
        const yr = bm.get('rows')
        const rc = yr ? yr.length : 0
        const cc = yr && rc > 0 ? yr.get(0).length : 0
        return `${bid}:table:${rc}x${cc}`
      }
      return `${bid}:${t}:${bm.get('level') || 0}`
    })
    .join('|')

  if (page.getAttribute('data-struct-sig') !== sig || page.getAttribute('data-editable') !== String(editable)) {
    page.setAttribute('data-struct-sig', sig)
    page.setAttribute('data-editable', String(editable))
    page.innerHTML = ''

    for (const bid of order) {
      const bm = blocks.get(bid)
      if (!bm) continue
      const btype = String(bm.get('type') || 'paragraph')
      const wrap = document.createElement('div')
      wrap.className = 'doc-block-wrap'
      wrap.setAttribute('data-block-id', bid)

      if (btype === 'table') {
        const tblWrap = document.createElement('div')
        tblWrap.className = 'doc-table-wrap'
        const tbl = document.createElement('table')
        tbl.className = 'doc-table'
        const tbody = document.createElement('tbody')
        const yRows = bm.get('rows')
        const rowCount = yRows ? yRows.length : 0
        for (let r = 0; r < rowCount; r += 1) {
          const tr = document.createElement('tr')
          const yRow = yRows.get(r)
          for (let c = 0; c < yRow.length; c += 1) {
            const td = document.createElement('td')
            const cellKey = `${bid}:r${r}c${c}`
            td.setAttribute('data-cursor-key', cellKey)
            const ta = document.createElement('textarea')
            ta.className = 'doc-cell-input'
            ta.setAttribute('data-cell-key', cellKey)
            ta.readOnly = !editable
            ta.rows = 1
            ta.value = yRow.get(c).toString()
            let composing = false
            ta.addEventListener('compositionstart', () => {
              composing = true
            })
            ta.addEventListener('compositionend', () => {
              composing = false
              const curRow = bm.get('rows')?.get(r)
              if (curRow && curRow.get(c)) applyStringDiffToYText(curRow.get(c), ta.value)
              autoSizeTextarea(ta)
            })
            ta.addEventListener('input', () => {
              autoSizeTextarea(ta)
              if (composing) return
              const curRow = bm.get('rows')?.get(r)
              if (curRow && curRow.get(c)) applyStringDiffToYText(curRow.get(c), ta.value)
            })
            ta.addEventListener('focus', () => sendCursor({ key: cellKey, blockId: bid, row: r, col: c }))
            td.appendChild(ta)
            tr.appendChild(td)
          }
          tbody.appendChild(tr)
        }
        tbl.appendChild(tbody)
        tblWrap.appendChild(tbl)
        wrap.appendChild(tblWrap)

        if (editable) {
          const actions = document.createElement('div')
          actions.className = 'doc-table-actions'
          const addRowBtn = document.createElement('button')
          addRowBtn.type = 'button'
          addRowBtn.className = 'tb-btn'
          addRowBtn.textContent = '+ 增加行'
          addRowBtn.onclick = () => addTableRow(bid)
          const addColBtn = document.createElement('button')
          addColBtn.type = 'button'
          addColBtn.className = 'tb-btn'
          addColBtn.textContent = '+ 增加列'
          addColBtn.onclick = () => addTableCol(bid)
          actions.appendChild(addRowBtn)
          actions.appendChild(addColBtn)
          wrap.appendChild(actions)
        }
      } else {
        wrap.setAttribute('data-cursor-key', bid)
        const ta = document.createElement('textarea')
        ta.className =
          btype === 'heading'
            ? `doc-heading-input level-${Math.min(3, Math.max(1, Number(bm.get('level') || 1)))}`
            : 'doc-para-input'
        ta.setAttribute('data-text-block', bid)
        ta.readOnly = !editable
        ta.rows = 1
        ta.placeholder = btype === 'heading' ? '输入标题...' : '输入正文内容...'
        const yt = bm.get('text')
        ta.value = yt ? yt.toString() : ''
        let composing = false
        ta.addEventListener('compositionstart', () => {
          composing = true
        })
        ta.addEventListener('compositionend', () => {
          composing = false
          const curText = bm.get('text')
          if (curText) applyStringDiffToYText(curText, ta.value)
          autoSizeTextarea(ta)
        })
        ta.addEventListener('input', () => {
          autoSizeTextarea(ta)
          if (composing) return
          const curText = bm.get('text')
          if (curText) applyStringDiffToYText(curText, ta.value)
        })
        ta.addEventListener('focus', () => sendCursor({ key: bid, blockId: bid }))
        wrap.appendChild(ta)
        requestAnimationFrame(() => autoSizeTextarea(ta))
      }
      page.appendChild(wrap)
    }
  } else {
    // 增量同步文本内容（保留当前聚焦输入框的光标选区）
    for (const bid of order) {
      const bm = blocks.get(bid)
      if (!bm) continue
      const btype = String(bm.get('type') || 'paragraph')
      if (btype === 'table') {
        const yRows = bm.get('rows')
        if (!yRows) continue
        for (let r = 0; r < yRows.length; r += 1) {
          const yRow = yRows.get(r)
          for (let c = 0; c < yRow.length; c += 1) {
            const cellKey = `${bid}:r${r}c${c}`
            const ta = page.querySelector(`textarea[data-cell-key="${cellKey}"]`)
            const val = yRow.get(c).toString()
            if (ta && ta.value !== val) {
              const selStart = ta.selectionStart
              const selEnd = ta.selectionEnd
              ta.value = val
              if (document.activeElement === ta) {
                try {
                  ta.setSelectionRange(Math.min(selStart, val.length), Math.min(selEnd, val.length))
                } catch {}
              }
              autoSizeTextarea(ta)
            }
          }
        }
      } else {
        const ta = page.querySelector(`textarea[data-text-block="${bid}"]`)
        const yt = bm.get('text')
        const val = yt ? yt.toString() : ''
        if (ta && ta.value !== val) {
          const selStart = ta.selectionStart
          const selEnd = ta.selectionEnd
          ta.value = val
          if (document.activeElement === ta) {
            try {
              ta.setSelectionRange(Math.min(selStart, val.length), Math.min(selEnd, val.length))
            } catch {}
          }
          autoSizeTextarea(ta)
        }
      }
    }
  }
  updateRemoteCursorDecorations()
}

// ---- XLSX 协同电子表格画布渲染 ----

function renderXlsxCanvas(canvasEl) {
  const editable = canEdit()
  const order = ydoc.getArray('sheetOrder').toArray()
  const sheetsMap = ydoc.getMap('sheets')
  if (!order.length) return
  if (activeSheetIdx >= order.length) activeSheetIdx = 0
  const curSheetId = order[activeSheetIdx]
  const sm = sheetsMap.get(curSheetId)
  if (!sm) return
  const rowCount = Math.max(20, Number(sm.get('rowCount') || 20))
  const colCount = Math.max(8, Number(sm.get('colCount') || 8))
  const cells = sm.get('cells')

  const sig = `${curSheetId}:${rowCount}x${colCount}:${order.join(',')}:${editable}`
  let container = canvasEl.querySelector('.sheet-container')
  if (!container || container.getAttribute('data-sheet-sig') !== sig) {
    canvasEl.innerHTML = ''
    container = document.createElement('div')
    container.className = 'sheet-container'
    container.setAttribute('data-sheet-sig', sig)

    const fbar = document.createElement('div')
    fbar.className = 'sheet-formula-bar'
    const refSpan = document.createElement('span')
    refSpan.id = 'sheet-cell-ref'
    refSpan.className = 'sheet-cell-ref'
    refSpan.textContent = `${colIndexToLetter(activeCell.c)}${activeCell.r + 1}`
    const fInput = document.createElement('input')
    fInput.id = 'sheet-formula-input'
    fInput.className = 'sheet-formula-input'
    fInput.readOnly = !editable
    fInput.placeholder = '输入内容或公式（如 =SUM(B2:B10)）'
    fInput.addEventListener('change', () => {
      if (!canEdit()) return
      ydoc.transact(() => {
        cells.set(`${activeCell.r}:${activeCell.c}`, fInput.value)
      }, 'local')
      syncDomFromYDoc()
    })
    fbar.appendChild(refSpan)
    fbar.appendChild(fInput)
    container.appendChild(fbar)

    const scroll = document.createElement('div')
    scroll.className = 'sheet-grid-scroll'
    const table = document.createElement('table')
    table.className = 'sheet-grid'
    const thead = document.createElement('thead')
    const hdrTr = document.createElement('tr')
    const corner = document.createElement('th')
    corner.className = 'row-hdr'
    hdrTr.appendChild(corner)
    for (let c = 0; c < colCount; c += 1) {
      const th = document.createElement('th')
      th.textContent = colIndexToLetter(c)
      hdrTr.appendChild(th)
    }
    thead.appendChild(hdrTr)
    table.appendChild(thead)

    const tbody = document.createElement('tbody')
    for (let r = 0; r < rowCount; r += 1) {
      const tr = document.createElement('tr')
      const rth = document.createElement('th')
      rth.className = 'row-hdr'
      rth.textContent = String(r + 1)
      tr.appendChild(rth)
      for (let c = 0; c < colCount; c += 1) {
        const td = document.createElement('td')
        const cKey = `${curSheetId}:${r}:${c}`
        td.setAttribute('data-cursor-key', cKey)
        const inp = document.createElement('input')
        inp.className = 'sheet-cell-input'
        inp.setAttribute('data-sheet-cell', `${r}:${c}`)
        inp.readOnly = !editable
        const v = cells ? cells.get(`${r}:${c}`) : ''
        inp.value = v === undefined || v === null ? '' : String(v)
        inp.addEventListener('focus', () => {
          activeCell = { r, c }
          refSpan.textContent = `${colIndexToLetter(c)}${r + 1}`
          fInput.value = inp.value
          sendCursor({ key: cKey, sheetId: curSheetId, row: r, col: c })
        })
        inp.addEventListener('input', () => {
          if (!canEdit()) return
          fInput.value = inp.value
          ydoc.transact(() => {
            cells.set(`${r}:${c}`, inp.value)
          }, 'local')
        })
        td.appendChild(inp)
        tr.appendChild(td)
      }
      tbody.appendChild(tr)
    }
    table.appendChild(tbody)
    scroll.appendChild(table)
    container.appendChild(scroll)

    const tabs = document.createElement('div')
    tabs.className = 'sheet-tabs'
    order.forEach((sid, idx) => {
      const m = sheetsMap.get(sid)
      const btn = document.createElement('button')
      btn.type = 'button'
      btn.className = 'sheet-tab' + (idx === activeSheetIdx ? ' active' : '')
      btn.textContent = m ? String(m.get('name') || `Sheet${idx + 1}`) : `Sheet${idx + 1}`
      btn.onclick = () => {
        activeSheetIdx = idx
        renderCanvas(true)
      }
      tabs.appendChild(btn)
    })
    container.appendChild(tabs)
    canvasEl.appendChild(container)
  } else if (cells) {
    for (let r = 0; r < rowCount; r += 1) {
      for (let c = 0; c < colCount; c += 1) {
        const inp = container.querySelector(`input[data-sheet-cell="${r}:${c}"]`)
        const v = cells.get(`${r}:${c}`)
        const strV = v === undefined || v === null ? '' : String(v)
        if (inp && inp.value !== strV && document.activeElement !== inp) {
          inp.value = strV
        }
      }
    }
  }
  updateRemoteCursorDecorations()
}

function renderCanvas() {
  const canvasEl = document.getElementById('collab-canvas')
  if (!canvasEl) return
  if (BOOT.docType === 'xlsx') {
    renderXlsxCanvas(canvasEl)
  } else {
    renderDocxCanvas(canvasEl)
  }
}

function syncDomFromYDoc() {
  renderCanvas()
}

function renderToolbar() {
  const tb = document.getElementById('collab-toolbar')
  if (!tb) return
  const editable = canEdit()
  tb.innerHTML = ''
  if (BOOT.docType === 'xlsx') {
    const addRowBtn = document.createElement('button')
    addRowBtn.type = 'button'
    addRowBtn.className = 'tb-btn'
    addRowBtn.disabled = !editable
    addRowBtn.textContent = '+ 增加 5 行'
    addRowBtn.onclick = () => {
      const order = ydoc.getArray('sheetOrder').toArray()
      const sm = ydoc.getMap('sheets').get(order[activeSheetIdx])
      if (!sm) return
      ydoc.transact(() => sm.set('rowCount', Number(sm.get('rowCount') || 20) + 5), 'local')
      renderCanvas()
    }
    const addSheetBtn = document.createElement('button')
    addSheetBtn.type = 'button'
    addSheetBtn.className = 'tb-btn'
    addSheetBtn.disabled = !editable
    addSheetBtn.textContent = '+ 新建工作表'
    addSheetBtn.onclick = () => {
      const order = ydoc.getArray('sheetOrder')
      const sheets = ydoc.getMap('sheets')
      const idx = order.length + 1
      const sid = `sheet-${Date.now().toString(36)}`
      ydoc.transact(() => {
        const sm = new Y.Map()
        sm.set('name', `Sheet${idx}`)
        sm.set('rowCount', 20)
        sm.set('colCount', 8)
        sm.set('merges', '[]')
        sm.set('colWidths', '{}')
        sm.set('cells', new Y.Map())
        sheets.set(sid, sm)
        order.push([sid])
      }, 'local')
      activeSheetIdx = order.length - 1
      renderCanvas()
    }
    tb.appendChild(addRowBtn)
    tb.appendChild(addSheetBtn)
  } else {
    const defs = [
      ['+ 一级标题', () => addDocxBlock('heading', 1)],
      ['+ 二级标题', () => addDocxBlock('heading', 2)],
      ['+ 正文段落', () => addDocxBlock('paragraph')],
      ['+ 插入表格', () => addDocxBlock('table')],
    ]
    for (const [label, fn] of defs) {
      const btn = document.createElement('button')
      btn.type = 'button'
      btn.className = 'tb-btn'
      btn.disabled = !editable
      btn.textContent = label
      btn.onclick = fn
      tb.appendChild(btn)
    }
  }
}

function mountShell() {
  ROOT.innerHTML = `
    <div class="collab-header">
      <div class="collab-title-group">
        <span id="collab-mode-badge" class="collab-badge">连接中...</span>
        <span class="collab-title" title="${BOOT.title || ''}">${BOOT.title || '未命名协同文档'}</span>
        <span id="collab-rev" class="collab-rev">版本 v1</span>
      </div>
      <div id="collab-presence" class="collab-presence"></div>
    </div>
    <div id="collab-toolbar" class="collab-toolbar"></div>
    <div id="collab-banner" class="collab-banner"></div>
    <div id="collab-canvas" class="collab-canvas"></div>
  `
  renderToolbar()
  renderPresence()
}

function connectWs() {
  if (closedByRevoke) return
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const readOnlyQ = currentRole !== 'editor' ? '?readOnly=1' : ''
  const wsUrl = `${proto}//${window.location.host}${BOOT.wsPath}${readOnlyQ}`
  ws = new WebSocket(wsUrl)

  ws.onopen = () => {
    showBanner('')
  }

  ws.onmessage = (ev) => {
    let msg
    try {
      msg = JSON.parse(ev.data)
    } catch {
      return
    }
    if (!msg || typeof msg !== 'object') return

    if (msg.type === 'init') {
      selfInfo = msg.self || selfInfo
      currentRole = msg.role || currentRole
      isLocked = Boolean(msg.locked)
      currentRev = Number(msg.rev || 1)
      onlineUsers = Array.isArray(msg.online_users) ? msg.online_users : []
      isApplyingRemote = true
      try {
        ydoc = new Y.Doc()
        attachYDocListener()
        if (msg.yjs_state_b64) {
          Y.applyUpdate(ydoc, b64ToU8(msg.yjs_state_b64), 'remote')
        }
      } finally {
        isApplyingRemote = false
      }
      renderToolbar()
      renderCanvas()
      renderPresence()
      if (isLocked) {
        showBanner('当前协同文档已锁定为只读，无法编辑。', 'warn')
      } else if (currentRole !== 'editor') {
        showBanner('当前以只读查看模式打开，无法修改文档内容。', 'warn')
      } else {
        showBanner('')
      }
      return
    }

    if (msg.type === 'yjs_update') {
      currentRev = Number(msg.rev || currentRev)
      if (msg.update_b64) {
        isApplyingRemote = true
        try {
          Y.applyUpdate(ydoc, b64ToU8(msg.update_b64), 'remote')
        } finally {
          isApplyingRemote = false
        }
      }
      renderCanvas()
      renderPresence()
      return
    }

    if (msg.type === 'ack') {
      currentRev = Number(msg.rev || currentRev)
      dirtyState = false
      postParent('collab-dirty', { dirty: false, rev: currentRev })
      renderPresence()
      return
    }

    if (msg.type === 'presence') {
      onlineUsers = Array.isArray(msg.online_users) ? msg.online_users : []
      renderPresence()
      return
    }

    if (msg.type === 'room_control') {
      isLocked = Boolean(msg.locked)
      currentRole = msg.role || currentRole
      renderToolbar()
      renderCanvas()
      renderPresence()
      if (isLocked) {
        showBanner('该文档已被锁定为只读，您的画布已即时切换为只读态。', 'warn')
      } else if (currentRole !== 'editor') {
        showBanner('您的权限已调整为仅查看。', 'warn')
      } else {
        showBanner('')
      }
      return
    }

    if (msg.type === 'room_reset') {
      currentRev = Number(msg.rev || currentRev)
      isApplyingRemote = true
      try {
        ydoc = new Y.Doc()
        attachYDocListener()
        if (msg.yjs_state_b64) {
          Y.applyUpdate(ydoc, b64ToU8(msg.yjs_state_b64), 'remote')
        }
      } finally {
        isApplyingRemote = false
      }
      renderCanvas()
      renderPresence()
      showBanner(`文档已回滚或更新至版本 v${currentRev}。`, 'warn')
      return
    }

    if (msg.type === 'acl_revoked') {
      closedByRevoke = true
      currentRole = 'viewer'
      isLocked = true
      renderToolbar()
      renderCanvas()
      showBanner(msg.message || '您的协同访问权限已被收回。', 'error')
      postParent('collab-error', { code: 'acl_revoked', message: msg.message || '权限已被收回' })
      return
    }

    if (msg.type === 'error') {
      showBanner(msg.message || '协同同步错误', 'error')
      postParent('collab-error', { code: msg.code || 'sync_error', message: msg.message || '协同同步错误' })
    }
  }

  ws.onclose = (ev) => {
    if (ev.code === 4403 || closedByRevoke) {
      closedByRevoke = true
      showBanner('您无权访问该协同文档或权限已被收回。', 'error')
      return
    }
    showBanner('协同连接暂时断开，正在自动重连...', 'warn')
    if (reconnectTimer) clearTimeout(reconnectTimer)
    reconnectTimer = setTimeout(connectWs, 1500)
  }
}

mountShell()
attachYDocListener()
connectWs()
