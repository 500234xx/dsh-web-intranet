import React, { useCallback, useEffect, useState } from 'react';
import { Icon } from './icons.js';
import { platformFetch } from './utils.js';
import {
  Button,
  Field,
  InlineNotice,
  Input,
  Modal,
  Tag,
  useConfirm,
  useToast,
} from './components.jsx';

export function PersonalKbTokensModal({
  open,
  onClose,
  onChanged,
  platformBase = '/services/platform',
  title = '管理专属 Token（支持绑定多个）',
  noticeTitle = '专属 Token 加密隔离与团队共享说明',
  noticeBody = '当部分部门、个人或业务场景知识库未对全员开放时，可在此绑定知识服务底座专属 Token（支持同时绑定多个）。Token 采用服务端主密钥加密存储；绑定至数字员工并经管理员审批上架后，平台会自动加密托管对应 Token 供获权同事零配置共享。',
  testId = 'personal-kb-tokens-modal',
}) {
  const toast = useToast();
  const confirm = useConfirm();

  const [tokens, setTokens] = useState([]);
  const [loading, setLoading] = useState(false);
  const [newName, setNewName] = useState('');
  const [newSecret, setNewSecret] = useState('');
  const [adding, setAdding] = useState(false);
  const [testingId, setTestingId] = useState('');
  const [testBanner, setTestBanner] = useState(null);

  const loadTokens = useCallback(async () => {
    setLoading(true);
    try {
      const res = await platformFetch(platformBase, '/api/library/kb/tokens');
      setTokens(Array.isArray(res?.tokens) ? res.tokens : []);
    } catch (err) {
      toast?.(err?.message || '读取专属 Token 失败', 'danger');
    } finally {
      setLoading(false);
    }
  }, [platformBase, toast]);

  useEffect(() => {
    if (!open) return;
    setTestBanner(null);
    void loadTokens();
  }, [open, loadTokens]);

  const notifyChanged = async () => {
    await loadTokens();
    if (typeof onChanged === 'function') {
      await onChanged();
    }
  };

  const handleCreate = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    if (!newName.trim() || !newSecret.trim()) {
      toast?.('请同时填写备注名称与知识底座 Bearer Token', 'warn');
      return;
    }
    setAdding(true);
    try {
      await platformFetch(platformBase, '/api/library/kb/tokens', {
        method: 'POST',
        body: { name: newName.trim(), token: newSecret.trim(), enabled: true },
      });
      setNewName('');
      setNewSecret('');
      toast?.('专属 Token 已加密保存');
      await notifyChanged();
    } catch (err) {
      toast?.(err?.message || '绑定专属 Token 失败', 'danger');
    } finally {
      setAdding(false);
    }
  };

  const handleToggle = async (tok) => {
    try {
      await platformFetch(platformBase, `/api/library/kb/tokens/${encodeURIComponent(tok.id)}`, {
        method: 'PUT',
        body: { enabled: !tok.enabled },
      });
      await notifyChanged();
    } catch (err) {
      toast?.(err?.message || '切换令牌状态失败', 'danger');
    }
  };

  const handleTest = async (payload, labelId) => {
    setTestingId(labelId);
    setTestBanner(null);
    try {
      const res = await platformFetch(platformBase, '/api/library/kb/tokens/test', {
        method: 'POST',
        body: payload,
      });
      if (res?.ok) {
        const names = (res.spaces || [])
          .slice(0, 4)
          .map((s) => s.name)
          .filter(Boolean)
          .join('、');
        setTestBanner({
          tone: 'brand',
          text: `连通成功（${res.latency_ms} ms）：该令牌有权访问 ${res.space_count || 0} 个知识空间${names ? `（${names}）` : ''}。`,
        });
      } else {
        setTestBanner({ tone: 'danger', text: `连通失败：${res?.error || '请检查令牌是否有效'}` });
      }
    } catch (err) {
      setTestBanner({ tone: 'danger', text: `连通失败：${err?.message || '请求异常'}` });
    } finally {
      setTestingId('');
    }
  };

  const handleDelete = async (tok) => {
    const ok = confirm
      ? await confirm({
          title: `移除专属 Token「${tok.name}」？`,
          body: '移除后该专属 Token 关联的部门或场景知识空间将不再出现在您的知识库列表中。',
          confirmText: '确认移除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认移除专属 Token「${tok.name}」？`);
    if (!ok) return;
    try {
      await platformFetch(platformBase, `/api/library/kb/tokens/${encodeURIComponent(tok.id)}`, {
        method: 'DELETE',
      });
      toast?.(`已移除令牌「${tok.name}」`);
      await notifyChanged();
    } catch (err) {
      toast?.(err?.message || '移除令牌失败', 'danger');
    }
  };

  return (
    <Modal
      open={open}
      size="m"
      title={title}
      onClose={onClose}
      testId={testId}
      footer={
        <Button variant="secondary" onClick={onClose}>
          完成
        </Button>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <InlineNotice tone="brand" title={noticeTitle}>
          {noticeBody}
        </InlineNotice>

        <form
          onSubmit={handleCreate}
          style={{
            display: 'grid',
            gridTemplateColumns: '170px 1fr auto',
            gap: 8,
            alignItems: 'end',
            padding: 12,
            borderRadius: 'var(--q-r-md)',
            border: '1px solid var(--q-line)',
            background: 'var(--q-surface-2)',
          }}
        >
          <Field label="备注名称" required style={{ marginBottom: 0 }}>
            <Input
              size="sm"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="如：运检部专库 / 财务场景专库"
              data-testid="personal-kb-token-name"
            />
          </Field>
          <Field label="Bearer Token" required style={{ marginBottom: 0 }}>
            <Input
              size="sm"
              type="password"
              value={newSecret}
              onChange={(e) => setNewSecret(e.target.value)}
              placeholder="粘贴知识底座分配的专属 Token"
              autoComplete="new-password"
              data-testid="personal-kb-token-secret"
            />
          </Field>
          <div style={{ display: 'flex', gap: 6 }}>
            <Button
              type="button"
              size="sm"
              variant="secondary"
              busy={testingId === '__new__'}
              disabled={!newSecret.trim()}
              onClick={() => void handleTest({ token: newSecret.trim() }, '__new__')}
            >
              测试
            </Button>
            <Button
              type="submit"
              size="sm"
              variant="primary"
              busy={adding}
              data-testid="personal-kb-token-add-btn"
            >
              添加绑定
            </Button>
          </div>
        </form>

        {testBanner ? (
          <InlineNotice tone={testBanner.tone === 'danger' ? 'danger' : 'brand'}>
            {testBanner.text}
          </InlineNotice>
        ) : null}

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
            {`已绑定的专属 Token（${tokens.length}）`}
          </div>
          {loading ? (
            <div className="q-subtle" style={{ padding: 12 }}>
              正在读取专属 Token…
            </div>
          ) : tokens.length === 0 ? (
            <div
              className="q-subtle"
              style={{
                padding: '18px 12px',
                textAlign: 'center',
                border: '1px solid var(--q-line)',
                borderRadius: 'var(--q-r-md)',
              }}
            >
              暂未绑定专属 Token
            </div>
          ) : (
            tokens.map((tok) => (
              <div
                key={tok.id}
                data-testid={`personal-kb-token-row-${tok.id}`}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 10,
                  padding: '10px 12px',
                  borderRadius: 'var(--q-r-md)',
                  border: '1px solid var(--q-line)',
                  background: 'var(--q-surface-1)',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                  <Icon name="key" size={15} style={{ color: 'var(--q-brand)', flexShrink: 0 }} />
                  <span style={{ fontWeight: 600, fontSize: 13.5 }}>{tok.name}</span>
                  <Tag>{tok.token_preview || '******'}</Tag>
                  <Tag tone={tok.enabled ? 'brand' : undefined}>{tok.enabled ? '已启用' : '已停用'}</Tag>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                  <Button
                    size="sm"
                    variant="ghost"
                    busy={testingId === tok.id}
                    onClick={() => void handleTest({ token_id: tok.id }, tok.id)}
                  >
                    测试
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => void handleToggle(tok)}>
                    {tok.enabled ? '停用' : '启用'}
                  </Button>
                  <Button size="sm" variant="danger" onClick={() => void handleDelete(tok)}>
                    移除
                  </Button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </Modal>
  );
}
