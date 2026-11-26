import React, { useCallback, useEffect, useState } from 'react';
import { Button, Field, InlineNotice, Input, StatusDot, fmtTime, platformFetch, useConfirm, useToast } from '@dsh-web/ui';
import { PBASE, expectedUrlUser, useIdentity } from './identity.js';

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

  useEffect(() => {
    void loadVault();
  }, [loadVault]);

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
        method: 'POST',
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
      if (toast) toast('自动登录凭据已更新');
    } catch (err) {
      setFeedback({ tone: 'danger', text: err.message || '保存失败，请稍后重试' });
    } finally {
      setSaving(false);
    }
  };

  const onClear = async () => {
    const ok = confirm
      ? await confirm({
          title: '清除自动登录凭据？',
          body: '清除后，网页自动操作遇到统一认证登录页时将不再自动代填。',
          confirmText: '确认清除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认清除自动登录凭据？');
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
      if (toast) toast('已清除自动登录凭据');
    } catch (err) {
      setFeedback({ tone: 'danger', text: err.message || '清除失败，请稍后重试' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }} data-testid="settings-vault-section">
      <div className="q-muted" style={{ fontSize: 13.5, lineHeight: '22px' }}>
        用于网页自动操作时代您登录统一认证，已加密保存，任何人无法查看原文
      </div>

      <div className="q-kv-list">
        <div className="q-kv-row">
          <span className="q-kv-label">当前状态</span>
          <span className="q-kv-val">
            {vaultState.configured ? (
              <StatusDot tone="ok" label={`已保存 · ${fmtTime(vaultState.updated_at)}`} />
            ) : (
              <StatusDot tone="idle" label="尚未配置" />
            )}
          </span>
        </div>
      </div>

      <form onSubmit={onSave} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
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

        <div style={{ display: 'flex', gap: 10, alignItems: 'center', paddingTop: 4 }}>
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
    </div>
  );
}
