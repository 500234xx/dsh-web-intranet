import './reactShim.js';
import React from 'react';
import { Icon, ensureQinghengStyles, platformFetch } from '@dsh-web/ui';
import { LibraryPage } from './LibraryPage.jsx';
import { NS, PANEL_ID, PBASE, ensureLibraryStyles, formatSpaceLabel } from './libraryStyles.js';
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

  if (ctx.inputTriggers && typeof ctx.inputTriggers.registerSource === 'function') {
    ctx.effect(
      () =>
        ctx.inputTriggers.registerSource({
          trigger: '@',
          name: 'library',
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
                .map((d) => ({
                  key: `library:${d.id}`,
                  label: d.title,
                  detail: formatSpaceLabel(d),
                  data: d,
                }));
            } catch {
              return [];
            }
          },
          onPick({ candidate }) {
            const d = candidate.data;
            if (
              typeof window.__dshInsertLibraryCitation === 'function' &&
              window.__dshInsertLibraryCitation({
                id: d.id,
                title: d.title,
                ext: d.ext || '',
              })
            ) {
              return { text: '' };
            }
            return { text: `@[${d.title}](library://${d.id}) ` };
          },
        }),
      'dsh-web-library: @library input trigger',
    );
  }
}
