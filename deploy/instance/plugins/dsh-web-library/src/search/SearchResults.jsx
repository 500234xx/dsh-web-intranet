import React from 'react';
import { Button, EmptyState, Tag } from '@dsh-web/ui';
import { extBadgeText, formatBytes } from '../libraryStyles.js';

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

export function SearchResults({
  query,
  hits = [],
  onOpenRelPath,
  onOpenWorkbench,
  onCiteHit,
  onClear,
}) {
  return (
    <div data-testid="library-search-results">
      <div className="q-section-head" style={{ marginBottom: 14 }}>
        <span className="q-section-title">{`搜索结果 · ${hits.length} 条`}</span>
        <Button
          size="sm"
          variant="secondary"
          icon="x"
          onClick={onClear}
          data-testid="library-clear-search-btn"
        >
          清除搜索
        </Button>
      </div>

      {hits.length === 0 ? (
        <EmptyState
          icon="search"
          title="未找到匹配的文件或段落"
          desc={`在个人资料库多级目录中未检索到与「${query}」相关的内容。`}
          action={
            <Button size="sm" variant="secondary" onClick={onClear}>
              返回目录列表
            </Button>
          }
        />
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          {hits.map((h, idx) => {
            const relPath = h.rel_path || h.doc_id;
            const badge = extBadgeText(h);
            return (
              <div
                key={`${relPath}-${idx}`}
                style={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  justifyContent: 'space-between',
                  gap: 12,
                  padding: '14px 12px',
                  borderBottom: '1px solid var(--q-line)',
                }}
              >
                <button
                  type="button"
                  onClick={() => onOpenRelPath(relPath)}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                    flex: 1,
                    minWidth: 0,
                    padding: 0,
                    border: 0,
                    background: 'transparent',
                    textAlign: 'left',
                    fontFamily: 'var(--q-font-sans)',
                    cursor: 'pointer',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span className="q-ext-badge" data-ext={badge}>
                      {badge}
                    </span>
                    <span style={{ fontWeight: 600, fontSize: 14, color: 'var(--q-text-1)' }}>
                      {renderHighlighted(h.title || relPath, query)}
                    </span>
                    <Tag icon="folder">{h.parent_path || '根目录'}</Tag>
                    {h.size_bytes ? (
                      <span className="q-subtle">{formatBytes(h.size_bytes)}</span>
                    ) : null}
                  </div>
                  {h.snippet ? (
                    <div style={{ fontSize: 13.5, lineHeight: '22px', color: 'var(--q-text-2)' }}>
                      {renderHighlighted(String(h.snippet).slice(0, 260), query)}
                    </div>
                  ) : null}
                </button>

                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      onOpenWorkbench({
                        relPath,
                        title: h.title || relPath.split('/').pop(),
                        ext: h.ext || '',
                      })
                    }
                  >
                    工作台编辑
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      onCiteHit({
                        id: relPath,
                        relPath,
                        title: h.title || relPath.split('/').pop(),
                        ext: h.ext || '',
                      })
                    }
                  >
                    在对话中引用
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
