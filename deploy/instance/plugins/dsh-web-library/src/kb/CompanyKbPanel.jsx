import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  Field,
  Icon,
  InlineNotice,
  Input,
  Modal,
  SearchInput,
  Tag,
  platformFetch,
  useConfirm,
  useToast,
} from '@dsh-web/ui';

export function CompanyKbPanel({ onCiteSpace, onAskWithSnippet, onSpacesCountChange }) {
  const toast = useToast();
  const confirm = useConfirm();

  const [spaces, setSpaces] = useState([]);
  const [kbMeta, setKbMeta] = useState({ kb_configured: false, kb_base_configured: false, kb_mock_enabled: false });
  const [loadingSpaces, setLoadingSpaces] = useState(true);
  const [selectedSpaceId, setSelectedSpaceId] = useState('');

  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [hits, setHits] = useState(null);
  const searchSeqRef = useRef(0);

  const [tokenModalOpen, setTokenModalOpen] = useState(false);
  const [tokens, setTokens] = useState([]);
  const [tokensLoading, setTokensLoading] = useState(false);
  const [newTokName, setNewTokName] = useState('');
  const [newTokSecret, setNewTokSecret] = useState('');
  const [addingTok, setAddingTok] = useState(false);
  const [testingId, setTestingId] = useState('');
  const [testBanner, setTestBanner] = useState(null);

  const loadSpaces = useCallback(
    async (forceRefresh = false) => {
      setLoadingSpaces(true);
      try {
        const res = await platformFetch(
          '/services/platform',
          forceRefresh ? '/api/library/kb/spaces?refresh=1' : '/api/library/kb/spaces',
        );
        const list = Array.isArray(res?.spaces) ? res.spaces : [];
        setSpaces(list);
        setKbMeta({
          kb_configured: Boolean(res?.kb_configured),
          kb_base_configured: Boolean(res?.kb_base_configured),
          kb_mock_enabled: Boolean(res?.kb_mock_enabled),
        });
        if (onSpacesCountChange) onSpacesCountChange(list.length);
      } catch (err) {
        toast?.(err?.message || '加载知识空间列表失败', 'danger');
      } finally {
        setLoadingSpaces(false);
      }
    },
    [onSpacesCountChange, toast],
  );

  const loadPersonalTokens = useCallback(async () => {
    setTokensLoading(true);
    try {
      const res = await platformFetch('/services/platform', '/api/library/kb/tokens');
      setTokens(Array.isArray(res?.tokens) ? res.tokens : []);
    } catch (err) {
      toast?.(err?.message || '读取个人专属知识令牌失败', 'danger');
    } finally {
      setTokensLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void loadSpaces(false);
  }, [loadSpaces]);

  const runKbSearch = useCallback(
    async (rawQ, spaceFilter = selectedSpaceId) => {
      const q = String(rawQ || '').trim();
      const seq = ++searchSeqRef.current;
      if (!q) {
        setHits(null);
        return;
      }
      setSearching(true);
      try {
        const res = await platformFetch('/services/platform', '/api/library/kb/search', {
          method: 'POST',
          body: {
            query: q,
            space_ids: spaceFilter ? [spaceFilter] : undefined,
            top_k: 12,
          },
        });
        if (seq !== searchSeqRef.current) return;
        setHits(Array.isArray(res?.hits) ? res.hits : []);
      } catch (err) {
        if (seq !== searchSeqRef.current) return;
        toast?.(err?.message || '知识底座检索失败', 'danger');
      } finally {
        if (seq === searchSeqRef.current) setSearching(false);
      }
    },
    [selectedSpaceId, toast],
  );

  const handleOpenTokenModal = () => {
    setTestBanner(null);
    setTokenModalOpen(true);
    void loadPersonalTokens();
  };

  const handleCreateToken = async (e) => {
    if (e) e.preventDefault();
    if (!newTokName.trim() || !newTokSecret.trim()) {
      toast?.('请同时填写备注名称与知识底座 Bearer Token', 'warn');
      return;
    }
    setAddingTok(true);
    try {
      await platformFetch('/services/platform', '/api/library/kb/tokens', {
        method: 'POST',
        body: { name: newTokName.trim(), token: newTokSecret.trim(), enabled: true },
      });
      setNewTokName('');
      setNewTokSecret('');
      toast?.('个人专属知识令牌已加密保存');
      await Promise.all([loadPersonalTokens(), loadSpaces(true)]);
    } catch (err) {
      toast?.(err?.message || '绑定个人知识令牌失败', 'danger');
    } finally {
      setAddingTok(false);
    }
  };

  const handleToggleToken = async (tok) => {
    try {
      await platformFetch('/services/platform', `/api/library/kb/tokens/${encodeURIComponent(tok.id)}`, {
        method: 'PUT',
        body: { enabled: !tok.enabled },
      });
      await Promise.all([loadPersonalTokens(), loadSpaces(true)]);
    } catch (err) {
      toast?.(err?.message || '切换令牌状态失败', 'danger');
    }
  };

  const handleTestToken = async (payload, labelId) => {
    setTestingId(labelId);
    setTestBanner(null);
    try {
      const res = await platformFetch('/services/platform', '/api/library/kb/tokens/test', {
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

  const handleDeleteToken = async (tok) => {
    const ok = confirm
      ? await confirm({
          title: `移除个人令牌「${tok.name}」？`,
          body: '移除后该专属令牌关联的部门/项目知识空间将不再出现在您的知识库列表中。',
          confirmText: '确认移除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认移除个人令牌「${tok.name}」？`);
    if (!ok) return;
    try {
      await platformFetch('/services/platform', `/api/library/kb/tokens/${encodeURIComponent(tok.id)}`, {
        method: 'DELETE',
      });
      toast?.(`已移除令牌「${tok.name}」`);
      await Promise.all([loadPersonalTokens(), loadSpaces(true)]);
    } catch (err) {
      toast?.(err?.message || '移除令牌失败', 'danger');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }} data-testid="company-kb-panel">
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 10,
          flexWrap: 'wrap',
          padding: '12px 14px',
          borderRadius: 'var(--q-r-md)',
          border: '1px solid var(--q-line)',
          background: 'var(--q-surface-1)',
        }}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runKbSearch(query, selectedSpaceId);
          }}
          style={{ display: 'flex', alignItems: 'center', gap: 8, flex: '1 1 320px', minWidth: 0 }}
        >
          <SearchInput
            value={query}
            onChange={(val) => {
              setQuery(val);
              if (!val.trim()) setHits(null);
            }}
            placeholder="跨公司公共与个人专属知识空间检索制度、规程条文与页码…"
            style={{ flex: 1, maxWidth: 460 }}
            data-testid="company-kb-search-input"
          />
          <Button
            type="submit"
            size="sm"
            variant="primary"
            busy={searching}
            disabled={!query.trim()}
            data-testid="company-kb-search-btn"
          >
            检索条文
          </Button>
          {hits !== null ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => {
                setQuery('');
                setHits(null);
              }}
            >
              清除结果
            </Button>
          ) : null}
        </form>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <Button
            size="sm"
            variant="secondary"
            icon="key"
            data-testid="company-kb-manage-tokens-btn"
            onClick={handleOpenTokenModal}
          >
            管理个人专属 Token
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon="refresh"
            busy={loadingSpaces}
            data-testid="company-kb-refresh-btn"
            onClick={() => void loadSpaces(true)}
          >
            刷新空间
          </Button>
        </div>
      </div>

      {!loadingSpaces && !spaces.length ? (
        <InlineNotice tone="info" title="当前暂无可见的公司或部门知识空间">
          {kbMeta.kb_base_configured
            ? '若您拥有部门或项目专属知识库权限，可点击右上角「管理个人专属 Token」绑定您的知识底座令牌；公共知识库由管理员在运营管理台统一配置。'
            : '管理员尚未在「运营管理台 → 服务与模型 → 协同与知识检索」启用公司知识服务底座或演示制度库。'}
        </InlineNotice>
      ) : null}

      {spaces.length > 0 ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
              {`已连接知识空间（共 ${spaces.length} 个，日常对话提问将自动跨全部可见空间并发检索）`}
            </span>
            {selectedSpaceId ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setSelectedSpaceId('');
                  if (query.trim()) void runKbSearch(query, '');
                }}
              >
                查看全部空间
              </Button>
            ) : null}
          </div>

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fill, minmax(270px, 1fr))',
              gap: 10,
            }}
          >
            {spaces.map((sp) => {
              const isPersonal = sp.source === 'personal';
              const isSelected = selectedSpaceId === sp.space_id;
              return (
                <div
                  key={sp.space_id}
                  data-testid={`company-kb-space-card-${sp.space_id}`}
                  onClick={() => {
                    const nextId = isSelected ? '' : sp.space_id;
                    setSelectedSpaceId(nextId);
                    if (query.trim()) void runKbSearch(query, nextId);
                  }}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                    gap: 10,
                    padding: '13px 15px',
                    borderRadius: 'var(--q-r-md)',
                    border: isSelected ? '1.5px solid var(--q-brand)' : '1px solid var(--q-line)',
                    background: isSelected ? 'var(--q-brand-subtle)' : 'var(--q-surface-1)',
                    cursor: 'pointer',
                    transition: 'border-color 140ms ease, background 140ms ease',
                  }}
                >
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span
                        style={{
                          fontSize: 14,
                          fontWeight: 600,
                          color: 'var(--q-text-1)',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                        title={sp.name}
                      >
                        {sp.name}
                      </span>
                      <Tag tone={isPersonal ? 'brand' : undefined}>
                        {isPersonal ? `专属 · ${sp.token_label || '个人令牌'}` : '公共'}
                      </Tag>
                    </div>
                    <div
                      style={{
                        fontSize: 12.5,
                        color: 'var(--q-text-2)',
                        lineHeight: 1.5,
                        display: '-webkit-box',
                        WebkitLineClamp: 2,
                        WebkitBoxOrient: 'vertical',
                        overflow: 'hidden',
                        minHeight: 36,
                      }}
                    >
                      {sp.synopsis || '直连知识服务底座在线检索条文原文与精确页码，零文件搬迁。'}
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <span className="q-subtle" style={{ fontSize: 12 }}>
                      {sp.doc_num ? `收录 ${sp.doc_num} 篇文档` : '在线同步'}
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="message"
                      data-testid={`company-kb-cite-btn-${sp.space_id}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onCiteSpace?.(sp);
                      }}
                    >
                      带入对话问答
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {hits !== null ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }} data-testid="company-kb-search-results">
          <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-2)' }}>
            {hits.length
              ? `检索命中 ${hits.length} 条制度/规程片段${selectedSpaceId ? '（已按选中空间过滤）' : ''}`
              : '未在可见知识空间中检索到匹配条文'}
          </div>
          {hits.map((h, idx) => (
            <div
              key={`${h.doc_id || 'hit'}-${idx}`}
              style={{
                padding: '12px 15px',
                borderRadius: 'var(--q-r-md)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flexWrap: 'wrap' }}>
                  <Tag tone={h.scope === 'personal' ? 'brand' : undefined}>
                    {h.scope === 'personal' ? `专属 · ${h.token_label || ''}` : h.public_space_name || '公共知识库'}
                  </Tag>
                  <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--q-text-1)' }}>{h.title}</span>
                  {h.page_label ? <span className="q-subtle">{h.page_label}</span> : null}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      const textToCopy = `${h.snippet}\n${h.citation || ''}`.trim();
                      navigator.clipboard?.writeText(textToCopy);
                      toast?.('已复制条文与标准引文出处');
                    }}
                  >
                    复制引文
                  </Button>
                  {onAskWithSnippet ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => onAskWithSnippet(h)}
                    >
                      带入对话追问
                    </Button>
                  ) : null}
                </div>
              </div>
              <div style={{ fontSize: 13, color: 'var(--q-text-1)', lineHeight: 1.65, whiteSpace: 'pre-wrap' }}>
                {h.snippet}
              </div>
              {h.citation ? (
                <div className="q-subtle" style={{ fontSize: 12 }}>
                  {h.citation}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      <Modal
        open={tokenModalOpen}
        size="m"
        title="管理个人专属知识底座 Token（支持绑定多个）"
        onClose={() => setTokenModalOpen(false)}
        testId="personal-kb-tokens-modal"
        footer={
          <Button variant="secondary" onClick={() => setTokenModalOpen(false)}>
            完成
          </Button>
        }
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <InlineNotice tone="brand" title="个人令牌加密隔离说明">
            当部分部门或专项知识库未对全员开放时，可在此绑定您本人申请的知识服务底座 Bearer Token（支持同时绑定多个）。令牌采用服务端主密钥加密存储，仅您本人会话可见与调用。
          </InlineNotice>

          <form
            onSubmit={handleCreateToken}
            style={{
              display: 'grid',
              gridTemplateColumns: '180px 1fr auto',
              gap: 8,
              alignItems: 'end',
              padding: 12,
              borderRadius: 'var(--q-r-md)',
              border: '1px solid var(--q-line)',
              background: 'var(--q-surface-2)',
            }}
          >
            <Field label="备注名称" required>
              <Input
                value={newTokName}
                onChange={(e) => setNewTokName(e.target.value)}
                placeholder="如：运检部专库"
                data-testid="personal-kb-token-name"
              />
            </Field>
            <Field label="Bearer Token" required>
              <Input
                type="password"
                value={newTokSecret}
                onChange={(e) => setNewTokSecret(e.target.value)}
                placeholder="粘贴知识底座分配的专属 Token"
                autoComplete="new-password"
                data-testid="personal-kb-token-secret"
              />
            </Field>
            <div style={{ display: 'flex', gap: 6 }}>
              <Button
                type="button"
                variant="secondary"
                busy={testingId === '__new__'}
                disabled={!newTokSecret.trim()}
                onClick={() => void handleTestToken({ token: newTokSecret.trim() }, '__new__')}
              >
                测试
              </Button>
              <Button
                type="submit"
                variant="primary"
                busy={addingTok}
                data-testid="personal-kb-token-add-btn"
              >
                添加绑定
              </Button>
            </div>
          </form>

          {testBanner ? (
            <InlineNotice tone={testBanner.tone === 'danger' ? 'danger' : 'brand'}>{testBanner.text}</InlineNotice>
          ) : null}

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
              {`已绑定的个人专属令牌（${tokens.length}）`}
            </div>
            {tokensLoading ? (
              <div className="q-subtle" style={{ padding: 12 }}>
                正在读取个人知识令牌…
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
                暂未绑定个人专属知识令牌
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
                      onClick={() => void handleTestToken({ token_id: tok.id }, tok.id)}
                    >
                      测试
                    </Button>
                    <Button size="sm" variant="secondary" onClick={() => void handleToggleToken(tok)}>
                      {tok.enabled ? '停用' : '启用'}
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => void handleDeleteToken(tok)}>
                      移除
                    </Button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </Modal>
    </div>
  );
}
