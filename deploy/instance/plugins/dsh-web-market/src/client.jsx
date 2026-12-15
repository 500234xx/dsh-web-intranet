import React from 'react';
import { Icon, ensureQinghengStyles } from '@dsh-web/ui';
import { installHotAppsManager } from './apps/hotAppsManager.jsx';
import { ComposerCitationStrip } from './composer/ComposerCitationStrip.jsx';
import { EquipmentBar } from './composer/EquipmentBar.jsx';
import { attachCitationToSession } from './composer/citationBus.js';
import { MEETINGS_PANEL_ID, NS, PANEL_ID } from './defaults.js';
import { HeroPresetGrid } from './hero/HeroPresetGrid.jsx';
import { ensureMarketStyles } from './marketStyles.js';
import { MeetingWorkbenchPage } from './meetings/MeetingWorkbenchPage.jsx';
import { runtimeBus } from './runtimeBus.js';
import { TurnFollowUps } from './session/TurnFollowUps.jsx';
import { TurnSpeaker, registerTurnSpeakerConversationNodes } from './session/TurnSpeaker.jsx';
import { ensureBlankSessionWithPreset, focusComposerInput } from './session/startPresetSession.js';
import { installSidebarEmployeeGrouping } from './sidebar/GroupedSessions.jsx';
import { installNewSessionPicker } from './sidebar/NewSessionPicker.jsx';
import { installSessionDeleteActions } from './sidebar/SessionDeleteAction.jsx';
import { ToolboxPage } from './toolbox/ToolboxPage.jsx';

function resolveSlotSessionId(slotArg, sessions) {
  if (typeof slotArg === 'string' && slotArg) return slotArg;
  if (slotArg && typeof slotArg === 'object' && typeof slotArg.sessionId === 'string' && slotArg.sessionId) {
    return slotArg.sessionId;
  }
  const byId =
    (sessions && sessions.list && typeof sessions.list.getSnapshot === 'function' && sessions.list.getSnapshot().byId) ||
    {};
  const mainBlank = Object.values(byId).find(
    (s) => s && s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0,
  );
  return (mainBlank && mainBlank.id) || '';
}

function NavPanelIcon() {
  return (
    <span style={{ display: 'inline-flex' }}>
      <Icon name="toolbox" size={16} />
    </span>
  );
}

function MeetingsNavPanelIcon() {
  return (
    <span style={{ display: 'inline-flex' }}>
      <Icon name="recordCircle" size={16} />
    </span>
  );
}

export const inject = {
  slots: { required: true },
  locale: { required: true },
  uiConversation: { required: false },
  remote: { required: false },
  'remote.agentPresets': { required: false },
  layout: { required: false },
  sessions: { required: false },
  uiWorkspace: { required: false },
};

export function apply(ctx) {
  ensureQinghengStyles();
  ensureMarketStyles();

  ctx.locale.register(NS, {
    zh: { navPanel: '工具箱', meetingsNavPanel: '会议纪要' },
    en: { navPanel: 'Toolbox', meetingsNavPanel: 'Meeting Minutes' },
  });
  const t = ctx.locale.bind(NS);

  // 监听来自资料库「用它起草」的自定义跨插件事件：切换回对话、选定对应数字员工并自动附着母版引用
  if (typeof window !== 'undefined') {
    window.__dshOpenMeetingWorkbench = () => {
      if (ctx.layout && typeof ctx.layout.selectPanel === 'function') {
        ctx.layout.selectPanel(MEETINGS_PANEL_ID);
        return true;
      }
      if (ctx.layout && typeof ctx.layout.openPanel === 'function') {
        ctx.layout.openPanel(MEETINGS_PANEL_ID);
        return true;
      }
      return false;
    };
    window.__dshStartPresetSession = (presetId) =>
      ensureBlankSessionWithPreset(
        {
          sessions: ctx.sessions,
          uiWorkspace: ctx.uiWorkspace,
          remote: ctx.remote,
          layout: ctx.layout,
        },
        presetId,
      );

    const onDraftWithDoc = async (ev) => {
      const detail = (ev && ev.detail) || {};
      const doc = detail.doc;
      if (!doc || (!doc.id && !doc.relPath)) return;

      const targetPreset = detail.presetId || 'standard';

      const resolvedSessionId = await ensureBlankSessionWithPreset(
        {
          sessions: ctx.sessions,
          uiWorkspace: ctx.uiWorkspace,
          remote: ctx.remote,
          layout: ctx.layout,
        },
        targetPreset,
      );

      attachCitationToSession(
        {
          id: doc.id || doc.relPath,
          title: doc.title,
          ext: doc.ext || '',
          ...(doc.relPath ? { relPath: doc.relPath } : {}),
        },
        resolvedSessionId || 'draft',
      );
      setTimeout(() => {
        focusComposerInput();
      }, 90);
    };

    ctx.effect(() => {
      window.addEventListener('dsh:draft-with-doc', onDraftWithDoc);
      return () => window.removeEventListener('dsh:draft-with-doc', onDraftWithDoc);
    }, 'dsh-web-market: dsh:draft-with-doc listener');
  }

  ctx.slots.register(
    {
      name: 'main',
      key: MEETINGS_PANEL_ID,
      locale: NS,
      inject: () => ({
        layout: ctx.layout,
        uiWorkspace: ctx.uiWorkspace,
        sessions: ctx.sessions,
        remote: ctx.remote,
      }),
    },
    MeetingWorkbenchPage,
  );

  ctx.slots.inject('sidebar.panellist', () =>
    ctx.slots.register(
      {
        name: 'sidebar.panellist',
        id: MEETINGS_PANEL_ID,
        order: -15,
        label: () => t('meetingsNavPanel'),
        locale: NS,
      },
      MeetingsNavPanelIcon,
    ),
  );

  ctx.slots.register(
    {
      name: 'main',
      key: PANEL_ID,
      locale: NS,
      inject: () => ({
        layout: ctx.layout,
        slots: ctx.slots,
        uiWorkspace: ctx.uiWorkspace,
        sessions: ctx.sessions,
        remote: ctx.remote,
      }),
    },
    ToolboxPage,
  );

  ctx.slots.inject('sidebar.panellist', () =>
    ctx.slots.register(
      {
        name: 'sidebar.panellist',
        id: PANEL_ID,
        order: 200,
        label: () => t('navPanel'),
        locale: NS,
      },
      NavPanelIcon,
    ),
  );

  ctx.slots.inject('conversation.hero.agentPreset', () =>
    ctx.slots.register(
      {
        name: 'conversation.hero.agentPreset',
        locale: NS,
        inject: (slotArg) => ({
          sessionId: resolveSlotSessionId(slotArg, ctx.sessions),
          sessions: ctx.sessions,
          remote: ctx.remote,
          uiWorkspace: ctx.uiWorkspace,
        }),
      },
      HeroPresetGrid,
    ),
  );

  if (ctx.uiConversation) {
    registerTurnSpeakerConversationNodes(ctx);
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['uiConversation'], (scope) => {
      registerTurnSpeakerConversationNodes(scope);
    });
  }

  ctx.slots.inject('conversation.chat.node', () =>
    ctx.slots.register(
      {
        name: 'conversation.chat.node',
        key: 'dsh-turn-speaker',
        locale: NS,
        inject: (sessionId) => ({ sessionId, sessions: ctx.sessions }),
      },
      TurnSpeaker,
    ),
  );

  ctx.slots.inject('conversation.chat.turnTail', () =>
    ctx.slots.register(
      {
        name: 'conversation.chat.turnTail',
        id: 'dsh-turn-followups',
        order: 20,
        locale: NS,
        inject: (slotArg) => ({
          sessionId: resolveSlotSessionId(slotArg, ctx.sessions),
          sessions: ctx.sessions,
        }),
      },
      TurnFollowUps,
    ),
  );

  ctx.slots.inject('conversation.input.dock', () =>
    ctx.slots.register(
      {
        name: 'conversation.input.dock',
        id: 'dsh-composer-citation-strip',
        order: -10,
        locale: NS,
        inject: (slotArg) => ({
          sessionId: resolveSlotSessionId(slotArg, ctx.sessions),
          sessions: ctx.sessions,
        }),
      },
      ComposerCitationStrip,
    ),
  );

  ctx.slots.inject('conversation.input.left', () =>
    ctx.slots.register(
      {
        name: 'conversation.input.left',
        id: 'dsh-equipment-bar',
        order: 20,
        locale: NS,
        inject: (slotArg) => ({
          sessionId: resolveSlotSessionId(slotArg, ctx.sessions),
          sessions: ctx.sessions,
          uiWorkspace: ctx.uiWorkspace,
          remote: ctx.remote,
          layout: ctx.layout,
          slots: ctx.slots,
        }),
      },
      EquipmentBar,
    ),
  );

  installSidebarEmployeeGrouping(ctx);
  installNewSessionPicker(ctx);
  installSessionDeleteActions(ctx);
  installHotAppsManager(ctx);
  void runtimeBus.refresh(false);
}
