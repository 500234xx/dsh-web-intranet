import React, { useEffect, useState } from 'react';
import { Avatar, QinghengRoot } from '@dsh-web/ui';
import { resolveEmployeeChar } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';

export function ReplyBadge({ sessionId, sessions }) {
  const { presets } = useRuntimeRoster();
  const [, setVer] = useState(0);

  useEffect(() => {
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => setVer((v) => v + 1));
  }, [sessions]);

  const sessionMap =
    (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
  const s = sessionId ? sessionMap[sessionId] : null;
  const pid = (s && s.projectionValues && s.projectionValues.agentPreset) || 'standard';
  const meta = presets.find((p) => p.presetId === pid) || {
    presetId: pid,
    title: pid === 'standard' ? '通用助手' : pid,
    roleTitle: '',
  };
  const char = resolveEmployeeChar(meta);

  return (
    <QinghengRoot>
      <div className="q-reply-badge" data-testid="assistant-employee-badge">
        <Avatar kind="employee" char={char} seed={meta.presetId} size="sm" />
        <span style={{ fontWeight: 600, color: 'var(--q-text-1)' }}>{meta.title}</span>
        {meta.roleTitle ? <span>{`· ${meta.roleTitle}`}</span> : null}
      </div>
    </QinghengRoot>
  );
}
