import React from 'react';
import { ensureQinghengStyles, instanceApiUrl } from '@dsh-web/ui';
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
      'guide.description': '查看网页自动操作步骤记录，并在遇到登录页时完成人工登录接管',
    },
    en: {
      'type.label': 'Web Activity',
      'guide.title': 'Web Activity',
      'guide.description': 'Inspect automated web step frames and complete manual sign-in when prompted',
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

  // 轮询状态：当命中 login_pause.active === true 或产生新网页操作步骤时，自动唤起右侧「网页操作」面板
  if (typeof window !== 'undefined' && typeof fetch === 'function') {
    ctx.effect(() => {
      const IDLE_PAUSE_MS = 5 * 60 * 1000;
      let initialized = false;
      let lastMaxStep = 0;
      let lastAutoOpenedPauseSince = '';
      let inflight = false;
      let lastActiveAt = Date.now();
      let pausedForIdle = false;

      const isInspectActive = () => {
        try {
          if (typeof globalThis !== 'undefined' && globalThis.__dshInspectContext?.active) return true;
          if (typeof window !== 'undefined') {
            if (window.location.hash && window.location.hash.includes('inspect_session=')) return true;
            if (window.location.search && window.location.search.includes('inspect_mode=1')) return true;
          }
          if (typeof sessionStorage !== 'undefined' && sessionStorage.getItem('dsh_inspect_active') === '1') {
            return true;
          }
        } catch {
          // ignore
        }
        return false;
      };

      const checkAutoOpen = async () => {
        if (inflight || (typeof document !== 'undefined' && document.hidden)) return;
        if (isInspectActive()) return;
        inflight = true;
        try {
          const r = await fetch(instanceApiUrl('api/dsh-web-browser/status'), {
            credentials: 'same-origin',
            cache: 'no-store',
          });
          if (!r.ok) return;
          const data = await r.json();
          const lp = (data && data.login_pause) || {};
          const loginActive = Boolean(lp.active);
          if (!loginActive) {
            lastAutoOpenedPauseSince = '';
          } else if (lp.reason !== 'manual') {
            const pauseKey = String(lp.since || lp.url || 'active');
            if (pauseKey !== lastAutoOpenedPauseSince) {
              lastAutoOpenedPauseSince = pauseKey;
              if (!document.querySelector('[data-testid="controlled-browser-live-panel"]')) {
                openBrowserTab();
              }
            }
          }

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

      const markActive = () => {
        const wasPaused = pausedForIdle;
        lastActiveAt = Date.now();
        if (wasPaused && (typeof document === 'undefined' || !document.hidden)) {
          pausedForIdle = false;
          void checkAutoOpen();
        }
      };
      const onFocus = () => {
        lastActiveAt = Date.now();
        if (typeof document === 'undefined' || !document.hidden) {
          pausedForIdle = false;
          void checkAutoOpen();
        }
      };
      const onVisibility = () => {
        if (typeof document !== 'undefined' && !document.hidden) {
          lastActiveAt = Date.now();
          pausedForIdle = false;
          void checkAutoOpen();
        }
      };

      const activityEvents = ['pointerdown', 'keydown', 'wheel', 'touchstart'];
      for (const ev of activityEvents) {
        window.addEventListener(ev, markActive, { passive: true, capture: true });
      }
      window.addEventListener('focus', onFocus);
      if (typeof document !== 'undefined') {
        document.addEventListener('visibilitychange', onVisibility);
      }

      void checkAutoOpen();
      const timer = setInterval(() => {
        if (typeof document !== 'undefined' && document.hidden) {
          pausedForIdle = true;
          return;
        }
        if (Date.now() - lastActiveAt >= IDLE_PAUSE_MS) {
          pausedForIdle = true;
          return;
        }
        void checkAutoOpen();
      }, 2000);
      return () => {
        clearInterval(timer);
        for (const ev of activityEvents) {
          window.removeEventListener(ev, markActive, true);
        }
        window.removeEventListener('focus', onFocus);
        if (typeof document !== 'undefined') {
          document.removeEventListener('visibilitychange', onVisibility);
        }
      };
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
