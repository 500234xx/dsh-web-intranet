import React, { useEffect, useRef, useState } from 'react';
import { Avatar, Button, QinghengRoot } from '@dsh-web/ui';
import { resolveEmployeeChar } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';

export function HeaderBadge({ sessionId, sessions }) {
  const { presets } = useRuntimeRoster();
  const [, setVer] = useState(0);
  const [popOpen, setPopOpen] = useState(false);
  const wrapRef = useRef(null);

  useEffect(() => {
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => setVer((v) => v + 1));
  }, [sessions]);

  useEffect(() => {
    if (!sessionId) return;
    fetch('api/dsh-web-market/session-equip', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ sessionId, activeOnly: true }),
    }).catch(() => {});
  }, [sessionId]);

  useEffect(() => {
    if (!popOpen || typeof document === 'undefined') return undefined;
    const onDoc = (ev) => {
      if (wrapRef.current && !wrapRef.current.contains(ev.target)) setPopOpen(false);
    };
    const onKey = (ev) => {
      if (ev.key === 'Escape') setPopOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [popOpen]);

  const sessionMap =
    (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
  const s = sessionId ? sessionMap[sessionId] : null;
  if (!s || s.blank) return null;
  const pid = (s.projectionValues && s.projectionValues.agentPreset) || 'standard';
  const meta = presets.find((p) => p.presetId === pid) || {
    presetId: pid,
    title: pid === 'standard' ? '通用助手' : pid,
    roleTitle: '当前会话身份',
    skills: [],
    mcps: ['platform'],
    playwright: false,
  };
  const char = resolveEmployeeChar(meta);

  return (
    <QinghengRoot>
      <div ref={wrapRef} className="q-emp-badge-wrap" data-testid="locked-digital-employee-badge">
        <button
          type="button"
          className="q-emp-badge"
          aria-expanded={popOpen ? 'true' : 'false'}
          onClick={() => setPopOpen((v) => !v)}
        >
          <Avatar kind="employee" char={char} seed={meta.presetId} size="sm" />
          <span>{meta.title}</span>
        </button>

        {popOpen ? (
          <div className="q-emp-pop">
            <div style={{ fontWeight: 600, color: 'var(--q-text-1)', marginBottom: 4 }}>
              {meta.title}
              {meta.roleTitle ? ` · ${meta.roleTitle}` : ''}
            </div>
            <div style={{ marginBottom: 6 }}>
              当前会话已固定该数字员工身份；如需切换其他专员，请新建对话。
            </div>
            {Array.isArray(meta.skills) && meta.skills.length > 0 ? (
              <div>{`已含技能：${meta.skills.join('、')}`}</div>
            ) : null}
            {meta.playwright ? (
              <div style={{ marginTop: 8 }}>
                <Button
                  size="sm"
                  variant="secondary"
                  icon="globe"
                  onClick={(e) => {
                    setPopOpen(false);
                    if (typeof window.__dshOpenBrowserLive === 'function') {
                      window.__dshOpenBrowserLive(e.currentTarget);
                    }
                  }}
                >
                  打开网页操作面板
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </QinghengRoot>
  );
}
