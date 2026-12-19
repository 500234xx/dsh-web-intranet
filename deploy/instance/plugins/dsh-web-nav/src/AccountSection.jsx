import React, { useEffect, useState } from 'react';
import * as P from '@deepseek-ai/dsh-client-ui-primitives';
import {
  Avatar,
  Button,
  instanceApiUrl,
  readSgccSsoStatus,
  requestSelfInstanceRestart,
  triggerSgccSsoAuthBtn,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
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

export function AccountSection() {
  const { me, publicConfig, inspectCtx } = useIdentity();
  const confirm = useConfirm();
  const toast = useToast();
  const [restarting, setRestarting] = useState(false);
  const [resettingPlugins, setResettingPlugins] = useState(false);
  const [mailAuth, setMailAuth] = useState(() => readSgccSsoStatus());
  const [mailRoster, setMailRoster] = useState(() => {
    const snap = typeof window !== 'undefined' ? window.__dshRuntimeRosterSnapshot : null;
    if (snap && snap.loaded) {
      return {
        loaded: true,
        notFoundFallback: false,
        plugins: Array.isArray(snap.plugins) ? snap.plugins : [],
      };
    }
    return { loaded: false, notFoundFallback: false, plugins: [] };
  });

  const inspectActive = Boolean(inspectCtx?.active);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    if (inspectActive) return undefined;
    let alive = true;
    const syncAuthFromApi = async () => {
      if (!alive || inspectActive) return;
      const domSnap = readSgccSsoStatus();
      if (domSnap.mounted) {
        setMailAuth((prev) =>
          prev.mounted === domSnap.mounted && prev.loggedIn === domSnap.loggedIn ? prev : domSnap,
        );
      }
      try {
        const r = await fetch(instanceApiUrl('api/dsh-sgcc-sso/status'), {
          credentials: 'same-origin',
          cache: 'no-store',
        });
        if (!alive) return;
        if (r.status === 404) {
          if (!domSnap.mounted) {
            setMailAuth((prev) => (prev.mounted ? { mounted: false, loggedIn: false, label: '' } : prev));
          }
          return;
        }
        if (!r.ok) return;
        const data = await r.json().catch(() => null);
        if (!alive || !data || data.inspect_mode) return;
        const next = {
          mounted: true,
          loggedIn: Boolean(data.logged_in),
          label: data.logged_in ? '已认证' : '未登录',
        };
        setMailAuth((prev) =>
          prev.mounted === next.mounted && prev.loggedIn === next.loggedIn ? prev : next,
        );
      } catch {
        // fallback to DOM snapshot when status endpoint is transiently unreachable
      }
    };
    const syncAuth = () => {
      void syncAuthFromApi();
    };
    syncAuth();
    const onRoster = (ev) => {
      const detail = (ev && ev.detail) || window.__dshRuntimeRosterSnapshot;
      if (!alive || !detail || !detail.loaded) return;
      setMailRoster({
        loaded: true,
        notFoundFallback: false,
        plugins: Array.isArray(detail.plugins) ? detail.plugins : [],
      });
      syncAuth();
    };
    window.addEventListener('dsh:runtime-roster-updated', onRoster);
    window.addEventListener('focus', syncAuth);
    let btnObs = null;
    const authBtn =
      typeof document !== 'undefined'
        ? document.getElementById('dsh-sgcc-sso-auth-btn') ||
          document.querySelector('[data-testid="composer-sgcc-sso-btn"]')
        : null;
    if (authBtn && typeof MutationObserver !== 'undefined') {
      btnObs = new MutationObserver(syncAuth);
      btnObs.observe(authBtn, { attributes: true, childList: true, subtree: true, characterData: true });
    }

    const snap = window.__dshRuntimeRosterSnapshot;
    if (!snap || !snap.loaded) {
      fetch(instanceApiUrl('api/dsh-web-market/runtime-state'), { credentials: 'same-origin' })
        .then(async (r) => {
          if (r.status === 404) return { __notFound: true };
          if (!r.ok) return null;
          return r.json().catch(() => null);
        })
        .then((data) => {
          if (!alive) return;
          if (data && data.__notFound) {
            setMailRoster((prev) => (prev.loaded ? prev : { ...prev, notFoundFallback: true }));
          } else if (data && Array.isArray(data.plugins)) {
            setMailRoster({
              loaded: true,
              notFoundFallback: false,
              plugins: data.plugins,
            });
          }
          syncAuth();
        })
        .catch(() => {
          // 网络或鉴权异常时 fail-closed，静默隐藏邮箱快捷认证行直至运行态恢复
        });
    }
    return () => {
      alive = false;
      window.removeEventListener('dsh:runtime-roster-updated', onRoster);
      window.removeEventListener('focus', syncAuth);
      if (btnObs) btnObs.disconnect();
    };
  }, [inspectActive]);

  const hasSsoPlugin = mailRoster.plugins.includes('dsh-sgcc-sso-auth');
  const showMailAuthRow =
    mailAuth.mounted && (mailRoster.notFoundFallback ? true : mailRoster.loaded && hasSsoPlugin);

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
        {showMailAuthRow && !inspectActive ? (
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
                    if (!triggerSgccSsoAuthBtn()) {
                      const chatTrigger = document.querySelector(
                        '[data-testid="nav-new-session"], button[aria-label="新会话"], button[aria-label="New session"]',
                      );
                      if (chatTrigger && typeof chatTrigger.click === 'function') {
                        chatTrigger.click();
                        setTimeout(() => {
                          if (!triggerSgccSsoAuthBtn() && toast) {
                            toast('请返回对话首页点击底栏「内网邮箱」完成认证');
                          }
                        }, 240);
                      } else if (toast) {
                        toast('请返回对话首页点击底栏「内网邮箱」完成认证');
                      }
                    }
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
