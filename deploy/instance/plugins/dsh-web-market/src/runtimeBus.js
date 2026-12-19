import { useEffect, useState } from 'react';
import { getInspectContext, instanceApiUrl } from '@dsh-web/ui';
import { DEFAULT_PRESETS, resolveEmployeeChar } from './defaults.js';

const BUILTIN_GENERAL_PRESET_IDS = new Set(['cordis']);

export function resolvePresetTierRank(p) {
  if (!p) return 9;
  if (p.presetId === 'standard' || p.source === 'system') return 0;
  if (p.source === 'builtin' || BUILTIN_GENERAL_PRESET_IDS.has(p.presetId)) return 1;
  if (p.source === 'app' || p.nativePreset) return 2;
  return 3;
}

function normalizePresets(list) {
  if (!Array.isArray(list) || list.length === 0) return DEFAULT_PRESETS;
  const fallbackMap = new Map(DEFAULT_PRESETS.map((d) => [d.presetId, d]));
  return list
    .map((p) => {
      const fb = fallbackMap.get(p.presetId);
      const starters =
        Array.isArray(p.starterPrompts) && p.starterPrompts.length > 0
          ? p.starterPrompts
          : (fb && fb.starterPrompts) || [];
      return {
        ...p,
        source: p.source || (fb && fb.source) || (p.nativePreset ? 'app' : 'custom'),
        order:
          typeof p.order === 'number' && Number.isFinite(p.order)
            ? p.order
            : fb && typeof fb.order === 'number'
              ? fb.order
              : 100,
        starterPrompts: starters,
        skills:
          Array.isArray(p.skills) && p.skills.length > 0
            ? p.skills
            : (fb && fb.skills) || [],
        mcps:
          Array.isArray(p.mcps) && p.mcps.length > 0
            ? p.mcps
            : (fb && fb.mcps) || [],
        playwright:
          typeof p.playwright === 'boolean' ? p.playwright : Boolean(fb && fb.playwright),
        avatarChar: resolveEmployeeChar(p),
        avatar: resolveEmployeeChar(p),
      };
    })
    .sort(
      (a, b) =>
        resolvePresetTierRank(a) - resolvePresetTierRank(b) ||
        (a.order ?? 100) - (b.order ?? 100) ||
        String(a.title || '').localeCompare(String(b.title || ''), 'zh-CN'),
    );
}

export const runtimeBus = {
  presets: DEFAULT_PRESETS,
  skills: [],
  mcps: [
    { id: 'platform', title: '个人资料库检索', source: 'builtin' },
    { id: 'browser', title: '网页操作（受控浏览器）', source: 'builtin' },
  ],
  apps: [],
  workbenchPluginIds: [],
  profilePluginVersions: {},
  appsSynced: false,
  loaded: false,
  loading: false,
  listeners: new Set(),

  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  },

  emit() {
    if (typeof window !== 'undefined') {
      const snap = {
        loaded: this.loaded,
        skills: this.skills,
        plugins: this.workbenchPluginIds,
      };
      window.__dshRuntimeRosterSnapshot = snap;
      if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        try {
          window.dispatchEvent(new CustomEvent('dsh:runtime-roster-updated', { detail: snap }));
        } catch {
          // ignore event dispatch error
        }
      }
    }
    for (const fn of this.listeners) {
      try {
        fn();
      } catch {
        // ignore listener error
      }
    }
  },

  syncPresetsFromPayload(rawPresets, shouldEmit = true) {
    if (!Array.isArray(rawPresets) || rawPresets.length === 0) return false;
    const nextPresets = normalizePresets(rawPresets);
    const prevSig = JSON.stringify(
      this.presets.map((p) => [p.presetId, p.title, p.order, p.roleTitle, p.avatarChar, p.skills, p.mcps, p.playwright]),
    );
    const nextSig = JSON.stringify(
      nextPresets.map((p) => [p.presetId, p.title, p.order, p.roleTitle, p.avatarChar, p.skills, p.mcps, p.playwright]),
    );
    this.presets = nextPresets;
    if (shouldEmit && prevSig !== nextSig) {
      this.emit();
      return true;
    }
    return prevSig !== nextSig;
  },

  async refresh(forceHotSync = false, extraBody = {}) {
    const inspectActive = Boolean(getInspectContext().active);
    const useHotSync = Boolean(forceHotSync) && !inspectActive;
    this.loading = true;
    this.emit();
    try {
      const r = await fetch(
        instanceApiUrl(useHotSync ? 'api/dsh-web-market/hot-sync' : 'api/dsh-web-market/runtime-state'),
        useHotSync
          ? {
              method: 'POST',
              credentials: 'same-origin',
              headers: { 'content-type': 'application/json' },
              body: JSON.stringify(extraBody || {}),
            }
          : { credentials: 'same-origin' },
      );
      if (r.ok) {
        const data = await r.json();
        this.syncPresetsFromPayload(data.presets || data.roster, false);
        if (Array.isArray(data.skills)) this.skills = data.skills;
        if (Array.isArray(data.mcps) && data.mcps.length > 0) this.mcps = data.mcps;
        if (data.profilePluginVersions && typeof data.profilePluginVersions === 'object') {
          this.profilePluginVersions = data.profilePluginVersions;
        }
        if (Array.isArray(data.plugins)) {
          this.workbenchPluginIds = data.plugins;
        }
        if (Array.isArray(data.apps)) {
          this.apps = data.apps;
          this.appsSynced = true;
        }
        this.loaded = true;
      }
    } catch {
      // keep fallback presets if offline
    } finally {
      this.loading = false;
      this.emit();
    }
  },
};

export function useRuntimeRoster() {
  const [, setTick] = useState(0);
  useEffect(() => {
    const off = runtimeBus.subscribe(() => setTick((n) => n + 1));
    if (!runtimeBus.loaded && !runtimeBus.loading) {
      void runtimeBus.refresh(false);
    }
    return off;
  }, []);
  return {
    presets: runtimeBus.presets,
    skills: runtimeBus.skills,
    mcps: runtimeBus.mcps,
    workbenchPluginIds: runtimeBus.workbenchPluginIds,
    loaded: runtimeBus.loaded,
    loading: runtimeBus.loading && !runtimeBus.loaded,
  };
}

if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  let lastFocusSyncAt = 0;
  const onFocusOrVisible = () => {
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
    const now = Date.now();
    if (now - lastFocusSyncAt < 2500 || runtimeBus.loading) return;
    lastFocusSyncAt = now;
    void runtimeBus.refresh(true);
  };
  window.addEventListener('focus', onFocusOrVisible);
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', onFocusOrVisible);
  }
}
