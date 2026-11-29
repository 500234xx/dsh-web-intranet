import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Field,
  InlineNotice,
  Input,
  StatusDot,
  Tag,
  fmtTime,
  platformFetch,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { PBASE, expectedUrlUser, useIdentity } from './identity.js';

function isForbiddenOpsUrl(rawUrl) {
  const s = String(rawUrl || '').trim().toLowerCase();
  return s.includes('/services/platform/ops') || s.includes('/api/admin') || s.includes('/hub/admin');
}

export function VaultSection() {
  const { me } = useIdentity();
  const confirm = useConfirm();
  const toast = useToast();

  const defaultLogin = (me && me.username) || expectedUrlUser() || '';
  const [vaultState, setVaultState] = useState({
    configured: false,
    isc_username: '',
    updated_at: '',
    loading: true,
  });
  const [iscUser, setIscUser] = useState(defaultLogin);
  const [password, setPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState(null);

  // 具体业务系统登录凭据状态
  const [sysItems, setSysItems] = useState([]);
  const [sysLoading, setSysLoading] = useState(true);
  const [sysFormOpen, setSysFormOpen] = useState(false);
  const [editingSysId, setEditingSysId] = useState(null);
  const [sysName, setSysName] = useState('');
  const [sysUrl, setSysUrl] = useState('');
  const [sysLoginUser, setSysLoginUser] = useState('');
  const [sysPassword, setSysPassword] = useState('');
  const [sysSaving, setSysSaving] = useState(false);
  const [sysFeedback, setSysFeedback] = useState(null);

  const loadVault = useCallback(async () => {
    try {
      const data = await platformFetch(PBASE, '/api/me/vault/isc');
      setVaultState({
        configured: Boolean(data.configured),
        isc_username: data.isc_username || defaultLogin,
        updated_at: data.updated_at || '',
        loading: false,
      });
      if (data.isc_username) setIscUser(data.isc_username);
      else if (defaultLogin) setIscUser((prev) => prev || defaultLogin);
    } catch {
      setVaultState((prev) => ({ ...prev, loading: false }));
    }
  }, [defaultLogin]);

  const loadSystems = useCallback(async () => {
    try {
      const data = await platformFetch(PBASE, '/api/me/vault/systems');
      setSysItems(Array.isArray(data && data.items) ? data.items : []);
    } catch {
      setSysItems([]);
    } finally {
      setSysLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadVault();
    void loadSystems();
  }, [loadVault, loadSystems]);

  const onSave = async (e) => {
    e.preventDefault();
    if (!password) {
      setFeedback({ tone: 'danger', text: '请输入统一认证登录密码' });
      return;
    }
    setSaving(true);
    setFeedback(null);
    try {
      const data = await platformFetch(PBASE, '/api/me/vault/isc', {
        method: 'PUT',
        body: {
          isc_username: (iscUser || defaultLogin).trim(),
          password,
        },
      });
      setPassword('');
      setVaultState({
        configured: true,
        isc_username: data.isc_username || iscUser || defaultLogin,
        updated_at: data.updated_at || new Date().toISOString(),
        loading: false,
      });
      setFeedback({ tone: 'default', text: '凭据已加密保存' });
      if (toast) toast('统一认证凭据已更新');
    } catch (err) {
      setFeedback({ tone: 'danger', text: err.message || '保存失败，请稍后重试' });
    } finally {
      setSaving(false);
    }
  };

  const onClear = async () => {
    const ok = confirm
      ? await confirm({
          title: '清除统一认证凭据？',
          body: '清除后，网页自动操作遇到统一认证登录页时将不再自动代填。',
          confirmText: '确认清除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认清除统一认证凭据？');
    if (!ok) return;

    setSaving(true);
    setFeedback(null);
    try {
      await platformFetch(PBASE, '/api/me/vault/isc', { method: 'DELETE' });
      setPassword('');
      setVaultState({
        configured: false,
        isc_username: defaultLogin,
        updated_at: '',
        loading: false,
      });
      setFeedback({ tone: 'default', text: '已清除保存的登录凭据' });
      if (toast) toast('已清除统一认证凭据');
    } catch (err) {
      setFeedback({ tone: 'danger', text: err.message || '清除失败，请稍后重试' });
    } finally {
      setSaving(false);
    }
  };

  const openAddSystem = () => {
    setEditingSysId(null);
    setSysName('');
    setSysUrl('');
    setSysLoginUser(defaultLogin);
    setSysPassword('');
    setSysFeedback(null);
    setSysFormOpen(true);
  };

  const openEditSystem = (item) => {
    setEditingSysId(item.id);
    setSysName(item.system_name || '');
    setSysUrl(item.login_url || '');
    setSysLoginUser(item.login_username || '');
    setSysPassword('');
    setSysFeedback(null);
    setSysFormOpen(true);
  };

  const cancelSysForm = () => {
    setSysFormOpen(false);
    setEditingSysId(null);
    setSysPassword('');
    setSysFeedback(null);
  };

  const onSaveSystem = async (e) => {
    e.preventDefault();
    const cleanName = sysName.trim();
    const cleanUrl = sysUrl.trim();
    const cleanUser = sysLoginUser.trim();

    if (!cleanName) {
      setSysFeedback({ tone: 'danger', text: '请填写业务系统名称' });
      return;
    }
    if (!/^https?:\/\/[^\s/$.?#].[^\s]*$/i.test(cleanUrl)) {
      setSysFeedback({ tone: 'danger', text: '请填写以 http:// 或 https:// 开头的系统登录页网址' });
      return;
    }
    if (isForbiddenOpsUrl(cleanUrl)) {
      setSysFeedback({ tone: 'danger', text: '安全策略禁止登记平台管理后台地址' });
      return;
    }
    if (!cleanUser) {
      setSysFeedback({ tone: 'danger', text: '请填写登录账号' });
      return;
    }
    if (!editingSysId && !sysPassword) {
      setSysFeedback({ tone: 'danger', text: '请输入该业务系统登录密码' });
      return;
    }

    setSysSaving(true);
    setSysFeedback(null);
    try {
      const payload = {
        ...(editingSysId != null ? { id: editingSysId } : {}),
        system_name: cleanName,
        login_url: cleanUrl,
        login_username: cleanUser,
        ...(sysPassword ? { password: sysPassword } : {}),
      };
      await platformFetch(PBASE, '/api/me/vault/systems', {
        method: 'POST',
        body: payload,
      });
      setSysPassword('');
      setSysFormOpen(false);
      setEditingSysId(null);
      await loadSystems();
      if (toast) toast(editingSysId != null ? '业务系统凭据已更新' : '业务系统凭据已加密保存');
    } catch (err) {
      setSysFeedback({ tone: 'danger', text: err.message || '保存业务系统凭据失败' });
    } finally {
      setSysSaving(false);
    }
  };

  const onDeleteSystem = async (item) => {
    const ok = confirm
      ? await confirm({
          title: `删除「${item.system_name}」登录凭据？`,
          body: '删除后，网页自动操作打开该系统登录页时将不再自动代填。',
          confirmText: '确认删除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认删除「${item.system_name}」登录凭据？`);
    if (!ok) return;

    try {
      await platformFetch(PBASE, `/api/me/vault/systems/${encodeURIComponent(item.id)}`, {
        method: 'DELETE',
      });
      if (editingSysId === item.id) cancelSysForm();
      await loadSystems();
      if (toast) toast(`已删除「${item.system_name}」登录凭据`);
    } catch (err) {
      if (toast) toast(err.message || '删除失败，请稍后重试', 'danger');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }} data-testid="settings-vault-section">
      {/* 第一层：统一认证（ISC_SSO）凭据 */}
      <section style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div className="q-section-head" style={{ marginBottom: 0 }}>
          <h4 className="q-section-title">统一认证（ISC_SSO）凭据</h4>
          {vaultState.configured ? (
            <StatusDot tone="ok" label={`已保存 · ${fmtTime(vaultState.updated_at)}`} />
          ) : (
            <StatusDot tone="idle" label="尚未配置" />
          )}
        </div>
        <div className="q-muted" style={{ fontSize: 13, lineHeight: '20px' }}>
          用于接入统一单点登录的内网业务系统自动代填，已加密保存，任何人无法查看密码原文。
        </div>

        <form onSubmit={onSave} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Field label="统一认证账号">
            <Input
              value={iscUser}
              onChange={(e) => setIscUser(e.target.value)}
              data-testid="vault-isc-username"
              placeholder={defaultLogin || '请输入统一认证账号'}
              autoComplete="username"
            />
          </Field>

          <Field label={vaultState.configured ? '更新登录密码' : '登录密码'}>
            <Input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              data-testid="vault-isc-password"
              autoComplete="new-password"
              placeholder={vaultState.configured ? '已保存，输入新密码可更新' : '请输入本人统一认证密码'}
            />
          </Field>

          {feedback ? (
            <InlineNotice tone={feedback.tone} testId="vault-feedback">
              {feedback.text}
            </InlineNotice>
          ) : null}

          <div style={{ display: 'flex', gap: 10, alignItems: 'center', paddingTop: 2 }}>
            <Button type="submit" variant="primary" busy={saving} data-testid="vault-save-btn">
              {vaultState.configured ? '更新' : '保存'}
            </Button>
            {vaultState.configured ? (
              <Button
                type="button"
                variant="danger"
                disabled={saving}
                data-testid="vault-clear-btn"
                onClick={onClear}
              >
                清除
              </Button>
            ) : null}
          </div>
        </form>
      </section>

      {/* 第二层：具体业务系统登录凭据 */}
      <section
        data-testid="vault-systems-section"
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: 14,
          paddingTop: 20,
          borderTop: '1px solid var(--q-line)',
        }}
      >
        <div className="q-section-head" style={{ marginBottom: 0 }}>
          <h4 className="q-section-title">具体业务系统登录凭据</h4>
          {!sysFormOpen ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              icon="plus"
              data-testid="vault-sys-add-btn"
              onClick={openAddSystem}
            >
              添加业务系统凭据
            </Button>
          ) : null}
        </div>

        <div className="q-muted" style={{ fontSize: 13, lineHeight: '20px' }}>
          内网独立登录的具体业务系统（未走统一认证时），可在此按系统网址预存专属账号密码，网页自动操作打开对应系统登录页时将自动安全代填。
        </div>

        {sysFormOpen ? (
          <form
            onSubmit={onSaveSystem}
            data-testid="vault-sys-form"
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              padding: 16,
              borderRadius: 'var(--q-r-md)',
              background: 'var(--q-surface-1)',
            }}
          >
            <div style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--q-text-1)' }}>
              {editingSysId != null ? '编辑业务系统凭据' : '新增业务系统凭据'}
            </div>

            <Field label="业务系统名称" required>
              <Input
                value={sysName}
                onChange={(e) => setSysName(e.target.value)}
                data-testid="vault-sys-name"
                placeholder="例如：信通设备运行巡检门户"
              />
            </Field>

            <Field label="系统登录页网址" required hint="按精确站点域名（Origin）匹配代填，禁止登记管理后台地址">
              <Input
                value={sysUrl}
                onChange={(e) => setSysUrl(e.target.value)}
                data-testid="vault-sys-url"
                placeholder="例如：http://pms.cq.sgcc.com.cn/login"
              />
            </Field>

            <Field label="登录账号" required>
              <Input
                value={sysLoginUser}
                onChange={(e) => setSysLoginUser(e.target.value)}
                data-testid="vault-sys-username"
                autoComplete="username"
                placeholder="请输入该业务系统登录账号"
              />
            </Field>

            <Field label="登录密码" required={editingSysId == null}>
              <Input
                type="password"
                value={sysPassword}
                onChange={(e) => setSysPassword(e.target.value)}
                data-testid="vault-sys-password"
                autoComplete="new-password"
                placeholder={
                  editingSysId != null ? '已加密保存，留空则不修改密码' : '请输入该业务系统登录密码'
                }
              />
            </Field>

            {sysFeedback ? (
              <InlineNotice tone={sysFeedback.tone} testId="vault-sys-feedback">
                {sysFeedback.text}
              </InlineNotice>
            ) : null}

            <div style={{ display: 'flex', gap: 8, alignItems: 'center', paddingTop: 2 }}>
              <Button type="submit" size="sm" variant="primary" busy={sysSaving} data-testid="vault-sys-save-btn">
                {editingSysId != null ? '保存修改' : '保存凭据'}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={sysSaving}
                data-testid="vault-sys-cancel-btn"
                onClick={cancelSysForm}
              >
                取消
              </Button>
            </div>
          </form>
        ) : null}

        {!sysLoading && sysItems.length === 0 && !sysFormOpen ? (
          <div
            className="q-subtle"
            style={{
              padding: '14px 16px',
              borderRadius: 'var(--q-r-md)',
              background: 'var(--q-surface-1)',
            }}
          >
            暂未登记独立业务系统凭据。如需让网页自动操作登录未接入统一认证的业务系统，请点击右上角添加。
          </div>
        ) : null}

        {sysItems.length > 0 ? (
          <div style={{ display: 'flex', flexDirection: 'column' }} data-testid="vault-sys-list">
            {sysItems.map((item) => (
              <div
                key={item.id}
                data-testid={`vault-sys-item-${item.id}`}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                  padding: '12px 4px',
                  borderBottom: '1px solid var(--q-line)',
                }}
              >
                <div style={{ minWidth: 0, flex: 1, display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--q-text-1)' }}>
                      {item.system_name}
                    </span>
                    <Tag icon="globe">{item.origin || item.login_url}</Tag>
                  </div>
                  <div className="q-subtle" style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span>{`账号：${item.login_username}`}</span>
                    <span>·</span>
                    <span>{`更新于 ${fmtTime(item.updated_at)}`}</span>
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    data-testid={`vault-sys-edit-${item.id}`}
                    onClick={() => openEditSystem(item)}
                  >
                    编辑
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="danger"
                    data-testid={`vault-sys-delete-${item.id}`}
                    onClick={() => onDeleteSystem(item)}
                  >
                    删除
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : null}
      </section>
    </div>
  );
}
