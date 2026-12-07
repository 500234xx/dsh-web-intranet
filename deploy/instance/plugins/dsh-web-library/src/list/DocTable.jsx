import React from 'react';
import { Button, DataTable, DropdownMenu, Icon, Tag, fmtTime } from '@dsh-web/ui';
import { extBadgeText, formatBytes, libraryDownloadUrl } from '../libraryStyles.js';
import { trashMoveLabel } from '../libraryCopy.js';

export function DocTable({
  items = [],
  loading = false,
  error = null,
  showParentColumn = false,
  onRetry,
  onOpenRow,
  onCiteFolder,
  onCiteFile,
  onDraftWithFile,
  onConvertLegacyFile,
  onPreviewOfd,
  onNewSubfolder,
  onMoveItem,
  onRenameItem,
  onDeleteItem,
  emptyTitle = '当前目录暂无文件',
  emptyDesc = '可点击上方「新建文件夹」「上传文件」，或直接将本地文件拖拽到此区域上传。',
  emptyAction,
}) {
  const columns = [
    {
      key: 'title',
      title: '名称',
      render: (row) => {
        const badge = extBadgeText(row);
        return (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
            {row.is_folder ? (
              <Icon name="folder" size={16} style={{ color: 'var(--q-brand)', flexShrink: 0 }} />
            ) : (
              <span className="q-ext-badge" data-ext={badge}>
                {badge}
              </span>
            )}
            <span
              style={{
                fontWeight: row.is_folder ? 600 : 500,
                color: 'var(--q-text-1)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={row.title}
            >
              {row.title}
            </span>
            {row.is_folder ? <Tag>{`${row.fileCount || 0} 项文件`}</Tag> : null}
          </div>
        );
      },
    },
    showParentColumn
      ? {
          key: 'parentPath',
          title: '所在文件夹',
          priority: '2',
          width: '188px',
          maxWidth: '188px',
          render: (row) => (
            <span
              className="q-muted q-nowrap"
              style={{
                display: 'inline-block',
                maxWidth: '164px',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                verticalAlign: 'middle',
              }}
              title={row.parentPath || '根目录'}
            >
              {row.parentPath || '根目录'}
            </span>
          ),
        }
      : null,
    {
      key: 'size_bytes',
      title: '大小',
      align: 'right',
      priority: '3',
      width: '108px',
      render: (row) => (
        <span className="q-subtle q-nowrap">{row.is_folder ? '—' : formatBytes(row.size_bytes)}</span>
      ),
    },
    {
      key: 'updated_at',
      title: '最近更新',
      className: 'q-nowrap',
      priority: '2',
      width: '148px',
      render: (row) => <span className="q-subtle q-nowrap">{fmtTime(row.updated_at)}</span>,
    },
    {
      key: 'actions',
      title: '操作',
      isActions: true,
      alwaysShowActions: true,
      render: (row) => {
        if (row.is_folder) {
          return (
            <div className="q-actions">
              {onCiteFolder ? (
                <Button
                  size="sm"
                  variant="ghost"
                  data-testid={`folder-cite-btn-${row.relPath}`}
                  onClick={() => onCiteFolder(row)}
                >
                  提问
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="ghost"
                onClick={() => onNewSubfolder(row.relPath)}
              >
                新建子夹
              </Button>
              <Button
                size="sm"
                variant="ghost"
                data-testid={`folder-del-btn-${row.relPath}`}
                onClick={() => onDeleteItem(row)}
              >
                删除
              </Button>
              <DropdownMenu
                label={`文件夹操作 ${row.title}`}
                testId={`doc-more-${row.relPath}`}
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
                    key: 'move',
                    icon: 'folder',
                    label: '移动位置',
                    onClick: () => onMoveItem(row),
                  },
                  {
                    key: 'rename',
                    icon: 'pencil',
                    label: '重命名',
                    onClick: () => onRenameItem(row),
                  },
                  { divider: true },
                  {
                    key: 'del',
                    icon: 'trash',
                    label: trashMoveLabel,
                    tone: 'danger',
                    onClick: () => onDeleteItem(row),
                  },
                ]}
              />
            </div>
          );
        }

        const downloadHref = libraryDownloadUrl(row.relPath);
        const lowerExt = String(row.ext || '').toLowerCase();
        const isOfd = lowerExt === '.ofd';
        const isLegacyOffice =
          lowerExt === '.doc' || lowerExt === '.xls' || lowerExt === '.ppt';
        return (
          <div className="q-actions">
            <Button
              size="sm"
              variant="ghost"
              data-testid={`doc-open-btn-${row.relPath}`}
              title={isOfd ? '在侧栏保真预览（电子公文/发票）' : undefined}
              onClick={() => (isOfd && onPreviewOfd ? onPreviewOfd(row) : onOpenRow(row))}
            >
              {isOfd ? '保真预览' : '打开'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              data-testid={`doc-cite-btn-${row.relPath}`}
              onClick={() => onCiteFile(row)}
            >
              引用
            </Button>
            <DropdownMenu
              label={`操作 ${row.title}`}
              testId={`doc-more-${row.relPath}`}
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
                ...(isLegacyOffice && onConvertLegacyFile
                  ? [
                      {
                        key: 'convertLegacy',
                        icon: 'refresh',
                        label: `转为可编辑新版（${lowerExt}x）`,
                        onClick: () => onConvertLegacyFile(row),
                      },
                    ]
                  : []),
                {
                  key: 'draft',
                  icon: 'penLine',
                  label: '带入对话起草加工',
                  onClick: () => onDraftWithFile(row),
                },
                { divider: true },
                {
                  key: 'move',
                  icon: 'folder',
                  label: '移动位置',
                  onClick: () => onMoveItem(row),
                },
                {
                  key: 'rename',
                  icon: 'pencil',
                  label: '重命名',
                  onClick: () => onRenameItem(row),
                },
                {
                  key: 'download',
                  icon: 'download',
                  label: '下载文件',
                  onClick: () => window.open(downloadHref, '_blank', 'noopener'),
                },
                { divider: true },
                {
                  key: 'delete',
                  icon: 'trash',
                  label: trashMoveLabel,
                  tone: 'danger',
                  onClick: () => onDeleteItem(row),
                },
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
      rows={items}
      rowKey="relPath"
      loading={loading}
      error={error}
      onRetry={onRetry}
      emptyTitle={emptyTitle}
      emptyDesc={emptyDesc}
      emptyAction={emptyAction}
      onRowClick={onOpenRow}
      ariaLabel="个人资料库文件列表"
      testId="library-doc-table"
    />
  );
}
