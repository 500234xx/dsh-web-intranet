import React, { memo, useEffect, useState } from 'react';
import { avatarSlot, stripPtcSuffix } from '@dsh-web/ui';
import { resolveEmployeeChar } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';

function readHeaderSessionState(sessions, sessionId) {
  if (!sessionId || !sessions || !sessions.list || !sessions.list.getSnapshot) {
    return { visible: false, presetId: 'standard' };
  }
  const s = (sessions.list.getSnapshot().byId || {})[sessionId];
  if (!s || s.blank) return { visible: false, presetId: 'standard' };
  const rawPreset = (s.projectionValues && s.projectionValues.agentPreset) || 'standard';
  return {
    visible: true,
    presetId: stripPtcSuffix(rawPreset),
  };
}

// 会话顶栏极轻量只读数字员工标注（对齐上游原生 AgentPresetLabel：22px 无框浅灰，@container <= 540px 自动隐藏让位）
export const HeaderBadge = memo(function HeaderBadge({ sessionId, sessions }) {
  const { presets } = useRuntimeRoster();
  const [snap, setSnap] = useState(() => readHeaderSessionState(sessions, sessionId));

  useEffect(() => {
    setSnap(readHeaderSessionState(sessions, sessionId));
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => {
      const next = readHeaderSessionState(sessions, sessionId);
      setSnap((prev) =>
        prev.visible === next.visible && prev.presetId === next.presetId ? prev : next,
      );
    });
  }, [sessions, sessionId]);

  if (!snap.visible) return null;

  const pid = snap.presetId;
  const meta = presets.find((p) => p.presetId === pid) || {
    presetId: pid,
    title: pid === 'standard' ? '通用助手' : pid,
    roleTitle: '',
  };
  const char = resolveEmployeeChar(meta);
  const slot = avatarSlot(meta.presetId || meta.title || char);
  const tip = [meta.title, meta.roleTitle].filter(Boolean).join(' · ');

  return (
    <span
      className="q-header-preset"
      data-testid="locked-digital-employee-badge"
      data-preset-id={meta.presetId}
      data-active-preset-id={meta.presetId}
      title={tip || undefined}
    >
      <span className="q-header-preset__dot" data-slot={slot} aria-hidden="true">
        {char}
      </span>
      <span className="q-header-preset__name">{meta.title}</span>
    </span>
  );
});
