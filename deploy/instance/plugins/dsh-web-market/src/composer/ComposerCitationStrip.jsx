import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Icon, resolveActivePresetMeta, stripPtcSuffix } from '@dsh-web/ui';
import { resolvePresetToolBadges } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';
import { cleanToolTitle } from './EquipmentBar.jsx';

const HIDDEN_CORE_SKILLS = new Set([
  'office',
  'office-docx',
  'office-xlsx',
  'office-pptx',
  'office-pdf',
  'skill-platform-help',
  'sgcc-intranet-mail',
]);

function readSessionStripContext(sessions, sessionId) {
  const byId =
    (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
  const curSession =
    (sessionId && byId[sessionId]) ||
    Object.values(byId).find((s) => s && s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0);
  const rawPreset =
    (curSession && curSession.projectionValues && curSession.projectionValues.agentPreset) || 'standard';
  return {
    isBlank: curSession ? Boolean(curSession.blank) : true,
    activePresetId: stripPtcSuffix(rawPreset),
  };
}

function resolveCitationIcon(c) {
  if (!c) return 'book';
  if (c.scope === 'all' || c.id === '__library_all__') return 'layers';
  if (c.scope === 'folder' || String(c.id || '').startsWith('__folder__:')) return 'folder';
  return 'book';
}

function CitePill({ icon, kind, title, onRemove, children }) {
  return (
    <span className="q-cite-chip" data-kind={kind} title={title || undefined}>
      {icon ? <Icon name={icon} size={13} /> : null}
      <span className="q-cite-chip__text">{children}</span>
      {onRemove ? (
        <button
          type="button"
          className="q-cite-chip__rm"
          aria-label="移除"
          onClick={(e) => {
            e.stopPropagation();
            onRemove();
          }}
        >
          <Icon name="x" size={11} />
        </button>
      ) : null}
    </span>
  );
}

export function ComposerCitationStrip({ sessionId, sessions }) {
  const { presets, skills, mcps, workbenchPluginIds } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const [sessionCtx, setSessionCtx] = useState(() => readSessionStripContext(sessions, sessionId));
  const prevKeyRef = useRef(sessionKey);

  useEffect(() => {
    setSessionCtx(readSessionStripContext(sessions, sessionId));
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => {
      const next = readSessionStripContext(sessions, sessionId);
      setSessionCtx((prev) =>
        prev.isBlank === next.isBlank && prev.activePresetId === next.activePresetId ? prev : next,
      );
    });
  }, [sessions, sessionId]);

  useEffect(() => {
    setActiveEquipmentSession(sessionKey);
    const migrated = migrateDraftEquipmentIfNeeded(prevKeyRef.current, sessionKey);
    prevKeyRef.current = sessionKey;
    setEquip(migrated || getSessionEquipment(sessionKey));

    return subscribeSessionEquipment(sessionKey, (next) => {
      setEquip(next);
    });
  }, [sessionKey]);

  const activePresetMeta = useMemo(
    () => resolveActivePresetMeta(sessionCtx.activePresetId, presets),
    [sessionCtx.activePresetId, presets],
  );

  const presetToolBadges = useMemo(
    () => resolvePresetToolBadges(activePresetMeta, { skills, mcps, workbenchPluginIds }),
    [activePresetMeta, skills, mcps, workbenchPluginIds],
  );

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
    for (const m of nonBrowserTools) map.set(m.id, cleanToolTitle(m, '扩展工具'));
    return map;
  }, [nonBrowserTools]);

  const hiddenSkillIds = useMemo(
    () =>
      new Set([
        ...HIDDEN_CORE_SKILLS,
        ...((activePresetMeta && Array.isArray(activePresetMeta.skills) && activePresetMeta.skills) || []),
      ]),
    [activePresetMeta],
  );

  const visibleSkills = useMemo(
    () => equip.skills.filter((sid) => sid && !hiddenSkillIds.has(sid)),
    [equip.skills, hiddenSkillIds],
  );

  const activeNonBrowserMcps = useMemo(
    () => equip.mcps.filter((id) => id && id !== 'browser' && id !== 'platform'),
    [equip.mcps],
  );

  const extraCount =
    equip.citations.length + visibleSkills.length + activeNonBrowserMcps.length;
  const showPresetSummary = sessionCtx.isBlank && presetToolBadges.length > 0;

  if (!showPresetSummary && extraCount === 0) return null;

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
      skills: cur.skills.filter((sid) => sid === 'sgcc-intranet-mail'),
      mcps: cur.mcps.filter((x) => x === 'browser'),
    });
  };

  const hasScopeCitation = equip.citations.some(
    (c) => c.scope === 'all' || c.scope === 'folder',
  );
  const labelText =
    equip.citations.length > 0
      ? hasScopeCitation
        ? '问答范围'
        : '引用'
      : '已加挂';

  const maxInlinePresetTools = 4;
  const visiblePresetTools = presetToolBadges.slice(0, maxInlinePresetTools);
  const overflowPresetTools = presetToolBadges.slice(maxInlinePresetTools);

  return (
    <div
      className="q-cite-strip"
      data-testid="composer-citation-strip"
      role="region"
      aria-label="当前数字员工工具与会话附加能力"
    >
      {showPresetSummary ? (
        <div
          className="q-cite-strip__preset-row"
          data-testid="composer-preset-tools"
          data-preset-id={activePresetMeta.presetId}
        >
          <span className="q-cite-strip__preset">
            <Icon name="layers" size={12} />
            <span>{activePresetMeta.title}</span>
          </span>
          {visiblePresetTools.map((label) => (
            <CitePill key={`preset-tool-${label}`} kind="preset-tool">
              {label}
            </CitePill>
          ))}
          {overflowPresetTools.length > 0 ? (
            <CitePill
              kind="preset-more"
              title={`全部已装配工具：${presetToolBadges.join('、')}`}
            >
              +{overflowPresetTools.length}
            </CitePill>
          ) : null}
        </div>
      ) : null}

      {showPresetSummary && extraCount > 0 ? (
        <span className="q-cite-strip__sep" aria-hidden="true" />
      ) : null}

      {extraCount > 0 ? (
        <>
          {!showPresetSummary ? (
            <span className="q-cite-strip__label">
              <Icon name={equip.citations.length > 0 ? 'book' : 'layers'} size={13} />
              <span>{labelText}</span>
            </span>
          ) : null}

          <div className="q-cite-strip__items">
            {equip.citations.map((c) => (
              <CitePill
                key={`cite-${c.id}`}
                icon={resolveCitationIcon(c)}
                kind="citation"
                onRemove={() => removeCitation(c.id)}
              >
                {c.title}
              </CitePill>
            ))}

            {visibleSkills.map((sid) => (
              <CitePill
                key={`skill-${sid}`}
                icon="layers"
                kind="skill"
                onRemove={() => removeSkill(sid)}
              >
                {skillTitleMap.get(sid) || sid}
              </CitePill>
            ))}

            {activeNonBrowserMcps.map((mid) => (
              <CitePill
                key={`tool-${mid}`}
                icon="plug"
                kind="tool"
                onRemove={() => removeConnector(mid)}
              >
                {toolTitleMap.get(mid) || mid}
              </CitePill>
            ))}
          </div>

          {extraCount >= 2 ? (
            <button
              type="button"
              className="q-cite-strip__clear"
              data-testid="composer-citation-clear-btn"
              onClick={clearAll}
            >
              清空
            </button>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
