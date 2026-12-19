import { getInspectContext, instanceApiUrl } from '@dsh-web/ui';
import { runtimeBus } from '../runtimeBus.js';

// 按会话键（sessionKey）严格隔离的装备与资料库范围引用总线，杜绝多标签页或多会话串扰
const equipmentBySession = new Map();
const listenersBySession = new Map();
const autoPresetStateBySession = new Map(); // sessionKey -> { skills: Set, mcps: Set }
let activeSessionKey = 'draft';

const HIDDEN_CORE_SKILLS = new Set([
  'office',
  'office-docx',
  'office-xlsx',
  'office-pptx',
  'office-pdf',
  'skill-platform-help',
]);

function emptyEquip() {
  return { skills: [], mcps: [], citations: [] };
}

function notifySession(sessionKey) {
  const set = listenersBySession.get(sessionKey);
  if (!set) return;
  const snap = getSessionEquipment(sessionKey);
  for (const fn of set) {
    try {
      fn(snap);
    } catch {
      // ignore
    }
  }
}

export function setActiveEquipmentSession(sessionKey) {
  activeSessionKey = sessionKey || 'draft';
}

export function getSessionEquipment(sessionKey) {
  const key = sessionKey || 'draft';
  const cur = equipmentBySession.get(key);
  if (!cur) return emptyEquip();
  return {
    skills: [...(cur.skills || [])],
    mcps: [...(cur.mcps || [])],
    citations: [...(cur.citations || [])],
  };
}

export function syncEquipmentToHost(sessionKey, nextEquip, extra = null) {
  const key = sessionKey || 'draft';
  const normalized = {
    skills: Array.isArray(nextEquip.skills) ? [...nextEquip.skills] : [],
    mcps: Array.isArray(nextEquip.mcps) ? [...nextEquip.mcps] : [],
    citations: Array.isArray(nextEquip.citations) ? [...nextEquip.citations] : [],
  };
  equipmentBySession.set(key, normalized);
  notifySession(key);

  if (getInspectContext().active) {
    return normalized;
  }

  const payload = {
    sessionId: key,
    skills: normalized.skills,
    mcps: normalized.mcps,
    citations: normalized.citations,
    ...(extra && typeof extra === 'object' ? extra : {}),
  };
  fetch(instanceApiUrl('api/dsh-web-market/session-equip'), {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  }).catch(() => {});

  return normalized;
}

export function clearSessionEquipment(sessionKey) {
  const key = sessionKey || 'draft';
  if (!equipmentBySession.has(key)) return;
  equipmentBySession.delete(key);
  notifySession(key);
  if (getInspectContext().active) return;
  fetch(instanceApiUrl('api/dsh-web-market/session-equip'), {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      sessionId: key,
      skills: [],
      mcps: [],
      citations: [],
    }),
  }).catch(() => {});
}

export function migrateDraftEquipmentIfNeeded(prevKey, nextKey, extra = null) {
  if (prevKey !== 'draft' || !nextKey || nextKey === 'draft') return null;
  if (equipmentBySession.has(nextKey) || !equipmentBySession.has('draft')) return null;
  const draft = getSessionEquipment('draft');
  equipmentBySession.delete('draft');
  notifySession('draft');
  const hasAny = draft.skills.length > 0 || draft.mcps.length > 0 || draft.citations.length > 0;
  if (!hasAny) return null;
  return syncEquipmentToHost(nextKey, draft, extra);
}

function normalizeCitationEntry(docMeta) {
  if (!docMeta || typeof docMeta !== 'object') return null;
  const resolvedId = String(docMeta.id || docMeta.relPath || '').trim();
  if (!resolvedId) return null;
  const scope =
    docMeta.scope ||
    (resolvedId === '__library_all__'
      ? 'all'
      : resolvedId.startsWith('__folder__:')
        ? 'folder'
        : 'file');
  return {
    id: resolvedId,
    scope,
    title:
      docMeta.title ||
      (scope === 'all'
        ? '全量个人资料库'
        : resolvedId.split('/').pop() || resolvedId),
    ext: docMeta.ext || '',
    ...(docMeta.relPath ? { relPath: String(docMeta.relPath) } : {}),
  };
}

export function attachCitationToSession(docMetaOrList, explicitSessionKey) {
  const rawList = Array.isArray(docMetaOrList) ? docMetaOrList : [docMetaOrList];
  const entries = rawList.map(normalizeCitationEntry).filter(Boolean);
  if (!entries.length) return false;

  const key = explicitSessionKey || activeSessionKey || 'draft';
  const cur = getSessionEquipment(key);
  let nextCitations = [...cur.citations];

  for (const item of entries) {
    if (item.scope === 'all') {
      // 选择「全量个人资料库」时自动收敛替代零散单文件夹或旧的全库项
      nextCitations = nextCitations.filter((c) => c.scope !== 'all' && c.scope !== 'folder');
      nextCitations.unshift(item);
    } else {
      nextCitations = nextCitations.filter((c) => c.id !== item.id && c.scope !== 'all');
      nextCitations.push(item);
    }
  }

  syncEquipmentToHost(key, { ...cur, citations: nextCitations });
  return true;
}

export function applyPresetDefaultEquipment(sessionKey, presetId) {
  const targetKey = typeof sessionKey === 'string' && sessionKey ? sessionKey : '';
  const uiKey = activeSessionKey || targetKey || 'draft';
  const pid = String(presetId || 'standard').trim();
  const cur = getSessionEquipment(uiKey);
  const prevAuto = autoPresetStateBySession.get(uiKey) || { skills: new Set(), mcps: new Set() };

  let nextSkills = cur.skills.filter((s) => !prevAuto.skills.has(s));
  let nextMcps = cur.mcps.filter((m) => !prevAuto.mcps.has(m));
  let nextCitations = cur.citations.filter((c) => !c.autoPreset);

  const nextAutoSkills = new Set();
  const nextAutoMcps = new Set();

  const presetMeta =
    pid !== 'standard'
      ? (runtimeBus.presets || []).find((p) => p && p.presetId === pid)
      : null;

  if (presetMeta) {
    for (const rawSid of presetMeta.skills || []) {
      const sid = String(rawSid || '').trim();
      if (!sid || HIDDEN_CORE_SKILLS.has(sid)) continue;
      if (!nextSkills.includes(sid)) {
        nextSkills.push(sid);
        nextAutoSkills.add(sid);
      }
    }
    for (const rawMid of presetMeta.mcps || []) {
      const mid = String(rawMid || '').trim();
      if (!mid || mid === 'platform') continue;
      if (!nextMcps.includes(mid)) {
        nextMcps.push(mid);
        nextAutoMcps.add(mid);
      }
    }
    if (presetMeta.playwright && !nextMcps.includes('browser')) {
      nextMcps.push('browser');
      nextAutoMcps.add('browser');
    }
  }

  autoPresetStateBySession.set(uiKey, { skills: nextAutoSkills, mcps: nextAutoMcps });

  const nextPayload = {
    skills: nextSkills,
    mcps: nextMcps,
    citations: nextCitations,
  };
  syncEquipmentToHost(uiKey, nextPayload);
  if (targetKey && targetKey !== uiKey) {
    autoPresetStateBySession.set(targetKey, {
      skills: new Set(nextAutoSkills),
      mcps: new Set(nextAutoMcps),
    });
    syncEquipmentToHost(targetKey, nextPayload);
  }
}

export function armCapabilityInSession(sessionKey, { skillId = '', mcpId = '' } = {}) {
  const key = sessionKey || activeSessionKey || 'draft';
  const cur = getSessionEquipment(key);
  const nextSkills =
    skillId && !cur.skills.includes(skillId) ? [...cur.skills, skillId] : cur.skills;
  const nextMcps = mcpId && !cur.mcps.includes(mcpId) ? [...cur.mcps, mcpId] : cur.mcps;
  return syncEquipmentToHost(key, {
    ...cur,
    skills: nextSkills,
    mcps: nextMcps,
  });
}

export function subscribeSessionEquipment(sessionKey, listener) {
  const key = sessionKey || 'draft';
  let set = listenersBySession.get(key);
  if (!set) {
    set = new Set();
    listenersBySession.set(key, set);
  }
  set.add(listener);
  return () => {
    const s = listenersBySession.get(key);
    if (!s) return;
    s.delete(listener);
    if (s.size === 0) listenersBySession.delete(key);
  };
}

export async function hydrateSessionEquipmentFromHost(sessionKey) {
  const key = sessionKey || 'draft';
  if (equipmentBySession.has(key)) return getSessionEquipment(key);
  try {
    const resp = await fetch(
      instanceApiUrl(`api/dsh-web-market/session-equip?sessionId=${encodeURIComponent(key)}`),
      { credentials: 'same-origin', cache: 'no-store' },
    );
    if (!resp.ok) return getSessionEquipment(key);
    const data = await resp.json().catch(() => null);
    if (!data || data.ok === false || equipmentBySession.has(key)) {
      return getSessionEquipment(key);
    }
    const hydrated = {
      skills: Array.isArray(data.skills) ? data.skills.map(String) : [],
      mcps: Array.isArray(data.mcps) ? data.mcps.map(String) : [],
      citations: Array.isArray(data.citations) ? data.citations : [],
    };
    if (hydrated.skills.length > 0 || hydrated.mcps.length > 0 || hydrated.citations.length > 0) {
      equipmentBySession.set(key, hydrated);
      notifySession(key);
    }
    return hydrated;
  } catch {
    return getSessionEquipment(key);
  }
}

export async function armBrowserForActiveSession(explicitSessionKey = '') {
  const key = explicitSessionKey || activeSessionKey || 'draft';
  const cur = getSessionEquipment(key);
  const nextMcps = cur.mcps.includes('browser') ? cur.mcps : [...cur.mcps, 'browser'];
  const normalized = {
    skills: [...cur.skills],
    mcps: nextMcps,
    citations: [...cur.citations],
  };
  equipmentBySession.set(key, normalized);
  notifySession(key);
  if (getInspectContext().active) return normalized;
  try {
    await fetch(instanceApiUrl('api/dsh-web-market/session-equip'), {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        sessionId: key,
        skills: normalized.skills,
        mcps: normalized.mcps,
        citations: normalized.citations,
      }),
    });
  } catch {
    // ignore transient sync error
  }
  return normalized;
}

if (typeof window !== 'undefined') {
  window.__dshInsertLibraryCitation = (docMeta, explicitSessionKey) =>
    attachCitationToSession(docMeta, explicitSessionKey);
  window.__dshArmBrowserForActiveSession = (explicitSessionKey) =>
    armBrowserForActiveSession(explicitSessionKey);
}
