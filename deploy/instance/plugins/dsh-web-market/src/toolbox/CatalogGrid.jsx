import React from 'react';
import { Avatar, EmptyState, Icon, Skeleton, Switch, Tag } from '@dsh-web/ui';
import { resolveCapabilityChar, resolveEmployeeChar } from '../defaults.js';

export function CatalogGrid({ items = [], loading = false, togglingSet = null, onSelectItem, onToggleItem }) {
  if (loading && items.length === 0) {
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

        const isFeatured = Boolean(it.featured);
        const ownerDept = String(it.owner_dept || '').trim();
        const enabledCount = Number(it.enabled_count);
        const hasEnabledCount = Number.isFinite(enabledCount) && enabledCount >= 0;
        const hasVideo = Boolean(String(it.demo_video_url || '').trim());

        return (
          <div
            key={it.item}
            role="button"
            tabIndex={0}
            className={`q-tb-item${isFeatured ? ' q-tb-item--featured' : ''}`}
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
            <div className="q-tb-item__body">
              <div className="q-tb-item__head">
                <span className="q-tb-item__title">{it.title}</span>
                {isFeatured ? <Tag tone="brand">重点推荐</Tag> : null}
                {hasVideo ? (
                  <span className="q-tb-video-pill" title="含实机演示视频">
                    <Icon name="video" size={12} />
                  </span>
                ) : null}
              </div>
              <div className="q-muted q-tb-item__desc" title={it.description || ''}>
                {it.description || '点击查看详细说明'}
              </div>
              <div className="q-tb-meta-row">
                {ownerDept ? <span className="q-tb-dept-tag">{ownerDept}</span> : null}
                {hasEnabledCount ? (
                  <span className="q-tb-count-text">{`${enabledCount} 人已启用`}</span>
                ) : null}
              </div>
            </div>
            <Switch
              checked={Boolean(it.enabled)}
              disabled={Boolean(it.systemAgent) || Boolean(togglingSet && togglingSet.has(it.item))}
              label={it.systemAgent ? `${it.title} 为系统助手，始终可用` : `启用 ${it.title}`}
              testId={`catalog-switch-${it.item}`}
              onChange={(next) => {
                if (it.systemAgent) return;
                onToggleItem(it, next);
              }}
            />
          </div>
        );
      })}
    </div>
  );
}
