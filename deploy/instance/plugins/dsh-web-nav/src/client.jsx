import React from 'react';
import { createPortal } from 'react-dom';
import {
  ensureQinghengStyles,
  getInspectContext,
  installSessionWarmBridge,
  warmSession,
} from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import * as Slots from '@deepseek-ai/dsh-client-ui-slots';
import { AccountSection } from './AccountSection.jsx';
import { AccountLauncher, BrandMark, BrandName } from './BrandName.jsx';
import { CommandPalette } from './CommandPalette.jsx';
import { FeedbackModalHost } from './FeedbackModal.jsx';
import { GeneralSection, normalizeThemePreference } from './GeneralSection.jsx';
import { OnboardingTour } from './OnboardingTour.jsx';
import { SettingsRoot, createSettingsShellStore } from './SettingsPanel.jsx';
import { WorkbenchTopBanners } from './WorkbenchTopBanners.jsx';
import { ensureHostCleanupStyles } from './hostCleanupCss.js';

const FOREIGN_HERO_TAGLINE = /into the unknown/i;

export function shouldAdoptChineseDefault(snapshot) {
  if (!snapshot || typeof snapshot !== 'object') return false;
  const explicit = snapshot.preference ?? snapshot.savedLocale ?? snapshot.explicitLocale;
  if (explicit === 'en' || explicit === 'zh' || explicit === 'zh-CN') return false;
  if (snapshot.source === 'user' || snapshot.userSet === true) return false;
  const active = String(snapshot.locale || snapshot.lang || '');
  if (active === 'zh' || active === 'zh-CN') return false;
  return snapshot.unset === true || snapshot.initialized === false || explicit === '';
}

function adoptChineseLocaleDefault(localeSvc) {
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.lang = 'zh-CN';
    document.documentElement.setAttribute('translate', 'no');
    document.documentElement.classList.add('notranslate');
  }
  if (!localeSvc || typeof localeSvc.getSnapshot !== 'function') return;
  let snap = null;
  try {
    snap = localeSvc.getSnapshot();
  } catch {
    return;
  }
  if (!shouldAdoptChineseDefault(snap)) return;
  for (const name of ['setLocale', 'setLanguage']) {
    if (typeof localeSvc[name] !== 'function') continue;
    try {
      const ret = localeSvc[name]('zh');
      if (ret && typeof ret.then === 'function') ret.catch(() => {});
      return;
    } catch {
      // 上游没有该写入口时保持现状，不覆盖已保存的英文偏好
    }
  }
}

function officePublicLabel(pathText) {
  const base = String(pathText || '').split('/').filter(Boolean).pop() || '预览文件';
  try {
    const all = JSON.parse(sessionStorage.getItem('dsh-office-public-labels') || '{}');
    const hit = Object.keys(all).find((key) => key && String(pathText).includes(key));
    if (hit && all[hit]) return String(all[hit]);
  } catch {
    // 没有记住原标题时退回文件名
  }
  return base.replace(/^[a-f0-9]{8,}-/, '');
}

function stripForeignHeroTagline() {
  if (typeof document === 'undefined') return;
  const scrub = () => {
    const walker = document.createTreeWalker(document.body || document, NodeFilter.SHOW_TEXT);
    const hits = [];
    while (walker.nextNode()) hits.push(walker.currentNode);
    for (const node of hits) {
      const raw = node.nodeValue || '';
      if (FOREIGN_HERO_TAGLINE.test(raw)) {
        node.nodeValue = raw.replace(FOREIGN_HERO_TAGLINE, '').trim();
        continue;
      }
      const cacheRe = /(?:\/home\/dsh\/[^\s"'<>]*|(?:^|[\s"'<>])\.univer-office-cache\/[^\s"'<>]*)/g;
      const next = raw.replace(cacheRe, (match) => {
        const prefix = match.slice(0, match.length - match.trimStart().length);
        const pathText = match.trimStart().replace(/^['"<>]/, '');
        return `${prefix}${officePublicLabel(pathText)}`;
      });
      if (next !== raw) node.nodeValue = next;
    }
    const root = document.body || document.documentElement;
    if (root && typeof root.querySelectorAll === 'function') {
      const titledEls = root.querySelectorAll('[title*="/home/dsh/"], [title*=".univer-office-cache"]');
      for (const el of titledEls) {
        const oldTitle = el.getAttribute('title') || '';
        const cleanLabel = officePublicLabel(oldTitle);
        if (cleanLabel && cleanLabel !== oldTitle) {
          el.setAttribute('title', cleanLabel);
        }
        const subWalker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        const subNodes = [];
        while (subWalker.nextNode()) subNodes.push(subWalker.currentNode);
        for (const sn of subNodes) {
          const val = (sn.nodeValue || '').trim();
          if (/^[a-f0-9]{10,24}$/i.test(val) || val === '.univer-office-cache' || val === 'ofd-preview') {
            sn.nodeValue = '';
          } else if (/^[a-f0-9]{10,24}\s+\S/.test(val)) {
            sn.nodeValue = val.replace(/^[a-f0-9]{10,24}\s+/, '');
          }
        }
      }
    }
  };
  scrub();
  if (typeof MutationObserver === 'undefined' || !document.body) return;
  const obs = new MutationObserver(() => scrub());
  obs.observe(document.body, { childList: true, subtree: true, characterData: true });
}

const NS_NAV = 'dsh-web-nav';
const NS_SETTINGS = 'settings';
const ALLOWED_SETTINGS_SECTION_IDS = new Set(['account', 'general']);

export const inject = {
  slots: { required: true },
  locale: { required: true },
  theme: { required: false },
  configForms: { required: false },
  connection: { required: false },
  shortcuts: { required: false },
  remoteAccess: { required: false },
  layout: { required: false },
  sessions: { required: false },
  uiSession: { required: false },
  uiWorkspace: { required: false },
  workspaces: { required: false },
};

let inspectSsoFetchGuarded = false;

function installInspectModeSsoGuard() {
  if (inspectSsoFetchGuarded || typeof window === 'undefined' || typeof window.fetch !== 'function') {
    return;
  }
  inspectSsoFetchGuarded = true;
  const origFetch = window.fetch.bind(window);
  window.fetch = function guardedInspectFetch(input, init) {
    try {
      const hash = String((window.location && window.location.hash) || '');
      const inspectCtx = getInspectContext();
      const inInspect = Boolean((inspectCtx && inspectCtx.active) || /[#&?]inspect_session=/.test(hash));
      if (inInspect) {
        const method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
        const rawUrl = typeof input === 'string' ? input : String((input && input.url) || '');
        if (method === 'GET' && /\/api\/dsh-sgcc-sso\/status(?:\?|$)/.test(rawUrl)) {
          return Promise.resolve(
            new Response(
              JSON.stringify({ configured: false, logged_in: false, inspect_mode: true }),
              { status: 200, headers: { 'content-type': 'application/json' } },
            ),
          );
        }
      }
    } catch {
      // ignore and delegate to native fetch
    }
    return origFetch(input, init);
  };
}

export function apply(ctx) {
  ensureQinghengStyles();
  ensureHostCleanupStyles();
  installInspectModeSsoGuard();
  installSessionWarmBridge();
  void warmSession();
  adoptChineseLocaleDefault(ctx && ctx.locale);
  stripForeignHeroTagline();

  // 初始化及主题变更时：若历史偏好残留 'system'（或非 'light'/'dark'），立即自动归一化为 'light'
  const themeSvc = ctx.theme || (ctx.get && ctx.get('theme')) || null;
  if (themeSvc) {
    normalizeThemePreference(themeSvc);
    if (typeof ctx.on === 'function') {
      ctx.effect(
        () =>
          ctx.on('theme/change', (snap) => {
            normalizeThemePreference(themeSvc, snap);
          }),
        'dsh-web-nav: normalize light/dark theme',
      );
    }
  }

  // 默认链接在新标签页打开，性能指标设为紧凑
  const chatForms = ctx.configForms && ctx.configForms.get ? ctx.configForms.get('ui-chat') : null;
  if (chatForms && chatForms.getSnapshot && chatForms.set) {
    let linkSynced = false;
    let perfSynced = false;
    const syncChatDefaults = () => {
      try {
        const snap = chatForms.getSnapshot();
        const val = snap && snap.value;
        if (!val) return;
        if (!linkSynced && val.linkOpening !== 'new-tab') {
          linkSynced = true;
          chatForms.set('linkOpening', 'new-tab').catch(() => {});
        }
        if (!perfSynced && val.performanceUsage !== 'compact') {
          perfSynced = true;
          chatForms.set('performanceUsage', 'compact').catch(() => {});
        }
      } catch {
        // ignore
      }
    };
    syncChatDefaults();
    if (chatForms.subscribe) {
      ctx.effect(() => chatForms.subscribe(syncChatDefaults));
    }
  }

  // 自动绑定唯一默认工作空间（绑定成功后立即释放定时器）
  if (ctx.workspaces && ctx.uiWorkspace) {
    let autoBound = false;
    let timer = null;
    const stopTimer = () => {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    };
    const tryBindDefaultWorkspace = () => {
      if (autoBound) {
        stopTimer();
        return;
      }
      try {
        const activePanel =
          ctx.layout && ctx.layout.panelInfo && ctx.layout.panelInfo.getSnapshot
            ? ctx.layout.panelInfo.getSnapshot().activePanelId
            : null;
        if (activePanel) return;
        const snap = ctx.workspaces.list.getSnapshot();
        if (!snap || snap.phase !== 'ready' || !snap.items || !snap.items.length) return;
        const ws = snap.items[0];
        const chip = document.querySelector(
          'button[aria-label="选择工作区"], button[aria-label="Choose workspace"]',
        );
        if (chip && /选择工作区|Choose workspace/.test(chip.textContent || '')) {
          autoBound = true;
          stopTimer();
          ctx.uiWorkspace.openWorkspace(ws.workspaceId).catch(() => {});
        }
      } catch {
        // ignore
      }
    };
    ctx.effect(() => {
      const unsub = ctx.workspaces.list.subscribe(tryBindDefaultWorkspace);
      timer = setInterval(tryBindDefaultWorkspace, 800);
      const stopTimeout = setTimeout(stopTimer, 12000);
      return () => {
        if (typeof unsub === 'function') unsub();
        stopTimer();
        clearTimeout(stopTimeout);
      };
    });
  }

  ctx.locale.register(NS_SETTINGS, {
    zh: {
      trigger: '设置',
      'shortcut.open': '打开设置',
      title: '设置',
      close: '关闭',
      'general.nav': '偏好设置',
      'connection.error': '连接异常，刷新重试',
      'connection.connecting': '重新连接中',
      'connection.connected': '连接正常',
      'connection.reconnect': '连接中断，点击重连',
      'connection.restart': '正在重连，点击立即重试',
    },
    en: {
      trigger: 'Settings',
      'shortcut.open': 'Open settings',
      title: 'Settings',
      close: 'Close',
      'general.nav': 'Preferences',
      'connection.error': 'Connection error, reload to retry',
      'connection.connecting': 'Reconnecting',
      'connection.connected': 'Connected',
      'connection.reconnect': 'Disconnected, click to reconnect',
      'connection.restart': 'Disconnected, retrying',
    },
  });

  ctx.locale.register(NS_NAV, {
    zh: {
      account: '账户',
    },
    en: {
      account: 'Account',
    },
  });

  // 在上游 ui-deliverables、ui-chat 与 ui-conversation 完成词典注册后原地覆写中文词条（绝不抢调 register 占用命名空间）
  const INPLACE_ZH_LOCALE_OVERRIDES = {
    deliverables: {
      'presented.unavailable':
        '文件已生成，可直接点击卡片预览，或在「资料库」在线查看编辑与下载',
      'presented.nativeUnavailable':
        '文件已生成，可直接点击卡片预览，或在「资料库」查看与下载',
    },
    chat: {
      'chat.deepDiving': '思考中',
      'chat.deepDivingFor': '思考中，用时 {duration} ···',
    },
    conversation: {
      'placeholder.hero': '发消息或交代任务，/ 调用指令，@ 引用资料或对话',
      'placeholder.default': '发消息或交代任务，/ 调用指令，@ 引用资料或对话',
    },
  };
  ctx.effect(() => {
    const patchHostLocaleDicts = (bumpRevisionIfChanged = false) => {
      try {
        const dicts = ctx.locale && ctx.locale.dicts;
        if (!dicts || typeof dicts.get !== 'function') return;
        let changed = false;
        for (const [nsName, overrides] of Object.entries(INPLACE_ZH_LOCALE_OVERRIDES)) {
          const nsMap = dicts.get(nsName);
          if (!nsMap || typeof nsMap.entries !== 'function' || !nsMap.has('zh')) continue;
          for (const [lang, dict] of nsMap.entries()) {
            if (!dict || typeof dict !== 'object') continue;
            if ((nsName === 'chat' || nsName === 'conversation') && lang !== 'zh') continue;
            for (const [k, v] of Object.entries(overrides)) {
              if (dict[k] !== v) {
                dict[k] = v;
                changed = true;
              }
            }
          }
        }
        if (changed && bumpRevisionIfChanged && typeof ctx.locale.register === 'function') {
          const dropBump = ctx.locale.register('dsh-deliverables-rev-bump', { zh: {}, en: {} });
          if (typeof dropBump === 'function') dropBump();
        }
      } catch {
        // ignore
      }
    };
    patchHostLocaleDicts(true);
    const unsub =
      ctx.locale && typeof ctx.locale.subscribe === 'function'
        ? ctx.locale.subscribe(() => patchHostLocaleDicts(false))
        : null;
    return () => {
      if (typeof unsub === 'function') unsub();
    };
  }, 'dsh-web-nav: host locale in-place patch');

  const tNav = ctx.locale.bind(NS_NAV);
  const tSettings = ctx.locale.bind(NS_SETTINGS);
  const connection = ctx.connection || (ctx.get && ctx.get('connection'));

  let rowsVersion = -1;
  let rowsRevision = -1;
  let rows = [];

  const shellInjected = () => ({
    reconnect: () => {
      if (connection && connection.reconnect) connection.reconnect();
    },
    hooks: {
      connectionState:
        connection && connection.state
          ? connection.state
          : { getSnapshot: () => 'connected', subscribe: () => () => {} },
      sections: {
        getSnapshot: () => {
          const version = ctx.slots.getVersion('settings.section');
          const revision = ctx.locale.getSnapshot().revision;
          if (version !== rowsVersion || revision !== rowsRevision) {
            rowsVersion = version;
            rowsRevision = revision;
            rows = ctx.slots
              .entries('settings.section')
              .filter((e) => ALLOWED_SETTINGS_SECTION_IDS.has((e.options && e.options.id) || ''))
              .map((e) => ({
                id: (e.options && e.options.id) || '',
                order: (e.options && e.options.order) || 0,
                label: Slots.resolveSlotLabel(e.options && e.options.label) || '',
              }))
              .sort((a, b) => a.order - b.order);
          }
          return rows;
        },
        subscribe: (listener) => {
          const offLedger = ctx.slots.subscribe('settings.section', listener);
          const offLocale = ctx.locale.subscribe(listener);
          return () => {
            offLedger();
            offLocale();
          };
        },
      },
    },
  });

  const mountSettingsShell = () =>
    ctx.slots.inject('sidebar.settings', () => {
      const shellHandle = createSettingsShellStore();
      const shellInstance = shellHandle.create();
      const shellStore = {
        ...shellHandle,
        create: () => shellInstance,
      };
      let disposeCommand = () => {};
      if (ctx.shortcuts && ctx.shortcuts.register) {
        disposeCommand = ctx.shortcuts.register({
          id: 'settings.open',
          label: () => tSettings('shortcut.open'),
          aliases: ['settings', 'preferences'],
          defaults: {
            'desktop:macos': { code: 'Comma', modifiers: ['primary'] },
            'desktop:windows': { code: 'Comma', modifiers: ['primary'] },
            'desktop:linux': { code: 'Comma', modifiers: ['primary'] },
            'web:macos': { code: 'Comma', modifiers: ['primary', 'alt'] },
            'web:windows': { code: 'Comma', modifiers: ['primary', 'alt'] },
          },
          regions: ['page', 'editable', 'terminal'],
          modals: ['settings'],
          resolve: ({ modal }) => {
            if (modal !== null && modal !== 'settings') {
              return { status: 'blocked', reason: 'modal' };
            }
            return {
              status: 'handled',
              run: () => {
                if (modal === 'settings' && P && P.closeTopModal) {
                  P.closeTopModal(document);
                } else {
                  shellInstance.actions.open();
                }
              },
            };
          },
        });
      }
      const disposeSlot = ctx.slots.register(
        {
          name: 'sidebar.settings',
          locale: NS_SETTINGS,
          store: shellStore,
          children: {
            'settings.launcher': { kind: 'single', scope: 'root' },
            'settings.trigger': { kind: 'single', scope: 'root' },
            'settings.header': { kind: 'single', scope: 'root' },
            'settings.action': { kind: 'list', scope: 'root' },
            'settings.close': { kind: 'single', scope: 'root' },
            'settings.section': { kind: 'list', scope: 'root' },
            'settings.section.icon': { kind: 'list', scope: 'root', inline: true },
            'settings.onboarding': { kind: 'list', scope: 'root' },
          },
          inject: shellInjected,
        },
        SettingsRoot,
      );
      return () => {
        disposeCommand();
        disposeSlot();
      };
    });

  if (ctx.remoteAccess && ctx.remoteAccess.whenAccess) {
    ctx.remoteAccess.whenAccess('settings/describe', mountSettingsShell);
  } else {
    mountSettingsShell();
  }

  ctx.slots.inject('settings.section', () =>
    ctx.slots.register(
      {
        name: 'settings.section',
        id: 'account',
        order: -10,
        locale: NS_NAV,
        label: () => tNav('account'),
        inject: () => ({ t: tNav }),
      },
      AccountSection,
    ),
  );

  ctx.slots.inject('settings.section', () =>
    ctx.slots.register(
      {
        name: 'settings.section',
        id: 'general',
        order: 0,
        locale: NS_SETTINGS,
        label: () => tSettings('general.nav'),
        inject: () => ({
          themeService: ctx.theme || (ctx.get && ctx.get('theme')) || null,
          subscribeTheme: (listener) => {
            if (typeof ctx.on !== 'function') return () => {};
            return ctx.on('theme/change', listener);
          },
        }),
        children: {
          'settings.general.item': { kind: 'list', scope: 'root' },
        },
      },
      GeneralSection,
    ),
  );

  ctx.slots.inject('sidebar.brand.mark', () =>
    ctx.slots.register({ name: 'sidebar.brand.mark' }, BrandMark),
  );

  ctx.slots.inject('conversation.hero.brand.mark', () =>
    ctx.slots.register({ name: 'conversation.hero.brand.mark' }, BrandMark),
  );

  ctx.slots.inject('sidebar.brand.name', () =>
    ctx.slots.register({ name: 'sidebar.brand.name' }, BrandName),
  );

  ctx.slots.inject('settings.launcher', () =>
    ctx.slots.register(
      {
        name: 'settings.launcher',
        locale: NS_NAV,
        inject: () => ({ t: tNav }),
      },
      AccountLauncher,
    ),
  );

  function WorkbenchGlobalOverlays() {
    if (typeof document === 'undefined' || !document.body) return null;
    return createPortal(
      <>
        <WorkbenchTopBanners
          layout={ctx.layout}
          uiWorkspace={ctx.uiWorkspace}
          uiSession={ctx.uiSession}
          sessions={ctx.sessions}
        />
        <OnboardingTour layout={ctx.layout} />
        <CommandPalette slots={ctx.slots} layout={ctx.layout} shortcuts={ctx.shortcuts} />
        <FeedbackModalHost sessions={ctx.sessions} />
      </>,
      document.body,
    );
  }

  ctx.slots.inject('shell.overlay', () =>
    ctx.slots.register(
      {
        name: 'shell.overlay',
        id: 'dsh-web-nav.overlays',
      },
      WorkbenchGlobalOverlays,
    ),
  );
}
