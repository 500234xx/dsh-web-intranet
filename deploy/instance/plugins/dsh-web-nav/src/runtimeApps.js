import { deriveShortSlotKeys, instanceApiUrl, peekSwrCache, swrFetch } from '@dsh-web/ui';

export const SWR_RUNTIME_KEY = 'cmdk:runtime-state';

export function peekRuntimeState() {
  return peekSwrCache(SWR_RUNTIME_KEY) || null;
}

export function fetchRuntimeState(onRevalidate) {
  return swrFetch(
    SWR_RUNTIME_KEY,
    async () => {
      const r = await fetch(instanceApiUrl('api/dsh-web-market/runtime-state'), {
        credentials: 'same-origin',
      });
      if (!r.ok) throw new Error('runtime-state failed');
      return r.json();
    },
    20000,
    onRevalidate ? { onRevalidate } : {},
  );
}

export function buildRuntimeAppLookup(runtimeApps) {
  const byAlias = new Map();
  const byTitle = new Map();
  const list = Array.isArray(runtimeApps) ? runtimeApps : [];
  for (const app of list) {
    const itemKey = String(app?.item || '').trim();
    if (!itemKey) continue;
    for (const alias of deriveShortSlotKeys(itemKey)) {
      if (!byAlias.has(alias)) byAlias.set(alias, app);
    }
    const normTitle = String(app?.title || '').trim().toLowerCase();
    if (normTitle && !byTitle.has(normTitle)) byTitle.set(normTitle, app);
  }
  return { byAlias, byTitle };
}

export function matchRuntimeApp(lookup, pid, rawLabel = '') {
  if (!lookup) return null;
  const cleanPid = String(pid || '').trim();
  const cleanLabel = String(rawLabel || '').trim().toLowerCase();
  return (
    (cleanPid && lookup.byAlias.get(cleanPid)) ||
    (cleanPid && deriveShortSlotKeys(cleanPid).map((k) => lookup.byAlias.get(k)).find(Boolean)) ||
    (cleanLabel && lookup.byTitle.get(cleanLabel)) ||
    null
  );
}
