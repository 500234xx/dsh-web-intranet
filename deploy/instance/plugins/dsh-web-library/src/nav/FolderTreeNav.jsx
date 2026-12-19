import React from 'react';
import { DropdownMenu, Icon, IconButton, formatBytes } from '@dsh-web/ui';
import { trashFootNote, trashMoveLabel, trashNavLabel } from '../libraryCopy.js';

function toFolderActionItem(node) {
  const rel = String(node?.relPath || '');
  const slashIdx = rel.lastIndexOf('/');
  return {
    ...node,
    relPath: rel,
    name: node?.name || node?.title || rel.slice(slashIdx + 1),
    title: node?.title || node?.name || rel.slice(slashIdx + 1),
    parentPath: node?.parentPath ?? (slashIdx >= 0 ? rel.slice(0, slashIdx) : ''),
    is_folder: true,
  };
}

function FolderTreeBranch({
  nodes = [],
  depth = 0,
  readOnly = false,
  selectedPath = '',
  trashActive = false,
  expandedSet,
  onToggleExpand,
  onSelectFolder,
  onNewSubfolder,
  onShareFolder,
  onRenameFolder,
  onMoveFolder,
  onDeleteFolder,
}) {
  if (!nodes.length) return null;

  return nodes.map((node) => {
    if (!node.is_folder) return null;
    const subFolders = (node.children || []).filter((c) => c.is_folder);
    const hasSubFolders = subFolders.length > 0;
    const isExpanded = expandedSet.has(node.relPath);
    const isActive = !trashActive && selectedPath === node.relPath;
    const folderItem = toFolderActionItem(node);

    return (
      <React.Fragment key={node.relPath}>
        <div
          className={`q-lib-tree-row${isActive ? ' is-active' : ''}`}
          style={{ paddingLeft: 6 + depth * 14 }}
          data-testid={`folder-tree-node-${node.relPath}`}
        >
          {hasSubFolders ? (
            <button
              type="button"
              className="q-lib-tree-toggle"
              aria-label={isExpanded ? `收起 ${node.name}` : `展开 ${node.name}`}
              onClick={(e) => {
                e.stopPropagation();
                onToggleExpand(node.relPath);
              }}
            >
              <Icon name={isExpanded ? 'chevronDown' : 'chevronRight'} size={13} />
            </button>
          ) : (
            <span style={{ width: 20, flexShrink: 0 }} />
          )}

          <button
            type="button"
            className="q-lib-tree-label"
            title={`${node.name}（${node.fileCount || 0} 个文件）`}
            onClick={() => {
              onSelectFolder(node.relPath);
              if (hasSubFolders && !isExpanded) {
                onToggleExpand(node.relPath, true);
              }
            }}
          >
            <Icon name="folder" size={15} />
            <span className="q-lib-tree-name">{node.name}</span>
          </button>

          <CountOrPending value={node.fileCount || 0} pending={false} />

          {!readOnly && (onNewSubfolder || onShareFolder || onRenameFolder || onMoveFolder || onDeleteFolder) ? (
            <span className="q-lib-tree-actions" onClick={(e) => e.stopPropagation()}>
              <DropdownMenu
                label={`目录操作 ${node.name}`}
                testId={`tree-folder-more-${node.relPath}`}
                trigger={
                  <button
                    type="button"
                    className="q-lib-tree-more"
                    title={`操作「${node.name}」`}
                    aria-label={`操作 ${node.name}`}
                  >
                    ⋯
                  </button>
                }
                items={[
                  onNewSubfolder
                    ? {
                        key: 'mkdir',
                        icon: 'plus',
                        label: '新建子文件夹',
                        onClick: () => onNewSubfolder(node.relPath),
                      }
                    : null,
                  onShareFolder
                    ? {
                        key: 'share',
                        icon: 'users',
                        label: '发起共享协同',
                        onClick: () => onShareFolder(folderItem),
                      }
                    : null,
                  onRenameFolder
                    ? {
                        key: 'rename',
                        icon: 'pencil',
                        label: '重命名',
                        onClick: () => onRenameFolder(folderItem),
                      }
                    : null,
                  onMoveFolder
                    ? {
                        key: 'move',
                        icon: 'folder',
                        label: '移动位置',
                        onClick: () => onMoveFolder(folderItem),
                      }
                    : null,
                  onDeleteFolder ? { divider: true } : null,
                  onDeleteFolder
                    ? {
                        key: 'delete',
                        icon: 'trash',
                        label: trashMoveLabel,
                        tone: 'danger',
                        onClick: () => onDeleteFolder(folderItem),
                      }
                    : null,
                ]}
              />
            </span>
          ) : null}
        </div>

        {hasSubFolders && isExpanded ? (
          <FolderTreeBranch
            nodes={subFolders}
            depth={depth + 1}
            readOnly={readOnly}
            selectedPath={selectedPath}
            trashActive={trashActive}
            expandedSet={expandedSet}
            onToggleExpand={onToggleExpand}
            onSelectFolder={onSelectFolder}
            onNewSubfolder={onNewSubfolder}
            onShareFolder={onShareFolder}
            onRenameFolder={onRenameFolder}
            onMoveFolder={onMoveFolder}
            onDeleteFolder={onDeleteFolder}
          />
        ) : null}
      </React.Fragment>
    );
  });
}

function CountOrPending({ value, pending }) {
  if (pending) {
    return <span className="q-lib-tree-count" aria-hidden="true" />;
  }
  return <span className="q-lib-tree-count">{value}</span>;
}

export function FolderTreeNav({
  rootNode,
  loading = false,
  readOnly = false,
  selectedPath = '',
  viewMode = 'files',
  trashActive = false,
  trashCount = 0,
  sharedOwnedCount = 0,
  sharedReceivedCount = 0,
  companyKbCount = 0,
  quota = null,
  expandedSet,
  onToggleExpand,
  onSelectFolder,
  onSelectSharedScope,
  onSelectCompanyKb,
  onOpenDocBatch,
  onSelectTrash,
  onNewSubfolder,
  onShareFolder,
  onRenameFolder,
  onMoveFolder,
  onDeleteFolder,
}) {
  const topFolders = ((rootNode && rootNode.children) || []).filter((c) => c.is_folder);
  const pending = Boolean(loading && !rootNode);
  const totalFiles = pending ? null : (rootNode && rootNode.fileCount) || 0;

  const usedBytes = Math.max(0, Number(quota?.used_bytes || 0));
  const quotaMb = Math.max(1, Number(quota?.quota_mb || 2048));
  const quotaBytes = quotaMb * 1024 * 1024;
  const pct = Math.min(100, Math.max(0, (usedBytes / quotaBytes) * 100));
  const quotaTone = pct >= 92 ? 'danger' : pct >= 80 ? 'warn' : 'brand';
  const quotaLabel = quotaMb >= 1024 ? `${(quotaMb / 1024).toFixed(quotaMb % 1024 === 0 ? 0 : 1)} GB` : `${quotaMb} MB`;

  return (
    <aside className="q-lib-nav" aria-label="资料库文件夹树" data-testid="library-folder-tree">
      <div className="q-lib-nav-head">
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <Icon name="book" size={15} />
          <span>我的资料</span>
        </span>
        {!readOnly && onNewSubfolder ? (
          <IconButton
            size="sm"
            icon="plus"
            label="在根目录新建文件夹"
            data-testid="tree-new-folder-btn"
            onClick={() => onNewSubfolder('')}
          />
        ) : null}
      </div>

      <div className="q-lib-tree-list">
        <div
          className={`q-lib-tree-row${viewMode === 'files' && !trashActive && selectedPath === '' ? ' is-active' : ''}`}
          data-testid="folder-tree-root"
        >
          <span style={{ width: 20, flexShrink: 0 }} />
          <button
            type="button"
            className="q-lib-tree-label"
            onClick={() => onSelectFolder('')}
          >
            <Icon name="layers" size={15} />
            <span className="q-lib-tree-name">全部资料</span>
          </button>
          <CountOrPending value={totalFiles || 0} pending={pending} />
        </div>

        <FolderTreeBranch
          nodes={topFolders}
          depth={0}
          readOnly={readOnly}
          selectedPath={viewMode === 'files' ? selectedPath : '__inactive__'}
          trashActive={trashActive || viewMode !== 'files'}
          expandedSet={expandedSet}
          onToggleExpand={onToggleExpand}
          onSelectFolder={onSelectFolder}
          onNewSubfolder={onNewSubfolder}
          onShareFolder={onShareFolder}
          onRenameFolder={onRenameFolder}
          onMoveFolder={onMoveFolder}
          onDeleteFolder={onDeleteFolder}
        />

        {onSelectSharedScope ? (
          <div style={{ marginTop: 14, paddingTop: 10, borderTop: '1px solid var(--q-line)' }} data-testid="library-shared-nav">
            <div
              style={{
                fontSize: 11.5,
                fontWeight: 600,
                color: 'var(--q-text-3)',
                padding: '2px 10px 6px',
                letterSpacing: '0.02em',
              }}
            >
              共享协同
            </div>
            <div
              className={`q-lib-tree-row${viewMode === 'shared-owned' ? ' is-active' : ''}`}
              data-testid="folder-tree-shared-owned"
            >
              <span style={{ width: 20, flexShrink: 0 }} />
              <button
                type="button"
                className="q-lib-tree-label"
                onClick={() => onSelectSharedScope('shared-owned')}
              >
                <Icon name="users" size={15} />
                <span className="q-lib-tree-name">我共享的</span>
              </button>
              <span className="q-lib-tree-count">{sharedOwnedCount}</span>
            </div>
            <div
              className={`q-lib-tree-row${viewMode === 'shared-received' ? ' is-active' : ''}`}
              data-testid="folder-tree-shared-received"
            >
              <span style={{ width: 20, flexShrink: 0 }} />
              <button
                type="button"
                className="q-lib-tree-label"
                onClick={() => onSelectSharedScope('shared-received')}
              >
                <Icon name="folder" size={15} />
                <span className="q-lib-tree-name">与我共享</span>
              </button>
              <span className="q-lib-tree-count">{sharedReceivedCount}</span>
            </div>
          </div>
        ) : null}

        {onSelectCompanyKb ? (
          <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--q-line)' }} data-testid="library-company-kb-nav">
            <div
              style={{
                fontSize: 11.5,
                fontWeight: 600,
                color: 'var(--q-text-3)',
                padding: '2px 10px 6px',
                letterSpacing: '0.02em',
              }}
            >
              公司知识库
            </div>
            <div
              className={`q-lib-tree-row${viewMode === 'company-kb' ? ' is-active' : ''}`}
              data-testid="folder-tree-company-kb"
            >
              <span style={{ width: 20, flexShrink: 0 }} />
              <button
                type="button"
                className="q-lib-tree-label"
                onClick={() => onSelectCompanyKb()}
              >
                <Icon name="book" size={15} />
                <span className="q-lib-tree-name">知识底座与专属 Token</span>
              </button>
              <span className="q-lib-tree-count">{companyKbCount}</span>
            </div>
          </div>
        ) : null}
        {!readOnly && onOpenDocBatch ? (
          <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--q-line)' }} data-testid="library-utilities-nav">
            <div
              style={{
                fontSize: 11.5,
                fontWeight: 600,
                color: 'var(--q-text-3)',
                padding: '2px 10px 6px',
                letterSpacing: '0.02em',
              }}
            >
              实用工具
            </div>
            <div className="q-lib-tree-row">
              <span style={{ width: 20, flexShrink: 0 }} />
              <button
                type="button"
                className="q-lib-tree-label"
                data-testid="folder-tree-doc-batch-btn"
                title="纯离线 Word/PDF/OFD/压缩包批量处理（清洗、合册、水印、抽表、解压）"
                onClick={() => onOpenDocBatch()}
              >
                <Icon name="layers" size={15} />
                <span className="q-lib-tree-name">文档批处理</span>
              </button>
            </div>
          </div>
        ) : null}
      </div>

      <div className="q-lib-bottom-dock">
        <button
          type="button"
          className={`q-lib-trash-btn${trashActive ? ' is-active' : ''}`}
          data-testid="folder-tree-trash-btn"
          onClick={() => (onSelectTrash ? onSelectTrash() : undefined)}
        >
          <Icon name="trash" size={15} />
          <span className="q-lib-tree-name">{trashNavLabel}</span>
          <span className="q-lib-tree-count">{trashCount}</span>
        </button>

        <div className="q-lib-quota-card" data-testid="library-quota-bar">
          <div className="q-lib-quota-head">
            <span>个人存储空间</span>
            <span className="q-lib-quota-nums">
              {formatBytes(usedBytes)} / {quotaLabel}
            </span>
          </div>
          <div className="q-lib-quota-track" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
            <div
              className="q-lib-quota-fill"
              data-tone={quotaTone}
              style={{ width: `${usedBytes > 0 ? Math.max(2, pct) : 0}%` }}
            />
          </div>
        </div>

        <div className="q-lib-nav-foot">
          {trashFootNote}
        </div>
      </div>
    </aside>
  );
}
