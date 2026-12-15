import React from 'react';
import { Avatar, BRAND_LOGO_DATA_URI, Icon, resolveProductName } from '@dsh-web/ui';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import { expectedUrlUser, useIdentity } from './identity.js';
import { AppsLauncherPill } from './AppsLauncher.jsx';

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

export function BrandName({ slots, layout, locale }) {
  const { me, publicConfig } = useIdentity();
  const title = resolveProductName(
    (me && me.product_name) || (publicConfig && publicConfig.product_name),
  );
  return (
    <span
      className="q-nav-brand-cluster"
      onClick={(e) => {
        e.stopPropagation();
      }}
    >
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
      <AppsLauncherPill slots={slots} layout={layout} locale={locale} />
    </span>
  );
}

export function AccountLauncher({ wide, settingsOpen, openSettings, t }) {
  const { me, inspectCtx } = useIdentity();
  const fallbackUser = expectedUrlUser();
  const name = (me && me.username) || fallbackUser || '';
  const label = (me && me.display_name) || name || (t ? t('account') : '账户');
  const isWide = wide !== false;
  const isAdmin = Boolean(
    me && (me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin'))),
  );
  const inspectActive = Boolean(inspectCtx?.active);
  const tipText = inspectActive
    ? `巡检管理员：${label}（被巡检实例：${inspectCtx.targetOwner || fallbackUser}）`
    : me && me.dept && name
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

  if (isWide) {
    return (
      <>
        {btn}
        <button
          type="button"
          className="dsh-nav-quick-btn"
          data-testid="sidebar-cmdk-btn"
          title="全局指令面板 (Ctrl+K)"
          aria-label="全局指令面板"
          onClick={() => window.dispatchEvent(new CustomEvent('dsh:open-command-palette'))}
        >
          <Icon name="command" size={14} />
        </button>
        {!inspectActive ? (
          <button
            type="button"
            className="dsh-nav-quick-btn"
            data-testid="sidebar-feedback-btn"
            title="问题反馈"
            aria-label="问题反馈"
            onClick={() => window.dispatchEvent(new CustomEvent('dsh:open-feedback'))}
          >
            <Icon name="feedback" size={14} />
          </button>
        ) : null}
        {isAdmin ? (
          <a
            className="dsh-nav-ops-link"
            data-testid="sidebar-ops-admin-btn"
            href="/services/platform/ops"
            target="_blank"
            rel="noopener noreferrer"
            title="打开平台运营管理台"
          >
            <Icon name="sliders" size={13} />
            <span>运营管理台</span>
          </a>
        ) : null}
      </>
    );
  }

  return btn;
}
