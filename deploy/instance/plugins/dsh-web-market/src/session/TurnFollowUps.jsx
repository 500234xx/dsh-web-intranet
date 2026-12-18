import React, { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Icon,
  getInspectContext,
  platformFetch,
  resolveActivePresetMeta,
  stripPtcSuffix,
  submitComposerInput,
} from '@dsh-web/ui';
import { PBASE } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';

const FOLLOWUP_MEM_CACHE = new Map();
const FOLLOWUP_INFLIGHT = new Map();
const STORAGE_PREFIX = 'dsh:followups:v1:';

function readCachedSuggestions(cacheKey) {
  if (!cacheKey) return null;
  if (FOLLOWUP_MEM_CACHE.has(cacheKey)) {
    return FOLLOWUP_MEM_CACHE.get(cacheKey);
  }
  try {
    if (typeof sessionStorage !== 'undefined') {
      const raw = sessionStorage.getItem(STORAGE_PREFIX + cacheKey);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          FOLLOWUP_MEM_CACHE.set(cacheKey, parsed);
          return parsed;
        }
      }
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function writeCachedSuggestions(cacheKey, items) {
  if (!cacheKey || !Array.isArray(items)) return;
  FOLLOWUP_MEM_CACHE.set(cacheKey, items);
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem(STORAGE_PREFIX + cacheKey, JSON.stringify(items));
    }
  } catch {
    // ignore storage quota errors
  }
}

function readSessionPresetId(sessions, sessionId) {
  if (!sessionId || !sessions || !sessions.list || !sessions.list.getSnapshot) {
    return 'standard';
  }
  const s = (sessions.list.getSnapshot().byId || {})[sessionId];
  const raw = (s && s.projectionValues && s.projectionValues.agentPreset) || 'standard';
  return stripPtcSuffix(raw);
}

// 仅用于兼容回放旧版历史会话中的后台记忆反思轮次（现役 dsh-prime-memory 纯后台零前台插队）
function isMemoryBackgroundTurn(snapshot, turnNum) {
  if (!snapshot || !snapshot.locations || !snapshot.nodes) return false;
  const keys =
    typeof snapshot.locations.getTurn === 'function' ? snapshot.locations.getTurn(turnNum) : [];
  if (!Array.isArray(keys) || keys.length === 0) return false;
  let hasHumanUser = false;
  let hasMeowMarker = false;
  for (const key of keys) {
    const node = snapshot.nodes.get(key);
    if (!node) continue;
    const loc = node.location;
    const tLoc = loc && (loc.kind === 'turn' || loc.kind === 'step') ? loc.turn : null;
    const opening =
      tLoc && tLoc.data && typeof tLoc.data.get === 'function'
        ? tLoc.data.get('dsh-turn-opening')
        : null;
    if (opening && opening.isMemoryBgTurn) return true;

    const src = node.data && node.data.source;
    if (node.kind === 'user' && src && src.kind === 'user') {
      hasHumanUser = true;
    }
    if (
      src &&
      (src.plugin === 'meow-memory' || String(src.kind || '').includes('meow-memory'))
    ) {
      hasMeowMarker = true;
    }
    if (node.kind === 'user' || node.kind === 'turn-trigger' || node.kind === 'context') {
      const blocks = Array.isArray(node.data && node.data.content) ? node.data.content : [];
      const text = blocks
        .map((b) => (b && typeof b.text === 'string' ? b.text : ''))
        .join('\n')
        .trimStart();
      if (text.startsWith('[meow-memory-reflect]') || text.startsWith('[meow-memory-dream]')) {
        hasMeowMarker = true;
      }
    }
  }
  return hasMeowMarker && !hasHumanUser;
}

function selectEncodedTurnState(snapshot, turnLoc) {
  const turnNum = turnLoc && typeof turnLoc.turn === 'number' ? turnLoc.turn : -1;
  if (turnNum < 0 || !snapshot || !snapshot.timeline || !snapshot.locations || !snapshot.nodes) {
    return '0|0||';
  }
  if (isMemoryBackgroundTurn(snapshot, turnNum)) {
    return '0|0||';
  }
  const order = Array.isArray(snapshot.timeline.turnOrder) ? snapshot.timeline.turnOrder : [];
  let latestRealTurn = -1;
  for (let i = order.length - 1; i >= 0; i -= 1) {
    const candidate = order[i];
    if (typeof candidate === 'number' && !isMemoryBackgroundTurn(snapshot, candidate)) {
      latestRealTurn = candidate;
      break;
    }
  }
  if (latestRealTurn !== turnNum) {
    return '0|0||';
  }

  const endKind = String(
    (turnLoc.end &&
      turnLoc.end.data &&
      turnLoc.end.data.reason &&
      turnLoc.end.data.reason.kind) ||
      '',
  );
  const closedOk =
    turnLoc.status === 'closed' &&
    endKind !== 'aborted' &&
    endKind !== 'interrupted' &&
    endKind !== 'error';

  if (!closedOk) {
    return '1|0||';
  }

  const keys =
    typeof snapshot.locations.getTurn === 'function' ? snapshot.locations.getTurn(turnNum) : [];
  const userParts = [];
  const assistantParts = [];
  for (const key of keys || []) {
    const node = snapshot.nodes.get(key);
    if (!node || !node.data) continue;
    if (
      (node.kind === 'user' || node.kind === 'steering') &&
      node.data.source &&
      node.data.source.kind === 'user'
    ) {
      const blocks = Array.isArray(node.data.content) ? node.data.content : [];
      for (const b of blocks) {
        if (b && b.type === 'text' && typeof b.text === 'string' && b.text.trim()) {
          userParts.push(b.text.trim());
        }
      }
    } else if (node.kind === 'assistant-step') {
      const blocks = Array.isArray(node.data.blocks) ? node.data.blocks : [];
      for (const b of blocks) {
        if (b && b.kind === 'text' && typeof b.text === 'string' && b.text.trim()) {
          assistantParts.push(b.text.trim());
        }
      }
    }
  }

  const userText = userParts.join('\n').slice(0, 800);
  const assistantText = assistantParts.join('\n').slice(0, 1800);
  return `1|1|${userText}\u0000${assistantText}`;
}

const useFallbackTurnChat = () => '0|0||';

export const TurnFollowUps = memo(function TurnFollowUps({
  turn,
  seq,
  sessionId,
  sessions,
  useChat,
}) {
  const { presets } = useRuntimeRoster();
  const markerRef = useRef(null);
  const useChatHook = typeof useChat === 'function' ? useChat : useFallbackTurnChat;
  const encoded = useChatHook((snapshot) => selectEncodedTurnState(snapshot, turn));

  const parsed = useMemo(() => {
    const firstSep = encoded.indexOf('|');
    const secondSep = encoded.indexOf('|', firstSep + 1);
    const isLatestReal = encoded.slice(0, firstSep) === '1';
    const closedOk = encoded.slice(firstSep + 1, secondSep) === '1';
    const payload = encoded.slice(secondSep + 1);
    const nulIdx = payload.indexOf('\u0000');
    const userText = nulIdx >= 0 ? payload.slice(0, nulIdx) : '';
    const assistantText = nulIdx >= 0 ? payload.slice(nulIdx + 1) : '';
    return { isLatestReal, closedOk, userText, assistantText };
  }, [encoded]);

  const turnNum = turn && typeof turn.turn === 'number' ? turn.turn : -1;
  const endSeq = (turn && turn.end && turn.end.seq) || seq || 0;
  const cacheKey =
    sessionId && turnNum >= 0 && endSeq ? `${sessionId}:${turnNum}:${endSeq}` : '';

  const [suggestions, setSuggestions] = useState(() => readCachedSuggestions(cacheKey) || []);

  useLayoutEffect(() => {
    const el = markerRef.current;
    const tailEl = el && el.closest ? el.closest('[data-turn-tail]') : null;
    if (!tailEl) return undefined;
    if (parsed.isLatestReal) {
      tailEl.setAttribute('data-dsh-latest-real-turn', 'true');
    } else {
      tailEl.removeAttribute('data-dsh-latest-real-turn');
    }
    return () => {
      tailEl.removeAttribute('data-dsh-latest-real-turn');
    };
  }, [parsed.isLatestReal]);

  const inspectCtx = getInspectContext();
  const isInspectMode = Boolean(
    (inspectCtx && inspectCtx.active) ||
      (typeof window !== 'undefined' &&
        /[#&?]inspect_session=/.test(String(window.location.hash || ''))),
  );

  useEffect(() => {
    if (!parsed.isLatestReal || !parsed.closedOk || !cacheKey || parsed.assistantText.length < 4) {
      setSuggestions([]);
      return undefined;
    }
    const cached = readCachedSuggestions(cacheKey);
    if (cached !== null) {
      setSuggestions(cached);
      return undefined;
    }
    if (isInspectMode) {
      return undefined;
    }

    let cancelled = false;
    const presetId = readSessionPresetId(sessions, sessionId);
    const meta = resolveActivePresetMeta(presetId, presets);

    let reqPromise = FOLLOWUP_INFLIGHT.get(cacheKey);
    if (!reqPromise) {
      reqPromise = platformFetch(PBASE, '/api/chat/followups', {
        method: 'POST',
        body: {
          user_text: parsed.userText,
          assistant_text: parsed.assistantText,
          employee_title: (meta && meta.title) || '',
        },
      })
        .then((res) => {
          const list = Array.isArray(res && res.suggestions)
            ? res.suggestions
                .map((x) => String(x || '').trim())
                .filter((x) => x.length >= 4 && x.length <= 48)
                .slice(0, 3)
            : [];
          if (list.length > 0) {
            writeCachedSuggestions(cacheKey, list);
          }
          return list;
        })
        .catch(() => [])
        .finally(() => {
          FOLLOWUP_INFLIGHT.delete(cacheKey);
        });
      FOLLOWUP_INFLIGHT.set(cacheKey, reqPromise);
    }

    reqPromise.then((list) => {
      if (!cancelled) {
        setSuggestions(list);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [
    cacheKey,
    isInspectMode,
    parsed.assistantText,
    parsed.closedOk,
    parsed.isLatestReal,
    parsed.userText,
    presets,
    sessionId,
    sessions,
  ]);

  if (!parsed.isLatestReal) return null;

  if (!suggestions || suggestions.length === 0) {
    return <span ref={markerRef} style={{ display: 'none' }} aria-hidden="true" />;
  }

  return (
    <div
      ref={markerRef}
      className="q-turn-followups"
      data-testid="turn-followup-suggestions"
      role="group"
      aria-label="继续追问建议"
    >
      {suggestions.map((item, idx) => (
        <button
          key={`${idx}-${item}`}
          type="button"
          className="q-turn-followup-chip"
          data-testid={`turn-followup-chip-${idx}`}
          disabled={isInspectMode}
          title={item}
          onClick={() => {
            if (!isInspectMode) {
              submitComposerInput(item, { onlyIfEmpty: false });
            }
          }}
        >
          <span className="q-turn-followup-chip__text">{item}</span>
          <span className="q-turn-followup-chip__arrow" aria-hidden="true">
            <Icon name="arrowUpRight" size={13} />
          </span>
        </button>
      ))}
    </div>
  );
});
