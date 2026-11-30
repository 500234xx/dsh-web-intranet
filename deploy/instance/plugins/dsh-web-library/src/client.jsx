import './reactShim.js';
import React from 'react';
import { Icon, ensureQinghengStyles } from '@dsh-web/ui';
import { LibraryPage } from './LibraryPage.jsx';
import {
  NS,
  PANEL_ID,
  ensureLibraryStyles,
  extBadgeText,
  libraryFetch,
} from './libraryStyles.js';
import { installGlobalPickerModal } from './picker/LibraryPickerModal.js';

function LibraryNavIcon() {
  return (
    <span style={{ display: 'inline-flex' }}>
      <Icon name="book" size={16} />
    </span>
  );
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

  ctx.locale.register(NS, {
    zh: { navPanel: '资料库' },
    en: { navPanel: 'Library' },
  });
  const t = ctx.locale.bind(NS);

  ctx.slots.register(
    {
      name: 'main',
      key: PANEL_ID,
      locale: NS,
      inject: () => ({
        layout: ctx.layout,
        sidebarRight: ctx.sidebarRight,
        sessions: ctx.sessions,
        uiWorkspace: ctx.uiWorkspace,
      }),
    },
    LibraryPage,
  );

  ctx.slots.inject('sidebar.panellist', () =>
    ctx.slots.register(
      {
        name: 'sidebar.panellist',
        id: PANEL_ID,
        order: -20,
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
