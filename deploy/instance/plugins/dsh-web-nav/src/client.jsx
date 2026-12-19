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
import { MemorySection } from './MemorySection.jsx';
import { OnboardingTour } from './OnboardingTour.jsx';
import { SettingsRoot, createSettingsShellStore } from './SettingsPanel.jsx';
import { ToolboxFlyout } from './ToolboxFlyout.jsx';
import { TraceExportAction } from './TraceExportAction.jsx';
import { WorkbenchTopBanners } from './WorkbenchTopBanners.jsx';
import { enhanceThinkingHeaders, ensureHostCleanupStyles } from './hostCleanupCss.js';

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

const SCRUB_SKIP_SELECTOR = '[contenteditable="true"], input, textarea, pre, code';
const CACHE_PATH_RE = /(?:\/home\/dsh\/[^\s"'<>]*|(?:^|[\s"'<>])\.univer-office-cache\/[^\s"'<>]*)/g;
const SCRUB_COALESCE_MS = 180;

function readOfficePublicLabels() {
  try {
    const raw = sessionStorage.getItem('dsh-office-public-labels');
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

function officePublicLabel(pathText, labelMap = undefined, labelKeys = null) {
  const base = String(pathText || '').split('/').filter(Boolean).pop() || '预览文件';
  const all = labelMap !== undefined ? labelMap : readOfficePublicLabels();
  if (all) {
    const keys = labelKeys || Object.keys(all);
    const pathStr = String(pathText);
    for (let i = 0; i < keys.length; i += 1) {
      const key = keys[i];
      if (key && pathStr.includes(key) && all[key]) return String(all[key]);
    }
  }
  return base.replace(/^[a-f0-9]{8,}-/, '');
}

function isSkippedScrubTarget(node) {
  let el = node && node.nodeType === 1 ? node : node && node.parentElement ? node.parentElement : null;
  if (!el) return false;
  if (typeof el.closest === 'function' && el.closest(SCRUB_SKIP_SELECTOR)) return true;
  while (el) {
    if (el.isContentEditable) return true;
    el = el.parentElement;
  }
  return false;
}

function scrubTextNode(node, labelMap, labelKeys) {
  if (!node || node.nodeType !== 3 || !node.isConnected) return;
  if (isSkippedScrubTarget(node)) return;
  const raw = node.nodeValue || '';
  if (!raw) return;
  if (FOREIGN_HERO_TAGLINE.test(raw)) {
    node.nodeValue = raw.replace(FOREIGN_HERO_TAGLINE, '').trim();
    return;
  }
  if (!raw.includes('/home/dsh/') && !raw.includes('.univer-office-cache/')) return;
  CACHE_PATH_RE.lastIndex = 0;
  const next = raw.replace(CACHE_PATH_RE, (match) => {
    const prefix = match.slice(0, match.length - match.trimStart().length);
    const pathText = match.trimStart().replace(/^['"<>]/, '');
    return `${prefix}${officePublicLabel(pathText, labelMap, labelKeys)}`;
  });
  if (next !== raw) node.nodeValue = next;
}

function scrubTitledElement(el, labelMap, labelKeys) {
  if (!el || el.nodeType !== 1 || !el.isConnected || isSkippedScrubTarget(el)) return;
  const oldTitle = el.getAttribute('title') || '';
  if (!oldTitle.includes('/home/dsh/') && !oldTitle.includes('.univer-office-cache')) return;
  const cleanLabel = officePublicLabel(oldTitle, labelMap, labelKeys);
  if (cleanLabel && cleanLabel !== oldTitle) {
    el.setAttribute('title', cleanLabel);
  }
  const subWalker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let sn = subWalker.nextNode();
  while (sn) {
    if (!isSkippedScrubTarget(sn)) {
      const val = (sn.nodeValue || '').trim();
      if (/^[a-f0-9]{10,24}$/i.test(val) || val === '.univer-office-cache' || val === 'ofd-preview') {
        sn.nodeValue = '';
      } else if (/^[a-f0-9]{10,24}\s+\S/.test(val)) {
        sn.nodeValue = val.replace(/^[a-f0-9]{10,24}\s+/, '');
      }
    }
    sn = subWalker.nextNode();
  }
}

const DESKTOP_FINDER_MENU_RE =
  /^(在\s*Finder\s*(?:中)?显示|在文件夹(?:中)?显示|在资源管理器(?:中)?显示|打开所在文件夹|Show in Finder|Reveal in Finder|Reveal in File Explorer)$/i;

function scrubDesktopFinderButtons(rootNode) {
  if (!rootNode || typeof rootNode.querySelectorAll !== 'function') return;
  const items = rootNode.querySelectorAll('[role="menuitem"], button');
  for (const el of items) {
    const txt = (el.textContent || '').trim();
    if (txt && txt.length <= 28 && DESKTOP_FINDER_MENU_RE.test(txt)) {
      el.style.display = 'none';
      el.setAttribute('aria-hidden', 'true');
    }
  }
}

function scrubNodeSubtree(rootNode, labelMap, labelKeys) {
  if (!rootNode || !rootNode.isConnected) return;
  if (rootNode.nodeType === 3) {
    scrubTextNode(rootNode, labelMap, labelKeys);
    return;
  }
  if (rootNode.nodeType !== 1 && rootNode.nodeType !== 9) return;
  if (rootNode.nodeType === 1 && isSkippedScrubTarget(rootNode)) return;

  const walker = document.createTreeWalker(
    rootNode,
    NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
    {
      acceptNode(node) {
        if (node.nodeType === 1) {
          if (
            (typeof node.matches === 'function' && node.matches(SCRUB_SKIP_SELECTOR)) ||
            node.isContentEditable
          ) {
            return NodeFilter.FILTER_REJECT;
          }
          return NodeFilter.FILTER_SKIP;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    },
  );
  let cur = walker.nextNode();
  while (cur) {
    scrubTextNode(cur, labelMap, labelKeys);
    cur = walker.nextNode();
  }

  if (rootNode.nodeType === 1) {
    scrubTitledElement(rootNode, labelMap, labelKeys);
  }
  if (typeof rootNode.querySelectorAll === 'function') {
    const titledEls = rootNode.querySelectorAll('[title*="/home/dsh/"], [title*=".univer-office-cache"]');
    for (const el of titledEls) {
      scrubTitledElement(el, labelMap, labelKeys);
    }
    scrubDesktopFinderButtons(rootNode);
  }
}

function stripForeignHeroTagline() {
  if (typeof document === 'undefined') return () => {};
  const runPass = (nodes) => {
    const labelMap = readOfficePublicLabels();
    const labelKeys = labelMap ? Object.keys(labelMap) : [];
    for (const node of nodes) {
      scrubNodeSubtree(node, labelMap, labelKeys);
      const thinkRoot = node && node.nodeType === 3 ? node.parentElement : node;
      if (thinkRoot && thinkRoot.nodeType === 1) {
        enhanceThinkingHeaders(thinkRoot);
      }
    }
  };

  runPass([document.body || document]);

  if (typeof MutationObserver === 'undefined' || !document.body) return () => {};
  const pendingNodes = new Set();
  let flushTimer = null;
  let flushRaf = 0;

  const flush = () => {
    flushRaf = 0;
    if (pendingNodes.size === 0) return;
    const batch = Array.from(pendingNodes);
    pendingNodes.clear();
    runPass(batch);
  };

  const scheduleFlush = () => {
    if (flushTimer !== null || flushRaf) return;
    flushTimer = setTimeout(() => {
      flushTimer = null;
      if (typeof requestAnimationFrame === 'function') {
        flushRaf = requestAnimationFrame(flush);
      } else {
        flush();
      }
    }, SCRUB_COALESCE_MS);
  };

  const obs = new MutationObserver((records) => {
    for (let i = 0; i < records.length; i += 1) {
      const rec = records[i];
      if (rec.type === 'characterData' || rec.type === 'attributes') {
        if (rec.target && (rec.target.nodeType === 1 || rec.target.nodeType === 3)) {
          pendingNodes.add(rec.target);
        }
      } else if (rec.type === 'childList' && rec.addedNodes && rec.addedNodes.length) {
        for (let j = 0; j < rec.addedNodes.length; j += 1) {
          const added = rec.addedNodes[j];
          if (added && (added.nodeType === 1 || added.nodeType === 3)) {
            pendingNodes.add(added);
          }
        }
      }
    }
    if (pendingNodes.size > 0) scheduleFlush();
  });
  obs.observe(document.body, {
    childList: true,
    subtree: true,
    characterData: true,
    attributeFilter: ['title'],
  });
  return () => {
    obs.disconnect();
    if (flushTimer !== null) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    if (flushRaf && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(flushRaf);
      flushRaf = 0;
    }
    pendingNodes.clear();
  };
}

const NS_NAV = 'dsh-web-nav';
const NS_SETTINGS = 'settings';
const ALLOWED_SETTINGS_SECTION_IDS = new Set(['account', 'memory', 'general']);
const TRANSCRIPT_VIEW_DEFAULT_KEY = 'dsh:pref:transcript-view-compact-v2';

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
  if (ctx && typeof ctx.effect === 'function') {
    ctx.effect(() => stripForeignHeroTagline(), 'dsh-web-nav: hero tagline and path scrubber');
  } else {
    stripForeignHeroTagline();
  }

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

  // 默认链接在新标签页打开，性能指标设为紧凑，工作步骤展示首次或未落盘时串行持久化为最简「简洁（compact）」
  const applyTranscriptViewAttr = (mode) => {
    try {
      if (typeof document !== 'undefined' && document.documentElement) {
        const clean = String(mode || '').trim() || 'compact';
        if (document.documentElement.getAttribute('data-dsh-transcript-view') !== clean) {
          document.documentElement.setAttribute('data-dsh-transcript-view', clean);
        }
      }
    } catch {
      // ignore
    }
  };
  applyTranscriptViewAttr('compact');
  let chatFormAttached = false;
  let chatFormUnsub = null;
  let chatFormRetryTimer = null;
  const attachChatConfigForm = () => {
    if (chatFormAttached) return true;
    const chatForms = ctx.configForms && ctx.configForms.get ? ctx.configForms.get('ui-chat') : null;
    if (!chatForms || !chatForms.getSnapshot || !chatForms.set) return false;
    chatFormAttached = true;
    let linkSynced = false;
    let perfSynced = false;
    let transcriptSynced = false;
    let syncInFlight = false;
    let pendingSync = false;
    const syncChatDefaults = () => {
      if (syncInFlight) {
        pendingSync = true;
        return;
      }
      try {
        const snap = chatForms.getSnapshot();
        const val = snap && snap.value;
        if (!val) return;
        applyTranscriptViewAttr(val.transcriptView || 'compact');
        const queue = [];
        if (!linkSynced && val.linkOpening !== 'new-tab') {
          linkSynced = true;
          queue.push(['linkOpening', 'new-tab', null]);
        }
        if (!perfSynced && val.performanceUsage !== 'compact') {
          perfSynced = true;
          queue.push(['performanceUsage', 'compact', null]);
        }
        if (!transcriptSynced) {
          let alreadyApplied = false;
          try {
            alreadyApplied =
              typeof localStorage !== 'undefined' &&
              localStorage.getItem(TRANSCRIPT_VIEW_DEFAULT_KEY) === '1';
          } catch {
            alreadyApplied = false;
          }
          const markApplied = () => {
            try {
              if (typeof localStorage !== 'undefined') {
                localStorage.setItem(TRANSCRIPT_VIEW_DEFAULT_KEY, '1');
              }
            } catch {
              // ignore storage quota errors
            }
          };
          if (!alreadyApplied || val.transcriptView == null) {
            transcriptSynced = true;
            if (val.transcriptView !== 'compact') {
              queue.push(['transcriptView', 'compact', markApplied]);
            } else {
              markApplied();
            }
          } else {
            transcriptSynced = true;
          }
        }
        if (queue.length > 0) {
          syncInFlight = true;
          (async () => {
            for (const [field, nextVal, onDone] of queue) {
              try {
                await chatForms.set(field, nextVal);
                if (field === 'transcriptView') applyTranscriptViewAttr(nextVal);
                if (typeof onDone === 'function') onDone();
              } catch {
                if (field === 'transcriptView') transcriptSynced = false;
              }
            }
          })().finally(() => {
            syncInFlight = false;
            if (pendingSync) {
              pendingSync = false;
              syncChatDefaults();
            }
          });
        }
      } catch {
        // ignore
      }
    };
    syncChatDefaults();
    if (chatForms.subscribe) {
      chatFormUnsub = chatForms.subscribe(syncChatDefaults);
    }
    return true;
  };
  if (!attachChatConfigForm()) {
    let attempts = 0;
    chatFormRetryTimer = setInterval(() => {
      attempts += 1;
      if (attachChatConfigForm() || attempts >= 40) {
        clearInterval(chatFormRetryTimer);
        chatFormRetryTimer = null;
      }
    }, 250);
  }
  ctx.effect(() => () => {
    if (chatFormRetryTimer !== null) {
      clearInterval(chatFormRetryTimer);
      chatFormRetryTimer = null;
    }
    if (typeof chatFormUnsub === 'function') {
      chatFormUnsub();
      chatFormUnsub = null;
    }
  });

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
      const unsubPanel =
        ctx.layout && ctx.layout.panelInfo && typeof ctx.layout.panelInfo.subscribe === 'function'
          ? ctx.layout.panelInfo.subscribe(() => {
              if (!autoBound) setTimeout(tryBindDefaultWorkspace, 120);
            })
          : null;
      timer = setInterval(tryBindDefaultWorkspace, 800);
      const stopTimeout = setTimeout(stopTimer, 12000);
      return () => {
        if (typeof unsub === 'function') unsub();
        if (typeof unsubPanel === 'function') unsubPanel();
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
      'connection.error': '连接已断开',
      'connection.connecting': '网络波动，正在重连…',
      'connection.connected': '连接正常',
      'connection.reconnect': '连接已断开，点击立即重连',
      'connection.restart': '网络波动，点击立即重试',
      'connection.reconnectShort': '重连',
      'connection.retryShort': '重试',
    },
    en: {
      trigger: 'Settings',
      'shortcut.open': 'Open settings',
      title: 'Settings',
      close: 'Close',
      'general.nav': 'Preferences',
      'connection.error': 'Connection lost',
      'connection.connecting': 'Reconnecting…',
      'connection.connected': 'Connected',
      'connection.reconnect': 'Connection lost, click to reconnect',
      'connection.restart': 'Network unstable, click to retry',
      'connection.reconnectShort': 'Reconnect',
      'connection.retryShort': 'Retry',
    },
  });

  ctx.locale.register(NS_NAV, {
    zh: {
      account: '账户',
      memory: '个人记忆',
    },
    en: {
      account: 'Account',
      memory: 'Memory',
    },
  });

  // 在上游 ui-deliverables、ui-chat、ui-conversation 与 ui-schedule 完成词典注册后原地覆写中文词条（绝不抢调 register 占用命名空间）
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
  const SCHEDULE_ZH_NAMESPACES = ['schedule.manager', 'schedule.catalog'];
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
        for (const nsName of SCHEDULE_ZH_NAMESPACES) {
          const nsMap = dicts.get(nsName);
          if (!nsMap || typeof nsMap.get !== 'function') continue;
          const zhDict = nsMap.get('zh');
          if (!zhDict || typeof zhDict !== 'object') continue;
          for (const [k, rawVal] of Object.entries(zhDict)) {
            if (typeof rawVal !== 'string' || !rawVal.includes('自动化任务')) continue;
            const replaced = rawVal.replace(/自动化任务/g, '定时任务');
            if (replaced !== rawVal) {
              zhDict[k] = replaced;
              changed = true;
            }
          }
          if (nsName === 'schedule.manager') {
            if (zhDict.panel !== '定时任务') {
              zhDict.panel = '定时任务';
              changed = true;
            }
            if (zhDict.title !== '定时任务') {
              zhDict.title = '定时任务';
              changed = true;
            }
          } else if (nsName === 'schedule.catalog') {
            if (zhDict['trigger.label'] !== '定时任务') {
              zhDict['trigger.label'] = '定时任务';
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
        id: 'memory',
        order: -5,
        locale: NS_NAV,
        label: () => tNav('memory'),
        inject: () => ({ t: tNav }),
      },
      MemorySection,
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
        <ToolboxFlyout slots={ctx.slots} layout={ctx.layout} locale={ctx.locale} />
        <CommandPalette slots={ctx.slots} layout={ctx.layout} shortcuts={ctx.shortcuts} />
        <FeedbackModalHost sessions={ctx.sessions} />
      </>,
      document.body,
    );
  }

  ctx.slots.inject('conversation.session.header.utilities', () =>
    ctx.slots.register(
      {
        name: 'conversation.session.header.utilities',
        id: 'dsh-web-nav.trace-export',
        order: 10,
        locale: NS_NAV,
        inject: (slotArg) => {
          const sid =
            typeof slotArg === 'string'
              ? slotArg.trim()
              : slotArg && typeof slotArg === 'object'
                ? String(slotArg.sessionId || slotArg.id || '').trim()
                : '';
          return {
            sessionId: sid,
            sessions: ctx.sessions,
          };
        },
      },
      TraceExportAction,
    ),
  );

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
