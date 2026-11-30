import React from 'react';
import { Button, DataTable, DropdownMenu, Icon, Tag, fmtTime } from '@dsh-web/ui';
import { PBASE, extBadgeText, formatBytes, formatSpaceLabel } from '../libraryStyles.js';

export function DocTable({
  docs = [],
  loading = false,
  error = null,
  hideSpaceColumn = false,
  inPersonalSpace = false,
  onRetry,
  onOpenDoc,
  onDraftWithDoc,
  onCiteDoc,
  onCopyToPersonal,
  onToggleStar,
  onRenameDoc,
  onDeleteDoc,
  emptyTitle = '当前列表暂无资料',
  emptyDesc = '可点击左上角新建 Word / Excel / PPT / 在线云文档，或直接拖拽上传本地办公文件。',
  emptyAction,
}) {
  const columns = [
    {
      key: 'title',
      title: '名称',
      render: (row) => {
        const badge = extBadgeText(row);
        const rowSpaceType = row.space_type || row.space_kind || '';
        const showSharedSpaceBadge =
          inPersonalSpace &&
          (rowSpaceType === 'dept' || rowSpaceType === 'team') &&
          Boolean(row.space_name);
        return (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
            <span className="q-ext-badge" data-ext={badge}>
              {badge}
            </span>
            <span
              style={{
                fontWeight: 500,
                color: 'var(--q-text-1)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={row.title}
            >
              {row.title}
            </span>
            {showSharedSpaceBadge ? (
              <Tag className="q-lib-space-badge" icon={rowSpaceType === 'dept' ? 'building' : 'folder'}>
                {row.space_name}
              </Tag>
            ) : null}
            {row.is_artifact ? <Tag>AI 对话产出</Tag> : null}
            {row.source === 'chat_upload' ? <Tag>对话上传</Tag> : null}
            {row.starred ? <Icon name="star" size={13} filled style={{ color: 'var(--q-warn)', flexShrink: 0 }} /> : null}
          </div>
        );
      },
    },
    !hideSpaceColumn
      ? {
          key: 'space_name',
          title: '所属位置',
          priority: '2',
          width: '176px',
          render: (row) => <span className="q-muted q-nowrap">{formatSpaceLabel(row)}</span>,
        }
      : null,
    {
      key: 'size_bytes',
      title: '大小',
      priority: '3',
      width: '96px',
      render: (row) => <span className="q-subtle">{row.is_folder ? '—' : formatBytes(row.size_bytes)}</span>,
    },
    {
      key: 'updated_at',
      title: '最近更新',
      priority: '2',
      width: '132px',
      render: (row) => <span className="q-subtle">{fmtTime(row.updated_at)}</span>,
    },
    {
      key: 'actions',
      title: '操作',
      isActions: true,
      alwaysShowActions: true,
      width: '164px',
      render: (row) => {
        if (row.is_folder) {
          return row.can_edit ? (
            <DropdownMenu
              label="文件夹操作"
              testId={`doc-more-${row.id}`}
              trigger={
                <button
                  type="button"
                  className="q-lib-more-btn"
                  aria-label={`操作 ${row.title}`}
                  title="更多操作"
                >
                  ⋯
                </button>
              }
              items={[
                onRenameDoc
                  ? {
                      key: 'rename',
                      icon: 'pencil',
                      label: '重命名',
                      onClick: () => onRenameDoc(row),
                    }
                  : null,
                {
                  key: 'del',
                  icon: 'trash',
                  label: '删除文件夹',
                  tone: 'danger',
                  onClick: () => onDeleteDoc(row),
                },
              ]}
            />
          ) : null;
        }
        const ext = String(row.ext || '').toLowerCase();
        const isTemplateCandidate =
          ext === '.docx' || ext === '.pptx' || ext === '.xlsx' || row.space_kind === 'company_templates';
        return (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            {isTemplateCandidate ? (
              <Button
                size="sm"
                variant="ghost"
                data-testid={`doc-draft-btn-${row.id}`}
                onClick={() => onDraftWithDoc(row)}
              >
                用它起草
              </Button>
            ) : null}
            <DropdownMenu
              label={`操作 ${row.title}`}
              testId={`doc-more-${row.id}`}
              trigger={
                <button
                  type="button"
                  className="q-lib-more-btn"
                  aria-label={`操作 ${row.title}`}
                  title="更多操作"
                >
                  ⋯
                </button>
              }
              items={[
                {
                  key: 'draft',
                  icon: 'penLine',
                  label: '用它起草',
                  onClick: () => onDraftWithDoc(row),
                },
                {
                  key: 'cite',
                  icon: 'message',
                  label: '在对话中引用',
                  onClick: () => onCiteDoc(row),
                },
                {
                  key: 'copy',
                  icon: 'copy',
                  label: '复制并编辑',
                  onClick: () => onCopyToPersonal(row),
                },
                {
                  key: 'star',
                  icon: 'star',
                  label: row.starred ? '取消收藏' : '加入收藏',
                  onClick: () => onToggleStar(row),
                },
                {
                  key: 'download',
                  icon: 'download',
                  label: '下载原件',
                  onClick: () => {
                    window.open(`${PBASE}/api/library/docs/${encodeURIComponent(row.id)}/raw`, '_blank', 'noopener');
                  },
                },
                row.can_edit ? { divider: true } : null,
                row.can_edit && onRenameDoc
                  ? {
                      key: 'rename',
                      icon: 'pencil',
                      label: '重命名',
                      onClick: () => onRenameDoc(row),
                    }
                  : null,
                row.can_edit
                  ? {
                      key: 'delete',
                      icon: 'trash',
                      label: '删除',
                      tone: 'danger',
                      onClick: () => onDeleteDoc(row),
                    }
                  : null,
              ]}
            />
          </div>
        );
      },
    },
  ].filter(Boolean);

  return (
    <DataTable
      columns={columns}
      rows={docs}
      rowKey="id"
      loading={loading}
      error={error}
      onRetry={onRetry}
      emptyTitle={emptyTitle}
      emptyDesc={emptyDesc}
      emptyAction={emptyAction}
      onRowClick={onOpenDoc}
      ariaLabel="资料文档列表"
      testId="library-doc-table"
    />
  );
}
