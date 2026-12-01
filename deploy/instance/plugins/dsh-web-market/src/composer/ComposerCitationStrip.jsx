import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Icon, Tag } from '@dsh-web/ui';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

function cleanConnectorTitle(m) {
  if (!m) return '扩展工具';
  if (m.id === 'browser') return '网页操作';
  if (m.id === 'platform') return '个人资料库检索';
  return String(m.title || m.id).trim();
}

function resolveCitationIcon(c) {
  if (!c) return 'book';
  if (c.scope === 'all' || c.id === '__library_all__') return 'layers';
  if (c.scope === 'folder' || String(c.id || '').startsWith('__folder__:')) return 'folder';
  return 'book';
}

export function ComposerCitationStrip({ sessionId }) {
  const { skills, mcps } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const prevKeyRef = useRef(sessionKey);

  useEffect(() => {
    setActiveEquipmentSession(sessionKey);
    const migrated = migrateDraftEquipmentIfNeeded(prevKeyRef.current, sessionKey);
    prevKeyRef.current = sessionKey;
    setEquip(migrated || getSessionEquipment(sessionKey));

    return subscribeSessionEquipment(sessionKey, (next) => {
      setEquip(next);
    });
  }, [sessionKey]);

  const nonBrowserTools = useMemo(
    () => (mcps || []).filter((m) => m && m.id !== 'platform' && m.id !== 'browser'),
    [mcps],
  );

  const skillTitleMap = useMemo(() => {
    const map = new Map();
    for (const s of skills || []) map.set(s.id, s.title || s.id);
    return map;
  }, [skills]);

  const toolTitleMap = useMemo(() => {
    const map = new Map();
    for (const m of nonBrowserTools) map.set(m.id, cleanConnectorTitle(m));
    return map;
  }, [nonBrowserTools]);

  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const totalCount =
    equip.citations.length + equip.skills.length + activeNonBrowserMcps.length;

  if (totalCount === 0) return null;

  const removeCitation = (docId) => {
    const cur = getSessionEquipment(sessionKey);
    syncEquipmentToHost(sessionKey, {
      ...cur,
      citations: cur.citations.filter((c) => c.id !== docId),
    });
  };

  const removeSkill = (sid) => {
    const cur = getSessionEquipment(sessionKey);
    syncEquipmentToHost(sessionKey, {
      ...cur,
      skills: cur.skills.filter((x) => x !== sid),
    });
  };

  const removeConnector = (mid) => {
    const cur = getSessionEquipment(sessionKey);
    syncEquipmentToHost(sessionKey, {
      ...cur,
      mcps: cur.mcps.filter((x) => x !== mid),
    });
  };

  const clearAll = () => {
    const cur = getSessionEquipment(sessionKey);
    syncEquipmentToHost(sessionKey, {
      ...cur,
      citations: [],
      skills: [],
      mcps: cur.mcps.filter((x) => x === 'browser'),
    });
  };

  const hasScopeCitation = equip.citations.some(
    (c) => c.scope === 'all' || c.scope === 'folder',
  );
  const labelText =
    equip.citations.length > 0
      ? hasScopeCitation
        ? '问答范围：'
        : '当前引用：'
      : '当前已启用：';

  return (
    <div
      className="q-cite-strip"
      data-testid="composer-citation-strip"
      role="region"
      aria-label="当前会话问答范围与能力"
    >
      <span className="q-cite-strip__label">
        <Icon name={equip.citations.length > 0 ? 'book' : 'layers'} size={14} />
        <span>{labelText}</span>
      </span>

      <div className="q-cite-strip__items">
        {equip.citations.map((c) => (
          <Tag
            key={`cite-${c.id}`}
            icon={resolveCitationIcon(c)}
            className="q-cite-chip"
            onRemove={() => removeCitation(c.id)}
          >
            {c.title}
          </Tag>
        ))}

        {equip.skills.map((sid) => (
          <Tag
            key={`skill-${sid}`}
            icon="layers"
            className="q-cite-chip"
            onRemove={() => removeSkill(sid)}
          >
            {skillTitleMap.get(sid) || sid}
          </Tag>
        ))}

        {activeNonBrowserMcps.map((mid) => (
          <Tag
            key={`tool-${mid}`}
            icon="plug"
            className="q-cite-chip"
            onRemove={() => removeConnector(mid)}
          >
            {toolTitleMap.get(mid) || mid}
          </Tag>
        ))}
      </div>

      {totalCount >= 2 ? (
        <button
          type="button"
          className="q-cite-strip__clear"
          data-testid="composer-citation-clear-btn"
          onClick={clearAll}
        >
          清空
        </button>
      ) : null}
    </div>
  );
}
