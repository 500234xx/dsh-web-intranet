import { stripPtcSuffix } from '@dsh-web/ui';
import {
  applyPresetDefaultEquipment,
  setActiveEquipmentSession,
} from '../composer/citationBus.js';
import { resolveActivePresetMeta } from '../defaults.js';
import { runtimeBus } from '../runtimeBus.js';

export { stripPtcSuffix };

export function getCurrentModelMode() {
  if (typeof globalThis !== 'undefined' && globalThis.__dshModelMode === 'thinking') {
    return 'thinking';
  }
  return 'fast';
}

export function setCurrentModelMode(mode) {
  const norm = mode === 'thinking' ? 'thinking' : 'fast';
  if (typeof globalThis !== 'undefined') {
    globalThis.__dshModelMode = norm;
  }
  return norm;
}

function shouldEnablePtcForPreset(baseId, mode = getCurrentModelMode()) {
  const cleanId = stripPtcSuffix(baseId);
  const meta = (runtimeBus.presets || []).find((p) => stripPtcSuffix(p.presetId) === cleanId);
  if (meta && meta.nativePreset) return false;
  if (meta && meta.ptcEnabled) return true;
  if (mode !== 'fast') return false;
  const pubCfg = typeof globalThis !== 'undefined' ? globalThis.__dshPublicConfig : null;
  return pubCfg?.fast_mode_ptc_default !== false;
}

function recordSessionPresetBinding(sessionId, basePresetId) {
  if (typeof window === 'undefined' || !sessionId) return;
  if (!(window.__dshSessionPresetMap instanceof Map)) {
    window.__dshSessionPresetMap = new Map();
  }
  window.__dshSessionPresetMap.set(String(sessionId), stripPtcSuffix(basePresetId));
}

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

async function selectPresetWithPtcFallback(agentPresets, sessionId, baseId, wantPtc) {
  if (!agentPresets || !sessionId) return false;
  const candidate = wantPtc ? `${baseId}--ptc` : baseId;
  try {
    const res = await agentPresets.select(sessionId, candidate);
    if (res && res.ok !== false) return true;
  } catch {
    // fallback below
  }
  if (wantPtc) {
    try {
      const fb = await agentPresets.select(sessionId, baseId);
      if (fb && fb.ok !== false) return true;
    } catch {
      return false;
    }
  }
  return false;
}

export async function syncBlankSessionPtcForMode({ sessions, remote }, nextMode) {
  const mode = setCurrentModelMode(nextMode);
  const blank = findMainViewBlankSession(sessions);
  const agentPresets = getAgentPresetsRemote(remote);
  if (!blank || !blank.id || !agentPresets) return false;
  const curRaw = (blank.projectionValues && blank.projectionValues.agentPreset) || 'standard';
  const baseId = stripPtcSuffix(curRaw);
  const wantPtc = shouldEnablePtcForPreset(baseId, mode);
  const desiredId = wantPtc ? `${baseId}--ptc` : baseId;
  if (curRaw === desiredId) return true;
  return selectPresetWithPtcFallback(agentPresets, blank.id, baseId, wantPtc);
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

// 确保主视图切换到空白新会话并锁定指定数字员工（自动按当前极速/思考档位同步 PTC 预设变体）
export async function ensureBlankSessionWithPreset(
  { sessions, uiWorkspace, remote, layout },
  targetPreset = 'standard',
  { timeoutMs = 4000 } = {},
) {
  const rawBase = stripPtcSuffix(targetPreset || 'standard');
  const basePreset = runtimeBus.loaded
    ? resolveActivePresetMeta(rawBase, runtimeBus.presets).presetId || 'standard'
    : rawBase;
  const wantPtc = shouldEnablePtcForPreset(basePreset);
  const effectivePreset = wantPtc ? `${basePreset}--ptc` : basePreset;
  const agentPresets = getAgentPresetsRemote(remote);

  const activePanel =
    layout && layout.panelInfo && typeof layout.panelInfo.getSnapshot === 'function'
      ? layout.panelInfo.getSnapshot().activePanelId
      : undefined;
  if (activePanel !== null && activePanel !== undefined) {
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    } else if (layout && typeof layout.selectPanel === 'function') {
      layout.selectPanel(null);
    }
  }

  let blank = findMainViewBlankSession(sessions);
  if (blank && agentPresets) {
    const ok = await selectPresetWithPtcFallback(agentPresets, blank.id, basePreset, wantPtc);
    if (ok) {
      recordSessionPresetBinding(blank.id, basePreset);
      setActiveEquipmentSession(blank.id);
      applyPresetDefaultEquipment(blank.id, basePreset);
      return blank.id;
    }
    blank = null;
  }

  if (!blank && uiWorkspace && typeof uiWorkspace.startSession === 'function') {
    try {
      uiWorkspace.startSession(undefined, {
        clearPreviousDraft: false,
        agentPreset: effectivePreset,
      });
    } catch {
      try {
        uiWorkspace.startSession(undefined, {
          clearPreviousDraft: false,
          agentPreset: basePreset,
        });
      } catch {
        // ignore synchronous workspace guard error
      }
    }
    blank = await waitForMainViewBlankSession(sessions, timeoutMs);
  }

  if (blank && blank.id) {
    if (agentPresets) {
      await selectPresetWithPtcFallback(agentPresets, blank.id, basePreset, wantPtc);
    }
    recordSessionPresetBinding(blank.id, basePreset);
    setActiveEquipmentSession(blank.id);
    applyPresetDefaultEquipment(blank.id, basePreset);
    return blank.id;
  }

  return null;
}
