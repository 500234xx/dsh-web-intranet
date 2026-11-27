import React, { useEffect, useMemo, useRef, useState } from 'react';
import { DropdownMenu, Icon, QinghengRoot, Tag } from '@dsh-web/ui';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  attachCitationToSession,
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

function cleanConnectorTitle(m) {
  if (!m) return '连接器';
  if (m.id === 'browser') return '网页自动操作';
  if (m.id === 'platform') return '资料库检索与母版';
  return String(m.title || m.id).replace(/\bMCP\b/gi, '连接器').trim();
}

export function EquipmentBar({ sessionId }) {
  const { skills, mcps } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);

  useEffect(() => {
    setActiveEquipmentSession(sessionKey);
    const migrated = migrateDraftEquipmentIfNeeded(prevKeyRef.current, sessionKey);
    prevKeyRef.current = sessionKey;
    setEquip(migrated || getSessionEquipment(sessionKey));

    if (sessionId) {
      fetch('api/dsh-web-market/session-equip', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId, activeOnly: true }),
      }).catch(() => {});
    }

    return subscribeSessionEquipment(sessionKey, (next) => {
      setEquip(next);
    });
  }, [sessionKey, sessionId]);

  const toggleSkill = (id) => {
    const cur = getSessionEquipment(sessionKey);
    const nextSkills = cur.skills.includes(id)
      ? cur.skills.filter((x) => x !== id)
      : [...cur.skills, id];
    syncEquipmentToHost(sessionKey, { ...cur, skills: nextSkills });
  };

  const toggleConnector = (id) => {
    const cur = getSessionEquipment(sessionKey);
    const wasArmed = cur.mcps.includes(id);
    const nextMcps = wasArmed ? cur.mcps.filter((x) => x !== id) : [...cur.mcps, id];
    syncEquipmentToHost(sessionKey, { ...cur, mcps: nextMcps });
    if (id === 'browser' && !wasArmed && typeof window.__dshOpenBrowserLive === 'function') {
      window.__dshOpenBrowserLive(barRef.current || undefined);
    }
  };

  const removeCitation = (docId) => {
    const cur = getSessionEquipment(sessionKey);
    const nextCites = cur.citations.filter((c) => c.id !== docId);
    syncEquipmentToHost(sessionKey, { ...cur, citations: nextCites });
  };

  const openLibraryPicker = () => {
    if (typeof window.__dshLibraryPickModal === 'function') {
      window.__dshLibraryPickModal((picked) => {
        attachCitationToSession(picked, sessionKey);
      });
    }
  };

  const toggleableConnectors = useMemo(
    () => (mcps || []).filter((m) => m && m.id !== 'platform'),
    [mcps],
  );

  const skillMenuItems = useMemo(
    () =>
      (skills || []).map((s) => {
        const armed = equip.skills.includes(s.id);
        return {
          key: s.id,
          icon: armed ? 'check' : 'layers',
          label: s.title || s.id,
          onClick: () => toggleSkill(s.id),
        };
      }),
    [skills, equip.skills],
  );

  const connectorMenuItems = useMemo(
    () =>
      toggleableConnectors.map((m) => {
        const armed = equip.mcps.includes(m.id);
        return {
          key: m.id,
          icon: armed ? 'check' : m.id === 'browser' ? 'globe' : 'plug',
          label: cleanConnectorTitle(m),
          onClick: () => toggleConnector(m.id),
        };
      }),
    [toggleableConnectors, equip.mcps],
  );

  const skillTitleMap = useMemo(() => {
    const map = new Map();
    for (const s of skills || []) map.set(s.id, s.title || s.id);
    return map;
  }, [skills]);

  const connectorTitleMap = useMemo(() => {
    const map = new Map();
    for (const m of toggleableConnectors) map.set(m.id, cleanConnectorTitle(m));
    return map;
  }, [toggleableConnectors]);

  const hasChips =
    equip.citations.length > 0 || equip.skills.length > 0 || equip.mcps.length > 0;

  return (
    <QinghengRoot>
      <div ref={barRef} className="q-equip-bar" data-testid="composer-equipment-bar">
        <button
          type="button"
          className="q-equip-btn"
          data-testid="composer-cite-library-btn"
          title="从资料库选择参考文档或母版"
          onClick={openLibraryPicker}
        >
          <Icon name="book" size={15} />
          <span>资料库</span>
        </button>

        {skillMenuItems.length > 0 ? (
          <DropdownMenu
            align="left"
            label="选择技能"
            testId="composer-skills-menu"
            items={skillMenuItems}
            trigger={
              <button type="button" className="q-equip-btn" title="临时启用技能">
                <Icon name="layers" size={15} />
                <span>技能</span>
              </button>
            }
          />
        ) : null}

        {connectorMenuItems.length > 0 ? (
          <DropdownMenu
            align="left"
            label="选择连接器"
            testId="composer-connectors-menu"
            items={connectorMenuItems}
            trigger={
              <button type="button" className="q-equip-btn" title="临时启用连接器或网页自动操作">
                <Icon name="plug" size={15} />
                <span>连接器</span>
              </button>
            }
          />
        ) : null}

        {hasChips ? <span className="q-equip-sep" aria-hidden="true" /> : null}

        {equip.citations.map((c) => (
          <Tag key={`cite-${c.id}`} icon="book" onRemove={() => removeCitation(c.id)}>
            {c.title}
          </Tag>
        ))}

        {equip.skills.map((sid) => (
          <Tag key={`skill-${sid}`} icon="layers" onRemove={() => toggleSkill(sid)}>
            {skillTitleMap.get(sid) || sid}
          </Tag>
        ))}

        {equip.mcps.map((mid) => (
          <Tag
            key={`mcp-${mid}`}
            icon={mid === 'browser' ? 'globe' : 'plug'}
            onRemove={() => toggleConnector(mid)}
          >
            {connectorTitleMap.get(mid) || mid}
          </Tag>
        ))}
      </div>
    </QinghengRoot>
  );
}
