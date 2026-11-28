import React from 'react';
import { ensureQinghengStyles } from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import * as Slots from '@deepseek-ai/dsh-client-ui-slots';
import { AccountSection } from './AccountSection.jsx';
import { AccountLauncher, BrandName } from './BrandName.jsx';
import { GeneralSection } from './GeneralSection.jsx';
import { SettingsRoot, createSettingsShellStore } from './SettingsPanel.jsx';
import { VaultSection } from './VaultSection.jsx';
import { ensureHostCleanupStyles } from './hostCleanupCss.js';

const NS_NAV = 'dsh-web-nav';
const NS_SETTINGS = 'settings';

export const inject = {
  slots: { required: true },
  locale: { required: true },
  configForms: { required: false },
  connection: { required: false },
  shortcuts: { required: false },
  remoteAccess: { required: false },
  layout: { required: false },
  uiWorkspace: { required: false },
  workspaces: { required: false },
};

function EmptyBrandMark() {
  return null;
}

export function apply(ctx) {
  ensureQinghengStyles();
  ensureHostCleanupStyles();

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
      vault: '自动登录凭据',
    },
    en: {
      account: 'Account',
      vault: 'Auto Login',
    },
  });

  // 在上游 ui-deliverables 完成词典注册后原地覆写无桌面容器英文警告（绝不抢调 register 占用命名空间）
  const DELIVERABLES_OVERRIDE_TEXT = {
    'presented.unavailable':
      '文件已生成，可直接点击卡片预览，或在「资料库 → 我的空间」在线查看编辑与下载',
    'presented.nativeUnavailable':
      '文件已生成，可直接点击卡片预览，或在「资料库 → 我的空间」查看与下载',
  };
  ctx.effect(() => {
    const patchDeliverablesDicts = (bumpRevisionIfChanged = false) => {
      try {
        const dicts = ctx.locale && ctx.locale.dicts;
        const nsMap = dicts && typeof dicts.get === 'function' ? dicts.get('deliverables') : null;
        if (!nsMap || typeof nsMap.entries !== 'function' || !nsMap.has('zh')) return;
        let changed = false;
        for (const [, dict] of nsMap.entries()) {
          if (!dict || typeof dict !== 'object') continue;
          for (const [k, v] of Object.entries(DELIVERABLES_OVERRIDE_TEXT)) {
            if (dict[k] !== v) {
              dict[k] = v;
              changed = true;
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
    patchDeliverablesDicts(true);
    const unsub =
      ctx.locale && typeof ctx.locale.subscribe === 'function'
        ? ctx.locale.subscribe(() => patchDeliverablesDicts(false))
        : null;
    return () => {
      if (typeof unsub === 'function') unsub();
    };
  }, 'dsh-web-nav: deliverables locale in-place patch');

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
        id: 'vault',
        order: -5,
        locale: NS_NAV,
        label: () => tNav('vault'),
        inject: () => ({ t: tNav }),
      },
      VaultSection,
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
        children: {
          'settings.general.item': { kind: 'list', scope: 'root' },
        },
      },
      GeneralSection,
    ),
  );

  ctx.slots.inject('sidebar.brand.mark', () =>
    ctx.slots.register({ name: 'sidebar.brand.mark' }, EmptyBrandMark),
  );

  ctx.slots.inject('conversation.hero.brand.mark', () =>
    ctx.slots.register({ name: 'conversation.hero.brand.mark' }, EmptyBrandMark),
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
}
