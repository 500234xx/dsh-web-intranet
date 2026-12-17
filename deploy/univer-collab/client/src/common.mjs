/**
 * 多人实时协同客户端公共壳层（嵌入态自动隐藏重复顶栏 + postMessage 契约 + WS 重连 + 远端光标叠层）。
 */

export function getBootConfig() {
  return window.__DSH_COLLAB_BOOT__ || {}
}

export function isEmbeddedMode(boot = getBootConfig()) {
  if (boot && boot.embedded) return true
  try {
    const qs = new URLSearchParams(window.location.search || '')
    const p = String(qs.get('embedded') || '').toLowerCase()
    if (p === '1' || p === 'true' || p === 'yes') return true
  } catch {}
  try {
    if (window.self !== window.top) return true
  } catch {
    return true
  }
  return false
}

export function b64ToU8(b64) {
  const bin = atob(b64)
  const arr = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i += 1) arr[i] = bin.charCodeAt(i)
  return arr
}

export function u8ToB64(u8) {
  let s = ''
  const chunkSize = 0x8000
  for (let i = 0; i < u8.length; i += chunkSize) {
    s += String.fromCharCode.apply(null, u8.subarray(i, i + chunkSize))
  }
  return btoa(s)
}

export function createCollabShell({ locale = 'zhCN' } = {}) {
  const boot = getBootConfig()
  const root = document.getElementById('app')
  const embedded = isEmbeddedMode(boot)
  if (embedded) {
    document.body.classList.add('is-embedded')
  }

  root.innerHTML = ''
  const header = document.createElement('div')
  header.className = 'collab-header'
  header.setAttribute('data-testid', 'collab-inner-header')

  const titleGroup = document.createElement('div')
  titleGroup.className = 'collab-title-group'
  const modeBadge = document.createElement('span')
  modeBadge.id = 'collab-mode-badge'
  modeBadge.className = 'collab-badge'
  modeBadge.textContent = '连接中...'
  const titleEl = document.createElement('span')
  titleEl.className = 'collab-title'
  titleEl.title = boot.title || ''
  titleEl.textContent = boot.title || '未命名协同文档'
  const revEl = document.createElement('span')
  revEl.id = 'collab-rev'
  revEl.className = 'collab-rev'
  revEl.textContent = '版本 v1'
  titleGroup.append(modeBadge, titleEl, revEl)

  const presenceEl = document.createElement('div')
  presenceEl.id = 'collab-presence'
  presenceEl.className = 'collab-presence'
  header.append(titleGroup, presenceEl)

  const bannerEl = document.createElement('div')
  bannerEl.id = 'collab-banner'
  bannerEl.className = 'collab-banner'

  const stageEl = document.createElement('div')
  stageEl.className = 'collab-stage'
  const univerRoot = document.createElement('div')
  univerRoot.id = 'univer-root'
  const cursorOverlay = document.createElement('div')
  cursorOverlay.id = 'collab-cursor-overlay'
  cursorOverlay.className = 'collab-cursor-overlay'
  const remoteDock = document.createElement('div')
  remoteDock.id = 'collab-remote-dock'
  remoteDock.className = 'collab-remote-dock'
  const loadingEl = document.createElement('div')
  loadingEl.id = 'collab-boot-loading'
  loadingEl.className = 'collab-boot-loading'
  loadingEl.textContent = '正在加载开源 Univer 协同画布…'
  stageEl.append(univerRoot, cursorOverlay, remoteDock, loadingEl)

  root.append(header, bannerEl, stageEl)

  const state = {
    boot,
    embedded,
    selfInfo: {
      clientId: '',
      username: boot.username || '',
      realName: boot.realName || boot.username || '',
      color: '#00695c',
    },
    role: boot.role || 'viewer',
    locked: Boolean(boot.locked),
    rev: 1,
    onlineUsers: [],
    closedByRevoke: false,
    ws: null,
    reconnectTimer: null,
  }

  function postParent(type, payload = {}) {
    try {
      if (window.parent && window.parent !== window) {
        const targetOrigin =
          window.location && window.location.origin && window.location.origin !== 'null'
            ? window.location.origin
            : '*'
        window.parent.postMessage(
          { source: 'dsh-univer-collab', type, collabId: boot.collabId, ...payload },
          targetOrigin,
        )
      }
    } catch {}
  }

  function canEdit() {
    return !state.locked && state.role === 'editor' && !state.closedByRevoke
  }

  function hideLoading() {
    loadingEl.classList.add('hidden')
  }

  function showBanner(msg, type = 'warn') {
    const clean = String(msg || '').trim()
    bannerEl.textContent = clean
    bannerEl.className =
      'collab-banner' + (clean ? ' visible' : '') + (type === 'error' ? ' error' : '')
  }

  function renderPresence(onCursorOverlayRefresh) {
    presenceEl.innerHTML = ''
    for (const u of state.onlineUsers) {
      const chip = document.createElement('span')
      chip.className = 'presence-chip'
      chip.setAttribute('data-user', u.username || '')
      const dot = document.createElement('span')
      dot.className = 'presence-dot'
      dot.style.background = u.color || '#00695c'
      const label = document.createElement('span')
      const isMe = u.clientId && u.clientId === state.selfInfo.clientId
      label.textContent = `${u.realName || u.username}${isMe ? '（我）' : ''}`
      chip.append(dot, label)
      presenceEl.appendChild(chip)
    }

    revEl.textContent = `版本 v${state.rev} · ${state.onlineUsers.length || 1} 人在线`
    if (state.locked) {
      modeBadge.textContent = '已锁定只读'
      modeBadge.className = 'collab-badge locked'
    } else if (state.role === 'editor') {
      modeBadge.textContent = '多人实时协同'
      modeBadge.className = 'collab-badge'
    } else {
      modeBadge.textContent = '仅查看'
      modeBadge.className = 'collab-badge locked'
    }

    if (typeof onCursorOverlayRefresh === 'function') {
      try {
        onCursorOverlayRefresh(state.onlineUsers, state.selfInfo)
      } catch {}
    }

    postParent('collab-presence', {
      users: state.onlineUsers.map((u) => ({
        username: u.username,
        realName: u.realName,
        color: u.color,
        role: u.role,
      })),
      rev: state.rev,
      locked: state.locked,
      locale,
    })
  }

  function sendJson(obj) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(obj))
      return true
    }
    return false
  }

  let cursorTimer = null
  let latestCursor = null
  let lastSentCursorSig = ''

  function scheduleCursor(cursor) {
    latestCursor = cursor
    if (cursorTimer) return
    cursorTimer = setTimeout(() => {
      cursorTimer = null
      const next = latestCursor
      if (!next) return
      const sig = JSON.stringify(next)
      if (sig === lastSentCursorSig) return
      lastSentCursorSig = sig
      sendJson({ type: 'cursor', cursor: next })
    }, 120)
  }

  function connectWs(handlers) {
    if (state.closedByRevoke) return
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const readOnlyQ = state.role !== 'editor' ? '?readOnly=1' : ''
    const wsUrl = `${proto}//${window.location.host}${boot.wsPath}${readOnlyQ}`
    const ws = new WebSocket(wsUrl)
    state.ws = ws

    ws.onopen = () => {
      if (state.locked) {
        showBanner('当前协同文档已锁定为只读，无法编辑。', 'warn')
      } else if (state.role !== 'editor') {
        showBanner('当前以只读查看模式打开，无法修改文档内容。', 'warn')
      } else {
        showBanner('')
      }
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
        state.selfInfo = msg.self || state.selfInfo
        state.role = msg.role || state.role
        state.locked = Boolean(msg.locked)
        state.rev = Number(msg.rev || 1)
        state.onlineUsers = Array.isArray(msg.online_users) ? msg.online_users : []
        if (typeof handlers.onInit === 'function') handlers.onInit(msg)
        hideLoading()
        renderPresence(handlers.onRenderCursors)
        if (state.locked) {
          showBanner('当前协同文档已锁定为只读，无法编辑。', 'warn')
        } else if (state.role !== 'editor') {
          showBanner('当前以只读查看模式打开，无法修改文档内容。', 'warn')
        } else {
          showBanner('')
        }
        return
      }

      if (msg.type === 'presence') {
        state.onlineUsers = Array.isArray(msg.online_users) ? msg.online_users : []
        renderPresence(handlers.onRenderCursors)
        return
      }

      if (msg.type === 'ack') {
        state.rev = Number(msg.rev || state.rev)
        if (typeof handlers.onAck === 'function') handlers.onAck(msg)
        postParent('collab-dirty', { dirty: false, rev: state.rev })
        renderPresence(handlers.onRenderCursors)
        return
      }

      if (msg.type === 'room_control') {
        state.locked = Boolean(msg.locked)
        state.role = msg.role || state.role
        if (typeof handlers.onRoomControl === 'function') handlers.onRoomControl(msg)
        renderPresence(handlers.onRenderCursors)
        if (state.locked) {
          showBanner('该文档已被锁定为只读，您的画布已即时切换为只读态。', 'warn')
        } else if (state.role !== 'editor') {
          showBanner('您的权限已调整为仅查看。', 'warn')
        } else {
          showBanner('')
        }
        return
      }

      if (msg.type === 'acl_revoked') {
        state.closedByRevoke = true
        state.role = 'viewer'
        state.locked = true
        if (typeof handlers.onRevoked === 'function') handlers.onRevoked(msg)
        showBanner(msg.message || '您的协同访问权限已被收回', 'error')
        postParent('collab-error', { code: 'acl_revoked', message: msg.message || '权限已被收回' })
        renderPresence(handlers.onRenderCursors)
        return
      }

      if (msg.type === 'error') {
        showBanner(msg.message || '协同同步出现异常', 'error')
        postParent('collab-error', { code: msg.code || 'sync_error', message: msg.message || '同步异常' })
        return
      }

      if (typeof handlers.onMessage === 'function') {
        handlers.onMessage(msg)
      }
    }

    ws.onclose = (ev) => {
      if (state.closedByRevoke || ev.code === 4403) return
      showBanner('协同连接暂时断开，正在自动重连…', 'warn')
      if (state.reconnectTimer) clearTimeout(state.reconnectTimer)
      state.reconnectTimer = setTimeout(() => {
        state.reconnectTimer = null
        connectWs(handlers)
      }, 2000)
    }

    ws.onerror = () => {
      // onclose handles auto reconnect
    }
  }

  return {
    state,
    stageEl,
    univerRoot,
    cursorOverlay,
    remoteDock,
    canEdit,
    postParent,
    showBanner,
    hideLoading,
    renderPresence,
    sendJson,
    scheduleCursor,
    connectWs,
  }
}
