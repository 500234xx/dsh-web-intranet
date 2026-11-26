import React from 'react';
import { Avatar } from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import { expectedUrlUser, useIdentity } from './identity.js';

export function BrandName() {
  const title = (typeof window !== 'undefined' && window.__DSH_PRODUCT_NAME__) || '信通千问';
  return (
    <span
      className="q-nav-brand"
      data-testid="sidebar-brand-name"
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
      }}
    >
      {title}
    </span>
  );
}

export function AccountLauncher({ wide, settingsOpen, openSettings, t }) {
  const { me } = useIdentity();
  const fallbackUser = expectedUrlUser();
  const name = (me && me.username) || fallbackUser || '';
  const label = (me && me.display_name) || name || (t ? t('account') : '账户');
  const isWide = wide !== false;
  const tipText =
    me && me.dept && name
      ? `${label} · ${me.dept} · ${name}`
      : name && label !== name
        ? `${label} · ${name}`
        : name || label;

  const btn = (
    <button
      type="button"
      className={`dsh-nav-launcher${isWide ? '' : ' rail'}`}
      data-testid="account-launcher-btn"
      onClick={() => (openSettings ? openSettings('account') : undefined)}
      aria-label={t ? t('account') : '账户'}
      title={isWide ? tipText : undefined}
    >
      <Avatar name={label} seed={name || label} size="sm" />
      {isWide ? <span className="dsh-nav-name">{label}</span> : null}
    </button>
  );

  if (!isWide && P && P.Tooltip) {
    return (
      <P.Tooltip disabled={Boolean(settingsOpen)} label={tipText} side="right">
        {btn}
      </P.Tooltip>
    );
  }
  return btn;
}
