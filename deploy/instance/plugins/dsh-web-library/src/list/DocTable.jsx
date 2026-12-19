import React from 'react';
import { Button, DataTable, DropdownMenu, Icon, Tag, fmtTime } from '@dsh-web/ui';
import { extBadgeText, formatBytes, libraryDownloadUrl } from '../libraryStyles.js';
import { trashMoveLabel } from '../libraryCopy.js';

export function DocTable({
  items = [],
  loading = false,
  error = null,
  readOnly = false,
  showParentColumn = false,
  onRetry,
  onOpenRow,
  onCiteFolder,
  onCiteFile,
  onConvertLegacyFile,
  onPreviewOfd,
  onOpenToolbox,
  onNewSubfolder,
  onShareItem,
  onTriggerIndex,
  onInspectIndex,
  indexStatusMap = null,
  onMoveItem,
  onRenameItem,
  onDeleteItem,
  selectedPaths = null,
  onToggleSelect,
  onToggleSelectAll,
  emptyTitle = '当前目录暂无文件',
  emptyDesc = '可点击上方「新建文件夹」「上传」，或直接将本地文件或文件夹拖拽到此区域上传。',
  emptyAction,
}) {
  const allRowPaths = items.map((it) => it && it.relPath).filter(Boolean);
  const selectedCount =
    selectedPaths && typeof selectedPaths.has === 'function'
      ? allRowPaths.filter((p) => selectedPaths.has(p)).length
      : 0;
  const allChecked = allRowPaths.length > 0 && selectedCount === allRowPaths.length;
  const someChecked = selectedCount > 0 && selectedCount < allRowPaths.length;

  const columns = [
    !readOnly && onToggleSelect
      ? {
          key: '__select',
          width: '38px',
          align: 'center',
          title: (
            <input
              type="checkbox"
              aria-label="全选当前目录项目"
              data-testid="lib-select-all-checkbox"
              checked={allChecked}
              ref={(el) => {
                if (el) el.indeterminate = someChecked;
              }}
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => {
                if (onToggleSelectAll) onToggleSelectAll(allRowPaths, e.target.checked);
              }}
              style={{ cursor: 'pointer', accentColor: 'var(--q-brand)' }}
            />
          ),
          render: (row) => {
            const isChecked = Boolean(selectedPaths && selectedPaths.has(row.relPath));
            return (
              <input
                type="checkbox"
                aria-label={`选择 ${row.title}`}
                data-testid={`lib-row-check-${row.relPath}`}
                checked={isChecked}
                onClick={(e) => e.stopPropagation()}
                onChange={() => onToggleSelect(row.relPath)}
                style={{ cursor: 'pointer', accentColor: 'var(--q-brand)' }}
              />
            );
          },
        }
      : null,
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
            {!row.is_folder &&
            indexStatusMap &&
            indexStatusMap[row.relPath] &&
            indexStatusMap[row.relPath].index_status !== 'skipped' ? (
              <button
                type="button"
                data-testid={`doc-index-btn-${row.relPath}`}
                onClick={(e) => {
                  e.stopPropagation();
                  if (onInspectIndex) onInspectIndex(row);
                }}
                title={
                  indexStatusMap[row.relPath].index_status === 'ready'
                    ? '分层语义索引已就绪（点击查看摘要、章节大纲与切片）'
                    : indexStatusMap[row.relPath].index_status === 'failed'
                      ? `索引失败：${indexStatusMap[row.relPath].index_error || '点击查看详情并重试'}`
                      : '结构目录与检索切片已就绪（点击查看章节大纲与切片）'
                }
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  width: 18,
                  height: 18,
                  padding: 0,
                  border: 'none',
                  borderRadius: '50%',
                  background: 'transparent',
                  cursor: 'pointer',
                  flexShrink: 0,
                }}
              >
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: '50%',
                    background:
                      indexStatusMap[row.relPath].index_status === 'ready'
                        ? 'var(--q-dot-active)'
                        : indexStatusMap[row.relPath].index_status === 'failed'
                          ? 'var(--q-dot-danger)'
                          : 'var(--q-dot-idle)',
                  }}
                />
              </button>
            ) : null}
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
          const folderMenuItems = readOnly
            ? []
            : [
                ...(onShareItem
                  ? [
                      {
                        key: 'share',
                        icon: 'users',
                        label: '发起共享协同',
                        onClick: () => onShareItem(row),
                      },
                    ]
                  : []),
                ...(onTriggerIndex
                  ? [
                      {
                        key: 'reindex',
                        icon: 'refresh',
                        label: '立即更新索引',
                        onClick: () => onTriggerIndex(row),
                      },
                    ]
                  : []),
                ...(onMoveItem
                  ? [
                      {
                        key: 'move',
                        icon: 'folder',
                        label: '移动位置',
                        onClick: () => onMoveItem(row),
                      },
                    ]
                  : []),
                ...(onRenameItem
                  ? [
                      {
                        key: 'rename',
                        icon: 'pencil',
                        label: '重命名',
                        onClick: () => onRenameItem(row),
                      },
                    ]
                  : []),
                ...(onDeleteItem
                  ? [
                      { divider: true },
                      {
                        key: 'del',
                        icon: 'trash',
                        label: trashMoveLabel,
                        tone: 'danger',
                        onClick: () => onDeleteItem(row),
                      },
                    ]
                  : []),
              ];
          return (
            <div className="q-actions">
              {!readOnly && onCiteFolder ? (
                <Button
                  size="sm"
                  variant="ghost"
                  data-testid={`folder-cite-btn-${row.relPath}`}
                  onClick={() => onCiteFolder(row)}
                >
                  提问
                </Button>
              ) : null}
              {!readOnly && onNewSubfolder ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => onNewSubfolder(row.relPath)}
                >
                  新建子夹
                </Button>
              ) : null}
              {folderMenuItems.length > 0 ? (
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
                  items={folderMenuItems}
                />
              ) : (
                <Button size="sm" variant="ghost" onClick={() => onOpenRow(row)}>
                  打开
                </Button>
              )}
            </div>
          );
        }

        const downloadHref = libraryDownloadUrl(row.relPath);
        const lowerExt = String(row.ext || '').toLowerCase();
        const isOfd = lowerExt === '.ofd';
        const isArchive = lowerExt === '.zip' || lowerExt === '.rar' || lowerExt === '.7z';
        const isLegacyOffice =
          lowerExt === '.doc' || lowerExt === '.xls' || lowerExt === '.ppt';
        return (
          <div className="q-actions">
            <Button
              size="sm"
              variant="ghost"
              data-testid={`doc-open-btn-${row.relPath}`}
              title={
                isArchive
                  ? readOnly
                    ? '查看压缩包文件信息（巡检只读）'
                    : '查看压缩包内部目录并一键解压到资料库'
                  : isOfd
                    ? '在侧栏保真预览（电子公文/发票）'
                    : undefined
              }
              onClick={() =>
                isArchive && onOpenToolbox
                  ? onOpenToolbox(row, 'archive')
                  : isOfd && onPreviewOfd
                    ? onPreviewOfd(row)
                    : onOpenRow(row)
              }
            >
              {isArchive ? (readOnly ? '查看' : '查看解压') : isOfd ? '保真预览' : '打开'}
            </Button>
            {!readOnly && onCiteFile ? (
              <Button
                size="sm"
                variant="ghost"
                data-testid={`doc-cite-btn-${row.relPath}`}
                onClick={() => onCiteFile(row)}
              >
                引用
              </Button>
            ) : null}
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
                ...(!readOnly && onOpenToolbox
                  ? [
                      {
                        key: 'toolbox',
                        icon: 'layers',
                        label: isArchive ? '查看包内目录并解压' : '用文档批处理打开',
                        onClick: () => onOpenToolbox(row, isArchive ? 'archive' : ''),
                      },
                    ]
                  : []),
                ...(!readOnly && isLegacyOffice && onConvertLegacyFile
                  ? [
                      {
                        key: 'convertLegacy',
                        icon: 'refresh',
                        label: `转为可编辑新版（${lowerExt}x）`,
                        onClick: () => onConvertLegacyFile(row),
                      },
                    ]
                  : []),
                ...(!readOnly && onShareItem
                  ? [
                      {
                        key: 'share',
                        icon: 'users',
                        label: '发起共享协同',
                        onClick: () => onShareItem(row),
                      },
                    ]
                  : []),
                ...(onInspectIndex
                  ? [
                      {
                        key: 'inspectIndex',
                        icon: 'book',
                        label: '查看索引大纲',
                        onClick: () => onInspectIndex(row),
                      },
                    ]
                  : []),
                ...(!readOnly && onTriggerIndex
                  ? [
                      {
                        key: 'reindex',
                        icon: 'refresh',
                        label: '重新生成索引',
                        onClick: () => onTriggerIndex(row),
                      },
                    ]
                  : []),
                ...(!readOnly && (onMoveItem || onRenameItem)
                  ? [{ divider: true }]
                  : []),
                ...(!readOnly && onMoveItem
                  ? [
                      {
                        key: 'move',
                        icon: 'folder',
                        label: '移动位置',
                        onClick: () => onMoveItem(row),
                      },
                    ]
                  : []),
                ...(!readOnly && onRenameItem
                  ? [
                      {
                        key: 'rename',
                        icon: 'pencil',
                        label: '重命名',
                        onClick: () => onRenameItem(row),
                      },
                    ]
                  : []),
                {
                  key: 'download',
                  icon: 'download',
                  label: '下载文件',
                  onClick: () => window.open(downloadHref, '_blank', 'noopener'),
                },
                ...(!readOnly && onDeleteItem
                  ? [
                      { divider: true },
                      {
                        key: 'delete',
                        icon: 'trash',
                        label: trashMoveLabel,
                        tone: 'danger',
                        onClick: () => onDeleteItem(row),
                      },
                    ]
                  : []),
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
