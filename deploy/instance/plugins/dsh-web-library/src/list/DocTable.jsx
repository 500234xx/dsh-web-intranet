import React from 'react';
import { Button, DataTable, DropdownMenu, Icon, Tag, fmtTime } from '@dsh-web/ui';
import { PBASE, extBadgeText, formatBytes } from '../libraryStyles.js';

export function DocTable({
  docs = [],
  loading = false,
  error = null,
  onRetry,
  onOpenDoc,
  onDraftWithDoc,
  onCiteDoc,
  onCopyToPersonal,
  onToggleStar,
  onDeleteDoc,
  emptyAction,
}) {
  const columns = [
    {
      key: 'title',
      title: '名称',
      render: (row) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
          <span className="q-ext-badge">{extBadgeText(row)}</span>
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
          {row.starred ? <Icon name="star" size={13} filled style={{ color: 'var(--q-warn)', flexShrink: 0 }} /> : null}
        </div>
      ),
    },
    {
      key: 'space_name',
      title: '所属空间',
      priority: 'p2',
      width: '180px',
      render: (row) => <span className="q-muted q-nowrap">{row.space_name || '—'}</span>,
    },
    {
      key: 'size_bytes',
      title: '大小',
      priority: 'p3',
      width: '96px',
      render: (row) => <span className="q-subtle">{row.is_folder ? '—' : formatBytes(row.size_bytes)}</span>,
    },
    {
      key: 'updated_at',
      title: '最近更新',
      priority: 'p2',
      width: '132px',
      render: (row) => <span className="q-subtle">{fmtTime(row.updated_at)}</span>,
    },
    {
      key: 'actions',
      title: '',
      isActions: true,
      width: '148px',
      render: (row) => {
        if (row.is_folder) {
          return row.can_edit ? (
            <DropdownMenu
              label="文件夹操作"
              items={[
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
        const isTemplateCandidate = ext === '.docx' || ext === '.pptx' || row.space_kind === 'company_templates';
        return (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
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
                  label: '复制到我的资料',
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
  ];

  return (
    <DataTable
      columns={columns}
      rows={docs}
      rowKey="id"
      loading={loading}
      error={error}
      onRetry={onRetry}
      emptyTitle="当前空间暂无资料"
      emptyDesc="支持新建在线文档、在线表格或上传 .docx / .pptx / .xlsx / .pdf 等常用办公文件。"
      emptyAction={emptyAction}
      onRowClick={onOpenDoc}
      ariaLabel="资料文档列表"
      testId="library-doc-table"
    />
  );
}
