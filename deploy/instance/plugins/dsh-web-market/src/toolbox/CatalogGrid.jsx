import React from 'react';
import { Avatar, EmptyState, Skeleton, Switch, useDelayedLoading } from '@dsh-web/ui';
import { resolveCapabilityChar, resolveEmployeeChar } from '../defaults.js';

export function CatalogGrid({ items = [], loading = false, togglingSet = null, onSelectItem, onToggleItem }) {
  const showSkel = useDelayedLoading(loading, 300);

  if (loading && showSkel && items.length === 0) {
    return (
      <div className="q-tb-grid">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="q-tb-item" style={{ cursor: 'default' }}>
            <div style={{ flex: 1, display: 'grid', gap: 8 }}>
              <Skeleton width="55%" height={15} />
              <Skeleton width="85%" height={12} />
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (!loading && items.length === 0) {
    return (
      <EmptyState
        icon="toolbox"
        title="暂无匹配能力"
        desc="您可以切换分类筛选，或前往「我的工坊」创建个人专属能力。"
      />
    );
  }

  return (
    <div className="q-tb-grid" data-testid="catalog-grid">
      {items.map((it) => {
        const spec = it.spec || {};
        const p = spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;
        const char =
          it.category === 'preset'
            ? resolveEmployeeChar({ ...p, presetId: p.presetId || it.item, title: it.title })
            : resolveCapabilityChar(it.title, '能');

        return (
          <div
            key={it.item}
            role="button"
            tabIndex={0}
            className="q-tb-item"
            data-testid={`catalog-card-${it.item}`}
            onClick={() => onSelectItem(it)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onSelectItem(it);
              }
            }}
          >
            <Avatar
              kind={it.category === 'preset' ? 'employee' : 'person'}
              char={char}
              seed={it.item}
            />
            <div style={{ minWidth: 0, flex: 1 }}>
              <div
                style={{
                  fontSize: 14.5,
                  fontWeight: 600,
                  color: 'var(--q-text-1)',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {it.title}
              </div>
              <div
                className="q-muted"
                style={{
                  fontSize: 13,
                  lineHeight: '20px',
                  marginTop: 2,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {it.description || '点击查看详细说明'}
              </div>
            </div>
            <Switch
              checked={Boolean(it.enabled)}
              disabled={Boolean(togglingSet && togglingSet.has(it.item))}
              label={`启用 ${it.title}`}
              testId={`catalog-switch-${it.item}`}
              onChange={(next) => onToggleItem(it, next)}
            />
          </div>
        );
      })}
    </div>
  );
}
