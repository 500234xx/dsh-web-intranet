import { useEffect, useState } from 'react';
import { DEFAULT_PRESETS, resolveEmployeeChar } from './defaults.js';

function normalizePresets(list) {
  if (!Array.isArray(list) || list.length === 0) return DEFAULT_PRESETS;
  return list.map((p) => ({
    ...p,
    avatarChar: resolveEmployeeChar(p),
    avatar: resolveEmployeeChar(p),
  }));
}

export const runtimeBus = {
  presets: DEFAULT_PRESETS,
  skills: [],
  mcps: [
    { id: 'platform', title: '资料库检索与母版', source: 'builtin' },
    { id: 'browser', title: '网页自动操作', source: 'builtin' },
  ],
  loaded: false,
  loading: false,
  listeners: new Set(),

  subscribe(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  },

  emit() {
    for (const fn of this.listeners) {
      try {
        fn();
      } catch {
        // ignore listener error
      }
    }
  },

  async refresh(forceHotSync = false, extraBody = {}) {
    this.loading = true;
    this.emit();
    try {
      const r = await fetch(
        forceHotSync ? 'api/dsh-web-market/hot-sync' : 'api/dsh-web-market/runtime-state',
        forceHotSync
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
        const rawPresets = data.presets || data.roster;
        if (Array.isArray(rawPresets) && rawPresets.length > 0) {
          this.presets = normalizePresets(rawPresets);
        }
        if (Array.isArray(data.skills)) this.skills = data.skills;
        if (Array.isArray(data.mcps) && data.mcps.length > 0) this.mcps = data.mcps;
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
    loading: runtimeBus.loading && !runtimeBus.loaded,
  };
}
