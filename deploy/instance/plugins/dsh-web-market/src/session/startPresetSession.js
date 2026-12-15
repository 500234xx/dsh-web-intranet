import { resolveActivePresetMeta, stripPtcSuffix } from '@dsh-web/ui';
import {
  applyPresetDefaultEquipment,
  setActiveEquipmentSession,
} from '../composer/citationBus.js';
import { runtimeBus } from '../runtimeBus.js';

export const FALLBACK_CHAT_TIERS = [
  {
    id: 'dsh-fast',
    name: '极速',
    description: '快速获取答案与日常办公',
    ptc_enabled: true,
    is_default: true,
  },
  {
    id: 'dsh-default',
    name: '思考',
    description: '擅长复杂推理与深度分析',
    ptc_enabled: false,
    is_default: false,
  },
];

function tierIdToMode(tierId) {
  if (tierId === 'dsh-default') return 'thinking';
  if (tierId === 'dsh-fast') return 'fast';
  return tierId || 'fast';
}

function resolveKnownTiers(explicitTiers) {
  if (Array.isArray(explicitTiers) && explicitTiers.length > 0) return explicitTiers;
  if (typeof globalThis !== 'undefined') {
    if (Array.isArray(globalThis.__dshModelTiers) && globalThis.__dshModelTiers.length > 0) {
      return globalThis.__dshModelTiers;
    }
    const pubTiers = globalThis.__dshPublicConfig?.chat_model_tiers;
    if (Array.isArray(pubTiers) && pubTiers.length > 0) return pubTiers;
  }
  return FALLBACK_CHAT_TIERS;
}

export function getCurrentModelTierState() {
  const tiers = resolveKnownTiers();
  const savedTierId =
    (typeof globalThis !== 'undefined' && globalThis.__dshModelTierId) || '';
  const savedMode =
    (typeof globalThis !== 'undefined' && globalThis.__dshModelMode) || '';
  let active =
    (savedTierId && tiers.find((t) => t && t.id === savedTierId)) ||
    (savedMode === 'thinking' && tiers.find((t) => t && t.id === 'dsh-default')) ||
    (savedMode === 'fast' && tiers.find((t) => t && t.id === 'dsh-fast')) ||
    (savedMode && tiers.find((t) => t && t.id === savedMode)) ||
    tiers.find((t) => t && t.is_default) ||
    tiers[0] ||
    FALLBACK_CHAT_TIERS[0];

  const ptcEnabled =
    typeof globalThis !== 'undefined' && typeof globalThis.__dshModelTierPtc === 'boolean' && savedTierId === active.id
      ? globalThis.__dshModelTierPtc
      : Boolean(active.ptc_enabled);

  return {
    tierId: active.id,
    mode: tierIdToMode(active.id),
    ptcEnabled,
    tiers,
  };
}

export function setCurrentModelTierState(input) {
  const explicitTiers =
    input && typeof input === 'object' && Array.isArray(input.tiers) && input.tiers.length > 0
      ? input.tiers
      : undefined;
  const tiers = resolveKnownTiers(explicitTiers);
  if (typeof globalThis !== 'undefined' && explicitTiers) {
    globalThis.__dshModelTiers = explicitTiers;
  }

  let rawTarget = '';
  let explicitPtc;
  if (typeof input === 'string') {
    rawTarget = input.trim();
  } else if (input && typeof input === 'object') {
    rawTarget = String(input.tierId || input.model || input.mode || '').trim();
    if (typeof input.ptcEnabled === 'boolean') explicitPtc = input.ptcEnabled;
    else if (typeof input.ptc_enabled === 'boolean') explicitPtc = input.ptc_enabled;
  }

  const targetTier =
    (rawTarget === 'thinking' && tiers.find((t) => t && t.id === 'dsh-default')) ||
    (rawTarget === 'fast' && tiers.find((t) => t && t.id === 'dsh-fast')) ||
    (rawTarget && tiers.find((t) => t && t.id === rawTarget)) ||
    tiers.find((t) => t && t.is_default) ||
    tiers[0] ||
    FALLBACK_CHAT_TIERS[0];

  const tierId = rawTarget && !tiers.some((t) => t && t.id === targetTier?.id) ? rawTarget : targetTier.id;
  const mode = tierIdToMode(tierId);
  const pubCfg = typeof globalThis !== 'undefined' ? globalThis.__dshPublicConfig : null;
  const fallbackPtc =
    tierId === 'dsh-default'
      ? false
      : tierId === 'dsh-fast'
        ? Boolean(
            targetTier?.ptc_enabled ??
              (pubCfg?.fast_mode_ptc_default !== undefined ? pubCfg.fast_mode_ptc_default : true),
          )
        : Boolean(targetTier?.ptc_enabled);
  const ptcEnabled = explicitPtc !== undefined ? explicitPtc : fallbackPtc;

  if (typeof globalThis !== 'undefined') {
    globalThis.__dshModelTierId = tierId;
    globalThis.__dshModelMode = mode;
    globalThis.__dshModelTierPtc = Boolean(ptcEnabled);
  }
  return { tierId, mode, ptcEnabled: Boolean(ptcEnabled), tiers };
}

export function getCurrentModelMode() {
  const { mode } = getCurrentModelTierState();
  return mode || 'fast';
}

export function setCurrentModelMode(modeOrTier) {
  return setCurrentModelTierState(modeOrTier).mode;
}

function shouldEnablePtcForPreset(baseId, modeOrState = undefined) {
  const cleanId = stripPtcSuffix(baseId);
  const meta = (runtimeBus.presets || []).find((p) => stripPtcSuffix(p.presetId) === cleanId);
  if (meta && meta.nativePreset) return false;
  if (meta && meta.ptcEnabled) return true;
  if (modeOrState && typeof modeOrState === 'object' && typeof modeOrState.ptcEnabled === 'boolean') {
    return modeOrState.ptcEnabled;
  }
  if (typeof modeOrState === 'string' && modeOrState) {
    return setCurrentModelTierState(modeOrState).ptcEnabled;
  }
  return getCurrentModelTierState().ptcEnabled;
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

export async function syncBlankSessionPtcForMode({ sessions, remote }, nextModeOrState) {
  const tierState =
    nextModeOrState !== undefined
      ? setCurrentModelTierState(nextModeOrState)
      : getCurrentModelTierState();
  const blank = findMainViewBlankSession(sessions);
  const agentPresets = getAgentPresetsRemote(remote);
  if (!blank || !blank.id || !agentPresets) return false;
  const curRaw = (blank.projectionValues && blank.projectionValues.agentPreset) || 'standard';
  const baseId = stripPtcSuffix(curRaw);
  const wantPtc = shouldEnablePtcForPreset(baseId, tierState);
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

export function focusComposerInput() {
  if (typeof document === 'undefined') return false;
  const ce = document.querySelector(
    '[data-composer-seat] [contenteditable="true"], [contenteditable="true"][role="textbox"], [data-composer-card] textarea',
  );
  if (ce && typeof ce.focus === 'function') {
    ce.focus();
    return true;
  }
  return false;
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
