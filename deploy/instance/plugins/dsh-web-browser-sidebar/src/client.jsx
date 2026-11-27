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

  const openBrowserTab = (el) => {
    try {
      const anchor =
        el ||
        (typeof document !== 'undefined' &&
          (document.querySelector('[data-composer-seat]') ||
            document.querySelector('[data-conversation-scroll]') ||
            document.body));
      if (!anchor) return;
      const target = ctx.sidebarRight.commandTarget(anchor);
      if (target !== undefined) {
        ctx.sidebarRight.openTabFromTarget('browser', target);
      }
    } catch {
      // ignore
    }
  };

  if (typeof window !== 'undefined') {
    window.__dshOpenBrowserLive = openBrowserTab;
  }

  // 自然语言直接触发网页自动操作时，检测到新增执行步骤即自动唤起右侧「网页操作」实况面板
  if (typeof window !== 'undefined' && typeof fetch === 'function') {
    ctx.effect(() => {
      let initialized = false;
      let lastMaxStep = 0;
      let inflight = false;

      const checkAutoOpen = async () => {
        if (inflight || (typeof document !== 'undefined' && document.hidden)) return;
        inflight = true;
        try {
          const r = await fetch('api/dsh-web-browser/live', { credentials: 'same-origin' });
          if (!r.ok) return;
          const data = await r.json();
          const steps = Array.isArray(data && data.steps) ? data.steps : [];
          const maxStep = steps.reduce((m, s) => Math.max(m, Number(s && s.step) || 0), 0);
          if (!initialized) {
            initialized = true;
            lastMaxStep = maxStep;
            return;
          }
          if (data && data.chromiumRunning && maxStep > lastMaxStep) {
            lastMaxStep = maxStep;
            if (!document.querySelector('[data-testid="controlled-browser-live-panel"]')) {
              openBrowserTab();
            }
          } else if (maxStep > lastMaxStep) {
            lastMaxStep = maxStep;
          }
        } catch {
          // ignore transient poll failure
        } finally {
          inflight = false;
        }
      };

      void checkAutoOpen();
      const timer = setInterval(() => {
        void checkAutoOpen();
      }, 3000);
      return () => clearInterval(timer);
    }, 'dsh-web-browser-sidebar: auto-open watcher');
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
