import React, { useEffect, useMemo, useRef, useState } from 'react';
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
import { DEFAULT_PRESETS, PBASE, resolveEmployeeChar, resolvePresetToolBadges } from '../defaults.js';
import { resolvePresetTierRank, useRuntimeRoster } from '../runtimeBus.js';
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
  const { presets, skills, mcps, workbenchPluginIds, loading } = useRuntimeRoster();
  const hostTheme = useHostTheme();
  const showSkel = useDelayedLoading(loading, 300);
  const displayName = useDisplayName();
  const [heroTarget, setHeroTarget] = useState(() => resolveHeroSessionTarget(sessions, sessionId));
  const [capMount, setCapMount] = useState(null);
  const [belowMount, setBelowMount] = useState(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const pickerRef = useRef(null);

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
    if (!menuOpen || typeof document === 'undefined') return undefined;
    const onPointerDown = (ev) => {
      if (pickerRef.current && pickerRef.current.contains(ev.target)) return;
      setMenuOpen(false);
    };
    const onKeyDown = (ev) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        setMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [menuOpen]);

  useEffect(() => {
    if (typeof document === 'undefined' || !heroTarget.isBlank) {
      setCapMount(null);
      setBelowMount(null);
      return undefined;
    }
    let capNode = null;
    let belowNode = null;
    const ensureMounts = () => {
      const card = document.querySelector('[data-composer-card]');
      const seat = document.querySelector('[data-composer-seat]');
      if (card) {
        let existingCap = card.querySelector(':scope > .q-composer-cap-mount');
        if (!existingCap) {
          existingCap = document.createElement('div');
          existingCap.className = 'q-composer-cap-mount';
          card.insertBefore(existingCap, card.firstChild);
        } else if (card.firstElementChild !== existingCap) {
          card.insertBefore(existingCap, card.firstChild);
        }
        capNode = existingCap;
        setCapMount((prev) => (prev === existingCap ? prev : existingCap));
      }
      const hostParent = (card && card.parentElement) || seat;
      if (hostParent) {
        let existingBelow = hostParent.querySelector(':scope > .q-hero-starters-mount');
        if (!existingBelow) {
          existingBelow = document.createElement('div');
          existingBelow.className = 'q-hero-starters-mount';
          if (card && card.parentElement) {
            const dock = card.parentElement.querySelector(':scope > [data-composer-dock]');
            (dock || card).insertAdjacentElement('afterend', existingBelow);
          } else if (seat) {
            seat.appendChild(existingBelow);
          }
        }
        belowNode = existingBelow;
        setBelowMount((prev) => (prev === existingBelow ? prev : existingBelow));
      }
      return Boolean(capNode || belowNode);
    };
    ensureMounts();
    let obs = null;
    if (typeof MutationObserver !== 'undefined' && document.body) {
      obs = new MutationObserver(() => {
        const card = document.querySelector('[data-composer-card]');
        if (
          !belowNode ||
          !belowNode.isConnected ||
          (card && (!capNode || !capNode.isConnected || card.firstElementChild !== capNode))
        ) {
          ensureMounts();
        }
      });
      obs.observe(document.body, { childList: true, subtree: true });
    }
    return () => {
      if (obs) obs.disconnect();
      if (capNode && capNode.parentNode) {
        capNode.parentNode.removeChild(capNode);
      }
      if (belowNode && belowNode.parentNode) {
        belowNode.parentNode.removeChild(belowNode);
      }
      setCapMount(null);
      setBelowMount(null);
    };
  }, [heroTarget.isBlank]);

  useEffect(() => {
    if (capMount) {
      capMount.setAttribute('data-theme', hostTheme);
    }
    if (belowMount) {
      belowMount.setAttribute('data-theme', hostTheme);
    }
  }, [capMount, belowMount, hostTheme]);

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
    setMenuOpen(false);
    if (!targetId || targetId === activePresetId) return;
    await ensureBlankSessionWithPreset({ sessions, uiWorkspace, remote }, targetId);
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

  const { generalPresets, extendedPresets } = useMemo(() => {
    const general = [];
    const extended = [];
    for (const p of presets || []) {
      if (!p || !p.presetId) continue;
      if (resolvePresetTierRank(p) <= 1) general.push(p);
      else extended.push(p);
    }
    return { generalPresets: general, extendedPresets: extended };
  }, [presets]);

  const activeChar = resolveEmployeeChar(activeMeta);
  const presetToolBadges = useMemo(
    () => resolvePresetToolBadges(activeMeta, { skills, mcps, workbenchPluginIds }),
    [activeMeta, skills, mcps, workbenchPluginIds],
  );
  const visiblePresetTools = presetToolBadges.slice(0, 4);
  const overflowPresetTools = presetToolBadges.slice(4);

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

  const renderMenuOption = (p) => {
    const isSel = p.presetId === activePresetId;
    const char = resolveEmployeeChar(p);
    return (
      <button
        key={p.presetId}
        type="button"
        role="option"
        aria-selected={isSel ? 'true' : 'false'}
        className={`q-hero-picker__item${isSel ? ' is-selected' : ''}`}
        data-testid={`hero-preset-option-${p.presetId}`}
        onClick={() => onPickPreset(p.presetId)}
      >
        <Avatar kind="employee" char={char} seed={p.presetId} size="sm" />
        <span className="q-hero-picker__name">{p.title}</span>
        {isSel ? (
          <span className="q-hero-picker__check" aria-hidden="true">
            <Icon name="check" size={14} />
          </span>
        ) : null}
      </button>
    );
  };

  const composerCap = heroTarget.isBlank ? (
    <div
      className="q-composer-cap"
      data-testid="composer-integrated-header"
      onMouseDown={(e) => e.stopPropagation()}
    >
      <div className="q-composer-cap__info">
        <Avatar kind="employee" char={activeChar} seed={activeMeta.presetId} size="sm" />
        <span className="q-composer-cap__title">{activeMeta.title}</span>
        {presetToolBadges.length > 0 ? (
          <span
            className="q-composer-cap__tools"
            data-testid="composer-preset-tools"
            data-preset-id={activeMeta.presetId}
            title={`已装配能力：${presetToolBadges.join('、')}`}
          >
            · {visiblePresetTools.join(' · ')}
            {overflowPresetTools.length > 0 ? ` +${overflowPresetTools.length}` : ''}
          </span>
        ) : null}
      </div>

      {showSkel && (!presets || presets.length === 0) ? (
        <div style={{ width: 88, flexShrink: 0 }}>
          <Skeleton width="100%" height={26} />
        </div>
      ) : (
        <div className="q-hero-picker" ref={pickerRef}>
          <button
            type="button"
            className={`q-composer-cap__switch${menuOpen ? ' is-open' : ''}`}
            data-testid="hero-preset-dropdown"
            aria-haspopup="listbox"
            aria-expanded={menuOpen ? 'true' : 'false'}
            aria-label={`当前数字员工：${activeMeta.title}，点击切换助手`}
            disabled={isInspectMode}
            onClick={() => {
              if (!isInspectMode) setMenuOpen((v) => !v);
            }}
          >
            <span>切换助手</span>
            <span className="q-hero-picker__caret" aria-hidden="true">
              <Icon name="chevronDown" size={13} />
            </span>
          </button>

          {menuOpen ? (
            <div
              className="q-hero-picker__menu"
              role="listbox"
              aria-label="切换数字员工"
              data-testid="hero-preset-menu"
            >
              {generalPresets.map(renderMenuOption)}
              {extendedPresets.length > 0 && generalPresets.length > 0 ? (
                <div className="q-hero-picker__divider" role="separator" />
              ) : null}
              {extendedPresets.map(renderMenuOption)}
            </div>
          ) : null}
        </div>
      )}
    </div>
  ) : null;

  return (
    <>
      <div className="q-hero-wrap" data-theme={hostTheme} data-testid="digital-employee-hero-cards">
        <div className="q-hero-greeting" data-testid="hero-greeting">
          {greetingText}
        </div>
      </div>
      {composerCap ? (capMount ? createPortal(composerCap, capMount) : composerCap) : null}
      {startersList ? (belowMount ? createPortal(startersList, belowMount) : startersList) : null}
    </>
  );
}
