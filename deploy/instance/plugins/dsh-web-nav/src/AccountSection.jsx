import React, { useState } from 'react';
import { Avatar, Button, platformFetch, useConfirm, useToast } from '@dsh-web/ui';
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
  const { me } = useIdentity();
  const confirm = useConfirm();
  const toast = useToast();
  const [restarting, setRestarting] = useState(false);
  const [resettingPlugins, setResettingPlugins] = useState(false);

  const uname = (me && me.username) || expectedUrlUser() || '';
  const dname = (me && me.display_name) || uname || '—';
  const employNo = (me && String(me.employ_no || '').trim()) || '未配置';
  const rawOrg = (me && (me.dept || me.company_name)) || '';
  const orgLine = rawOrg ? rawOrg.replace(/\s*\/\s*/g, ' / ') : '—';
  const roleLine = formatRoleLine(me && me.position, me && me.duty);
  const isAdmin = Boolean(me && me.is_admin);

  const handleRestart = async () => {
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
      const res = await platformFetch(PBASE, '/api/instance/restart', {
        method: 'POST',
        body: {},
      });
      const spawnUrl = res && res.spawn_url;
      location.href = spawnUrl || (uname ? `/hub/spawn/${encodeURIComponent(uname)}` : '/hub/home');
    } catch (err) {
      setRestarting(false);
      if (toast) toast(err.message || '重启请求失败，请稍后重试', 'danger');
    }
  };

  const handleResetPlugins = async () => {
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
      const res = await platformFetch(PBASE, '/api/instance/reset-plugins', {
        method: 'POST',
        body: {},
      });
      const spawnUrl = res && res.spawn_url;
      location.href = spawnUrl || (uname ? `/hub/spawn/${encodeURIComponent(uname)}` : '/hub/home');
    } catch (err) {
      setResettingPlugins(false);
      if (toast) toast(err.message || '重置插件环境请求失败，请稍后重试', 'danger');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }} data-testid="settings-account-section">
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <Avatar name={dname} seed={uname || dname} />
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--q-text-1)' }}>{dname}</div>
          <div className="q-subtle">{uname || '已认证账号'}</div>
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
        <Button
          variant="secondary"
          icon="refresh"
          busy={restarting}
          disabled={resettingPlugins}
          data-testid="restart-instance-btn"
          onClick={handleRestart}
        >
          {restarting ? '正在重启…' : '重启工作台'}
        </Button>
        <Button
          variant="secondary"
          icon="layers"
          busy={resettingPlugins}
          disabled={restarting}
          data-testid="reset-plugins-btn"
          onClick={handleResetPlugins}
        >
          {resettingPlugins ? '正在重置…' : '重置插件运行环境'}
        </Button>
        <Button
          variant="ghost"
          data-testid="logout-btn"
          onClick={() => {
            location.href = '/hub/logout';
          }}
        >
          退出登录
        </Button>
      </div>
    </div>
  );
}
