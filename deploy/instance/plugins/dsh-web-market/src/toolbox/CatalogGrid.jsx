import React from 'react';
import {
  Avatar,
  Button,
  DropdownMenu,
  EmptyState,
  Icon,
  Skeleton,
  StatusDot,
  Switch,
} from '@dsh-web/ui';
import { resolveCapabilityChar, resolveEmployeeChar, resolveMcpFormTag } from '../defaults.js';

function resolveBundledPresetNames(item) {
  const spec = (item && item.spec) || {};
  const raw = Array.isArray(spec.nativePresets) ? spec.nativePresets : [];
  const names = [];
  for (const p of raw) {
    const label = String((p && (p.title || p.name || p.id)) || '').trim();
    if (label && !names.includes(label)) names.push(label);
  }
  return names;
}

export function CatalogGrid({
  items = [],
  workshopItems = [],
  pubStatusByWorkshopKey = null,
  appTitleByItem = null,
  loading = false,
  togglingSet = null,
  inspectActive = false,
  emptyTitle = '暂无匹配能力',
  emptyDesc = '您可以调整筛选条件或换个关键词试试。',
  emptyAction = null,
  showEmpty = true,
  gridTestId = 'catalog-grid',
  onSelectItem,
  onToggleItem,
  onOpenApp,
  onEditWorkshop,
  onInspectBundle,
  onPublishWorkshop,
  onDeleteWorkshop,
}) {
  const totalCount = items.length + workshopItems.length;

  if (loading && totalCount === 0) {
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

  if (!loading && totalCount === 0) {
    if (!showEmpty) return null;
    return <EmptyState icon="toolbox" title={emptyTitle} desc={emptyDesc} action={emptyAction} />;
  }

  return (
    <div className="q-tb-grid" data-testid={gridTestId}>
      {items.map((it) => {
        const spec = it.spec || {};
        const p =
          spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;
        const char =
          it.category === 'preset'
            ? resolveEmployeeChar({ ...p, presetId: p.presetId || it.item, title: it.title })
            : resolveCapabilityChar(it.title, '能');

        const ownerDept = String(it.owner_dept || '').trim();
        const enabledCount = Number(it.enabled_count);
        const hasEnabledCount = Number.isFinite(enabledCount) && enabledCount >= 0;
        const hasVideo = Boolean(String(it.demo_video_url || '').trim());
        const isLockedCore = Boolean(it.systemAgent || it.core_protected);
        const sourceAppId = String(p.sourceApp || spec.sourceApp || '').trim();
        const sourceAppTitle =
          sourceAppId && appTitleByItem && appTitleByItem.get(sourceAppId)
            ? appTitleByItem.get(sourceAppId)
            : sourceAppId
              ? '业务应用'
              : '';
        const mcpFormTag = it.category === 'mcp' ? resolveMcpFormTag(it) : '';
        const bundledPresets = it.category === 'app' ? resolveBundledPresetNames(it) : [];

        return (
          <div
            key={it.item}
            role="button"
            tabIndex={0}
            className="q-tb-item"
            data-testid={`catalog-card-${it.item}`}
            onClick={() => onSelectItem && onSelectItem(it)}
            onKeyDown={(e) => {
              if (e.target !== e.currentTarget) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                if (onSelectItem) onSelectItem(it);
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
                {hasVideo ? (
                  <span className="q-tb-video-pill" title="含实机演示视频">
                    <Icon name="video" size={12} />
                  </span>
                ) : null}
                {sourceAppTitle ? (
                  <span
                    className="q-tb-origin-tag"
                    data-testid={`catalog-origin-${it.item}`}
                    title={`随业务应用「${sourceAppTitle}」授权挂载`}
                  >
                    {`来自：${sourceAppTitle}`}
                  </span>
                ) : null}
                {isLockedCore ? (
                  <span className="q-tb-core-tag" title="平台核心底座能力，常驻开启">
                    核心默认
                  </span>
                ) : null}
              </div>
              <div className="q-muted q-tb-item__desc" title={it.description || ''}>
                {it.description || '点击查看详细说明'}
              </div>
              <div className="q-tb-meta-row">
                {mcpFormTag ? <span className="q-tb-form-tag">{mcpFormTag}</span> : null}
                {ownerDept ? <span className="q-tb-dept-tag">{ownerDept}</span> : null}
                {it.category === 'app' && it.version ? (
                  <span className="q-tb-count-text">{`v${it.version}`}</span>
                ) : null}
                {bundledPresets.length > 0 ? (
                  <span
                    className="q-tb-form-tag"
                    title={`含随包数字员工：${bundledPresets.join('、')}`}
                  >
                    {`含专员：${bundledPresets[0]}${bundledPresets.length > 1 ? ` +${bundledPresets.length - 1}` : ''}`}
                  </span>
                ) : null}
                {hasEnabledCount ? (
                  <span className="q-tb-count-text">{`${enabledCount} 人已启用`}</span>
                ) : null}
              </div>
            </div>
            {it.category === 'app' ? (
              <div
                style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexShrink: 0 }}
                onClick={(e) => e.stopPropagation()}
              >
                {Boolean(it.enabled) ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    data-testid={`catalog-open-app-${it.item}`}
                    onClick={() => {
                      if (onOpenApp) onOpenApp(it);
                    }}
                  >
                    打开
                  </Button>
                ) : null}
                <Switch
                  checked={Boolean(it.enabled)}
                  disabled={inspectActive || isLockedCore || Boolean(togglingSet && togglingSet.has(it.item))}
                  label={`启用 ${it.title}`}
                  testId={`catalog-switch-${it.item}`}
                  onChange={(next) => {
                    if (inspectActive || isLockedCore || !onToggleItem) return;
                    onToggleItem(it, next);
                  }}
                />
              </div>
            ) : (
              <Switch
                checked={Boolean(it.enabled)}
                disabled={inspectActive || isLockedCore || Boolean(togglingSet && togglingSet.has(it.item))}
                label={
                  isLockedCore
                    ? `${it.title} 为平台核心底座能力，始终开启`
                    : `启用 ${it.title}`
                }
                testId={`catalog-switch-${it.item}`}
                onChange={(next) => {
                  if (inspectActive || isLockedCore || !onToggleItem) return;
                  onToggleItem(it, next);
                }}
              />
            )}
          </div>
        );
      })}

      {workshopItems.map((ws) => {
        const banned = ws.status === 'banned';
        const isBundle = ws.category === 'app' || ws.category === 'plugin';
        const wsSpec = (ws && ws.spec) || {};
        const pubReq =
          (pubStatusByWorkshopKey && pubStatusByWorkshopKey.get(`id:${ws.id}`)) ||
          (pubStatusByWorkshopKey && pubStatusByWorkshopKey.get(`${ws.category}:${ws.slug}`)) ||
          null;
        const char =
          ws.category === 'preset'
            ? resolveEmployeeChar({ ...wsSpec, title: ws.title })
            : resolveCapabilityChar(ws.title, '工');
        const wsFormTag = ws.category === 'mcp' ? resolveMcpFormTag(ws) : '';
        const canDirectOpenApp =
          ws.category === 'app' &&
          !banned &&
          !wsSpec.has_service &&
          !wsSpec.has_host_service &&
          !wsSpec.requires_host_boot;
        const bundleStatusHint = isBundle
          ? wsSpec.has_service
            ? '含独立后端 · 需审批上架'
            : ws.category === 'plugin' || wsSpec.has_host_service || wsSpec.requires_host_boot
              ? '本人私有可用 · 重启生效'
              : '本人私有可用 · 可申报共享'
          : '仅本人可见 · 可申报共享';
        const handleCardClick = () => {
          if (banned || inspectActive) return;
          if (isBundle && onInspectBundle) {
            onInspectBundle(ws);
          } else if (onEditWorkshop) {
            onEditWorkshop(ws);
          }
        };

        return (
          <div
            key={`ws-${ws.id}`}
            role="button"
            tabIndex={0}
            className="q-tb-item"
            data-testid={`workshop-item-${ws.slug}`}
            onClick={handleCardClick}
            onKeyDown={(e) => {
              if (e.target !== e.currentTarget) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                handleCardClick();
              }
            }}
          >
            <Avatar
              kind={ws.category === 'preset' ? 'employee' : 'person'}
              char={char}
              seed={`ws-${ws.id}`}
            />
            <div className="q-tb-item__body">
              <div className="q-tb-item__head">
                <span className="q-tb-item__title">{ws.title}</span>
                <span className="q-tb-mine-tag">自建</span>
                {banned ? (
                  <StatusDot tone="danger" label="已停用" />
                ) : pubReq ? (
                  <StatusDot
                    tone={
                      pubReq.status === 'approved'
                        ? 'ok'
                        : pubReq.status === 'rejected'
                          ? 'danger'
                          : 'warn'
                    }
                    label={
                      pubReq.status === 'approved'
                        ? '已上架'
                        : pubReq.status === 'rejected'
                          ? '已退回'
                          : '待审核'
                    }
                  />
                ) : null}
              </div>
              <div
                className="q-muted q-tb-item__desc"
                title={banned ? ws.ban_reason || '合规管控' : ws.description || ''}
              >
                {banned
                  ? `原因：${ws.ban_reason || '合规管控'}`
                  : ws.description || (isBundle ? '点击查看包详情与预检报告' : '点击进入编辑')}
              </div>
              <div className="q-tb-meta-row">
                {wsFormTag ? <span className="q-tb-form-tag">{wsFormTag}</span> : null}
                {isBundle && wsSpec.version ? (
                  <span className="q-tb-count-text">{`v${wsSpec.version}`}</span>
                ) : null}
                <span className="q-tb-count-text">{bundleStatusHint}</span>
              </div>
            </div>
            {!inspectActive ? (
              <div
                style={{ alignSelf: 'center', flexShrink: 0, display: 'inline-flex', alignItems: 'center', gap: 6 }}
                onClick={(e) => e.stopPropagation()}
              >
                {canDirectOpenApp && onOpenApp ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    data-testid={`workshop-open-app-${ws.slug}`}
                    onClick={() =>
                      onOpenApp({
                        item: wsSpec.package_name || ws.slug,
                        title: ws.title,
                        category: 'app',
                      })
                    }
                  >
                    打开
                  </Button>
                ) : null}
                {!banned && isBundle && onPublishWorkshop && (!pubReq || pubReq.status === 'rejected') ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="send"
                    data-testid={`workshop-publish-${ws.slug}`}
                    onClick={() => onPublishWorkshop(ws)}
                  >
                    {pubReq && pubReq.status === 'rejected' ? '重新申请上架' : '申请上架'}
                  </Button>
                ) : null}
                <DropdownMenu
                  label={`操作 ${ws.title}`}
                  items={[
                    !banned && isBundle && onInspectBundle
                      ? {
                          key: 'inspect',
                          icon: 'eye',
                          label: '查看详情与预检',
                          onClick: () => onInspectBundle(ws),
                        }
                      : !banned && onEditWorkshop
                        ? {
                            key: 'edit',
                            icon: 'pencil',
                            label: '编辑',
                            onClick: () => onEditWorkshop(ws),
                          }
                        : null,
                    !banned &&
                    onPublishWorkshop &&
                    (!pubReq || pubReq.status !== 'pending') &&
                    !(isBundle && (!pubReq || pubReq.status === 'rejected'))
                      ? {
                          key: 'publish',
                          icon: 'send',
                          label: '申请上架',
                          onClick: () => onPublishWorkshop(ws),
                        }
                      : null,
                    onDeleteWorkshop
                      ? {
                          key: 'delete',
                          icon: 'trash',
                          label: '删除',
                          tone: 'danger',
                          onClick: () => onDeleteWorkshop(ws),
                        }
                      : null,
                  ]}
                />
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
