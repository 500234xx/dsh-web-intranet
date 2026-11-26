import React from 'react';
import { ensureQinghengStyles } from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import { defineStore } from '@deepseek-ai/dsh-client-store';
import { LivePanel } from './LivePanel.jsx';

const NS = 'dsh-web-browser-sidebar';
const BROWSER_ID = 'dsh-web-browser-sidebar';

const store = defineStore({
  init: () => ({ selectedStep: null }),
  actions: {
    selectStep: (draft, stepNo) => {
      draft.selectedStep = stepNo;
    },
  },
});

function LiveTitle() {
  return (
    <span
      style={{
        overflow: 'hidden',
        textOverflow: 'ellipsis',
        whiteSpace: 'nowrap',
        fontSize: 12.5,
      }}
    >
      网页操作
    </span>
  );
}

export const inject = ['slots', 'locale', 'sidebarRight', 'sidebarRightTabs'];

export function apply(ctx) {
  ensureQinghengStyles();
  const t = ctx.locale.bind(NS);

  ctx.locale.register(NS, {
    zh: {
      'type.label': '网页操作',
      'guide.title': '网页操作',
      'guide.description': '查看网页自动操作步骤记录与关键画面',
      'shortcut.noSession': '当前没有可打开面板的会话区',
    },
    en: {
      'type.label': 'Web Activity',
      'guide.title': 'Web Activity',
      'guide.description': 'Inspect automated web step frames',
      'shortcut.noSession': 'No session pane available',
    },
  });

  if (typeof window !== 'undefined') {
    window.__dshOpenBrowserLive = (el) => {
      try {
        const target = ctx.sidebarRight.commandTarget(el || document.body);
        if (target !== undefined) {
          ctx.sidebarRight.openTabFromTarget('browser', target);
        }
      } catch {
        // ignore
      }
    };
  }

  ctx.effect(
    () =>
      ctx.sidebarRightTabs.register({
        id: BROWSER_ID,
        kind: 'browser',
        multiple: false,
        priority: 'builtin',
        title: () => t('type.label'),
        guide: [
          {
            id: 'new',
            order: 30,
            title: () => t('guide.title'),
            description: () => t('guide.description'),
            icon: P ? P.GuideArtworkBrowser : undefined,
          },
        ],
      }),
    'dsh-web-browser-sidebar: type',
  );

  ctx.slots.inject('sidebar.right.pane.tab', () =>
    ctx.slots.register(
      {
        name: 'sidebar.right.pane.tab',
        key: BROWSER_ID,
        locale: NS,
        store,
        inject: (sessionId) => ({ sessionId }),
      },
      LivePanel,
    ),
  );

  ctx.slots.inject('sidebar.right.pane.tab.title', () =>
    ctx.slots.register(
      {
        name: 'sidebar.right.pane.tab.title',
        key: BROWSER_ID,
        locale: NS,
        store,
      },
      LiveTitle,
    ),
  );
}
