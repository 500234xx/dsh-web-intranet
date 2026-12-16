import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as Slots from '@deepseek-ai/dsh-client-ui-slots';
import {
  Icon,
  QinghengRoot,
  SIDEBAR_PINNED_APPS_KEY,
  SIDEBAR_PINS_CHANGED_EVENT,
  activatePanelById,
  avatarSlot,
  isOfficeWorkbenchPanelId,
  isRevokedSidebarPanel,
  isSidebarAppPinned,
  matchesPanelIdPrefix,
  navigateToolbox,
  readPinnedSidebarApps,
  readSidebarPanelEntries,
  resolveBaseSidebarNavRank,
  togglePinnedSidebarApp,
} from '@dsh-web/ui';
import {
  buildRuntimeAppLookup,
  fetchRuntimeState,
  matchRuntimeApp,
  peekRuntimeState,
} from './runtimeApps.js';

const INTERNAL_NON_APP_PANELS = [
  'dsh-web-nav',
  'dsh-web-browser-sidebar',
  'dsh-web-entry-menu',
  'dsh-web-default-model',
  'dsh-web-sample',
];

const AVATAR_BADGE_STYLES = [
  { background: 'var(--q-av-bg-0)', color: 'var(--q-av-fg-0)' },
  { background: 'var(--q-av-bg-1)', color: 'var(--q-av-fg-1)' },
  { background: 'var(--q-av-bg-2)', color: 'var(--q-av-fg-2)' },
  { background: 'var(--q-av-bg-3)', color: 'var(--q-av-fg-3)' },
  { background: 'var(--q-av-bg-4)', color: 'var(--q-av-fg-4)' },
  { background: 'var(--q-av-bg-5)', color: 'var(--q-av-fg-5)' },
];

function isInternalNonAppPanel(pid) {
  return INTERNAL_NON_APP_PANELS.some((prefix) => matchesPanelIdPrefix(pid, prefix));
}

function readActivePanelId(layout) {
  try {
    if (layout && layout.panelInfo && typeof layout.panelInfo.getSnapshot === 'function') {
      return layout.panelInfo.getSnapshot()?.activePanelId || null;
    }
  } catch {
    // ignore
  }
  return null;
}

function findToolboxButton(target) {
  if (!target || typeof target.closest !== 'function') return null;
  const byPanel = target.closest('[data-panel-id="dsh-web-market"] button');
  if (byPanel) return byPanel;
  const btn = target.closest(
    '[data-nav-group-container="1"] button[aria-label], aside button[aria-label], nav button[aria-label]',
  );
  if (btn) {
    const label = String(btn.getAttribute('aria-label') || '').trim();
    if (label === '工具箱' || label === 'Toolbox') return btn;
  }
  return null;
}

function resolveToolboxRowAndButton() {
  if (typeof document === 'undefined') return { row: null, button: null };
  const row = document.querySelector('[data-panel-id="dsh-web-market"]');
  if (row) {
    return { row, button: row.querySelector('button') };
  }
  const btn =
    document.querySelector(
      '[data-nav-group-container="1"] button[aria-label="工具箱"], aside button[aria-label="工具箱"], nav button[aria-label="工具箱"]',
    ) ||
    document.querySelector(
      '[data-nav-group-container="1"] button[aria-label="Toolbox"], aside button[aria-label="Toolbox"], nav button[aria-label="Toolbox"]',
    );
  return { row: btn ? btn.parentElement : null, button: btn };
}

function resolveSidebarEdgeContainer(btn) {
  if (!btn || typeof btn.closest !== 'function') return null;
  const railRoot = btn.closest('[data-sidebar-rail]');
  if (railRoot) {
    const r = railRoot.getBoundingClientRect();
    if (r.width > 0 && r.width < 520) return railRoot;
  }
  const landmark = btn.closest('aside, nav');
  if (landmark) {
    const r = landmark.getBoundingClientRect();
    if (r.width > 0 && r.width < 520) return landmark;
  }
  let cur = btn.parentElement;
  while (cur && cur !== document.body && cur !== document.documentElement) {
    const cls = typeof cur.className === 'string' ? cur.className : '';
    if (cls.includes('_root')) {
      const r = cur.getBoundingClientRect();
      if (r.width > 0 && r.width < 520) return cur;
    }
    cur = cur.parentElement;
  }
  return null;
}

function resolveOfficeWorkbenchMeta(pid, rawLabel) {
  const id = String(pid || '').trim();
  if (id === 'dsh-web-market.meetings' || id.startsWith('dsh-web-market.meetings')) {
    return {
      title: rawLabel || '会议纪要',
      subtitle: '防丢分片录音、声纹转写与纪要待办导出',
      icon: 'recordCircle',
      rank: 2,
    };
  }
  return {
    title: rawLabel || '演示文稿',
    subtitle: '可视化 PPT 制作、导入改稿与离线放映',
    icon: 'pptSlide',
    rank: 1,
  };
}

function firstDisplayGlyph(title) {
  const clean = String(title || '').trim();
  if (!clean) return '应';
  return Array.from(clean)[0] || '应';
}

export function ToolboxFlyout({ slots, layout, locale }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ left: 288, top: 180, maxHeight: 440 });
  const [pinnedIds, setPinnedIds] = useState(() => readPinnedSidebarApps());
  const [activePanelId, setActivePanelId] = useState(() => readActivePanelId(layout));
  const [slotTick, setSlotTick] = useState(0);
  const [runtimeData, setRuntimeData] = useState(() => peekRuntimeState());
  const anchorBtnRef = useRef(null);
  const popRef = useRef(null);
  const openRef = useRef(false);
  openRef.current = open;

  const refreshRuntime = useCallback(() => {
    void fetchRuntimeState(setRuntimeData)
      .then((d) => {
        if (d) setRuntimeData(d);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    setActivePanelId(readActivePanelId(layout));
    if (layout && layout.panelInfo && typeof layout.panelInfo.subscribe === 'function') {
      return layout.panelInfo.subscribe(() => {
        setActivePanelId(readActivePanelId(layout));
      });
    }
    return undefined;
  }, [layout]);

  useEffect(() => {
    const bumpSlots = () => setSlotTick((n) => n + 1);
    const offSlots =
      slots && typeof slots.subscribe === 'function'
        ? slots.subscribe('sidebar.panellist', bumpSlots)
        : () => {};
    const offLocale =
      locale && typeof locale.subscribe === 'function' ? locale.subscribe(bumpSlots) : () => {};
    const onPinsChanged = () => setPinnedIds(readPinnedSidebarApps());
    const onStorage = (ev) => {
      if (!ev || ev.key === null || ev.key === SIDEBAR_PINNED_APPS_KEY) {
        setPinnedIds(readPinnedSidebarApps());
      }
    };
    window.addEventListener('dsh:sidebar-shelf-updated', bumpSlots);
    window.addEventListener(SIDEBAR_PINS_CHANGED_EVENT, onPinsChanged);
    window.addEventListener('storage', onStorage);
    return () => {
      if (typeof offSlots === 'function') offSlots();
      if (typeof offLocale === 'function') offLocale();
      window.removeEventListener('dsh:sidebar-shelf-updated', bumpSlots);
      window.removeEventListener(SIDEBAR_PINS_CHANGED_EVENT, onPinsChanged);
      window.removeEventListener('storage', onStorage);
    };
  }, [slots, locale]);

  const shelfItems = useMemo(() => {
    void slotTick;
    const entries = readSidebarPanelEntries(slots);
    const runtimeLookup = buildRuntimeAppLookup(runtimeData?.apps);

    const workbenches = [];
    const apps = [];
    const seenIds = new Set();
    const seenTitles = new Set();

    for (const ent of entries) {
      const opts = (ent && ent.options) || {};
      const pid = String(opts.id || '').trim();
      if (!pid || seenIds.has(pid)) continue;
      if (resolveBaseSidebarNavRank(pid) || isInternalNonAppPanel(pid)) continue;
      if (isRevokedSidebarPanel(pid)) continue;

      const rawLabel = String(
        (Slots && Slots.resolveSlotLabel
          ? Slots.resolveSlotLabel(opts.label)
          : typeof opts.label === 'function'
            ? opts.label()
            : opts.label) || pid,
      ).trim();

      if (isOfficeWorkbenchPanelId(pid)) {
        seenIds.add(pid);
        const meta = resolveOfficeWorkbenchMeta(pid, rawLabel);
        workbenches.push({
          panelId: pid,
          title: meta.title,
          subtitle: meta.subtitle,
          icon: meta.icon,
          isWorkbench: true,
          rank: meta.rank,
        });
        continue;
      }

      const matchedApp = matchRuntimeApp(runtimeLookup, pid, rawLabel);
      const title = String(matchedApp?.title || rawLabel).trim();
      const normTitle = title.toLowerCase();
      if (normTitle && seenTitles.has(normTitle)) continue;
      seenIds.add(pid);
      if (normTitle) seenTitles.add(normTitle);
      apps.push({
        panelId: pid,
        title,
        subtitle: String(matchedApp?.description || '已授权挂载的独立业务工作台').trim(),
        isWorkbench: false,
        avSlot: avatarSlot(pid),
        glyph: firstDisplayGlyph(title),
      });
    }

    workbenches.sort((a, b) => a.rank - b.rank || a.title.localeCompare(b.title, 'zh-CN'));
    return [...workbenches, ...apps];
  }, [slots, runtimeData, slotTick]);

  const shelfCountRef = useRef(shelfItems.length);
  shelfCountRef.current = shelfItems.length;

  const activeShelfUnpinned = useMemo(() => {
    if (!activePanelId) return false;
    const matched = shelfItems.find((item) => item.panelId === activePanelId);
    if (!matched) return false;
    return !isSidebarAppPinned(matched.panelId, pinnedIds);
  }, [activePanelId, shelfItems, pinnedIds]);

  const computePosition = useCallback((anchorBtn) => {
    const liveAnchor =
      anchorBtn && anchorBtn.isConnected
        ? anchorBtn
        : anchorBtnRef.current && anchorBtnRef.current.isConnected
          ? anchorBtnRef.current
          : resolveToolboxRowAndButton().button;
    if (!liveAnchor || typeof window === 'undefined') return;
    anchorBtnRef.current = liveAnchor;
    const btnRect = liveAnchor.getBoundingClientRect();
    const sidebarRoot = resolveSidebarEdgeContainer(liveAnchor);
    const sidebarRight = sidebarRoot
      ? Math.round(sidebarRoot.getBoundingClientRect().right)
      : Math.round(btnRect.right);
    const popWidth = 248;
    const estHeight = Math.min(440, Math.max(120, shelfCountRef.current * 38 + 60));
    const maxLeft = Math.max(12, window.innerWidth - popWidth - 12);
    const left = Math.min(Math.max(12, sidebarRight + 8), maxLeft);
    const desiredTop = Math.round(btnRect.top - 6);
    const maxTop = Math.max(12, window.innerHeight - estHeight - 16);
    const top = Math.min(Math.max(12, desiredTop), maxTop);
    const maxHeight = Math.min(460, Math.max(180, window.innerHeight - top - 16));
    setPos({ left, top, maxHeight });
  }, []);

  // 拦截左侧栏「工具箱」按钮点击与键盘回车/空格，改为紧贴左侧栏右缘弹出统一平铺应用浮层
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    const triggerFromBtn = (btn) => {
      const nextOpen = !openRef.current;
      if (nextOpen) {
        computePosition(btn);
      }
      setOpen(nextOpen);
    };
    const onDocClick = (ev) => {
      const btn = findToolboxButton(ev.target);
      if (!btn) return;
      ev.preventDefault();
      ev.stopPropagation();
      triggerFromBtn(btn);
    };
    const onDocKeyDown = (ev) => {
      if (ev.repeat) return;
      if (ev.key !== 'Enter' && ev.key !== ' ') return;
      const btn = findToolboxButton(ev.target);
      if (!btn) return;
      ev.preventDefault();
      ev.stopPropagation();
      triggerFromBtn(btn);
    };
    document.addEventListener('click', onDocClick, true);
    document.addEventListener('keydown', onDocKeyDown, true);
    return () => {
      document.removeEventListener('click', onDocClick, true);
      document.removeEventListener('keydown', onDocKeyDown, true);
    };
  }, [computePosition]);

  // 同步工具箱导航行的展开态与未钉选子应用激活态属性
  useEffect(() => {
    const syncRowAttrs = () => {
      const { row, button } = resolveToolboxRowAndButton();
      if (row) {
        row.setAttribute('data-toolbox-flyout-open', open ? '1' : '0');
        row.setAttribute('data-toolbox-shelf-active', activeShelfUnpinned ? '1' : '0');
      }
      if (button) {
        button.setAttribute('aria-haspopup', 'menu');
        button.setAttribute('aria-expanded', open ? 'true' : 'false');
      }
    };
    syncRowAttrs();
    const raf = requestAnimationFrame(syncRowAttrs);
    window.addEventListener('dsh:sidebar-shelf-updated', syncRowAttrs);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('dsh:sidebar-shelf-updated', syncRowAttrs);
    };
  }, [open, activeShelfUnpinned, slotTick]);

  useEffect(() => {
    if (!open) return undefined;
    computePosition(anchorBtnRef.current);
    refreshRuntime();
    const closeFlyout = () => setOpen(false);
    const onPointerDown = (ev) => {
      const target = ev.target;
      if (popRef.current && popRef.current.contains(target)) return;
      if (findToolboxButton(target)) return;
      setOpen(false);
    };
    const onOutsideClick = (ev) => {
      const target = ev.target;
      if (popRef.current && popRef.current.contains(target)) return;
      if (findToolboxButton(target)) return;
      setOpen(false);
    };
    const onFocusIn = (ev) => {
      const target = ev.target;
      if (!target || typeof target.closest !== 'function') return;
      if (
        target.closest(
          '[data-shortcut-modal="settings"], [data-testid="new-session-employee-picker"], [data-testid="command-palette-overlay"]',
        )
      ) {
        setOpen(false);
      }
    };
    const onKeyDown = (ev) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        setOpen(false);
        return;
      }
      if (ev.metaKey || ev.ctrlKey) {
        const lower = String(ev.key || '').toLowerCase();
        if (ev.code === 'KeyK' || ev.code === 'Comma' || lower === 'k' || lower === ',') {
          setOpen(false);
        }
      }
    };
    const onResize = () => computePosition(anchorBtnRef.current);
    const overlayEvents = [
      'dsh:open-command-palette',
      'dsh:open-settings',
      'dsh:open-feedback',
      'dsh:open-new-session-picker',
    ];
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('click', onOutsideClick, true);
    document.addEventListener('focusin', onFocusIn, true);
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', onResize);
    for (const evName of overlayEvents) {
      window.addEventListener(evName, closeFlyout);
    }
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('click', onOutsideClick, true);
      document.removeEventListener('focusin', onFocusIn, true);
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('resize', onResize);
      for (const evName of overlayEvents) {
        window.removeEventListener(evName, closeFlyout);
      }
    };
  }, [open, computePosition, refreshRuntime]);

  const handleOpenItem = useCallback(
    (ev, panelId) => {
      ev.preventDefault();
      ev.stopPropagation();
      setOpen(false);
      activatePanelById(layout, panelId);
    },
    [layout],
  );

  const handleTogglePin = useCallback((ev, panelId) => {
    ev.preventDefault();
    ev.stopPropagation();
    const { pinned } = togglePinnedSidebarApp(panelId);
    setPinnedIds(pinned);
  }, []);

  const handleOpenMoreToolbox = useCallback(
    (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      setOpen(false);
      navigateToolbox(layout, { category: 'preset' });
    },
    [layout],
  );

  if (!open) return null;

  return (
    <QinghengRoot overlay>
      <div
        ref={popRef}
        className="q-tb-flyout"
        data-testid="sidebar-toolbox-flyout"
        role="menu"
        aria-label="工具箱快捷应用"
        style={{ left: pos.left, top: pos.top, maxHeight: pos.maxHeight }}
        onClick={(ev) => ev.stopPropagation()}
      >
        <div className="q-tb-flyout__list">
          {shelfItems.length > 0 ? (
            shelfItems.map((item) => {
              const isActive = activePanelId === item.panelId;
              const pinned = isSidebarAppPinned(item.panelId, pinnedIds);
              return (
                <div
                  key={item.panelId}
                  className={`q-tb-flyout__row${isActive ? ' is-active' : ''}${pinned ? ' is-pinned' : ''}`}
                  data-testid={`sidebar-app-item-${item.panelId}`}
                >
                  <button
                    type="button"
                    className="q-tb-flyout__main"
                    title={item.subtitle}
                    onClick={(ev) => handleOpenItem(ev, item.panelId)}
                  >
                    {item.isWorkbench ? (
                      <span className="q-tb-flyout__icon">
                        <Icon name={item.icon} size={14} />
                      </span>
                    ) : (
                      <span
                        className="q-tb-flyout__badge"
                        style={AVATAR_BADGE_STYLES[item.avSlot] || AVATAR_BADGE_STYLES[0]}
                      >
                        {item.glyph}
                      </span>
                    )}
                    <span className="q-tb-flyout__name">{item.title}</span>
                    {isActive ? <span className="q-tb-flyout__dot" aria-label="当前打开" /> : null}
                  </button>
                  <button
                    type="button"
                    className={`q-tb-flyout__pin${pinned ? ' is-pinned' : ''}`}
                    data-testid={`sidebar-app-pin-${item.panelId}`}
                    aria-label={pinned ? `取消钉选 ${item.title}` : `钉选 ${item.title} 到左侧栏`}
                    aria-pressed={pinned}
                    title={pinned ? '取消钉选至左侧栏' : '钉选至左侧栏'}
                    onClick={(ev) => handleTogglePin(ev, item.panelId)}
                  >
                    <Icon name="star" size={13.5} filled={pinned} />
                  </button>
                </div>
              );
            })
          ) : (
            <div className="q-tb-flyout__empty">暂无可启动的扩展应用</div>
          )}
        </div>
        <div className="q-tb-flyout__foot">
          <button
            type="button"
            className="q-tb-flyout__more"
            data-testid="sidebar-toolbox-more-btn"
            onClick={handleOpenMoreToolbox}
          >
            <span className="q-tb-flyout__more-left">
              <Icon name="toolbox" size={14} />
              <span>更多…</span>
            </span>
            <Icon name="arrowUpRight" size={13} />
          </button>
        </div>
      </div>
    </QinghengRoot>
  );
}
