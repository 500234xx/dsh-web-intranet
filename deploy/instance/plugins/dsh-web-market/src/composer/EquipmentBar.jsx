import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Icon, QinghengRoot, Tag } from '@dsh-web/ui';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  attachCitationToSession,
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

function cleanToolTitle(m) {
  if (!m) return '扩展工具';
  if (m.id === 'browser') return '网页操作';
  if (m.id === 'platform') return '知识库检索与模板';
  return String(m.title || m.id).replace(/连接器/g, '工具').trim();
}

export function EquipmentBar({ sessionId }) {
  const { skills, mcps } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuPos, setMenuPos] = useState({ top: 0, left: 0, openUp: false });

  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);
  const toolsBtnRef = useRef(null);
  const menuRef = useRef(null);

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
      fetch('api/dsh-web-browser/active-session', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId }),
      }).catch(() => {});
    }

    return subscribeSessionEquipment(sessionKey, (next) => {
      setEquip(next);
    });
  }, [sessionKey, sessionId]);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onDocDown = (e) => {
      if (
        menuRef.current &&
        !menuRef.current.contains(e.target) &&
        toolsBtnRef.current &&
        !toolsBtnRef.current.contains(e.target)
      ) {
        setMenuOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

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

  const handleToggleBrowser = () => {
    const cur = getSessionEquipment(sessionKey);
    const wasArmed = cur.mcps.includes('browser');
    toggleConnector('browser');
    if (wasArmed && typeof window.__dshCloseBrowserLive === 'function') {
      window.__dshCloseBrowserLive();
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

  const openToolsMenu = () => {
    if (menuOpen) {
      setMenuOpen(false);
      return;
    }
    if (toolsBtnRef.current) {
      const rect = toolsBtnRef.current.getBoundingClientRect();
      const openUp = rect.bottom + 300 > window.innerHeight && rect.top > 240;
      setMenuPos({
        left: Math.max(8, Math.min(rect.left, window.innerWidth - 270)),
        top: openUp ? rect.top - 6 : rect.bottom + 6,
        openUp,
      });
    }
    setMenuOpen(true);
  };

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
    for (const m of nonBrowserTools) map.set(m.id, cleanToolTitle(m));
    return map;
  }, [nonBrowserTools]);

  const browserArmed = equip.mcps.includes('browser');
  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const activeToolsCount = equip.skills.length + activeNonBrowserMcps.length;
  const hasToolsDropdown = (skills && skills.length > 0) || nonBrowserTools.length > 0;
  const hasChips =
    equip.citations.length > 0 || equip.skills.length > 0 || activeNonBrowserMcps.length > 0;

  return (
    <QinghengRoot>
      <div ref={barRef} className="q-equip-bar" data-testid="composer-equipment-bar">
        <button
          type="button"
          className="q-equip-btn"
          data-testid="composer-cite-library-btn"
          title="从知识库选择参考文档、制度或标准模板"
          onClick={openLibraryPicker}
        >
          <Icon name="book" size={15} />
          <span>知识库</span>
        </button>

        <button
          type="button"
          className={`q-equip-btn${browserArmed ? ' q-equip-btn--active' : ''}`}
          aria-pressed={browserArmed ? 'true' : 'false'}
          data-testid="composer-browser-toggle-btn"
          title="开启后可自动打开网页、查询公开动态并在右侧展示实时画面"
          onClick={handleToggleBrowser}
        >
          <Icon name="globe" size={15} />
          <span>网页操作</span>
        </button>

        {hasToolsDropdown ? (
          <button
            ref={toolsBtnRef}
            type="button"
            className={`q-equip-btn${activeToolsCount > 0 ? ' q-equip-btn--active' : ''}`}
            aria-expanded={menuOpen ? 'true' : 'false'}
            data-testid="composer-tools-btn"
            title="按需勾选专业办公技能与扩展工具"
            onClick={openToolsMenu}
          >
            <Icon name="layers" size={15} />
            <span>技能与工具</span>
            {activeToolsCount > 0 ? <span className="q-equip-count">{activeToolsCount}</span> : null}
          </button>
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

        {activeNonBrowserMcps.map((mid) => (
          <Tag key={`tool-${mid}`} icon="plug" onRemove={() => toggleConnector(mid)}>
            {toolTitleMap.get(mid) || mid}
          </Tag>
        ))}
      </div>

      {menuOpen && typeof document !== 'undefined'
        ? createPortal(
            <QinghengRoot className="q-portal-root">
              <div
                ref={menuRef}
                role="menu"
                aria-label="选择技能与工具"
                data-testid="composer-tools-menu"
                className="q-pop"
                style={{
                  position: 'fixed',
                  left: menuPos.left,
                  top: menuPos.openUp ? 'auto' : menuPos.top,
                  bottom: menuPos.openUp ? window.innerHeight - menuPos.top : 'auto',
                  minWidth: 256,
                  maxWidth: 320,
                }}
              >
                {skills && skills.length > 0 ? (
                  <>
                    <div className="q-combo__group">办公专业技能</div>
                    {skills.map((s) => {
                      const armed = equip.skills.includes(s.id);
                      return (
                        <button
                          key={s.id}
                          type="button"
                          role="menuitemcheckbox"
                          aria-checked={armed ? 'true' : 'false'}
                          className="q-menu-item"
                          onClick={() => toggleSkill(s.id)}
                        >
                          <Icon name={armed ? 'check' : 'layers'} size={14} />
                          <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            {s.title || s.id}
                          </span>
                        </button>
                      );
                    })}
                  </>
                ) : null}

                {skills && skills.length > 0 && nonBrowserTools.length > 0 ? (
                  <div className="q-menu-sep" />
                ) : null}

                {nonBrowserTools.length > 0 ? (
                  <>
                    <div className="q-combo__group">业务扩展工具</div>
                    {nonBrowserTools.map((m) => {
                      const armed = equip.mcps.includes(m.id);
                      return (
                        <button
                          key={m.id}
                          type="button"
                          role="menuitemcheckbox"
                          aria-checked={armed ? 'true' : 'false'}
                          className="q-menu-item"
                          onClick={() => toggleConnector(m.id)}
                        >
                          <Icon name={armed ? 'check' : 'plug'} size={14} />
                          <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            {cleanToolTitle(m)}
                          </span>
                        </button>
                      );
                    })}
                  </>
                ) : null}
              </div>
            </QinghengRoot>,
            document.body,
          )
        : null}
    </QinghengRoot>
  );
}
