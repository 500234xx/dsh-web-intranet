import React from 'react';
import { Button, EmptyState, Tag } from '@dsh-web/ui';
import { formatSpaceLabel } from '../libraryStyles.js';

function renderHighlighted(text, query) {
  const raw = String(text || '');
  const tokens = String(query || '')
    .trim()
    .split(/[\s,，。；;、/|]+/)
    .filter(Boolean);
  if (!tokens.length || !raw) return raw;

  const escaped = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const re = new RegExp(`(${escaped.join('|')})`, 'gi');
  const parts = raw.split(re);
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark key={idx} className="q-search-mark">
        {part}
      </mark>
    ) : (
      part
    ),
  );
}

export function SearchResults({ query, hits = [], onOpenDocId, onClear }) {
  return (
    <div data-testid="library-search-results">
      <div className="q-section-head" style={{ marginBottom: 14 }}>
        <span className="q-section-title">{`全文检索结果 · ${hits.length} 条`}</span>
        <Button size="sm" variant="secondary" icon="x" onClick={onClear} data-testid="library-clear-search-btn">
          清除搜索
        </Button>
      </div>

      {hits.length === 0 ? (
        <EmptyState
          icon="search"
          title="未找到匹配的文档段落"
          desc={`在您有权访问的资料空间中未检索到与「${query}」相关的内容。`}
          action={
            <Button size="sm" variant="secondary" onClick={onClear}>
              返回文档列表
            </Button>
          }
        />
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          {hits.map((h, idx) => (
            <button
              key={`${h.doc_id}-${h.chunk_index}-${idx}`}
              type="button"
              onClick={() => onOpenDocId(h.doc_id)}
              style={{
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
                width: '100%',
                padding: '14px 12px',
                border: 0,
                borderBottom: '1px solid var(--q-line)',
                background: 'transparent',
                textAlign: 'left',
                fontFamily: 'var(--q-font-sans)',
                cursor: 'pointer',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ fontWeight: 600, fontSize: 14, color: 'var(--q-text-1)' }}>
                  {renderHighlighted(h.doc_title, query)}
                </span>
                {h.heading ? <Tag>{h.heading}</Tag> : null}
                <span className="q-subtle">{formatSpaceLabel(h)}</span>
              </div>
              <div style={{ fontSize: 13.5, lineHeight: '22px', color: 'var(--q-text-2)' }}>
                {renderHighlighted((h.snippet || h.content || '').slice(0, 260), query)}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
