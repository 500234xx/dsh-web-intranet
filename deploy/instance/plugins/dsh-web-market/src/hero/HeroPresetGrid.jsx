import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Avatar,
  Icon,
  Skeleton,
  expectedUrlUser,
  fillComposerInput,
  getInspectContext,
  greetingNow,
  platformFetch,
  stripPtcSuffix,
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
  fillComposerInput(promptText);
}

function resolveHeroSessionTarget(sessions, sessionId) {
  const sessionMap =
    (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
  const curSession =
    (sessionId && sessionMap[sessionId]) ||
    Object.values(sessionMap).find((s) => s && s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0);
  const rawPreset =
    (curSession && curSession.projectionValues && curSession.projectionValues.agentPreset) || 'standard';
  const isBlank = curSession ? Boolean(curSession.blank) : true;
  return {
    targetSessionId: (curSession && curSession.id) || sessionId || '',
    activePresetId: stripPtcSuffix(rawPreset),
    isBlank,
  };
}

export function HeroPresetGrid({ sessionId, sessions, remote, uiWorkspace }) {
  const { presets, loading } = useRuntimeRoster();
  const hostTheme = useHostTheme();
  const showSkel = useDelayedLoading(loading, 300);
  const displayName = useDisplayName();
  const [heroTarget, setHeroTarget] = useState(() => resolveHeroSessionTarget(sessions, sessionId));
  const [belowMount, setBelowMount] = useState(null);

  useEffect(() => {
    setHeroTarget(resolveHeroSessionTarget(sessions, sessionId));
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => {
      const next = resolveHeroSessionTarget(sessions, sessionId);
      setHeroTarget((prev) =>
        prev.targetSessionId === next.targetSessionId &&
        prev.activePresetId === next.activePresetId &&
        prev.isBlank === next.isBlank
          ? prev
          : next,
      );
    });
  }, [sessions, sessionId]);

  useEffect(() => {
    if (typeof document === 'undefined' || !heroTarget.isBlank) {
      setBelowMount(null);
      return undefined;
    }
    let mountNode = null;
    const ensureMount = () => {
      const card = document.querySelector('[data-composer-card]');
      const seat = document.querySelector('[data-composer-seat]');
      const hostParent = (card && card.parentElement) || seat;
      if (!hostParent) return false;
      let existing = hostParent.querySelector(':scope > .q-hero-starters-mount');
      if (!existing) {
        existing = document.createElement('div');
        existing.className = 'q-hero-starters-mount';
        if (card && card.parentElement) {
          const dock = card.parentElement.querySelector(':scope > [data-composer-dock]');
          (dock || card).insertAdjacentElement('afterend', existing);
        } else if (seat) {
          seat.appendChild(existing);
        }
      }
      mountNode = existing;
      setBelowMount((prev) => (prev === existing ? prev : existing));
      return true;
    };
    ensureMount();
    let obs = null;
    if (typeof MutationObserver !== 'undefined' && document.body) {
      obs = new MutationObserver(() => {
        if (!mountNode || !mountNode.isConnected) {
          ensureMount();
        }
      });
      obs.observe(document.body, { childList: true, subtree: true });
    }
    return () => {
      if (obs) obs.disconnect();
      if (mountNode && mountNode.parentNode) {
        mountNode.parentNode.removeChild(mountNode);
      }
      setBelowMount(null);
    };
  }, [heroTarget.isBlank]);

  useEffect(() => {
    if (belowMount) {
      belowMount.setAttribute('data-theme', hostTheme);
    }
  }, [belowMount, hostTheme]);

  const activePresetId = heroTarget.activePresetId;
  const matchedActiveMeta = presets.find((p) => p.presetId === activePresetId);
  const activeMeta = matchedActiveMeta || presets[0] || DEFAULT_PRESETS[0];
  const fallbackPreset = DEFAULT_PRESETS.find((p) => p.presetId === activePresetId) || DEFAULT_PRESETS[0];
  const activeStarters =
    activeMeta && Array.isArray(activeMeta.starterPrompts) && activeMeta.starterPrompts.length > 0
      ? activeMeta.starterPrompts
      : fallbackPreset.starterPrompts || [];

  useEffect(() => {
    if (loading || activePresetId === 'standard' || matchedActiveMeta || presets.length === 0) {
      return;
    }
    const sid = heroTarget.targetSessionId || sessionId;
    const agentPresets = remote && remote.agentPresets;
    if (sid && agentPresets && typeof agentPresets.select === 'function') {
      Promise.resolve(agentPresets.select(sid, 'standard')).catch(() => {});
    }
  }, [loading, activePresetId, matchedActiveMeta, presets.length, heroTarget.targetSessionId, sessionId, remote]);

  const onPickPreset = async (targetId) => {
    const nextId = targetId === activePresetId && targetId !== 'standard' ? 'standard' : targetId;
    await ensureBlankSessionWithPreset({ sessions, uiWorkspace, remote }, nextId);
  };

  const inspectCtx = getInspectContext();
  const targetOwner = (inspectCtx && inspectCtx.targetOwner) || expectedUrlUser();
  const isInspectMode = Boolean(
    (inspectCtx && inspectCtx.active) ||
      (typeof window !== 'undefined' && /[#&?]inspect_session=/.test(String(window.location.hash || ''))),
  );
  const greetingText = isInspectMode
    ? `只读巡检视图 · 成员 ${targetOwner || '当前实例'}`
    : displayName
      ? `${greetingNow()}，${displayName}`
      : greetingNow();
  const baseSlice = presets.slice(0, 9);
  const visiblePresets =
    baseSlice.some((p) => p.presetId === activePresetId) || !matchedActiveMeta
      ? baseSlice
      : [...baseSlice.slice(0, 8), matchedActiveMeta];

  const startersList =
    heroTarget.isBlank && activeStarters.length > 0 ? (
      <div className="q-hero-starters-below" data-testid="hero-starter-prompts">
        {activeStarters.slice(0, 4).map((sp, i) => (
          <button
            key={i}
            type="button"
            className="q-hero-starter"
            data-testid={`hero-starter-chip-${i}`}
            title={sp}
            onClick={() => fillComposerStarter(sp)}
          >
            <span className="q-hero-starter__text">{sp}</span>
            <span className="q-hero-starter__arrow" aria-hidden="true">
              <Icon name="arrowUpRight" size={14} />
            </span>
          </button>
        ))}
      </div>
    ) : null;

  return (
    <>
      <div className="q-hero-wrap" data-theme={hostTheme} data-testid="digital-employee-hero-cards">
        <div className="q-hero-greeting" data-testid="hero-greeting">
          {greetingText}
        </div>

        {showSkel && (!visiblePresets || visiblePresets.length === 0) ? (
          <div className="q-hero-grid" data-count={visiblePresets.length}>
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} style={{ padding: '12px 14px', display: 'grid', gap: 8 }}>
                <Skeleton width="64%" height={15} />
                <Skeleton width="88%" height={12} />
              </div>
            ))}
          </div>
        ) : (
          <div className="q-hero-grid" data-count={visiblePresets.length}>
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
      </div>
      {startersList ? (belowMount ? createPortal(startersList, belowMount) : startersList) : null}
    </>
  );
}
