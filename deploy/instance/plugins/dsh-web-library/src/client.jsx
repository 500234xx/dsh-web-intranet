import React from 'react';
import { Icon, ensureQinghengStyles, mutateSwrCache } from '@dsh-web/ui';
import { LibraryPage } from './LibraryPage.jsx';
import {
  NS,
  PANEL_ID,
  buildSessionFileResourceUri,
  ensureLibraryStyles,
  extBadgeText,
  formatBytes,
  libraryFetch,
} from './libraryStyles.js';
import { installGlobalPickerModal } from './picker/LibraryPickerModal.js';
import { installGlobalFolderUploadBridge } from './folderUpload.js';
import { GlobalDocToolboxOverlayHost } from './toolbox/DocToolboxModal.jsx';

function LibraryNavIcon() {
  return (
    <span style={{ display: 'inline-flex' }}>
      <Icon name="book" size={16} />
    </span>
  );
}

const NARROW_SPLIT_VIEWPORT_MAX_W = 1366;

function findLeftSidebarContext() {
  if (typeof document === 'undefined') return { sidebarEl: null, expanded: false, brandEl: null };
  const launcher = document.querySelector('[data-testid="account-launcher-btn"]');
  const wsHeader = document.querySelector('[data-sidebar-workspace-header]');
  const brandEl = document.querySelector('.q-nav-brand, [class*="_brandIdentity"]');
  const anchor = launcher || wsHeader || brandEl;
  const sidebarEl = anchor
    ? anchor.closest('aside, nav, [data-sidebar-left]') ||
      (anchor.parentElement && anchor.parentElement.parentElement) ||
      null
    : null;

  if (launcher && launcher.classList.contains('rail')) {
    return { sidebarEl, expanded: false, brandEl };
  }
  if (sidebarEl) {
    const w = sidebarEl.getBoundingClientRect().width;
    return { sidebarEl, expanded: w >= 140, brandEl };
  }
  return { sidebarEl: null, expanded: Boolean(launcher && !launcher.classList.contains('rail')), brandEl };
}

let _lastAutoCollapseAt = 0;

function collapseLeftSidebarOnNarrowViewport(ctx) {
  if (typeof window === 'undefined' || window.innerWidth > NARROW_SPLIT_VIEWPORT_MAX_W) {
    return false;
  }
  const now = Date.now();
  if (now - _lastAutoCollapseAt < 900) {
    return false;
  }
  const initial = findLeftSidebarContext();
  if (!initial.expanded) return false;

  const layoutSvc = ctx && ctx.layout;
  try {
    if (layoutSvc && typeof layoutSvc.toggleSidebar === 'function') {
      _lastAutoCollapseAt = now;
      layoutSvc.toggleSidebar();
      return true;
    }
    if (layoutSvc && typeof layoutSvc.collapseSidebar === 'function') {
      _lastAutoCollapseAt = now;
      layoutSvc.collapseSidebar();
      return true;
    }
  } catch {
    // fallback to native DOM toggle button below
  }

  if (!findLeftSidebarContext().expanded) return true;
  if (typeof document === 'undefined') return false;

  const { sidebarEl, brandEl } = findLeftSidebarContext();
  const scopeRoot = sidebarEl || document;
  const buttons = Array.from(scopeRoot.querySelectorAll('button:not([disabled])'));
  const explicitToggle = buttons.find((btn) => {
    if (
      btn.closest('main, [data-sidebar-right], .q-drawer, .q-modal, .dsh-st-overlay') ||
      btn.hasAttribute('data-testid') ||
      btn.hasAttribute('data-row-key') ||
      btn.className?.includes?.('_fishHitbox')
    ) {
      return false;
    }
    const label = `${btn.getAttribute('aria-label') || ''} ${btn.getAttribute('title') || ''}`.trim();
    return /(收起|折叠|隐藏|切换).*(侧栏|侧边栏|导航)|(collapse|toggle|hide)\s*(left\s*)?sidebar/i.test(
      label,
    );
  });

  if (explicitToggle) {
    explicitToggle.click();
    return true;
  }

  // 回退定位左侧栏顶部品牌栏右侧的原生折叠按钮（[渝电小信   ◧]），点击触发原生状态切换
  if (brandEl) {
    let topBar = brandEl.parentElement;
    for (let depth = 0; depth < 4 && topBar && topBar !== sidebarEl; depth += 1) {
      const topBarBtns = Array.from(topBar.querySelectorAll('button:not([disabled])')).filter(
        (btn) =>
          !brandEl.contains(btn) &&
          !btn.hasAttribute('data-testid') &&
          !String(btn.className || '').includes('_fishHitbox'),
      );
      if (topBarBtns.length === 1) {
        const rect = topBarBtns[0].getBoundingClientRect();
        if (rect.width > 0 && rect.left < 340 && rect.top < 96) {
          topBarBtns[0].click();
          return true;
        }
      }
      topBar = topBar.parentElement;
    }
  }
  return false;
}

function isRightPreviewPaneOpen() {
  if (typeof document === 'undefined') return false;
  const candidates = document.querySelectorAll(
    '.uvf_fileView, iframe.uvf_frame, [data-univer-iframe], iframe[src*="/univer-viewer"], iframe[src*="ofd-preview-pdf"], iframe[src*="legacy-preview-pdf"], [data-sidebar-right]',
  );
  for (const previewEl of candidates) {
    if (
      previewEl.closest?.(
        'dialog, [role="dialog"], .q-modal, .q-drawer, .q-doc-surface, .q-doc-buffer',
      )
    ) {
      continue;
    }
    const rect = previewEl.getBoundingClientRect();
    if (rect.width > 80 && rect.height > 80) return true;
  }
  return false;
}

function resolveMountedOrActiveSessionId(ctx) {
  const mounted = ctx.sidebarRight?.mounted?.getSnapshot?.();
  if (mounted) return String(mounted);
  const byId = ctx.sessions?.list?.getSnapshot?.()?.byId || {};
  const mainRetained = Object.values(byId).find(
    (s) => s && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0,
  );
  if (mainRetained?.id) return String(mainRetained.id);
  const firstAny = Object.values(byId).find((s) => s && s.id);
  return firstAny?.id ? String(firstAny.id) : '';
}

export const inject = {
  slots: { required: true },
  locale: { required: true },
  layout: { required: false },
  sidebarRight: { required: false },
  sessions: { required: false },
  uiWorkspace: { required: false },
  inputTriggers: { required: false },
};

export function apply(ctx) {
  ensureQinghengStyles();
  ensureLibraryStyles();
  installGlobalPickerModal();
  installGlobalFolderUploadBridge({
    libraryFetchFn: libraryFetch,
    formatBytesFn: formatBytes,
    onTreeDirty: () => {
      mutateSwrCache('library:tree', null);
      mutateSwrCache('library:quota', null);
    },
  });

  ctx.locale.register(NS, {
    zh: { navPanel: '资料库' },
    en: { navPanel: 'Library' },
  });
  const t = ctx.locale.bind(NS);

  const openInNativeSidebar = async (rawRelPath, options = {}) => {
    const cleanRel = String(rawRelPath || '')
      .replace(/\\/g, '/')
      .replace(/^\/+/, '')
      .trim();
    if (!cleanRel || !ctx.sidebarRight) return false;
    const inspectActive = Boolean(globalThis.__dshInspectContext?.active);
    const readOnly = Boolean(inspectActive || options.readOnly === true);
    const keepPanel = options.keepPanel !== false;
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem('dsh-office-open-mode', readOnly ? 'readonly' : 'edit');
    }

    if (!keepPanel) {
      if (ctx.layout && typeof ctx.layout.closePanel === 'function') {
        ctx.layout.closePanel();
      } else if (ctx.layout && typeof ctx.layout.selectPanel === 'function') {
        ctx.layout.selectPanel(null);
      }
    }

    const preferredSid = typeof options.sessionId === 'string' ? options.sessionId.trim() : '';
    let sessionId = preferredSid || resolveMountedOrActiveSessionId(ctx);
    if (keepPanel && !sessionId) return false;
    if (!sessionId && !keepPanel) {
      if (typeof window !== 'undefined' && typeof window.__dshStartPresetSession === 'function') {
        sessionId = (await window.__dshStartPresetSession('standard')) || '';
      } else if (ctx.uiWorkspace && typeof ctx.uiWorkspace.startSession === 'function') {
        ctx.uiWorkspace.startSession();
      }
    }

    const deadline = Date.now() + 2400;
    while (Date.now() < deadline) {
      const mountedSid = ctx.sidebarRight?.mounted?.getSnapshot?.();
      if (mountedSid) {
        sessionId = String(mountedSid);
        break;
      }
      await new Promise((r) => setTimeout(r, 40));
    }
    if (!sessionId) {
      sessionId = preferredSid || resolveMountedOrActiveSessionId(ctx);
    }
    if (!sessionId) return false;

    const address = buildSessionFileResourceUri(sessionId, cleanRel);
    if (!address) return false;

    try {
      const mountedSid = ctx.sidebarRight?.mounted?.getSnapshot?.();
      let opened = false;
      if (mountedSid && typeof ctx.sidebarRight.openResource === 'function') {
        ctx.sidebarRight.openResource(address);
        opened = true;
      } else if (typeof ctx.sidebarRight.openResourceIn === 'function') {
        ctx.sidebarRight.openResourceIn(sessionId, address);
        opened = true;
      }
      if (opened) {
        collapseLeftSidebarOnNarrowViewport(ctx);
        if (typeof requestAnimationFrame === 'function') {
          requestAnimationFrame(() => collapseLeftSidebarOnNarrowViewport(ctx));
        }
        return true;
      }
    } catch {
      return false;
    }
    return false;
  };

  const previewOfdInNativeSidebar = async (rawRelPath) => {
    const cleanRel = String(rawRelPath || '')
      .replace(/\\/g, '/')
      .replace(/^\/+/, '')
      .trim();
    if (!cleanRel) return false;
    const isInspect = Boolean(globalThis.__dshInspectContext?.active);
    const res = isInspect
      ? await libraryFetch(`ofd-preview-meta?path=${encodeURIComponent(cleanRel)}`)
      : await libraryFetch('preview-ofd', {
          method: 'POST',
          body: { path: cleanRel },
        });
    if (res && res.preview_rel_path) {
      const sourceTitle = String(res.source_title || '').trim();
      if (sourceTitle && typeof sessionStorage !== 'undefined') {
        try {
          const key = 'dsh-office-public-labels';
          const all = JSON.parse(sessionStorage.getItem(key) || '{}');
          all[String(res.preview_rel_path)] = sourceTitle;
          sessionStorage.setItem(key, JSON.stringify(all));
        } catch {
          // 标题记忆失败时仍打开预览，界面只显示文件名
        }
      }
      const ok = await openInNativeSidebar(res.preview_rel_path);
      if (ok) return true;
    }
    return false;
  };

  if (typeof window !== 'undefined') {
    window.__dshOpenNativeFilePreview = (rel, options) =>
      openInNativeSidebar(rel, { readOnly: false, keepPanel: true, ...(options || {}) });
    window.__dshPreviewOfdInSidebar = previewOfdInNativeSidebar;

    // 监听对话流文件卡片或 Univer 右侧分屏首次展开（仅在关闭 -> 打开上升沿触发，保留用户随时手动重展开左侧栏的自由）
    ctx.effect(() => {
      if (typeof document === 'undefined' || !document.body || typeof MutationObserver === 'undefined') {
        return () => {};
      }
      let wasRightOpen = isRightPreviewPaneOpen();
      let rafId = 0;
      const checkTransition = () => {
        rafId = 0;
        const nowOpen = isRightPreviewPaneOpen();
        if (!wasRightOpen && nowOpen) {
          collapseLeftSidebarOnNarrowViewport(ctx);
        }
        wasRightOpen = nowOpen;
      };
      const mo = new MutationObserver(() => {
        if (!rafId) {
          rafId = requestAnimationFrame(checkTransition);
        }
      });
      mo.observe(document.body, { childList: true, subtree: true });
      return () => {
        mo.disconnect();
        if (rafId) cancelAnimationFrame(rafId);
      };
    }, 'dsh-web-library: narrow viewport split-screen auto-collapse');
  }

  ctx.slots.register(
    {
      name: 'main',
      key: PANEL_ID,
      locale: NS,
      inject: () => ({
        layout: ctx.layout,
        onOpenNativePreview: openInNativeSidebar,
      }),
    },
    LibraryPage,
  );

  ctx.slots.register(
    {
      name: 'shell.overlay',
      id: 'dsh-web-library.doc-toolbox',
      inject: () => ({
        onOpenNativePreview: openInNativeSidebar,
      }),
    },
    GlobalDocToolboxOverlayHost,
  );

  ctx.slots.inject('sidebar.panellist', () =>
    ctx.slots.register(
      {
        name: 'sidebar.panellist',
        id: PANEL_ID,
        order: -30,
        label: () => t('navPanel'),
        locale: NS,
      },
      LibraryNavIcon,
    ),
  );

  const libraryTriggerSource = {
    trigger: '@',
    name: 'library',
    order: -10,
    showGroupTitle: false,
    async candidates(_session, { query, signal }) {
      try {
        const data = await libraryFetch(
          `search?q=${encodeURIComponent(query || '')}&limit=14`,
          { signal },
        );
        return (data.items || []).slice(0, 14).map((d) => {
          const relPath = d.rel_path || d.doc_id || '';
          const displayTitle = d.title || relPath.split('/').pop() || relPath;
          const folderLabel = d.parent_path || '根目录';
          return {
            name: displayTitle,
            description: `${extBadgeText(d)} · ${folderLabel}`,
            icon: 'file',
            section: '个人资料库文件',
            value: JSON.stringify({
              id: relPath,
              relPath,
              scope: 'file',
              title: displayTitle,
              ext: d.ext || '',
            }),
          };
        });
      } catch {
        return [];
      }
    },
    onPick({ candidate, session }) {
      let d = null;
      try {
        d = candidate && candidate.value ? JSON.parse(candidate.value) : null;
      } catch {
        d = null;
      }
      if (!d || (!d.id && !d.relPath)) return undefined;
      const explicitSessionId =
        session && session.sessionId ? String(session.sessionId) : undefined;
      if (
        typeof window !== 'undefined' &&
        typeof window.__dshInsertLibraryCitation === 'function' &&
        window.__dshInsertLibraryCitation(
          {
            id: d.id || d.relPath,
            relPath: d.relPath || d.id,
            scope: 'file',
            title: d.title || candidate.name,
            ext: d.ext || '',
          },
          explicitSessionId,
        )
      ) {
        return { text: '' };
      }
      return { text: `@${d.title || candidate.name} ` };
    },
  };

  const mountLibraryTrigger = (scope) => {
    if (!scope.inputTriggers || typeof scope.inputTriggers.registerSource !== 'function') return;
    try {
      const localeSvc = scope.locale || ctx.locale;
      const nsMap = localeSvc && localeSvc.dicts && localeSvc.dicts.get('slash.menu');
      if (nsMap && typeof nsMap.get === 'function') {
        const zhDict = nsMap.get('zh');
        if (zhDict && typeof zhDict === 'object') zhDict.library = '个人资料库文件';
        const enDict = nsMap.get('en');
        if (enDict && typeof enDict === 'object') enDict.library = 'Personal Library';
      }
    } catch {
      // ignore if dictionary is frozen or unavailable
    }
    scope.effect(() => {
      try {
        return scope.inputTriggers.registerSource(libraryTriggerSource);
      } catch {
        return () => {};
      }
    }, 'dsh-web-library: @library input trigger');
  };

  if (typeof ctx.inject === 'function') {
    ctx.inject(['inputTriggers'], mountLibraryTrigger);
  } else if (ctx.inputTriggers) {
    mountLibraryTrigger(ctx);
  }
}
