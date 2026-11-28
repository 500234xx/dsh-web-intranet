import './reactShim.js';
import React from 'react';
import { Icon, ensureQinghengStyles, platformFetch } from '@dsh-web/ui';
import { LibraryPage } from './LibraryPage.jsx';
import {
  NS,
  PANEL_ID,
  PBASE,
  ensureLibraryStyles,
  extBadgeText,
  formatSpaceLabel,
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
      inject: () => ({ layout: ctx.layout }),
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
        const data = await platformFetch(
          PBASE,
          `/api/library/docs?view=recent&q=${encodeURIComponent(query || '')}`,
          { signal },
        );
        return (data.docs || [])
          .filter((d) => !d.is_folder)
          .slice(0, 12)
          .map((d) => {
            const displayTitle = d.display_title || d.title || d.id;
            const fromTemplate =
              d.space_kind === 'company_templates' || d.space_id === 'sp-company-templates';
            return {
              name: displayTitle,
              description: `${extBadgeText(d)} · ${formatSpaceLabel(d)}`,
              icon: 'file',
              section: '资料库文档与模板',
              value: JSON.stringify({
                id: d.id,
                title: displayTitle,
                ext: d.ext || '',
                ...(fromTemplate ? { fromTemplate: true } : {}),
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
      if (!d || !d.id) return undefined;
      const explicitSessionId =
        session && session.sessionId ? String(session.sessionId) : undefined;
      if (
        typeof window !== 'undefined' &&
        typeof window.__dshInsertLibraryCitation === 'function' &&
        window.__dshInsertLibraryCitation(
          {
            id: d.id,
            title: d.title || candidate.name,
            ext: d.ext || '',
            ...(d.fromTemplate ? { fromTemplate: true } : {}),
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
        if (zhDict && typeof zhDict === 'object') zhDict.library = '资料库文档与模板';
        const enDict = nsMap.get('en');
        if (enDict && typeof enDict === 'object') enDict.library = 'Library Documents';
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
