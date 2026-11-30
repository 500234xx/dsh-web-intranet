import React from 'react';
import { Icon, IconButton } from '@dsh-web/ui';

function FolderTreeBranch({
  nodes = [],
  depth = 0,
  selectedPath = '',
  expandedSet,
  onToggleExpand,
  onSelectFolder,
  onNewSubfolder,
}) {
  if (!nodes.length) return null;

  return nodes.map((node) => {
    if (!node.is_folder) return null;
    const subFolders = (node.children || []).filter((c) => c.is_folder);
    const hasSubFolders = subFolders.length > 0;
    const isExpanded = expandedSet.has(node.relPath);
    const isActive = selectedPath === node.relPath;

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

          <span className="q-lib-tree-count">{node.fileCount || 0}</span>

          <button
            type="button"
            className="q-lib-tree-add"
            title={`在「${node.name}」下新建子文件夹`}
            aria-label={`在 ${node.name} 下新建子文件夹`}
            onClick={(e) => {
              e.stopPropagation();
              onNewSubfolder(node.relPath);
            }}
          >
            <Icon name="plus" size={13} />
          </button>
        </div>

        {hasSubFolders && isExpanded ? (
          <FolderTreeBranch
            nodes={subFolders}
            depth={depth + 1}
            selectedPath={selectedPath}
            expandedSet={expandedSet}
            onToggleExpand={onToggleExpand}
            onSelectFolder={onSelectFolder}
            onNewSubfolder={onNewSubfolder}
          />
        ) : null}
      </React.Fragment>
    );
  });
}

export function FolderTreeNav({
  rootNode,
  selectedPath = '',
  expandedSet,
  onToggleExpand,
  onSelectFolder,
  onNewSubfolder,
}) {
  const topFolders = ((rootNode && rootNode.children) || []).filter((c) => c.is_folder);
  const totalFiles = (rootNode && rootNode.fileCount) || 0;

  return (
    <aside className="q-lib-nav" aria-label="资料库文件夹树" data-testid="library-folder-tree">
      <div className="q-lib-nav-head">
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <Icon name="book" size={15} />
          <span>个人资料库</span>
        </span>
        <IconButton
          size="sm"
          icon="plus"
          label="在根目录新建文件夹"
          data-testid="tree-new-folder-btn"
          onClick={() => onNewSubfolder('')}
        />
      </div>

      <div className="q-lib-tree-list">
        <div
          className={`q-lib-tree-row${selectedPath === '' ? ' is-active' : ''}`}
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
          <span className="q-lib-tree-count">{totalFiles}</span>
        </div>

        <FolderTreeBranch
          nodes={topFolders}
          depth={0}
          selectedPath={selectedPath}
          expandedSet={expandedSet}
          onToggleExpand={onToggleExpand}
          onSelectFolder={onSelectFolder}
          onNewSubfolder={onNewSubfolder}
        />
      </div>

      <div className="q-lib-nav-foot">
        对话生成的正式成果自动归入对应数字员工文件夹；本地上传与新建笔记默认归入「个人上传与笔记」。
      </div>
    </aside>
  );
}
