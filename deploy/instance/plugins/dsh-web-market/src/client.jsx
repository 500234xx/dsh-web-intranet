import React from 'react';
import { Icon, ensureQinghengStyles } from '@dsh-web/ui';
import { EquipmentBar } from './composer/EquipmentBar.jsx';
import { attachCitationToSession, getActiveEquipmentSession } from './composer/citationBus.js';
import { NS, PANEL_ID } from './defaults.js';
import { HeroPresetGrid } from './hero/HeroPresetGrid.jsx';
import { ensureMarketStyles } from './marketStyles.js';
import { runtimeBus } from './runtimeBus.js';
import { HeaderBadge } from './session/HeaderBadge.jsx';
import { ReplyBadge } from './session/ReplyBadge.jsx';
import { installSidebarEmployeeGrouping } from './sidebar/GroupedSessions.jsx';
import { ToolboxPage } from './toolbox/ToolboxPage.jsx';

function NavPanelIcon() {
  return (
    <span style={{ display: 'inline-flex' }}>
      <Icon name="toolbox" size={16} />
    </span>
  );
}

export const inject = {
  slots: { required: true },
  locale: { required: true },
  remote: { required: false },
  layout: { required: false },
  sessions: { required: false },
  uiWorkspace: { required: false },
};

export function apply(ctx) {
  ensureQinghengStyles();
  ensureMarketStyles();

  ctx.locale.register(NS, {
    zh: { navPanel: '工具箱' },
    en: { navPanel: 'Toolbox' },
  });
  const t = ctx.locale.bind(NS);

  // 监听来自资料库「用它起草」的自定义跨插件事件：切换回对话、选定对应数字员工并自动附着母版引用
  if (typeof window !== 'undefined') {
    const onDraftWithDoc = async (ev) => {
      const detail = (ev && ev.detail) || {};
      const doc = detail.doc;
      if (!doc || !doc.id) return;

      const ext = String(doc.ext || '').toLowerCase();
      const targetPreset =
        detail.presetId ||
        (ext === '.docx' ? 'doc-writer' : ext === '.pptx' ? 'ppt-expert' : 'standard');

      if (ctx.layout && typeof ctx.layout.closePanel === 'function') {
        ctx.layout.closePanel();
      } else if (ctx.layout && typeof ctx.layout.selectPanel === 'function') {
        ctx.layout.selectPanel(null);
      }

      let resolvedSessionKey = 'draft';
      try {
        const sessionMap =
          (ctx.sessions &&
            ctx.sessions.list &&
            ctx.sessions.list.getSnapshot &&
            ctx.sessions.list.getSnapshot().byId) ||
          {};
        const blankSession = Object.values(sessionMap).find(
          (s) => s && s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0,
        );

        if (blankSession && ctx.remote && ctx.remote.agentPresets && ctx.remote.agentPresets.select) {
          await ctx.remote.agentPresets.select(blankSession.id, targetPreset);
          resolvedSessionKey = blankSession.id;
        } else if (ctx.uiWorkspace && typeof ctx.uiWorkspace.startSession === 'function') {
          const started = await ctx.uiWorkspace.startSession(undefined, {
            clearPreviousDraft: false,
            agentPreset: targetPreset,
          });
          if (started && started.id) resolvedSessionKey = started.id;
          else resolvedSessionKey = getActiveEquipmentSession() || 'draft';
        }
      } catch {
        resolvedSessionKey = getActiveEquipmentSession() || 'draft';
      }

      setTimeout(() => {
        const activeKey =
          resolvedSessionKey !== 'draft' ? resolvedSessionKey : getActiveEquipmentSession() || 'draft';
        attachCitationToSession(
          { id: doc.id, title: doc.title, ext: doc.ext || '' },
          activeKey,
        );
      }, 80);
    };

    ctx.effect(() => {
      window.addEventListener('dsh:draft-with-doc', onDraftWithDoc);
      return () => window.removeEventListener('dsh:draft-with-doc', onDraftWithDoc);
    }, 'dsh-web-market: dsh:draft-with-doc listener');
  }

  ctx.slots.register(
    {
      name: 'main',
      key: PANEL_ID,
      locale: NS,
      inject: () => ({ layout: ctx.layout, uiWorkspace: ctx.uiWorkspace }),
    },
    ToolboxPage,
  );

  ctx.slots.inject('sidebar.panellist', () =>
    ctx.slots.register(
      {
        name: 'sidebar.panellist',
        id: PANEL_ID,
        order: -10,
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
        inject: (sessionId) => ({
          sessionId,
          sessions: ctx.sessions,
          remote: ctx.remote,
          uiWorkspace: ctx.uiWorkspace,
        }),
      },
      HeroPresetGrid,
    ),
  );

  ctx.slots.inject('conversation.session.header.actions', () =>
    ctx.slots.register(
      {
        name: 'conversation.session.header.actions',
        id: 'digital-employee-badge',
        order: -10,
        locale: NS,
        inject: (sessionId) => ({ sessionId, sessions: ctx.sessions }),
      },
      HeaderBadge,
    ),
  );

  ctx.slots.inject('conversation.chat.turnTail', () =>
    ctx.slots.register(
      {
        name: 'conversation.chat.turnTail',
        id: 'digital-employee-reply-badge',
        order: -100,
        locale: NS,
        inject: (sessionId) => ({ sessionId, sessions: ctx.sessions }),
      },
      ReplyBadge,
    ),
  );

  ctx.slots.inject('conversation.input.left', () =>
    ctx.slots.register(
      {
        name: 'conversation.input.left',
        id: 'dsh-equipment-bar',
        order: 20,
        locale: NS,
        inject: (sessionId) => ({ sessionId }),
      },
      EquipmentBar,
    ),
  );

  installSidebarEmployeeGrouping(ctx);
  void runtimeBus.refresh(false);
}
