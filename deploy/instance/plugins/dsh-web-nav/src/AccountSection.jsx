import React, { useState } from 'react';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import { Avatar, Button, requestSelfInstanceRestart, useConfirm, useToast } from '@dsh-web/ui';
import { PBASE, expectedUrlUser, useIdentity } from './identity.js';

function formatRoleLine(position, duty) {
  const pos = String(position || '').trim();
  const dt = String(duty || '').trim();
  if (pos && dt) {
    if (pos.endsWith(dt) || pos.includes(dt)) return pos;
    if (dt.includes(pos)) return dt;
    return `${pos} · ${dt}`;
  }
  return pos || dt || '—';
}

function readSgccMailAuthSnapshot() {
  if (typeof document === 'undefined') return { mounted: false, loggedIn: false };
  const btn =
    document.getElementById('dsh-sgcc-sso-auth-btn') ||
    document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
  if (!btn) return { mounted: false, loggedIn: false };
  const txt = String(btn.textContent || '').trim();
  const titleAttr = String(btn.getAttribute('title') || '');
  const loggedIn =
    Boolean(btn.querySelector('.q-sgcc-dot--on, [data-status="on"]')) ||
    /已登录|已认证/.test(`${txt} ${titleAttr}`);
  return { mounted: true, loggedIn };
}

export function AccountSection() {
  const { me, publicConfig, inspectCtx } = useIdentity();
  const confirm = useConfirm();
  const toast = useToast();
  const [restarting, setRestarting] = useState(false);
  const [resettingPlugins, setResettingPlugins] = useState(false);
  const mailAuth = readSgccMailAuthSnapshot();

  const inspectActive = Boolean(inspectCtx?.active);
  const uname = (me && me.username) || expectedUrlUser() || '';
  const dname = (me && me.display_name) || uname || '—';
  const employNo = (me && String(me.employ_no || '').trim()) || '未配置';
  const rawOrg = (me && (me.dept || me.company_name)) || '';
  const orgLine = rawOrg ? rawOrg.replace(/\s*\/\s*/g, ' / ') : '—';
  const roleLine = formatRoleLine(me && me.position, me && me.duty);
  const isAdmin = Boolean(me && me.is_admin);
  const tlsCaAvailable = Boolean(
    (me && me.tls_ca_available) || (publicConfig && publicConfig.tls_ca_available),
  );

  const handleRestart = async () => {
    if (inspectActive) return;
    const ok = confirm
      ? await confirm({
          title: '重启个人工作台？',
          body: '正在执行的临时任务将中断，已保存的历史会话与资料库文件不受影响。',
          confirmText: '确认重启',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认重启个人工作台？');
    if (!ok) return;

    setRestarting(true);
    try {
      await requestSelfInstanceRestart(PBASE, {
        endpoint: '/api/instance/restart',
        username: uname,
      });
    } catch (err) {
      setRestarting(false);
      if (toast) toast(err.message || '重启请求失败，请稍后重试', 'danger');
    }
  };

  const handleResetPlugins = async () => {
    if (inspectActive) return;
    const ok = confirm
      ? await confirm({
          title: '重置插件运行环境？',
          body: '将恢复为平台默认黄金插件环境并自动重启工作台，您的个人资料库全部文件、对话历史与自建数字员工均完整保留。',
          confirmText: '确认重置并重启',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认重置插件运行环境并重启工作台？');
    if (!ok) return;

    setResettingPlugins(true);
    try {
      await requestSelfInstanceRestart(PBASE, {
        endpoint: '/api/instance/reset-plugins',
        username: uname,
      });
    } catch (err) {
      setResettingPlugins(false);
      if (toast) toast(err.message || '重置插件环境请求失败，请稍后重试', 'danger');
    }
  };

  const handleReplayOnboarding = () => {
    try {
      if (P && typeof P.closeTopModal === 'function') {
        P.closeTopModal(document);
      }
    } catch {
      // ignore
    }
    setTimeout(() => {
      window.dispatchEvent(new CustomEvent('dsh:replay-onboarding'));
    }, 60);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }} data-testid="settings-account-section">
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <Avatar name={dname} seed={uname || dname} />
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--q-text-1)' }}>{dname}</div>
          <div className="q-subtle">
            {inspectActive
              ? `${uname}（正在只读巡检实例：${inspectCtx.targetOwner || expectedUrlUser()}）`
              : uname || '已认证账号'}
          </div>
        </div>
      </div>

      <div className="q-kv-list">
        <div className="q-kv-row">
          <span className="q-kv-label">登录账号</span>
          <span className="q-kv-val">{uname || '—'}</span>
        </div>
        <div className="q-kv-row">
          <span className="q-kv-label">员工工号</span>
          <span className="q-kv-val" data-testid="account-employ-no">
            {employNo}
          </span>
        </div>
        <div className="q-kv-row">
          <span className="q-kv-label">所属组织</span>
          <span className="q-kv-val">{orgLine}</span>
        </div>
        <div className="q-kv-row">
          <span className="q-kv-label">岗位职务</span>
          <span className="q-kv-val">{roleLine}</span>
        </div>
        {mailAuth.mounted && !inspectActive ? (
          <div className="q-kv-row" data-testid="account-intranet-mail-sso-row">
            <span className="q-kv-label">内网邮箱认证</span>
            <span className="q-kv-val" style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
              <span>{mailAuth.loggedIn ? '已认证' : '未登录'}</span>
              <Button
                size="sm"
                variant="secondary"
                data-testid="account-manage-mail-sso-btn"
                onClick={() => {
                  try {
                    if (P && typeof P.closeTopModal === 'function') P.closeTopModal(document);
                  } catch {
                    // ignore
                  }
                  setTimeout(() => {
                    const btn =
                      document.getElementById('dsh-sgcc-sso-auth-btn') ||
                      document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
                    if (btn) btn.click();
                  }, 60);
                }}
              >
                {mailAuth.loggedIn ? '切换或退出' : '登录邮箱账号'}
              </Button>
            </span>
          </div>
        ) : null}
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, paddingTop: 4 }}>
        {isAdmin ? (
          <Button
            variant="primary"
            icon="external"
            data-testid="open-ops-console-btn"
            onClick={() => window.open(`${PBASE}/ops`, '_blank', 'noopener')}
          >
            运营管理台
          </Button>
        ) : null}
        {!inspectActive ? (
          <Button
            variant="secondary"
            icon="compass"
            data-testid="replay-onboarding-btn"
            onClick={handleReplayOnboarding}
          >
            重播新手引导
          </Button>
        ) : null}
        {tlsCaAvailable ? (
          <Button
            variant="secondary"
            icon="download"
            data-testid="download-root-ca-btn"
            onClick={() => {
              const a = document.createElement('a');
              a.href = '/services/platform/api/public/root-ca.crt';
              a.download = 'dsh-intranet-root-ca.crt';
              document.body.appendChild(a);
              a.click();
              a.remove();
            }}
          >
            下载内网根证书
          </Button>
        ) : null}
        <Button
          variant="secondary"
          icon="refresh"
          busy={restarting}
          disabled={resettingPlugins || inspectActive}
          data-testid="restart-instance-btn"
          onClick={handleRestart}
        >
          {restarting ? '正在重启…' : '重启工作台'}
        </Button>
        <Button
          variant="secondary"
          icon="layers"
          busy={resettingPlugins}
          disabled={restarting || inspectActive}
          data-testid="reset-plugins-btn"
          onClick={handleResetPlugins}
        >
          {resettingPlugins ? '正在重置…' : '重置插件运行环境'}
        </Button>
        <Button
          variant="secondary"
          data-testid="logout-btn"
          onClick={() => {
            location.href = '/hub/logout';
          }}
        >
          退出登录 / 切换账号
        </Button>
      </div>
    </div>
  );
}
