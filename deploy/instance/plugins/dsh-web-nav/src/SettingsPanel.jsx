import React, { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { Icon, IconButton, QinghengRoot } from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import { defineStore } from '@deepseek-ai/dsh-client-store';

export function createSettingsShellStore() {
  return defineStore({
    init: () => ({ open: false, activeId: undefined }),
    actions: {
      open: (d) => {
        d.open = true;
      },
      close: (d) => {
        d.open = false;
        d.activeId = undefined;
      },
      select: (d, id) => {
        d.activeId = id;
      },
      openSection: (d, id) => {
        d.activeId = id;
        d.open = true;
      },
    },
  });
}

function fallbackNavIcon(id) {
  if (id === 'account') return <Icon name="user" size={16} />;
  if (id === 'memory') return <Icon name="spark" size={16} />;
  return <Icon name="sliders" size={16} />;
}

const PLATFORM_SETTINGS_SECTION_IDS = new Set(['general', 'memory', 'account']);
const useSafeModalLayer =
  P && typeof P.useModalLayer === 'function' ? P.useModalLayer : () => {};

function filterPlatformSettingsRows(rows) {
  if (!Array.isArray(rows)) return [];
  const filtered = rows.filter((r) => r && PLATFORM_SETTINGS_SECTION_IDS.has(r.id));
  return filtered.length > 0 ? filtered : rows;
}

export function SettingsPanel({ rows, renderSlot, activeId, onSelect, onClose, t }) {
  const cleanRows = filterPlatformSettingsRows(rows);
  const activeRow = cleanRows.find((r) => r.id === activeId) || cleanRows[0];
  const active = activeRow ? activeRow.id : undefined;
  const titleId = useId();
  const panelRef = useRef(null);

  useSafeModalLayer(panelRef, true, onClose);

  return createPortal(
    <QinghengRoot overlay>
      <div className="dsh-st-overlay" role="presentation">
        <div className="dsh-st-mask" aria-hidden="true" onClick={onClose} />
        <div
          ref={panelRef}
          tabIndex={-1}
          data-shortcut-modal="settings"
          data-testid="dsh-settings-modal"
          className="dsh-st-panel"
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
        >
          <div className="dsh-st-nav-title" id={titleId}>
            {t('title')}
          </div>
          <nav className="dsh-st-nav">
            <div className="dsh-st-nav-list">
              {cleanRows.map((row) => (
                <button
                  key={row.id}
                  type="button"
                  className={`dsh-st-nav-btn${row.id === active ? ' active' : ''}`}
                  data-testid={`settings-nav-${row.id}`}
                  aria-current={row.id === active ? 'true' : undefined}
                  onClick={() => onSelect(row.id)}
                >
                  <span aria-hidden="true" style={{ display: 'inline-flex', alignItems: 'center' }}>
                    {renderSlot(
                      'settings.section.icon',
                      { size: 16, active: row.id === active },
                      { only: row.id, fallback: fallbackNavIcon(row.id) },
                    )}
                  </span>
                  <span>{row.label}</span>
                </button>
              ))}
            </div>
          </nav>
          <div className="dsh-st-header">
            <span className="dsh-st-sec-heading">{activeRow ? activeRow.label : t('title')}</span>
            <IconButton icon="x" label={t('close')} size="sm" onClick={onClose} />
          </div>
          <div className="dsh-st-options">
            {active !== undefined ? renderSlot('settings.section', { close: onClose }, { only: active }) : null}
          </div>
        </div>
      </div>
    </QinghengRoot>,
    document.body,
  );
}

export function SettingsRoot(props) {
  const { wide, renderSlot, useSections, useConnectionState, reconnect, useStore, actions, t } = props;
  const open = useStore((s) => s.open);
  const activeId = useStore((s) => s.activeId);
  const rows = useSections((v) => v);
  const connectionState = useConnectionState((v) => v);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const onOpenSettings = (e) => {
      const sec = e && e.detail && typeof e.detail.section === 'string' ? e.detail.section : '';
      if (sec) actions.openSection(sec);
      else actions.open();
    };
    window.addEventListener('dsh:open-settings', onOpenSettings);
    return () => window.removeEventListener('dsh:open-settings', onOpenSettings);
  }, [actions]);

  let connectionIndicator;
  if (connectionState === 'connecting') connectionIndicator = 'connecting';
  else if (connectionState === 'disconnected') connectionIndicator = 'disconnected';

  return (
    <>
      <div className={`dsh-st-trigger-row${wide ? '' : ' rail'}`}>
        {renderSlot('settings.launcher', {
          wide,
          settingsOpen: open,
          openSettings: (sectionId) => {
            if (sectionId === undefined) actions.open();
            else actions.openSection(sectionId);
          },
          openOnboarding: () => {},
        })}
        {wide && connectionIndicator && P && P.ConnectionIndicator ? (
          <P.ConnectionIndicator
            state={connectionIndicator}
            disconnectedLabel={t('connection.error')}
            connectingLabel={t('connection.connecting')}
            recoveredLabel={t('connection.connected')}
            reconnectActionLabel={t('connection.reconnect')}
            restartActionLabel={t('connection.restart')}
            onReconnect={reconnect}
          />
        ) : null}
      </div>
      {open ? (
        <SettingsPanel
          rows={rows}
          renderSlot={renderSlot}
          activeId={activeId}
          onSelect={actions.select}
          onClose={actions.close}
          t={t}
        />
      ) : null}
    </>
  );
}
