import * as ReactModule from 'react';
import * as ReactDOMModule from 'react-dom';
import * as JsxRuntimeModule from 'react/jsx-runtime';
import * as PrimitivesModule from '@deepseek-ai/dsh-client-ui-primitives';
import * as SlotsModule from '@deepseek-ai/dsh-client-ui-slots';
import * as UiKitModule from '@dsh-web/ui';
import {
  Button,
  Icon,
  QinghengRoot,
  SIDEBAR_PINNED_APPS_KEY,
  SIDEBAR_PINS_CHANGED_EVENT,
  deriveShortSlotKeys,
  expectedUrlUser,
  instanceApiUrl,
  isSidebarAppPinned,
  matchesPanelIdPrefix,
  readPinnedSidebarApps,
  readSidebarPanelEntries,
  requestSelfInstanceRestart,
  resolveBaseSidebarNavRank,
} from '@dsh-web/ui';
import { PBASE } from '../defaults.js';
import { runtimeBus } from '../runtimeBus.js';

import pluginsManifest from '../../../../../plugins-manifest.json';

const React = ReactModule.default || ReactModule;

const BUILTIN_PANEL_IDS = new Set([
  'library',
  'schedules',
  'dsh-web-library',
  'dsh-web-market',
  'dsh-web-nav',
  'dsh-web-browser-sidebar',
  'dsh-web-entry-menu',
  'dsh-web-default-model',
  'dsh-web-sample',
]);

const BUILTIN_WORKBENCH_PLUGIN_IDS = new Set([
  ...(Array.isArray(pluginsManifest?.plugins) ? pluginsManifest.plugins.map((p) => p.id) : []),
  ...(Array.isArray(pluginsManifest?.retired_builtin_ids) ? pluginsManifest.retired_builtin_ids : []),
]);

function isBuiltinPanelId(slotId) {
  if (!slotId) return false;
  for (const b of BUILTIN_PANEL_IDS) {
    if (matchesPanelIdPrefix(slotId, b)) return true;
  }
  return false;
}

function isWorkbenchPluginId(slotOrPkgId) {
  if (!slotOrPkgId) return false;
  for (const p of BUILTIN_WORKBENCH_PLUGIN_IDS) {
    if (matchesPanelIdPrefix(slotOrPkgId, p)) return true;
  }
  const dynamicPlugins = Array.isArray(runtimeBus.workbenchPluginIds)
    ? runtimeBus.workbenchPluginIds
    : [];
  for (const p of dynamicPlugins) {
    if (matchesPanelIdPrefix(slotOrPkgId, p)) return true;
  }
  return false;
}

function isBusinessAppEntry(raw) {
  if (!raw || typeof raw !== 'object' || !raw.item) return false;
  const item = String(raw.item);
  if (isWorkbenchPluginId(item) || raw.category === 'plugin') return false;
  const spec = raw.spec && typeof raw.spec === 'object' ? raw.spec : {};
  return raw.category === 'app' || spec.appKind === 'business-app';
}

function isAuthorizedStaticSlot(slotId, desiredMap) {
  if (!slotId || !desiredMap) return false;
  if (desiredMap.has(slotId)) return true;
  for (const pkgKey of desiredMap.keys()) {
    if (matchesPanelIdPrefix(slotId, pkgKey)) return true;
    for (const shortKey of deriveShortSlotKeys(pkgKey)) {
      if (matchesPanelIdPrefix(slotId, shortKey)) return true;
    }
  }
  return false;
}

function normalizeAppRecord(raw) {
  if (!isBusinessAppEntry(raw)) return null;
  const spec = raw.spec && typeof raw.spec === 'object' ? raw.spec : {};
  const managedService =
    raw.managedService ||
    raw.managed_service ||
    spec.managedService ||
    spec.managed_service ||
    '';
  const managedGatewayPrefix =
    raw.managedGatewayPrefix ||
    raw.managed_gateway_prefix ||
    spec.managedGatewayPrefix ||
    spec.managed_gateway_prefix ||
    (managedService ? `/services/platform/apps/${managedService}` : '');
  const requiresHostBoot = Boolean(raw.requiresHostBoot || spec.requiresHostBoot);
  const hasHostService = Boolean(
    requiresHostBoot || (!managedService && (raw.hasHostService || spec.hasHostService)),
  );
  return {
    item: String(raw.item),
    title: String(raw.title || spec.title || raw.item),
    description: String(raw.description || ''),
    version: String(raw.version || spec.version || ''),
    tarballSha256: String(raw.tarballSha256 || spec.tarballSha256 || spec.tarball_sha256 || ''),
    staticBootVersion: String(raw.staticBootVersion || ''),
    requiresHostBoot,
    hasHostService,
    managedService: String(managedService),
    managedGatewayPrefix: String(managedGatewayPrefix),
  };
}

function PendingRestartAppView({ appMeta, reasonText }) {
  const [restarting, setRestarting] = React.useState(false);
  const [errMsg, setErrMsg] = React.useState('');

  const handleRestart = async () => {
    if (restarting) return;
    setRestarting(true);
    setErrMsg('');
    try {
      await requestSelfInstanceRestart(PBASE, {
        endpoint: '/api/instance/restart',
        username: expectedUrlUser(),
      });
    } catch (err) {
      setRestarting(false);
      setErrMsg(String((err && err.message) || '重启请求失败，请稍后重试'));
    }
  };

  return (
    <QinghengRoot>
      <div
        data-testid={`pending-restart-app-${appMeta.item}`}
        style={{
          minHeight: '100%',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '32px 24px',
          background: 'var(--q-bg)',
          color: 'var(--q-text-1)',
        }}
      >
        <div
          style={{
            width: '100%',
            maxWidth: '520px',
            padding: '28px',
            borderRadius: '12px',
            background: 'var(--q-surface-1)',
            border: '1px solid var(--q-line)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '12px' }}>
            <Icon name="layers" size={20} />
            <h2 style={{ margin: 0, fontSize: '18px', fontWeight: 600, color: 'var(--q-text-1)' }}>
              {appMeta.title}
            </h2>
          </div>
          {appMeta.description ? (
            <p style={{ margin: '0 0 12px 0', fontSize: '14px', color: 'var(--q-text-2)', lineHeight: 1.6 }}>
              {appMeta.description}
            </p>
          ) : null}
          <p style={{ margin: '0 0 20px 0', fontSize: '14px', color: 'var(--q-text-2)', lineHeight: 1.6 }}>
            {reasonText ||
              '管理员已为您开通该业务应用权限。该应用包含工作台文档处理服务组件，重启个人工作台后即可完整启用全部功能（历史对话与资料库文件均完整保留）。'}
          </p>
          {errMsg ? (
            <p style={{ margin: '0 0 16px 0', fontSize: '13px', color: 'var(--q-danger)' }}>{errMsg}</p>
          ) : null}
          <div style={{ display: 'flex', gap: '12px' }}>
            <Button variant="primary" disabled={restarting} onClick={handleRestart}>
              {restarting ? '正在重启个人工作台...' : '立即重启工作台启用'}
            </Button>
          </div>
        </div>
      </div>
    </QinghengRoot>
  );
}

let CachedSlotErrorBoundary = null;

function getDynamicSlotErrorBoundary() {
  if (CachedSlotErrorBoundary) return CachedSlotErrorBoundary;
  const BaseComp = (React && React.Component) || ReactModule.Component;
  if (typeof BaseComp !== 'function') return null;

  class DynamicSlotErrorBoundary extends BaseComp {
    constructor(props) {
      super(props);
      this.state = { hasError: false };
    }

    static getDerivedStateFromError() {
      return { hasError: true };
    }

    componentDidCatch() {
      // Isolate dynamic business-app render failure so host workbench never crashes
    }

    render() {
      if (this.state.hasError) {
        if (this.props.slotName === 'main') {
          return (
            <PendingRestartAppView
              appMeta={this.props.appMeta}
              reasonText="该业务应用包含待初始化的工作台服务组件，重启个人工作台后即可正常打开使用（历史对话与资料库文件均完整保留）。"
            />
          );
        }
        if (this.props.slotName === 'sidebar.panellist') {
          return (
            <span style={{ display: 'inline-flex' }}>
              <Icon name="layers" size={16} />
            </span>
          );
        }
        return null;
      }
      return this.props.children;
    }
  }

  CachedSlotErrorBoundary = DynamicSlotErrorBoundary;
  return CachedSlotErrorBoundary;
}

function wrapDynamicSlotComponent(Component, slotName, appMeta) {
  if (typeof Component !== 'function' && !(Component && typeof Component === 'object')) {
    return Component;
  }
  const Boundary = getDynamicSlotErrorBoundary();
  if (!Boundary) return Component;
  function SafeDynamicSlotWrapper(props) {
    return (
      <Boundary slotName={slotName} appMeta={appMeta}>
        <Component {...props} />
      </Boundary>
    );
  }
  SafeDynamicSlotWrapper.displayName = `SafeDynamicSlot(${appMeta.item}:${slotName || 'slot'})`;
  return SafeDynamicSlotWrapper;
}

function createBundleRequire(item) {
  return (modId) => {
    if (modId === 'react') return ReactModule.default || ReactModule;
    if (modId === 'react-dom') return ReactDOMModule.default || ReactDOMModule;
    if (modId === 'react/jsx-runtime' || modId === 'react/jsx-dev-runtime') {
      return JsxRuntimeModule;
    }
    if (modId === '@deepseek-ai/dsh-client-ui-primitives') return PrimitivesModule;
    if (modId === '@deepseek-ai/dsh-client-ui-slots') return SlotsModule;
    if (modId === '@dsh-web/ui') return UiKitModule;
    throw new Error(`Unsupported dynamic app dependency "${modId}" in ${item}`);
  };
}

function evaluateClientBundle(item, code) {
  let captured = null;
  const shimWindow = new Proxy(typeof window !== 'undefined' ? window : globalThis, {
    get(target, prop) {
      if (prop === '__ModuleLoader__') {
        return {
          load(spec) {
            captured = spec;
          },
        };
      }
      const val = target[prop];
      return typeof val === 'function' && !val.prototype && !/^[A-Z]/.test(String(prop))
        ? val.bind(target)
        : val;
    },
  });

  // eslint-disable-next-line no-new-func
  const runner = new Function('window', 'globalThis', 'self', code);
  runner(shimWindow, shimWindow, shimWindow);

  const loaderFn =
    captured &&
    (typeof captured.factory === 'function'
      ? captured.factory
      : typeof captured.load === 'function'
        ? captured.load
        : null);
  if (!loaderFn) {
    throw new Error(`Dynamic app bundle ${item} did not register via __ModuleLoader__.load`);
  }
  const modExports = loaderFn(createBundleRequire(item));
  if (!modExports || typeof modExports.apply !== 'function') {
    throw new Error(`Dynamic app bundle ${item} missing apply(ctx)`);
  }
  return modExports;
}

function createScopedDynamicCtx(ctx, record) {
  const disposers = [];
  const panelIds = new Set([record.item]);

  const registerSlotTracked = (options, Component) => {
    if (options && (options.id || options.key)) {
      panelIds.add(String(options.id || options.key));
    }
    const slotName = options && options.name ? String(options.name) : '';
    const SafeComponent = wrapDynamicSlotComponent(Component, slotName, record);
    const dispose = ctx.slots.register(options, SafeComponent);
    if (typeof dispose === 'function') disposers.push(dispose);
    return dispose;
  };

  const scopedSlots = Object.create(ctx.slots);
  scopedSlots.register = registerSlotTracked;
  scopedSlots.inject = (slotName, callback) => {
    const dispose = ctx.slots.inject(slotName, () => {
      const inner = callback();
      if (typeof inner === 'function') {
        disposers.push(inner);
      } else if (inner && typeof inner[Symbol.iterator] === 'function') {
        const collected = [...inner];
        for (const fn of collected) {
          if (typeof fn === 'function') disposers.push(fn);
        }
        return collected;
      }
      return inner;
    });
    if (typeof dispose === 'function') disposers.push(dispose);
    return dispose;
  };

  const scopedLocale = Object.create(ctx.locale);
  scopedLocale.register = (ns, localeOrDicts, singleDict) => {
    try {
      const dispose =
        singleDict !== undefined
          ? ctx.locale.register(ns, localeOrDicts, singleDict)
          : ctx.locale.register(ns, localeOrDicts);
      if (typeof dispose === 'function') disposers.push(dispose);
      return dispose;
    } catch {
      // 若同名命名空间已存在（例如同页面重复热重载），安全合并字典键值而不抛异常
      try {
        const nsMap = ctx.locale && ctx.locale.dicts && ctx.locale.dicts.get(ns);
        if (nsMap) {
          const pairs =
            typeof localeOrDicts === 'string'
              ? [[localeOrDicts, singleDict || {}]]
              : Object.entries(localeOrDicts || {});
          for (const [lang, entries] of pairs) {
            const target = nsMap.get(String(lang).toLowerCase());
            if (target && entries && typeof entries === 'object') {
              Object.assign(target, entries);
            }
          }
        }
      } catch {
        // ignore
      }
      return () => {};
    }
  };

  const scopedCtx = Object.create(ctx);
  Object.defineProperty(scopedCtx, 'slots', { value: scopedSlots, enumerable: true });
  Object.defineProperty(scopedCtx, 'locale', { value: scopedLocale, enumerable: true });
  scopedCtx.effect = (fn) => {
    try {
      const cleanup = fn();
      if (typeof cleanup === 'function') disposers.push(cleanup);
    } catch {
      // ignore effect error inside dynamic app
    }
  };

  const disposeAll = () => {
    for (let i = disposers.length - 1; i >= 0; i -= 1) {
      try {
        disposers[i]();
      } catch {
        // ignore
      }
    }
    disposers.length = 0;
  };

  return { scopedCtx, panelIds, disposeAll };
}

function mountGatewayIframeFallback(ctx, appMeta) {
  const { scopedCtx, panelIds, disposeAll } = createScopedDynamicCtx(ctx, appMeta);
  const ns = `dyn-app-${appMeta.item}`;
  const panelId = appMeta.item;
  const gatewayHref = `${appMeta.managedGatewayPrefix.replace(/\/$/, '')}/`;

  scopedCtx.locale.register(ns, {
    zh: { panel: appMeta.title },
    en: { panel: appMeta.title },
  });
  const t = scopedCtx.locale.bind(ns);

  function FallbackIcon() {
    return (
      <span style={{ display: 'inline-flex' }}>
        <Icon name="layers" size={16} />
      </span>
    );
  }

  function FallbackPanel() {
    return (
      <div className="q-app-iframe-panel" data-testid={`dynamic-app-panel-${panelId}`}>
        <iframe
          title={appMeta.title}
          src={gatewayHref}
          className="q-app-iframe-panel__frame"
        />
      </div>
    );
  }

  scopedCtx.slots.register({ name: 'main', key: panelId, locale: ns }, FallbackPanel);
  scopedCtx.slots.inject('sidebar.panellist', () =>
    scopedCtx.slots.register(
      {
        name: 'sidebar.panellist',
        id: panelId,
        order: 88,
        locale: ns,
        label: () => t('panel'),
      },
      FallbackIcon,
    ),
  );

  return { panelIds, dispose: disposeAll, version: appMeta.version, tarballSha256: appMeta.tarballSha256 || '' };
}

function mountPendingHostRestartFallback(ctx, appMeta) {
  const { scopedCtx, panelIds, disposeAll } = createScopedDynamicCtx(ctx, appMeta);
  const ns = `dyn-app-pending-${appMeta.item}`;
  const panelId = appMeta.item;

  scopedCtx.locale.register(ns, {
    zh: { panel: appMeta.title },
    en: { panel: appMeta.title },
  });
  const t = scopedCtx.locale.bind(ns);

  function PendingIcon() {
    return (
      <span style={{ display: 'inline-flex' }}>
        <Icon name="layers" size={16} />
      </span>
    );
  }

  function PendingPanel() {
    return <PendingRestartAppView appMeta={appMeta} />;
  }

  scopedCtx.slots.register({ name: 'main', key: panelId, locale: ns }, PendingPanel);
  scopedCtx.slots.inject('sidebar.panellist', () =>
    scopedCtx.slots.register(
      {
        name: 'sidebar.panellist',
        id: panelId,
        order: 88,
        locale: ns,
        label: () => t('panel'),
      },
      PendingIcon,
    ),
  );

  return { panelIds, dispose: disposeAll, version: appMeta.version, tarballSha256: appMeta.tarballSha256 || '' };
}

async function fetchAppClientPayload(item) {
  const r = await fetch(instanceApiUrl(`api/dsh-web-market/app-client?item=${encodeURIComponent(item)}`), {
    credentials: 'same-origin',
  });
  if (!r.ok) return null;
  const ctype = String(r.headers.get('content-type') || '').toLowerCase();
  if (ctype.includes('application/json')) {
    const data = await r.json();
    if (data && data.ok !== false && typeof data.code === 'string' && data.code.trim()) {
      return {
        code: data.code,
        requiresHostBoot: Boolean(data.requiresHostBoot),
        title: data.title ? String(data.title) : '',
        description: data.description ? String(data.description) : '',
      };
    }
    return null;
  }
  const text = await r.text();
  return text && text.trim() ? { code: text, requiresHostBoot: false } : null;
}

function closePanelIfActive(ctx, panelIds) {
  try {
    const activeId =
      ctx.layout &&
      ctx.layout.panelInfo &&
      typeof ctx.layout.panelInfo.getSnapshot === 'function'
        ? ctx.layout.panelInfo.getSnapshot().activePanelId
        : null;
    if (activeId && panelIds.has(activeId) && typeof ctx.layout.selectPanel === 'function') {
      ctx.layout.selectPanel(null);
    }
  } catch {
    // ignore
  }
}

function findSidebarRootElements() {
  if (typeof document === 'undefined') return [];
  const roots = new Set();
  const minHeight = typeof window !== 'undefined' ? Math.max(360, window.innerHeight * 0.55) : 360;
  const anchors = document.querySelectorAll(
    '[data-nav-group-container="1"], button[class*="_newSession"], [data-sidebar-workspace-header]',
  );
  anchors.forEach((anchor) => {
    let cur = anchor.parentElement;
    let matchedRoot = null;
    while (cur && cur !== document.body && cur !== document.documentElement) {
      const tag = cur.tagName;
      const cls = typeof cur.className === 'string' ? cur.className : '';
      if (tag === 'ASIDE' || tag === 'NAV' || cls.includes('_root')) {
        const rect = cur.getBoundingClientRect();
        if (rect.height >= minHeight && rect.width > 0 && rect.width < 520) {
          matchedRoot = cur;
        }
      }
      cur = cur.parentElement;
    }
    if (matchedRoot) roots.add(matchedRoot);
  });
  return [...roots];
}

function syncSidebarRailFlags() {
  if (typeof document === 'undefined') return;
  for (const el of findSidebarRootElements()) {
    const width = el.getBoundingClientRect().width;
    if (width <= 0) continue;
    const next = width < 120 ? '1' : '0';
    if (el.getAttribute('data-sidebar-rail') !== next) {
      el.setAttribute('data-sidebar-rail', next);
    }
  }
}

function syncSidebarDataPanelAttributes(ctx, revokedStaticIds, knownStaticTitles) {
  if (typeof document === 'undefined') return;
  if (typeof window !== 'undefined') {
    window.__dshRevokedPanelIds = new Set(revokedStaticIds);
  }
  const entries = readSidebarPanelEntries(ctx.slots);
  const labelToId = new Map();
  if (knownStaticTitles) {
    for (const [sid, title] of knownStaticTitles.entries()) {
      if (sid && title) labelToId.set(title, sid);
    }
  }
  for (const ent of entries) {
    const opts = (ent && ent.options) || {};
    const pid = opts.id ? String(opts.id) : '';
    if (!pid) continue;
    const label = String(
      (SlotsModule && SlotsModule.resolveSlotLabel
        ? SlotsModule.resolveSlotLabel(opts.label)
        : typeof opts.label === 'function'
          ? opts.label()
          : opts.label) || pid,
    );
    labelToId.set(label, pid);
  }

  const revokedLabels = new Set();
  for (const [label, mappedPid] of labelToId.entries()) {
    if (revokedStaticIds.has(mappedPid)) {
      revokedLabels.add(label);
    }
  }

  const pinnedApps = readPinnedSidebarApps();
  const markedPinnedContainers = new Set();
  document.querySelectorAll('aside button[aria-label], nav button[aria-label]').forEach((btn) => {
    const aria = btn.getAttribute('aria-label') || '';
    const pid = labelToId.get(aria);
    const rowWrap = btn.parentElement;
    if (!rowWrap || rowWrap.tagName !== 'DIV') return;
    if (pid && rowWrap.getAttribute('data-panel-id') !== pid) {
      rowWrap.setAttribute('data-panel-id', pid);
    }
    const isRevoked = Boolean(
      (pid && revokedStaticIds.has(pid)) || (aria && revokedLabels.has(aria)),
    );
    if (isRevoked) {
      if (rowWrap.getAttribute('data-dsh-hidden-nav') !== '1') {
        rowWrap.setAttribute('data-dsh-hidden-nav', '1');
      }
      rowWrap.removeAttribute('data-nav-group');
      rowWrap.removeAttribute('data-nav-rank');
      rowWrap.removeAttribute('data-nav-pinned');
      rowWrap.removeAttribute('data-nav-pinned-first');
    } else {
      if (rowWrap.hasAttribute('data-dsh-hidden-nav')) {
        rowWrap.removeAttribute('data-dsh-hidden-nav');
      }
      if (pid) {
        const navContainer = rowWrap.parentElement;
        if (navContainer && navContainer.getAttribute('data-nav-group-container') !== '1') {
          navContainer.setAttribute('data-nav-group-container', '1');
        }
        const baseRank = resolveBaseSidebarNavRank(pid);
        if (baseRank) {
          if (rowWrap.getAttribute('data-nav-group') !== 'base') {
            rowWrap.setAttribute('data-nav-group', 'base');
          }
          if (rowWrap.getAttribute('data-nav-rank') !== baseRank) {
            rowWrap.setAttribute('data-nav-rank', baseRank);
          }
          rowWrap.removeAttribute('data-nav-pinned');
          rowWrap.removeAttribute('data-nav-pinned-first');
        } else if (pid === 'dsh-web-sample') {
          // 仅在 E2E 测试栈显式挂载的示例验证插件保持侧栏直达可见（生产默认不安装）
          rowWrap.removeAttribute('data-nav-group');
          rowWrap.removeAttribute('data-nav-rank');
          rowWrap.removeAttribute('data-nav-pinned');
          rowWrap.removeAttribute('data-nav-pinned-first');
        } else {
          if (rowWrap.getAttribute('data-nav-group') !== 'app-shelf') {
            rowWrap.setAttribute('data-nav-group', 'app-shelf');
          }
          if (rowWrap.hasAttribute('data-nav-rank')) {
            rowWrap.removeAttribute('data-nav-rank');
          }
          const pinned = isSidebarAppPinned(pid, pinnedApps);
          const pinnedAttr = pinned ? '1' : '0';
          if (rowWrap.getAttribute('data-nav-pinned') !== pinnedAttr) {
            rowWrap.setAttribute('data-nav-pinned', pinnedAttr);
          }
          if (pinned && navContainer && !markedPinnedContainers.has(navContainer)) {
            markedPinnedContainers.add(navContainer);
            if (rowWrap.getAttribute('data-nav-pinned-first') !== '1') {
              rowWrap.setAttribute('data-nav-pinned-first', '1');
            }
          } else if (rowWrap.hasAttribute('data-nav-pinned-first')) {
            rowWrap.removeAttribute('data-nav-pinned-first');
          }
        }
      }
    }
  });
  syncSidebarRailFlags();

  if (revokedStaticIds.size === 0) {
    document
      .querySelectorAll('aside div[data-dsh-hidden-nav="1"], nav div[data-dsh-hidden-nav="1"]')
      .forEach((el) => {
        el.removeAttribute('data-dsh-hidden-nav');
      });
  }

  let styleEl = document.getElementById('dsh-revoked-apps-css');
  if (revokedStaticIds.size === 0) {
    if (styleEl && styleEl.textContent) styleEl.textContent = '';
    return;
  }
  if (!styleEl) {
    styleEl = document.createElement('style');
    styleEl.id = 'dsh-revoked-apps-css';
    document.head.appendChild(styleEl);
  }

  const rules = ['[data-dsh-hidden-nav="1"] { display: none !important; }'];
  for (const pid of revokedStaticIds) {
    const safePid = pid.replace(/["\\]/g, '\\$&');
    rules.push(`[data-panel-id="${safePid}"] { display: none !important; }`);
    for (const [label, mappedPid] of labelToId.entries()) {
      if (mappedPid === pid) {
        const safeLabel = label.replace(/["\\]/g, '\\$&');
        rules.push(
          `aside div:has(> button[aria-label="${safeLabel}"]) { display: none !important; }`,
        );
        rules.push(
          `nav div:has(> button[aria-label="${safeLabel}"]) { display: none !important; }`,
        );
      }
    }
  }
  const nextCss = rules.join('\n');
  if (styleEl.textContent !== nextCss) {
    styleEl.textContent = nextCss;
  }
}

export function installHotAppsManager(ctx) {
  if (typeof window === 'undefined' || window.__dshHotAppsInstalled) return;
  window.__dshHotAppsInstalled = true;

  const mountedDynamic = new Map(); // item -> { panelIds: Set<string>, dispose: () => void, version: string }
  const revokedStaticIds = new Set();
  const knownStaticTitles = new Map(); // item -> title
  let syncing = false;
  let queued = false;

  const getStaticBootAppIds = (desiredMap) => {
    const dynamicPanelIds = new Set();
    for (const rec of mountedDynamic.values()) {
      for (const pid of rec.panelIds) dynamicPanelIds.add(pid);
    }
    const bootAppPkgs = new Set();
    const staticIds = new Set();
    const profileMap =
      runtimeBus.profilePluginVersions && typeof runtimeBus.profilePluginVersions === 'object'
        ? runtimeBus.profilePluginVersions
        : {};
    for (const pid of Object.keys(profileMap)) {
      if (!pid || isBuiltinPanelId(pid) || isWorkbenchPluginId(pid) || dynamicPanelIds.has(pid)) {
        continue;
      }
      bootAppPkgs.add(pid);
      staticIds.add(pid);
    }
    if (desiredMap) {
      for (const [item, appMeta] of desiredMap.entries()) {
        if (
          appMeta.staticBootVersion &&
          !isBuiltinPanelId(item) &&
          !isWorkbenchPluginId(item) &&
          !dynamicPanelIds.has(item)
        ) {
          bootAppPkgs.add(item);
          staticIds.add(item);
        }
        if (staticIds.has(item) && appMeta.title) {
          knownStaticTitles.set(item, appMeta.title);
        }
      }
    }
    if (bootAppPkgs.size > 0) {
      for (const ent of readSidebarPanelEntries(ctx.slots)) {
        const opts = (ent && ent.options) || {};
        const pid = opts.id ? String(opts.id) : '';
        if (!pid || isBuiltinPanelId(pid) || isWorkbenchPluginId(pid) || dynamicPanelIds.has(pid)) {
          continue;
        }
        const belongsToBootApp = [...bootAppPkgs].some((pkg) => {
          if (matchesPanelIdPrefix(pid, pkg) || opts.locale === pkg) return true;
          return deriveShortSlotKeys(pkg).some((sk) => matchesPanelIdPrefix(pid, sk));
        });
        if (belongsToBootApp) {
          staticIds.add(pid);
        }
      }
    }
    return staticIds;
  };

  const reconcileAuthorizedApps = async (rawApps) => {
    if (!Array.isArray(rawApps)) return;
    const desiredMap = new Map();
    for (const row of rawApps) {
      const norm = normalizeAppRecord(row);
      if (norm) desiredMap.set(norm.item, norm);
    }

    // 1. 卸载已被下架或撤销授权的动态挂载应用（1 秒内立即从左侧栏消失）
    for (const [item, handle] of [...mountedDynamic.entries()]) {
      const nextMeta = desiredMap.get(item);
      const versionChanged =
        nextMeta && nextMeta.version && handle.version && nextMeta.version !== handle.version;
      const shaChanged =
        nextMeta &&
        (nextMeta.tarballSha256 || handle.tarballSha256) &&
        nextMeta.tarballSha256 !== handle.tarballSha256;
      if (!nextMeta || versionChanged || shaChanged) {
        mountedDynamic.delete(item);
        closePanelIfActive(ctx, handle.panelIds);
        handle.dispose();
      }
    }

    // 2. 处理容器启动时静态预装但运行期被管理员下架/撤权（或重新授权）的应用
    const staticIds = getStaticBootAppIds(desiredMap);
    revokedStaticIds.clear();
    for (const sid of staticIds) {
      if (!isAuthorizedStaticSlot(sid, desiredMap)) {
        revokedStaticIds.add(sid);
      }
    }
    if (revokedStaticIds.size > 0) {
      closePanelIfActive(ctx, revokedStaticIds);
    }
    syncSidebarDataPanelAttributes(ctx, revokedStaticIds, knownStaticTitles);

    // 3. 免重启热挂载新上架授权的业务应用：
    //    - 若含未启动的 Node 宿主服务（cordis.patch.yml + host.js，无外部托管容器），挂载青衡重启引导面板，杜绝宿主路由未就绪导致前端报错崩溃；
    //    - 其余全栈应用动态执行 lib/client.js 并包裹 React 错误边界与异常回滚清理。
    for (const [item, appMeta] of desiredMap.entries()) {
      if (staticIds.has(item) || mountedDynamic.has(item)) continue;
      if (
        !appMeta.staticBootVersion &&
        (appMeta.requiresHostBoot || (appMeta.hasHostService && !appMeta.managedGatewayPrefix))
      ) {
        mountedDynamic.set(item, mountPendingHostRestartFallback(ctx, appMeta));
        continue;
      }
      try {
        const payload = await fetchAppClientPayload(item);
        if (
          payload &&
          payload.requiresHostBoot &&
          !appMeta.staticBootVersion &&
          (appMeta.requiresHostBoot || !appMeta.managedGatewayPrefix)
        ) {
          const enrichedMeta = {
            ...appMeta,
            title: payload.title || appMeta.title,
            description: payload.description || appMeta.description,
          };
          mountedDynamic.set(item, mountPendingHostRestartFallback(ctx, enrichedMeta));
          continue;
        }
        if (payload && payload.code) {
          const pluginExports = evaluateClientBundle(item, payload.code);
          const { scopedCtx, panelIds, disposeAll } = createScopedDynamicCtx(ctx, appMeta);
          try {
            await Promise.resolve(pluginExports.apply(scopedCtx));
          } catch (applyErr) {
            disposeAll();
            throw applyErr;
          }
          mountedDynamic.set(item, {
            panelIds,
            dispose: disposeAll,
            version: appMeta.version,
            tarballSha256: appMeta.tarballSha256 || '',
          });
        } else if (appMeta.managedGatewayPrefix) {
          const fallbackHandle = mountGatewayIframeFallback(ctx, appMeta);
          mountedDynamic.set(item, fallbackHandle);
        }
      } catch {
        if (!mountedDynamic.has(item)) {
          if (appMeta.managedGatewayPrefix) {
            mountedDynamic.set(item, mountGatewayIframeFallback(ctx, appMeta));
          } else {
            mountedDynamic.set(item, mountPendingHostRestartFallback(ctx, appMeta));
          }
        }
      }
    }

    syncSidebarDataPanelAttributes(ctx, revokedStaticIds, knownStaticTitles);
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('dsh:sidebar-shelf-updated'));
    }
  };

  const pollCatalogApps = async () => {
    if (syncing) {
      queued = true;
      return;
    }
    syncing = true;
    try {
      const r = await fetch(instanceApiUrl('api/dsh-web-market/catalog'), { credentials: 'same-origin' });
      if (r.ok) {
        const data = await r.json();
        if (data && data.profilePluginVersions && typeof data.profilePluginVersions === 'object') {
          runtimeBus.profilePluginVersions = data.profilePluginVersions;
        }
        if (data && Array.isArray(data.plugins)) {
          runtimeBus.workbenchPluginIds = data.plugins;
        }
        if (data && Array.isArray(data.skills)) {
          runtimeBus.skills = data.skills;
        }
        if (data && Array.isArray(data.presets || data.roster)) {
          runtimeBus.syncPresetsFromPayload(data.presets || data.roster);
        }
        const appsList = Array.isArray(data && data.apps)
          ? data.apps.filter(isBusinessAppEntry)
          : Array.isArray(data && data.items)
            ? data.items.filter(isBusinessAppEntry)
            : null;
        if (appsList !== null) {
          runtimeBus.apps = appsList;
          await reconcileAuthorizedApps(appsList);
        }
      } else {
        const fb = await fetch(instanceApiUrl('api/dsh-web-market/runtime-state'), { credentials: 'same-origin' });
        if (fb.ok) {
          const fbData = await fb.json();
          if (
            fbData &&
            fbData.profilePluginVersions &&
            typeof fbData.profilePluginVersions === 'object'
          ) {
            runtimeBus.profilePluginVersions = fbData.profilePluginVersions;
          }
          if (fbData && Array.isArray(fbData.plugins)) {
            runtimeBus.workbenchPluginIds = fbData.plugins;
          }
          if (fbData && Array.isArray(fbData.skills)) {
            runtimeBus.skills = fbData.skills;
          }
          if (fbData && Array.isArray(fbData.presets || fbData.roster)) {
            runtimeBus.syncPresetsFromPayload(fbData.presets || fbData.roster);
          }
          if (Array.isArray(fbData && fbData.apps)) {
            const filteredFbApps = fbData.apps.filter(isBusinessAppEntry);
            runtimeBus.apps = filteredFbApps;
            await reconcileAuthorizedApps(filteredFbApps);
          }
        }
      }
    } catch {
      // keep existing mounted apps on transient network error
    } finally {
      syncing = false;
      if (queued) {
        queued = false;
        void pollCatalogApps();
      }
    }
  };

  ctx.effect(() => {
    const IDLE_PAUSE_MS = 5 * 60 * 1000;
    let lastActiveAt = Date.now();
    let pausedForIdle = false;

    const markActive = () => {
      const wasPaused = pausedForIdle;
      lastActiveAt = Date.now();
      if (wasPaused && (typeof document === 'undefined' || !document.hidden)) {
        pausedForIdle = false;
        void pollCatalogApps();
      }
    };
    const onFocus = () => {
      lastActiveAt = Date.now();
      pausedForIdle = false;
      void pollCatalogApps();
    };
    const onVis = () => {
      if (typeof document !== 'undefined' && !document.hidden) {
        lastActiveAt = Date.now();
        pausedForIdle = false;
        void pollCatalogApps();
      }
    };
    const offBus = runtimeBus.subscribe(() => {
      if (Array.isArray(runtimeBus.apps) && runtimeBus.appsSynced) {
        void reconcileAuthorizedApps(runtimeBus.apps);
      }
    });
    let sidebarSyncRaf = 0;
    let railResizeObserver = null;
    const observedRails = new WeakSet();
    const bindRailResizeObservers = () => {
      if (typeof ResizeObserver === 'undefined' || typeof document === 'undefined') return;
      if (!railResizeObserver) {
        railResizeObserver = new ResizeObserver(() => {
          syncSidebarRailFlags();
        });
      }
      for (const el of findSidebarRootElements()) {
        if (observedRails.has(el)) continue;
        observedRails.add(el);
        railResizeObserver.observe(el);
      }
    };
    const scheduleSidebarSync = () => {
      if (sidebarSyncRaf) return;
      sidebarSyncRaf = requestAnimationFrame(() => {
        sidebarSyncRaf = 0;
        syncSidebarDataPanelAttributes(ctx, revokedStaticIds, knownStaticTitles);
        bindRailResizeObservers();
      });
    };
    const onPinsChanged = () => scheduleSidebarSync();
    const onStoragePins = (ev) => {
      if (!ev || ev.key === null || ev.key === SIDEBAR_PINNED_APPS_KEY) {
        scheduleSidebarSync();
      }
    };
    const offSlots = ctx.slots.subscribe('sidebar.panellist', scheduleSidebarSync);
    let sidebarObserver = null;
    if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined' && document.body) {
      sidebarObserver = new MutationObserver((mutations) => {
        if (revokedStaticIds.size > 0) {
          scheduleSidebarSync();
          return;
        }
        for (const m of mutations) {
          const tgt = m.target;
          if (tgt && tgt.nodeType === 1 && tgt.closest && tgt.closest('aside, nav')) {
            scheduleSidebarSync();
            return;
          }
          for (const n of m.addedNodes || []) {
            if (
              n &&
              n.nodeType === 1 &&
              ((n.matches && n.matches('aside, nav')) ||
                (n.querySelector && n.querySelector('aside button[aria-label], nav button[aria-label]')))
            ) {
              scheduleSidebarSync();
              return;
            }
          }
        }
      });
      sidebarObserver.observe(document.body, { childList: true, subtree: true });
    }

    const activityEvents = ['pointerdown', 'keydown', 'wheel', 'touchstart'];
    for (const ev of activityEvents) {
      window.addEventListener(ev, markActive, { passive: true, capture: true });
    }
    window.addEventListener('focus', onFocus);
    window.addEventListener('dsh:apps-updated', onFocus);
    window.addEventListener(SIDEBAR_PINS_CHANGED_EVENT, onPinsChanged);
    window.addEventListener('storage', onStoragePins);
    document.addEventListener('visibilitychange', onVis);

    const timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) {
        pausedForIdle = true;
        return;
      }
      if (Date.now() - lastActiveAt >= IDLE_PAUSE_MS) {
        pausedForIdle = true;
        return;
      }
      void pollCatalogApps();
    }, 15000);

    scheduleSidebarSync();
    void pollCatalogApps();

    return () => {
      clearInterval(timer);
      if (sidebarSyncRaf) cancelAnimationFrame(sidebarSyncRaf);
      if (sidebarObserver) sidebarObserver.disconnect();
      if (railResizeObserver) railResizeObserver.disconnect();
      offBus();
      if (typeof offSlots === 'function') offSlots();
      for (const ev of activityEvents) {
        window.removeEventListener(ev, markActive, true);
      }
      window.removeEventListener('focus', onFocus);
      window.removeEventListener('dsh:apps-updated', onFocus);
      window.removeEventListener(SIDEBAR_PINS_CHANGED_EVENT, onPinsChanged);
      window.removeEventListener('storage', onStoragePins);
      document.removeEventListener('visibilitychange', onVis);
      for (const handle of mountedDynamic.values()) {
        handle.dispose();
      }
      mountedDynamic.clear();
    };
  }, 'dsh-web-market: hot fullstack apps manager');
}
