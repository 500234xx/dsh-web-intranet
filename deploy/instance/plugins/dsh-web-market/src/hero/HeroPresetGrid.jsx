import React, { useEffect, useState } from 'react';
import {
  Avatar,
  Icon,
  Skeleton,
  greetingNow,
  platformFetch,
  useDelayedLoading,
  useHostTheme,
} from '@dsh-web/ui';
import { DEFAULT_PRESETS, PBASE, resolveEmployeeChar } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';

let cachedDisplayName = '';

function readSharedCachedName() {
  if (cachedDisplayName) return cachedDisplayName;
  const sharedMe = globalThis.__dshNavIdentityState && globalThis.__dshNavIdentityState.cachedMe;
  const dn = (sharedMe && (sharedMe.display_name || sharedMe.username)) || '';
  if (dn) cachedDisplayName = dn;
  return cachedDisplayName;
}

function useDisplayName() {
  const [name, setName] = useState(readSharedCachedName);
  useEffect(() => {
    const existing = readSharedCachedName();
    if (existing) {
      if (existing !== name) setName(existing);
      return undefined;
    }
    let cancelled = false;
    platformFetch(PBASE, '/api/whoami')
      .then((me) => {
        const dn = (me && (me.display_name || me.username)) || '';
        if (dn) {
          cachedDisplayName = dn;
          if (!cancelled) setName(dn);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  return name;
}

function fillComposerStarter(promptText) {
  if (typeof document === 'undefined') return;
  const ce =
    document.querySelector('[data-composer-seat] [contenteditable="true"]') ||
    document.querySelector('[contenteditable="true"][role="textbox"]') ||
    document.querySelector('[contenteditable="true"]');
  if (ce) {
    ce.focus();
    try {
      const sel = window.getSelection && window.getSelection();
      if (sel && document.createRange) {
        const range = document.createRange();
        range.selectNodeContents(ce);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      const ok =
        typeof document.execCommand === 'function' &&
        document.execCommand('insertText', false, promptText);
      if (!ok) {
        ce.textContent = promptText;
        ce.dispatchEvent(
          typeof InputEvent === 'function'
            ? new InputEvent('input', { bubbles: true, inputType: 'insertText', data: promptText })
            : new Event('input', { bubbles: true }),
        );
      }
    } catch {
      ce.textContent = promptText;
      ce.dispatchEvent(new Event('input', { bubbles: true }));
    }
    return;
  }
  const ta = document.querySelector('textarea');
  if (!ta) return;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
  if (setter) setter.call(ta, promptText);
  else ta.value = promptText;
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  ta.focus();
}

function resolveHeroSessionTarget(sessions, sessionId) {
  const sessionMap =
    (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
  const curSession =
    (sessionId && sessionMap[sessionId]) ||
    Object.values(sessionMap).find((s) => s && s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0);
  return {
    targetSessionId: (curSession && curSession.id) || sessionId || '',
    activePresetId:
      (curSession && curSession.projectionValues && curSession.projectionValues.agentPreset) || 'standard',
  };
}

export function HeroPresetGrid({ sessionId, sessions, remote, uiWorkspace }) {
  const { presets, loading } = useRuntimeRoster();
  const hostTheme = useHostTheme();
  const showSkel = useDelayedLoading(loading, 300);
  const displayName = useDisplayName();
  const [heroTarget, setHeroTarget] = useState(() => resolveHeroSessionTarget(sessions, sessionId));

  useEffect(() => {
    setHeroTarget(resolveHeroSessionTarget(sessions, sessionId));
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => {
      const next = resolveHeroSessionTarget(sessions, sessionId);
      setHeroTarget((prev) =>
        prev.targetSessionId === next.targetSessionId && prev.activePresetId === next.activePresetId
          ? prev
          : next,
      );
    });
  }, [sessions, sessionId]);

  const activePresetId = heroTarget.activePresetId;
  const activeMeta = presets.find((p) => p.presetId === activePresetId) || presets[0] || DEFAULT_PRESETS[0];
  const fallbackPreset = DEFAULT_PRESETS.find((p) => p.presetId === activePresetId) || DEFAULT_PRESETS[0];
  const activeStarters =
    activeMeta && Array.isArray(activeMeta.starterPrompts) && activeMeta.starterPrompts.length > 0
      ? activeMeta.starterPrompts
      : fallbackPreset.starterPrompts || [];

  const onPickPreset = async (targetId) => {
    const nextId = targetId === activePresetId && targetId !== 'standard' ? 'standard' : targetId;
    try {
      const sid = heroTarget.targetSessionId || sessionId;
      const agentPresets = remote && remote.agentPresets;
      if (sid && agentPresets && typeof agentPresets.select === 'function') {
        const res = await agentPresets.select(sid, nextId);
        if (res && res.ok !== false) return;
      }
      await ensureBlankSessionWithPreset({ sessions, uiWorkspace, remote }, nextId);
    } catch {
      await ensureBlankSessionWithPreset({ sessions, uiWorkspace, remote }, nextId);
    }
  };

  const greetingText = displayName ? `${greetingNow()}，${displayName}` : greetingNow();
  const visiblePresets = presets.slice(0, 9);

  return (
    <div className="q-hero-wrap" data-theme={hostTheme} data-testid="digital-employee-hero-cards">
      <div className="q-hero-greeting" data-testid="hero-greeting">
        {greetingText}
      </div>

      {showSkel && (!visiblePresets || visiblePresets.length === 0) ? (
        <div className="q-hero-grid">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div key={idx} style={{ padding: '12px 14px', display: 'grid', gap: 8 }}>
              <Skeleton width="64%" height={15} />
              <Skeleton width="88%" height={12} />
            </div>
          ))}
        </div>
      ) : (
        <div className="q-hero-grid">
          {visiblePresets.map((p) => {
            const isSel = p.presetId === activePresetId;
            const char = resolveEmployeeChar(p);
            const desc = p.roleTitle || p.description || '';
            const hoverTitle = [p.title, p.description || p.roleTitle].filter(Boolean).join(' — ');
            return (
              <button
                key={p.presetId}
                type="button"
                aria-pressed={isSel ? 'true' : 'false'}
                className="q-hero-card"
                data-testid={`hero-preset-card-${p.presetId}`}
                title={hoverTitle}
                onClick={() => onPickPreset(p.presetId)}
              >
                <Avatar kind="employee" char={char} seed={p.presetId} />
                <div className="q-hero-card__body">
                  <div className="q-hero-card__title">{p.title}</div>
                  <div className="q-hero-card__desc">{desc}</div>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {activeStarters.length > 0 ? (
        <div className="q-hero-starters" data-testid="hero-starter-prompts">
          {activeStarters.slice(0, 3).map((sp, i) => (
            <button
              key={i}
              type="button"
              className="q-hero-starter"
              data-testid={`hero-starter-chip-${i}`}
              onClick={() => fillComposerStarter(sp)}
            >
              <span className="q-nowrap" style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {sp}
              </span>
              <Icon name="chevronRight" size={13} />
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
