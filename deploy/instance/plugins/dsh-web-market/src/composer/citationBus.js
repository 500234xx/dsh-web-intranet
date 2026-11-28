// 按会话键（sessionKey）严格隔离的装备与引用总线，杜绝多标签页或多会话串扰
const equipmentBySession = new Map();
const listenersBySession = new Map();
let activeSessionKey = 'draft';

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

export function getActiveEquipmentSession() {
  return activeSessionKey || 'draft';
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

export function syncEquipmentToHost(sessionKey, nextEquip) {
  const key = sessionKey || 'draft';
  const normalized = {
    skills: Array.isArray(nextEquip.skills) ? [...nextEquip.skills] : [],
    mcps: Array.isArray(nextEquip.mcps) ? [...nextEquip.mcps] : [],
    citations: Array.isArray(nextEquip.citations) ? [...nextEquip.citations] : [],
  };
  equipmentBySession.set(key, normalized);
  notifySession(key);

  fetch('api/dsh-web-market/session-equip', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      sessionId: key,
      skills: normalized.skills,
      mcps: normalized.mcps,
      citations: normalized.citations,
    }),
  }).catch(() => {});

  return normalized;
}

export function clearSessionEquipment(sessionKey) {
  const key = sessionKey || 'draft';
  if (!equipmentBySession.has(key)) return;
  equipmentBySession.delete(key);
  notifySession(key);
  fetch('api/dsh-web-market/session-equip', {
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

export function migrateDraftEquipmentIfNeeded(prevKey, nextKey) {
  if (prevKey !== 'draft' || !nextKey || nextKey === 'draft') return null;
  if (equipmentBySession.has(nextKey) || !equipmentBySession.has('draft')) return null;
  const draft = getSessionEquipment('draft');
  equipmentBySession.delete('draft');
  notifySession('draft');
  const hasAny = draft.skills.length > 0 || draft.mcps.length > 0 || draft.citations.length > 0;
  if (!hasAny) return null;
  return syncEquipmentToHost(nextKey, draft);
}

export function attachCitationToSession(docMeta, explicitSessionKey, options = {}) {
  if (!docMeta || !docMeta.id) return false;
  const key = explicitSessionKey || activeSessionKey || 'draft';
  const isTemplate = Boolean(
    options.fromTemplate ||
      options.replaceTemplate ||
      docMeta.fromTemplate ||
      docMeta.is_template ||
      docMeta.category === 'template',
  );
  const shouldReplaceTemplate = Boolean(options.replaceTemplate || isTemplate);

  // 从模板中心点击「用它起草」挂载新模板时，清理草稿态与其他空白会话中尚未发出的旧模板引用，防止叠加
  if (shouldReplaceTemplate) {
    const blankSet =
      options.blankSessionIds instanceof Set ? options.blankSessionIds : null;
    for (const [k, existing] of equipmentBySession.entries()) {
      if (k !== 'draft' && k !== key && (!blankSet || !blankSet.has(k))) continue;
      if (Array.isArray(existing.citations) && existing.citations.some((c) => c.fromTemplate)) {
        const filtered = existing.citations.filter((c) => !c.fromTemplate);
        if (filtered.length !== existing.citations.length) {
          syncEquipmentToHost(k, { ...existing, citations: filtered });
        }
      }
    }
  }

  const cur = getSessionEquipment(key);
  const nextCitations = shouldReplaceTemplate
    ? cur.citations.filter((c) => !c.fromTemplate && c.id !== docMeta.id)
    : cur.citations.filter((c) => c.id !== docMeta.id);

  nextCitations.push({
    id: docMeta.id,
    title: docMeta.title || docMeta.id,
    ext: docMeta.ext || '',
    ...(isTemplate ? { fromTemplate: true } : {}),
    ...(docMeta.space_id ? { space_id: docMeta.space_id } : {}),
  });

  syncEquipmentToHost(key, { ...cur, citations: nextCitations });
  return true;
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

if (typeof window !== 'undefined') {
  window.__dshInsertLibraryCitation = (docMeta, explicitSessionKey, options) =>
    attachCitationToSession(docMeta, explicitSessionKey, options);
}
