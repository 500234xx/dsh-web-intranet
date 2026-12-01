import {
  applyPresetDefaultEquipment,
  setActiveEquipmentSession,
} from '../composer/citationBus.js';

function findMainViewBlankSession(sessions) {
  if (!sessions || !sessions.list || typeof sessions.list.getSnapshot !== 'function') {
    return null;
  }
  const byId = sessions.list.getSnapshot().byId || {};
  for (const s of Object.values(byId)) {
    if (!s || !s.blank) continue;
    const retainedMain =
      (s.retainedBy && s.retainedBy.mainView) ||
      (typeof sessions.retainInfo === 'function' &&
        sessions.retainInfo(s.id) &&
        sessions.retainInfo(s.id).getSnapshot &&
        sessions.retainInfo(s.id).getSnapshot().retainedBy &&
        sessions.retainInfo(s.id).getSnapshot().retainedBy.mainView) ||
      0;
    if (retainedMain > 0) return s;
  }
  return null;
}

function getAgentPresetsRemote(remote) {
  try {
    const svc = remote && remote.agentPresets;
    return svc && typeof svc.select === 'function' ? svc : null;
  } catch {
    return null;
  }
}

function waitForMainViewBlankSession(sessions, timeoutMs = 4000) {
  return new Promise((resolve) => {
    const immediate = findMainViewBlankSession(sessions);
    if (immediate) {
      resolve(immediate);
      return;
    }
    if (!sessions || !sessions.list) {
      resolve(null);
      return;
    }
    let settled = false;
    let unsub = null;
    let poll = null;
    let timer = null;

    const finish = (val) => {
      if (settled) return;
      settled = true;
      if (typeof unsub === 'function') unsub();
      if (poll !== null) clearInterval(poll);
      if (timer !== null) clearTimeout(timer);
      resolve(val);
    };

    const check = () => {
      const found = findMainViewBlankSession(sessions);
      if (found) finish(found);
    };

    if (typeof sessions.list.subscribe === 'function') {
      unsub = sessions.list.subscribe(check);
    }
    poll = setInterval(check, 40);
    timer = setTimeout(() => finish(findMainViewBlankSession(sessions)), timeoutMs);
  });
}

// 确保主视图切换到空白新会话并锁定指定数字员工（兼容 uiWorkspace.startSession 返回 void 及复用空白会话场景）
export async function ensureBlankSessionWithPreset(
  { sessions, uiWorkspace, remote, layout },
  targetPreset = 'standard',
  { timeoutMs = 4000 } = {},
) {
  const preset = targetPreset || 'standard';
  const agentPresets = getAgentPresetsRemote(remote);

  const activePanel =
    layout && layout.panelInfo && typeof layout.panelInfo.getSnapshot === 'function'
      ? layout.panelInfo.getSnapshot().activePanelId
      : undefined;
  if (activePanel !== null) {
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    } else if (layout && typeof layout.selectPanel === 'function') {
      layout.selectPanel(null);
    }
  }

  let blank = findMainViewBlankSession(sessions);
  if (blank && agentPresets) {
    try {
      const res = await agentPresets.select(blank.id, preset);
      if (res && res.ok !== false) {
        setActiveEquipmentSession(blank.id);
        applyPresetDefaultEquipment(blank.id, preset);
        return blank.id;
      }
      blank = null;
    } catch {
      blank = null;
    }
  }

  if (!blank && uiWorkspace && typeof uiWorkspace.startSession === 'function') {
    try {
      uiWorkspace.startSession(undefined, {
        clearPreviousDraft: false,
        agentPreset: preset,
      });
    } catch {
      // ignore synchronous workspace guard error
    }
    blank = await waitForMainViewBlankSession(sessions, timeoutMs);
  }

  if (blank && blank.id) {
    if (agentPresets) {
      try {
        await agentPresets.select(blank.id, preset);
      } catch {
        // ignore if preset already locked or unavailable
      }
    }
    setActiveEquipmentSession(blank.id);
    applyPresetDefaultEquipment(blank.id, preset);
    return blank.id;
  }

  return null;
}
