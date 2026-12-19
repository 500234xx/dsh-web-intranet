import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  InlineNotice,
  PersonalKbTokensModal,
  SearchInput,
  Tag,
  copyToClipboard,
  platformFetch,
  useToast,
} from '@dsh-web/ui';

export function CompanyKbPanel({ readOnly = false, onCiteSpace, onAskWithSnippet, onSpacesCountChange }) {
  const toast = useToast();

  const [spaces, setSpaces] = useState([]);
  const [kbMeta, setKbMeta] = useState({ kb_configured: false, kb_base_configured: false, kb_mock_enabled: false });
  const [loadingSpaces, setLoadingSpaces] = useState(true);
  const [selectedSpaceId, setSelectedSpaceId] = useState('');

  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [hits, setHits] = useState(null);
  const searchSeqRef = useRef(0);

  const [tokenModalOpen, setTokenModalOpen] = useState(false);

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
    setTokenModalOpen(true);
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
            placeholder="跨公司公共与专属知识空间检索制度、规程条文与页码…"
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
          {!readOnly ? (
            <Button
              size="sm"
              variant="secondary"
              icon="key"
              data-testid="company-kb-manage-tokens-btn"
              onClick={handleOpenTokenModal}
            >
              管理专属 Token
            </Button>
          ) : null}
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
            ? '若您拥有部门、个人或业务场景专属知识库权限，可点击右上角「管理专属 Token」绑定知识底座专属 Token；公共知识库由管理员在运营管理台统一配置。'
            : '管理员尚未在「运营管理台 → 服务与模型 → 知识底座与协同」启用公司知识服务底座或演示制度库。'}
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
              const isAssigned = sp.source === 'assigned';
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
                      <Tag tone={isPersonal || isAssigned ? 'brand' : undefined}>
                        {isPersonal
                          ? `专属 · ${sp.token_label || '专属 Token'}`
                          : isAssigned
                            ? `场景共享 · ${sp.token_label || '平台托管'}`
                            : '公共'}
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
                    {!readOnly && onCiteSpace ? (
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
                    ) : null}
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
                  <Tag tone={h.scope === 'personal' || h.scope === 'assigned' ? 'brand' : undefined}>
                    {h.scope === 'personal'
                      ? `专属 · ${h.token_label || ''}`
                      : h.scope === 'assigned'
                        ? `场景共享 · ${h.token_label || ''}`
                        : h.public_space_name || '公共知识库'}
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
                      void copyToClipboard(textToCopy).then((ok) => {
                        toast?.(
                          ok ? '已复制条文与标准引文出处' : '当前浏览器不支持自动复制，请手动选中文本复制',
                          ok ? undefined : 'warn',
                        );
                      });
                    }}
                  >
                    复制引文
                  </Button>
                  {!readOnly && onAskWithSnippet ? (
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

      <PersonalKbTokensModal
        open={tokenModalOpen}
        onClose={() => setTokenModalOpen(false)}
        onChanged={() => loadSpaces(true)}
      />
    </div>
  );
}
