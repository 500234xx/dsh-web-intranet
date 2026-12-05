import React, { memo, useEffect, useState } from 'react';
import { Avatar, stripPtcSuffix } from '@dsh-web/ui';
import { resolveEmployeeChar } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';

function readSessionPresetId(sessions, sessionId) {
  if (!sessionId || !sessions || !sessions.list || !sessions.list.getSnapshot) {
    return 'standard';
  }
  const s = (sessions.list.getSnapshot().byId || {})[sessionId];
  const raw = (s && s.projectionValues && s.projectionValues.agentPreset) || 'standard';
  return stripPtcSuffix(raw);
}

export const TurnSpeaker = memo(function TurnSpeaker({ sessionId, sessions }) {
  const { presets } = useRuntimeRoster();
  const [presetId, setPresetId] = useState(() => readSessionPresetId(sessions, sessionId));

  useEffect(() => {
    setPresetId(readSessionPresetId(sessions, sessionId));
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => {
      const next = readSessionPresetId(sessions, sessionId);
      setPresetId((prev) => (prev === next ? prev : next));
    });
  }, [sessions, sessionId]);

  const meta = presets.find((p) => p.presetId === presetId) || {
    presetId,
    title: presetId === 'standard' ? '通用助手' : presetId,
    roleTitle: '',
  };
  const char = resolveEmployeeChar(meta);

  return (
    <div
      className="q-turn-speaker"
      data-testid="dsh-turn-speaker"
      data-preset-id={meta.presetId}
    >
      <Avatar kind="employee" char={char} seed={meta.presetId} size="sm" />
      <span className="q-turn-speaker__name">{meta.title}</span>
      {meta.roleTitle ? <span className="q-turn-speaker__role">{meta.roleTitle}</span> : null}
    </div>
  );
});

function resolveTurnLocation(context) {
  const loc = (context.start && context.start.location) || (context.matches[0] && context.matches[0].location);
  return loc && (loc.kind === 'turn' || loc.kind === 'step') ? loc.turn : undefined;
}

function eventTurnNumber(event) {
  const t = event && event.data && event.data.turn;
  return typeof t === 'number' && Number.isSafeInteger(t) && t >= 0 ? t : undefined;
}

function isMemoryBackgroundMessage(event) {
  if (!event || event.type !== 'user/message') return false;
  const src = event.data && event.data.source;
  if (!src || (src.kind !== 'plugin:meow-memory' && src.plugin !== 'meow-memory')) return false;
  const blocks = Array.isArray(event.data && event.data.content) ? event.data.content : [];
  const text = blocks.map((b) => (b && typeof b.text === 'string' ? b.text : '')).join('\n').trimStart();
  if (text.startsWith('[meow-memory-reflect]') || text.startsWith('[meow-memory-dream]')) {
    return true;
  }
  const sections = Array.isArray(src.sections) ? src.sections : [];
  for (const sec of sections) {
    if (sec && sec.name === '__meta__' && typeof sec.text === 'string') {
      if (sec.text.includes('"reflect') || sec.text.includes('"dream')) return true;
    }
  }
  return false;
}

// 注册每轮 AI 回复正上方的数字员工说话人节点（dsh-turn-speaker）：
// 1. 在 turn/start 即刻创建节点上下文；
// 2. 通过轻量状态辅助节点捕获本轮首条用户消息锚点（openingSeq），使 dsh-turn-speaker 严格位于用户提问气泡正下方、
//    且排在该轮 turn-process（「用时 X 秒」折叠条）与 assistant-step 正文之前，流式输出期间保持稳定引用零重排；
// 3. 识别 meow-memory 后台记忆反思/梦境轮次并静默跳过，避免「通用助手」抬头串入反思折叠卡片。
export function registerTurnSpeakerConversationNodes(scope) {
  const uiConv = scope && scope.uiConversation;
  if (!uiConv || !uiConv.events || typeof uiConv.events.register !== 'function') return;

  // 记录后台记忆反思/梦境消息锚点（纯状态捕获节点，严禁写 buildLocationData 以免同轮多条反思触发多属主冲突）
  uiConv.events.register({
    kind: 'dsh-memory-bg-turn',
    match: {
      'user/message': (event) => {
        if (!isMemoryBackgroundMessage(event)) return null;
        if (event.surfaceOp && event.surfaceOp !== 'append') return null;
        return { id: String(event.data.id || event.seq), role: 'start' };
      },
    },
    start: (_ctx, match) => {
      const loc = match.location;
      const turn = loc && (loc.kind === 'turn' || loc.kind === 'step') ? loc.turn.turn : undefined;
      const step = loc && loc.kind === 'step' ? loc.step.step : undefined;
      return { turn, step };
    },
    update: (context) => context.state,
    publication: () => 'none',
  });

  // 记录人类提问与重试触发消息的轮次锚点（忽略 skill-invocation 等上下文注入）
  uiConv.events.register({
    kind: 'dsh-opening-human',
    match: {
      'user/message': (event) => {
        if (!event || event.surfaceOp !== 'append') return null;
        const srcKind = event.data && event.data.source && event.data.source.kind;
        const isEmptyRetry =
          srcKind === 'retry' && Array.isArray(event.data && event.data.content) && event.data.content.length === 0;
        if (srcKind !== 'user' && !isEmptyRetry) return null;
        return { id: String(event.data.id), role: 'start' };
      },
    },
    start: (_ctx, match) => {
      const loc = match.location;
      const turn = loc && (loc.kind === 'turn' || loc.kind === 'step') ? loc.turn.turn : undefined;
      const step = loc && loc.kind === 'step' ? loc.step.step : undefined;
      return { seq: match.event.seq, turn, step };
    },
    update: (context) => context.state,
    publication: () => 'none',
  });

  // 在每轮首个 request/header 发布本轮 openingSeq 与后台记忆轮次标记到 Turn LocationData（单属主保证 + 0ms 零延迟）
  uiConv.events.register({
    kind: 'dsh-turn-opening',
    match: {
      'request/header': (event) => ({ id: String(event.seq), role: 'start' }),
    },
    start: (_ctx, match, reader) => {
      const loc = match.location;
      const turn = loc && (loc.kind === 'turn' || loc.kind === 'step') ? loc.turn.turn : undefined;
      const prevSelf = reader.previous('dsh-turn-opening');
      const isFirstInTurn = turn !== undefined && (!prevSelf || !prevSelf.state || prevSelf.state.turn !== turn);
      const prevHuman = isFirstInTurn ? reader.previous('dsh-opening-human') : undefined;
      const openingSeq =
        prevHuman && prevHuman.state && prevHuman.state.turn === turn && prevHuman.state.step === 1
          ? prevHuman.state.seq
          : undefined;
      const prevMemBg = isFirstInTurn && openingSeq === undefined ? reader.previous('dsh-memory-bg-turn') : undefined;
      const isMemoryBgTurn = Boolean(
        prevMemBg &&
          prevMemBg.state &&
          prevMemBg.state.turn === turn &&
          (prevMemBg.state.step === undefined || prevMemBg.state.step === 1)
      );
      return { turn, isFirstInTurn, openingSeq, isMemoryBgTurn };
    },
    update: (context) => context.state,
    publication: () => 'none',
    buildLocationData: (context, dataScope, previous) => {
      if (dataScope !== 'turn') return null;
      const st = context.state;
      if (!st || !st.isFirstInTurn || typeof st.turn !== 'number') return null;
      if (
        previous &&
        previous.kind === 'turn' &&
        previous.turn === st.turn &&
        previous.key === 'dsh-turn-opening' &&
        previous.value &&
        previous.value.openingSeq === st.openingSeq &&
        Boolean(previous.value.isMemoryBgTurn) === Boolean(st.isMemoryBgTurn)
      ) {
        return previous;
      }
      return {
        kind: 'turn',
        turn: st.turn,
        key: 'dsh-turn-opening',
        value: { openingSeq: st.openingSeq, isMemoryBgTurn: Boolean(st.isMemoryBgTurn) },
      };
    },
  });

  const matchSpeaker = (event) => {
    if (event.type === 'turn/start') {
      return { id: String(event.data.turn), role: 'start' };
    }
    const turn = eventTurnNumber(event);
    return turn === undefined ? null : { id: String(turn), role: 'update' };
  };

  uiConv.events.register({
    kind: 'dsh-turn-speaker',
    target: 'chat',
    match: {
      'turn/start': matchSpeaker,
      'step/start': matchSpeaker,
      'assistant/live-chunk': matchSpeaker,
      'assistant/message': matchSpeaker,
      'tool/call': matchSpeaker,
      'turn/end': matchSpeaker,
    },
    start: (_ctx, match) => ({
      turn: match.event.data.turn,
      turnStartSeq: match.event.seq,
      settled: false,
    }),
    update: (context, match) => {
      if (context.state.settled) return context.state;
      if (match.event.type !== 'turn/start' && match.event.type !== 'step/start') {
        return { ...context.state, settled: true };
      }
      return context.state;
    },
    publication: (match) => {
      if (match.event.type === 'turn/start' || match.event.type === 'step/start' || match.event.type === 'turn/end') {
        return 'immediate';
      }
      if (match.event.type === 'assistant/live-chunk') {
        const chunkType = match.event.data && match.event.data.chunk && match.event.data.chunk.type;
        return chunkType === 'usage' || chunkType === 'finish' ? 'none' : 'animation-frame';
      }
      return 'immediate';
    },
    buildViewNode: (context) => {
      const state = context.state;
      if (!state) return null;
      const turnLoc = resolveTurnLocation(context);
      const openingData = turnLoc && turnLoc.data ? turnLoc.data.get('dsh-turn-opening') : undefined;
      if (openingData && openingData.isMemoryBgTurn) {
        return null;
      }
      const location =
        (context.start && context.start.location) ||
        (context.matches[0] && context.matches[0].location) ||
        { kind: 'unresolved' };
      const openingSeq = openingData && typeof openingData.openingSeq === 'number' ? openingData.openingSeq : undefined;

      // 当捕获到本轮首条人类提问锚点时，以 groupTree: 'turn' + anchorSeq = openingSeq 排在用户气泡之后、turn-process 之前；
      // 若尚在首帧等待阶段或无用户提问轮次，则以 turnStartSeq - 0.2 + groupTree: 'process' 锚定在轮次最前且永不被过程折叠隐藏。
      const anchorSeq = openingSeq !== undefined ? openingSeq : state.turnStartSeq - 0.2;
      const groupTree = openingSeq !== undefined ? 'turn' : 'process';

      const prevNode = context.current.get('chat');
      if (
        prevNode &&
        prevNode.anchorSeq === anchorSeq &&
        prevNode.groupTree === groupTree &&
        prevNode.location === location &&
        prevNode.visibility === 'visible'
      ) {
        return prevNode;
      }

      return {
        key: context.key,
        kind: 'dsh-turn-speaker',
        id: context.id,
        target: 'chat',
        anchorSeq,
        location,
        visibility: 'visible',
        groupTree,
        data: { turn: state.turn },
      };
    },
  });
}
