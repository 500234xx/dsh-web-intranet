import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import * as Slots from '@deepseek-ai/dsh-client-ui-slots';
import {
  Icon,
  QinghengRoot,
  SIDEBAR_PINNED_APPS_KEY,
  SIDEBAR_PINS_CHANGED_EVENT,
  activatePanelById,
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

export function AppsLauncherPill({ slots, layout, locale }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ left: 12, top: 48, maxHeight: 480 });
  const [pinnedIds, setPinnedIds] = useState(() => readPinnedSidebarApps());
  const [activePanelId, setActivePanelId] = useState(() => readActivePanelId(layout));
  const [slotTick, setSlotTick] = useState(0);
  const [runtimeData, setRuntimeData] = useState(() => peekRuntimeState());
  const triggerRef = useRef(null);
  const popRef = useRef(null);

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

  const computePosition = useCallback(() => {
    if (!triggerRef.current || typeof window === 'undefined') return;
    const rect = triggerRef.current.getBoundingClientRect();
    const popWidth = 296;
    const maxLeft = Math.max(12, window.innerWidth - popWidth - 12);
    const left = Math.min(Math.max(12, Math.round(rect.left)), maxLeft);
    const top = Math.min(Math.round(rect.bottom + 8), Math.max(44, window.innerHeight - 160));
    const maxHeight = Math.min(480, Math.max(180, window.innerHeight - top - 16));
    setPos({ left, top, maxHeight });
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    computePosition();
    refreshRuntime();
    const closePopover = () => setOpen(false);
    const onPointerDown = (ev) => {
      const target = ev.target;
      if (popRef.current && popRef.current.contains(target)) return;
      if (triggerRef.current && triggerRef.current.contains(target)) return;
      setOpen(false);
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
        if (lower === 'k' || lower === ',') {
          setOpen(false);
        }
      }
    };
    const onResize = () => computePosition();
    const overlayEvents = [
      'dsh:open-command-palette',
      'dsh:open-settings',
      'dsh:open-feedback',
      'dsh:open-new-session-picker',
    ];
    document.addEventListener('pointerdown', onPointerDown, true);
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', onResize);
    for (const evName of overlayEvents) {
      window.addEventListener(evName, closePopover);
    }
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('resize', onResize);
      for (const evName of overlayEvents) {
        window.removeEventListener(evName, closePopover);
      }
    };
  }, [open, computePosition, refreshRuntime]);

  const { officeWorkbenches, businessApps } = useMemo(() => {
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
        icon: 'grid',
      });
    }

    workbenches.sort((a, b) => a.rank - b.rank || a.title.localeCompare(b.title, 'zh-CN'));
    return { officeWorkbenches: workbenches, businessApps: apps };
  }, [slots, runtimeData, slotTick]);

  const allShelfItems = useMemo(
    () => [...officeWorkbenches, ...businessApps],
    [officeWorkbenches, businessApps],
  );

  const activeShelfUnpinned = useMemo(() => {
    if (!activePanelId) return false;
    const matched = allShelfItems.find((item) => item.panelId === activePanelId);
    if (!matched) return false;
    return !isSidebarAppPinned(matched.panelId, pinnedIds);
  }, [activePanelId, allShelfItems, pinnedIds]);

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

  const handleOpenToolboxApps = useCallback(
    (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      setOpen(false);
      navigateToolbox(layout, { category: 'app' });
    },
    [layout],
  );

  const renderShelfRow = (item) => {
    const isActive = activePanelId === item.panelId;
    const pinned = isSidebarAppPinned(item.panelId, pinnedIds);
    return (
      <div
        key={item.panelId}
        className={`q-apps-pop__row${isActive ? ' is-active' : ''}${pinned ? ' is-pinned' : ''}`}
        data-testid={`sidebar-app-item-${item.panelId}`}
      >
        <button
          type="button"
          className="q-apps-pop__main"
          onClick={(ev) => handleOpenItem(ev, item.panelId)}
        >
          <span className="q-apps-pop__icon">
            <Icon name={item.icon} size={15} />
          </span>
          <span className="q-apps-pop__meta">
            <span className="q-apps-pop__title-line">
              <span className="q-apps-pop__name">{item.title}</span>
              {isActive ? <span className="q-apps-pop__active-dot" aria-label="当前打开" /> : null}
            </span>
            <span className="q-apps-pop__desc">{item.subtitle}</span>
          </span>
        </button>
        <button
          type="button"
          className={`q-apps-pop__pin${pinned ? ' is-pinned' : ''}`}
          data-testid={`sidebar-app-pin-${item.panelId}`}
          aria-label={pinned ? `取消钉选 ${item.title}` : `钉选 ${item.title} 到左侧栏`}
          aria-pressed={pinned}
          title={pinned ? '取消钉选至左侧栏' : '钉选至左侧栏'}
          onClick={(ev) => handleTogglePin(ev, item.panelId)}
        >
          <Icon name="star" size={14} filled={pinned} />
        </button>
      </div>
    );
  };

  return (
    <>
      <span
        ref={triggerRef}
        role="button"
        tabIndex={0}
        className={`q-nav-apps-pill${open ? ' is-open' : ''}${activeShelfUnpinned ? ' is-active' : ''}`}
        data-testid="sidebar-apps-launcher-btn"
        aria-haspopup="menu"
        aria-expanded={open}
        title="打开办公工作台与已授权业务应用"
        onClick={(ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          setOpen((prev) => !prev);
        }}
        onKeyDown={(ev) => {
          if (ev.target !== ev.currentTarget) return;
          if (ev.key === 'Enter' || ev.key === ' ') {
            ev.preventDefault();
            ev.stopPropagation();
            setOpen((prev) => !prev);
          }
        }}
      >
        <span>应用</span>
        <span className="q-nav-apps-pill__chev">
          <Icon name="chevronDown" size={12} />
        </span>
      </span>
      {open && typeof document !== 'undefined' && document.body
        ? createPortal(
            <QinghengRoot overlay>
              <div
                ref={popRef}
                className="q-apps-pop"
                data-testid="sidebar-apps-popover"
                role="menu"
                aria-label="办公工作台与已授权业务应用"
                style={{ left: pos.left, top: pos.top, maxHeight: pos.maxHeight }}
                onClick={(ev) => ev.stopPropagation()}
              >
                <div className="q-apps-pop__scroll">
                  {officeWorkbenches.length > 0 ? (
                    <div className="q-apps-pop__section" data-testid="sidebar-apps-sec-workbenches">
                      <div className="q-apps-pop__sec-hd">办公工作台</div>
                      {officeWorkbenches.map(renderShelfRow)}
                    </div>
                  ) : null}
                  {businessApps.length > 0 ? (
                    <div className="q-apps-pop__section" data-testid="sidebar-apps-sec-business">
                      <div className="q-apps-pop__sec-hd">业务应用</div>
                      {businessApps.map(renderShelfRow)}
                    </div>
                  ) : null}
                  {officeWorkbenches.length === 0 && businessApps.length === 0 ? (
                    <div className="q-apps-pop__empty">暂无可启动的扩展应用</div>
                  ) : null}
                </div>
                <div className="q-apps-pop__foot">
                  <button
                    type="button"
                    className="q-apps-pop__manage"
                    data-testid="sidebar-apps-manage-btn"
                    onClick={handleOpenToolboxApps}
                  >
                    <span>在工具箱管理全部应用</span>
                    <Icon name="arrowUpRight" size={13} />
                  </button>
                </div>
              </div>
            </QinghengRoot>,
            document.body,
          )
        : null}
    </>
  );
}
