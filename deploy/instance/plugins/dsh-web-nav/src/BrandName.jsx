import React from 'react';
import { Avatar, BRAND_LOGO_DATA_URI, DEFAULT_PRODUCT_NAME, Icon } from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import { expectedUrlUser, useIdentity } from './identity.js';

export function BrandMark({ size = 24, className = '' }) {
  const src =
    (typeof window !== 'undefined' && window.__DSH_BRAND_LOGO__) || BRAND_LOGO_DATA_URI;
  const px = Number(size) || 24;
  return (
    <img
      src={src}
      width={px}
      height={px}
      alt=""
      aria-hidden="true"
      draggable={false}
      data-testid="brand-logo-img"
      className={`q-brand-logo ${className}`.trim()}
      style={{
        width: px,
        height: px,
        objectFit: 'contain',
        display: 'block',
        flexShrink: 0,
      }}
    />
  );
}

export function BrandName() {
  const title =
    (typeof window !== 'undefined' && window.__DSH_PRODUCT_NAME__) || DEFAULT_PRODUCT_NAME;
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
  const isAdmin = Boolean(
    me && (me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin'))),
  );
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

  if (isWide && isAdmin) {
    return (
      <>
        {btn}
        <a
          className="dsh-nav-ops-link"
          data-testid="sidebar-ops-admin-btn"
          href="/services/platform/ops"
          target="_blank"
          rel="noopener noreferrer"
          title="打开平台运营管理台"
        >
          <Icon name="sliders" size={13} />
          <span>管理后台</span>
        </a>
      </>
    );
  }

  return btn;
}
