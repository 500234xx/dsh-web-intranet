import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  DropdownMenu,
  Field,
  Icon,
  Input,
  Modal,
  QinghengRoot,
  SearchInput,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { DocumentPage } from './doc/DocumentPage.jsx';
import {
  libraryFetch,
  normalizeRenamedTitle,
  openFileInWorkbench,
} from './libraryStyles.js';
import { DocTable } from './list/DocTable.jsx';
import { FolderTreeNav } from './nav/FolderTreeNav.jsx';
import { SearchResults } from './search/SearchResults.jsx';

const CREATE_DOC_SPECS = {
  md: { modalTitle: '新建 Markdown 笔记', defaultName: '未命名笔记', ext: '.md' },
  xlsx: { modalTitle: '新建 Excel 空白表格', defaultName: '未命名数据表', ext: '.xlsx' },
  docx: { modalTitle: '新建 Word 空白文档', defaultName: '未命名文档', ext: '.docx' },
  csv: { modalTitle: '新建 CSV 数据表', defaultName: '未命名统计表', ext: '.csv' },
  txt: { modalTitle: '新建纯文本笔记', defaultName: '未命名文本', ext: '.txt' },
};

function findFolderNode(node, targetRelPath) {
  if (!node) return null;
  if (node.relPath === targetRelPath) return node;
  for (const child of node.children || []) {
    if (child.is_folder) {
      const found = findFolderNode(child, targetRelPath);
      if (found) return found;
    }
  }
  return null;
}

function ancestorPathsOf(relPath) {
  const parts = String(relPath || '')
    .split('/')
    .filter(Boolean);
  const out = [];
  for (let i = 1; i <= parts.length; i += 1) {
    out.push(parts.slice(0, i).join('/'));
  }
  return out;
}

function LibraryPageInner({ layout, sidebarRight, sessions, uiWorkspace }) {
  const confirm = useConfirm();
  const toast = useToast();

  const workbenchCtx = useMemo(
    () => ({ layout, sidebarRight, sessions, uiWorkspace }),
    [layout, sidebarRight, sessions, uiWorkspace],
  );

  const [treeRoot, setTreeRoot] = useState(null);
  const [allFolders, setAllFolders] = useState([]);
  const [selectedFolder, setSelectedFolder] = useState('');
  const [expandedFolders, setExpandedFolders] = useState(() => new Set());
  const [openFilePath, setOpenFilePath] = useState('');

  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState(null);
  const [tidying, setTidying] = useState(false);
  const [draggingOver, setDraggingOver] = useState(false);

  const [searchQ, setSearchQ] = useState('');
  const [searchHits, setSearchHits] = useState(null);

  const [mkdirModal, setMkdirModal] = useState(null); // { parentPath }
  const [mkdirName, setMkdirName] = useState('');
  const [mkdirBusy, setMkdirBusy] = useState(false);

  const [createDocModal, setCreateDocModal] = useState(null); // { kind }
  const [createDocTitle, setCreateDocTitle] = useState('');
  const [createDocBusy, setCreateDocBusy] = useState(false);

  const [renameTarget, setRenameTarget] = useState(null);
  const [renameTitle, setRenameTitle] = useState('');
  const [renameBusy, setRenameBusy] = useState(false);

  const [moveTarget, setMoveTarget] = useState(null);
  const [moveDestDir, setMoveDestDir] = useState('');
  const [moveBusy, setMoveBusy] = useState(false);

  const uploadInputRef = useRef(null);
  const dragDepthRef = useRef(0);
  const treeSeqRef = useRef(0);
  const searchSeqRef = useRef(0);
  const searchTimerRef = useRef(null);

  const loadTree = useCallback(async (silent = false) => {
    const seq = ++treeSeqRef.current;
    if (!silent) setLoading(true);
    setLoadErr(null);
    try {
      const data = await libraryFetch('tree');
      if (seq !== treeSeqRef.current) return null;
      setTreeRoot(data.root || null);
      setAllFolders(Array.isArray(data.folders) ? data.folders : []);
      return data;
    } catch (err) {
      if (seq !== treeSeqRef.current) return null;
      setLoadErr(err.message || '加载个人资料库目录失败');
      return null;
    } finally {
      if (!silent && seq === treeSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadTree(false);
  }, [loadTree]);

  useEffect(() => {
    return () => {
      if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    };
  }, []);

  const ensureExpandedTo = useCallback((folderRel) => {
    if (!folderRel) return;
    const ancestors = ancestorPathsOf(folderRel);
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      for (const a of ancestors) next.add(a);
      return next;
    });
  }, []);

  // 若选中的文件夹已被删除或移动，自动回退至根目录
  useEffect(() => {
    if (!treeRoot || !selectedFolder) return;
    if (!findFolderNode(treeRoot, selectedFolder)) {
      setSelectedFolder('');
    }
  }, [treeRoot, selectedFolder]);

  const activeFolderNode = useMemo(() => {
    if (!treeRoot) return null;
    return findFolderNode(treeRoot, selectedFolder) || treeRoot;
  }, [treeRoot, selectedFolder]);

  const currentItems = useMemo(
    () => (activeFolderNode && Array.isArray(activeFolderNode.children) ? activeFolderNode.children : []),
    [activeFolderNode],
  );

  const breadcrumbs = useMemo(() => {
    if (!selectedFolder) return [];
    const parts = selectedFolder.split('/').filter(Boolean);
    return parts.map((seg, idx) => ({
      name: seg,
      relPath: parts.slice(0, idx + 1).join('/'),
    }));
  }, [selectedFolder]);

  const handleToggleExpand = useCallback((folderRel, forceOpen) => {
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      const shouldOpen = typeof forceOpen === 'boolean' ? forceOpen : !next.has(folderRel);
      if (shouldOpen) next.add(folderRel);
      else next.delete(folderRel);
      return next;
    });
  }, []);

  const handleSelectFolder = useCallback(
    (folderRel) => {
      setOpenFilePath('');
      setSearchQ('');
      setSearchHits(null);
      setSelectedFolder(folderRel);
      if (folderRel) ensureExpandedTo(folderRel);
    },
    [ensureExpandedTo],
  );

  const executeSearch = useCallback(
    async (rawQuery) => {
      const q = String(rawQuery || '').trim();
      const seq = ++searchSeqRef.current;
      if (!q) {
        setSearchHits(null);
        return;
      }
      try {
        const res = await libraryFetch(`search?q=${encodeURIComponent(q)}&limit=30`);
        if (seq !== searchSeqRef.current) return;
        setSearchHits(Array.isArray(res.items) ? res.items : []);
      } catch (err) {
        if (seq !== searchSeqRef.current) return;
        if (toast) toast(err.message || '检索失败', 'danger');
      }
    },
    [toast],
  );

  const handleSearchChange = (val) => {
    setSearchQ(val);
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    const trimmed = val.trim();
    if (!trimmed) {
      searchSeqRef.current += 1;
      setSearchHits(null);
      return;
    }
    searchTimerRef.current = setTimeout(() => {
      void executeSearch(trimmed);
    }, 220);
  };

  const handleRunSearch = async (e) => {
    if (e) e.preventDefault();
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    await executeSearch(searchQ);
  };

  const handleClearSearch = () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    searchSeqRef.current += 1;
    setSearchQ('');
    setSearchHits(null);
  };

  const handleOpenRow = (row) => {
    if (!row) return;
    if (row.is_folder) {
      handleSelectFolder(row.relPath);
      return;
    }
    setOpenFilePath(row.relPath);
  };

  const handleOpenWorkbench = useCallback(
    async (fileRow) => {
      const rel = fileRow && (fileRow.relPath || fileRow.rel_path || fileRow.id);
      if (!rel) return;
      const ok = await openFileInWorkbench(workbenchCtx, rel);
      if (!ok && toast) {
        toast('已切换回工作台对话视图，可在右侧文件栏打开查看');
      }
    },
    [workbenchCtx, toast],
  );

  const handleCiteFile = useCallback(
    (fileRow) => {
      if (!fileRow) return;
      const rel = fileRow.relPath || fileRow.rel_path || fileRow.id;
      const displayName = fileRow.title || (rel && rel.split('/').pop()) || '引用文档';
      if (layout && typeof layout.closePanel === 'function') {
        layout.closePanel();
      } else if (layout && typeof layout.selectPanel === 'function') {
        layout.selectPanel(null);
      }
      if (typeof window !== 'undefined' && typeof window.__dshInsertLibraryCitation === 'function') {
        window.__dshInsertLibraryCitation({
          id: rel,
          relPath: rel,
          title: displayName,
          ext: fileRow.ext || '',
        });
      }
      if (toast) toast(`已将《${displayName}》挂载至当前对话引用条带`);
    },
    [layout, toast],
  );

  const handleDraftWithFile = useCallback(
    (fileRow) => {
      if (!fileRow) return;
      const rel = fileRow.relPath || fileRow.rel_path || fileRow.id;
      const displayName = fileRow.title || (rel && rel.split('/').pop()) || '参考文档';
      const ext = String(fileRow.ext || '').toLowerCase();
      const presetId =
        ext === '.docx'
          ? 'doc-writer'
          : ext === '.pptx'
            ? 'ppt-expert'
            : ext === '.xlsx' || ext === '.xls' || ext === '.csv'
              ? 'data-analyst'
              : 'standard';
      if (layout && typeof layout.closePanel === 'function') {
        layout.closePanel();
      }
      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent('dsh:draft-with-doc', {
            detail: {
              presetId,
              doc: {
                id: rel,
                relPath: rel,
                title: displayName,
                ext: fileRow.ext || '',
              },
            },
          }),
        );
      }
      if (toast) toast(`已带入《${displayName}》，可直接输入加工要求`);
    },
    [layout, toast],
  );

  const openMkdirModal = (parentPath = selectedFolder) => {
    setMkdirName('');
    setMkdirModal({ parentPath: parentPath || '' });
  };

  const handleConfirmMkdir = async (e) => {
    if (e) e.preventDefault();
    if (!mkdirModal || !mkdirName.trim()) return;
    setMkdirBusy(true);
    try {
      const res = await libraryFetch('mkdir', {
        method: 'POST',
        body: { parentPath: mkdirModal.parentPath, name: mkdirName.trim() },
      });
      setMkdirModal(null);
      await loadTree(true);
      if (res && res.relPath) {
        ensureExpandedTo(res.relPath);
        setSelectedFolder(res.relPath);
        setOpenFilePath('');
      }
      if (toast) toast(`已新建文件夹「${res.name}」`);
    } catch (err) {
      if (toast) toast(err.message || '新建文件夹失败', 'danger');
    } finally {
      setMkdirBusy(false);
    }
  };

  const openCreateDocModal = (kind = 'md') => {
    const spec = CREATE_DOC_SPECS[kind] || CREATE_DOC_SPECS.md;
    setCreateDocTitle(spec.defaultName);
    setCreateDocModal({ kind });
  };

  const handleConfirmCreateDoc = async (e) => {
    if (e) e.preventDefault();
    if (!createDocModal || !createDocTitle.trim()) return;
    const spec = CREATE_DOC_SPECS[createDocModal.kind] || CREATE_DOC_SPECS.md;
    setCreateDocBusy(true);
    try {
      const res = await libraryFetch('create-doc', {
        method: 'POST',
        body: {
          parentPath: selectedFolder,
          title: createDocTitle.trim(),
          ext: spec.ext,
        },
      });
      setCreateDocModal(null);
      await loadTree(true);
      if (res && res.file && res.file.relPath) {
        if (res.file.parentPath) {
          ensureExpandedTo(res.file.parentPath);
          setSelectedFolder(res.file.parentPath);
        }
        setOpenFilePath(res.file.relPath);
        if (toast) toast(`已新建「${res.file.title}」（位于 ${res.file.parentPath}）`);
      }
    } catch (err) {
      if (toast) toast(err.message || '新建文档失败', 'danger');
    } finally {
      setCreateDocBusy(false);
    }
  };

  const handleUploadFiles = useCallback(
    async (fileList) => {
      const arr = Array.from(fileList || []);
      if (!arr.length) return;
      let lastFile = null;
      for (const f of arr) {
        try {
          const buf = await f.arrayBuffer();
          const qs = new URLSearchParams({
            parentPath: selectedFolder || '',
            filename: f.name,
          });
          const res = await libraryFetch(`upload?${qs.toString()}`, {
            method: 'POST',
            headers: { 'content-type': f.type || 'application/octet-stream' },
            body: buf,
          });
          if (res && res.file) {
            lastFile = res.file;
          }
        } catch (err) {
          if (toast) toast(err.message || `上传 ${f.name} 失败`, 'danger');
        }
      }
      await loadTree(true);
      if (lastFile) {
        if (lastFile.parentPath) {
          ensureExpandedTo(lastFile.parentPath);
          if (!selectedFolder) setSelectedFolder(lastFile.parentPath);
        }
        if (toast) {
          toast(
            arr.length === 1
              ? `已上传至「${lastFile.parentPath}」：${lastFile.title}`
              : `已上传 ${arr.length} 个文件至「${lastFile.parentPath}」`,
          );
        }
        if (arr.length === 1) {
          setOpenFilePath(lastFile.relPath);
        }
      }
    },
    [selectedFolder, loadTree, ensureExpandedTo, toast],
  );

  const handleUploadInput = async (e) => {
    const files = Array.from((e.target && e.target.files) || []);
    e.target.value = '';
    await handleUploadFiles(files);
  };

  const handleTidyNow = async () => {
    setTidying(true);
    try {
      const res = await libraryFetch('tidy', { method: 'POST', body: {} });
      await loadTree(true);
      const movedCount = Number(res.movedCount || 0);
      const cleanedCount = Number(res.cleanedTempCount || 0);
      const syncedAtt = Number(res.syncedAttachments || 0);
      if (movedCount === 0 && cleanedCount === 0 && syncedAtt === 0) {
        if (toast) toast('当前资料库目录整洁，无散落文件或临时残留需整理');
      } else if (toast) {
        toast(
          `整理完成：归整散落文件 ${movedCount} 项，同步附件 ${syncedAtt} 项，清理临时残留 ${cleanedCount} 项`,
        );
      }
    } catch (err) {
      if (toast) toast(err.message || '整理资料库失败', 'danger');
    } finally {
      setTidying(false);
    }
  };

  const openRenameModal = (item) => {
    if (!item) return;
    setRenameTitle(item.title || item.name || '');
    setRenameTarget(item);
  };

  const handleConfirmRename = async (e) => {
    if (e) e.preventDefault();
    if (!renameTarget || !renameTitle.trim()) return;
    const nextName = normalizeRenamedTitle(
      renameTitle,
      renameTarget.title,
      Boolean(renameTarget.is_folder),
    );
    if (!nextName || nextName === renameTarget.title) {
      setRenameTarget(null);
      return;
    }
    setRenameBusy(true);
    try {
      const res = await libraryFetch('move', {
        method: 'POST',
        body: { fromPath: renameTarget.relPath, newName: nextName },
      });
      setRenameTarget(null);
      await loadTree(true);
      if (openFilePath === renameTarget.relPath && res.relPath) {
        setOpenFilePath(res.relPath);
      }
      if (selectedFolder === renameTarget.relPath && res.relPath) {
        setSelectedFolder(res.relPath);
        ensureExpandedTo(res.relPath);
      }
      if (toast) toast(`已重命名为「${res.name || nextName}」`);
    } catch (err) {
      if (toast) toast(err.message || '重命名失败', 'danger');
    } finally {
      setRenameBusy(false);
    }
  };

  const openMoveModal = (item) => {
    if (!item) return;
    setMoveDestDir(item.parentPath || '');
    setMoveTarget(item);
  };

  const validMoveDestinations = useMemo(() => {
    const opts = [{ relPath: '', label: '根目录（全部资料）', depth: 0 }];
    for (const f of allFolders) {
      if (moveTarget && moveTarget.is_folder) {
        if (f.relPath === moveTarget.relPath || f.relPath.startsWith(`${moveTarget.relPath}/`)) {
          continue;
        }
      }
      opts.push({
        relPath: f.relPath,
        label: f.relPath,
        depth: f.depth || 1,
      });
    }
    return opts;
  }, [allFolders, moveTarget]);

  const handleConfirmMove = async (e) => {
    if (e) e.preventDefault();
    if (!moveTarget) return;
    setMoveBusy(true);
    try {
      const res = await libraryFetch('move', {
        method: 'POST',
        body: { fromPath: moveTarget.relPath, toDir: moveDestDir },
      });
      setMoveTarget(null);
      await loadTree(true);
      if (openFilePath === moveTarget.relPath && res.relPath) {
        setOpenFilePath(res.relPath);
      }
      if (moveDestDir) ensureExpandedTo(moveDestDir);
      if (toast) {
        toast(`已移动至「${moveDestDir || '根目录'}」`);
      }
    } catch (err) {
      if (toast) toast(err.message || '移动位置失败', 'danger');
    } finally {
      setMoveBusy(false);
    }
  };

  const handleDeleteItem = async (item) => {
    if (!item) return;
    const ok = confirm
      ? await confirm({
          title: `删除「${item.title}」？`,
          body: item.is_folder
            ? '删除文件夹将同时移除其中包含的全部子文件夹和文档，且不可恢复。'
            : '删除后该文件将从个人资料库与工作空间中移除，且不可恢复。',
          confirmText: '确认删除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认删除「${item.title}」？`);
    if (!ok) return;

    try {
      await libraryFetch('delete', {
        method: 'POST',
        body: { path: item.relPath },
      });
      if (openFilePath === item.relPath || openFilePath.startsWith(`${item.relPath}/`)) {
        setOpenFilePath('');
      }
      await loadTree(true);
      if (toast) toast(`已删除「${item.title}」`);
    } catch (err) {
      if (toast) toast(err.message || '删除失败', 'danger');
    }
  };

  const onDragEnter = (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes('Files')) return;
    e.preventDefault();
    dragDepthRef.current += 1;
    setDraggingOver(true);
  };

  const onDragOver = (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes('Files')) return;
    e.preventDefault();
  };

  const onDragLeave = (e) => {
    if (!e.dataTransfer) return;
    e.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) setDraggingOver(false);
  };

  const onDrop = async (e) => {
    e.preventDefault();
    dragDepthRef.current = 0;
    setDraggingOver(false);
    const files = e.dataTransfer && e.dataTransfer.files;
    if (files && files.length > 0) {
      await handleUploadFiles(files);
    }
  };

  const effectiveUploadFolderLabel = selectedFolder || '个人上传与笔记';
  const createSpec = createDocModal
    ? CREATE_DOC_SPECS[createDocModal.kind] || CREATE_DOC_SPECS.md
    : null;

  return (
    <div className="q-lib-shell" data-testid="dsh-library-page">
      <FolderTreeNav
        rootNode={treeRoot}
        selectedPath={selectedFolder}
        expandedSet={expandedFolders}
        onToggleExpand={handleToggleExpand}
        onSelectFolder={handleSelectFolder}
        onNewSubfolder={(parentRel) => openMkdirModal(parentRel)}
      />

      <input
        ref={uploadInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadInput}
      />

      <section
        className="q-lib-main"
        onDragEnter={onDragEnter}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
      >
        {draggingOver ? (
          <div className="q-lib-drop-overlay" data-testid="library-drop-overlay">
            <Icon name="upload" size={18} />
            <span>{`松开鼠标即可上传文件至「${effectiveUploadFolderLabel}」`}</span>
          </div>
        ) : null}

        {openFilePath ? (
          <DocumentPage
            relPath={openFilePath}
            onBack={() => setOpenFilePath('')}
            onOpenWorkbench={handleOpenWorkbench}
            onCiteFile={handleCiteFile}
            onDraftWithFile={handleDraftWithFile}
            onMoveItem={openMoveModal}
            onRenameItem={openRenameModal}
            onDeleteItem={handleDeleteItem}
            onSaved={() => void loadTree(true)}
          />
        ) : (
          <>
            <header className="q-lib-topbar">
              <nav className="q-lib-crumbs" aria-label="当前目录路径" data-testid="library-breadcrumbs">
                <button
                  type="button"
                  className={`q-lib-crumb-btn${selectedFolder === '' ? ' is-current' : ''}`}
                  onClick={() => handleSelectFolder('')}
                >
                  全部资料
                </button>
                {breadcrumbs.map((crumb, idx) => {
                  const isLast = idx === breadcrumbs.length - 1;
                  return (
                    <React.Fragment key={crumb.relPath}>
                      <span className="q-sep">/</span>
                      <button
                        type="button"
                        className={`q-lib-crumb-btn${isLast ? ' is-current' : ''}`}
                        onClick={() => handleSelectFolder(crumb.relPath)}
                      >
                        {crumb.name}
                      </button>
                    </React.Fragment>
                  );
                })}
              </nav>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <form onSubmit={handleRunSearch} style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <SearchInput
                    value={searchQ}
                    onChange={handleSearchChange}
                    placeholder="搜索文件名或全文内容…"
                    style={{ width: 220 }}
                    data-testid="library-search-input"
                  />
                </form>

                <Button
                  size="sm"
                  variant="secondary"
                  icon="plus"
                  data-testid="lib-mkdir-btn"
                  onClick={() => openMkdirModal(selectedFolder)}
                >
                  新建文件夹
                </Button>

                <DropdownMenu
                  label="新建文档类型"
                  testId="lib-create-doc-menu"
                  trigger={
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="fileText"
                      data-testid="lib-create-doc-btn"
                    >
                      新建文档
                    </Button>
                  }
                  items={[
                    {
                      key: 'md',
                      icon: 'fileText',
                      label: 'Markdown 笔记 (.md)',
                      onClick: () => openCreateDocModal('md'),
                    },
                    {
                      key: 'xlsx',
                      icon: 'table',
                      label: 'Excel 表格 (.xlsx)',
                      onClick: () => openCreateDocModal('xlsx'),
                    },
                    {
                      key: 'docx',
                      icon: 'file',
                      label: 'Word 文档 (.docx)',
                      onClick: () => openCreateDocModal('docx'),
                    },
                    {
                      key: 'csv',
                      icon: 'table',
                      label: 'CSV 数据表 (.csv)',
                      onClick: () => openCreateDocModal('csv'),
                    },
                    {
                      key: 'txt',
                      icon: 'fileText',
                      label: '纯文本 (.txt)',
                      onClick: () => openCreateDocModal('txt'),
                    },
                  ]}
                />

                <Button
                  size="sm"
                  variant="primary"
                  icon="upload"
                  data-testid="lib-upload-btn"
                  onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                >
                  上传文件
                </Button>

                <Button
                  size="sm"
                  variant="ghost"
                  icon="refresh"
                  busy={tidying}
                  data-testid="lib-tidy-btn"
                  title="自动清理根目录临时锁文件，并将散落裸文件归整至对应数字员工或待整理文件夹"
                  onClick={handleTidyNow}
                >
                  一键整理
                </Button>
              </div>
            </header>

            <div className="q-lib-content">
              {searchHits !== null ? (
                <SearchResults
                  query={searchQ}
                  hits={searchHits}
                  onOpenRelPath={(rel) => setOpenFilePath(rel)}
                  onOpenWorkbench={handleOpenWorkbench}
                  onCiteHit={handleCiteFile}
                  onClear={handleClearSearch}
                />
              ) : (
                <DocTable
                  items={currentItems}
                  loading={loading}
                  error={loadErr}
                  onRetry={() => void loadTree(false)}
                  onOpenRow={handleOpenRow}
                  onOpenWorkbench={handleOpenWorkbench}
                  onCiteFile={handleCiteFile}
                  onDraftWithFile={handleDraftWithFile}
                  onNewSubfolder={(parentRel) => openMkdirModal(parentRel)}
                  onMoveItem={openMoveModal}
                  onRenameItem={openRenameModal}
                  onDeleteItem={handleDeleteItem}
                  emptyAction={
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                      <Button
                        variant="primary"
                        icon="upload"
                        onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                      >
                        上传本地文件
                      </Button>
                      <Button
                        variant="secondary"
                        icon="plus"
                        onClick={() => openCreateDocModal('md')}
                      >
                        新建 Markdown 笔记
                      </Button>
                      <Button
                        variant="secondary"
                        icon="folder"
                        onClick={() => openMkdirModal(selectedFolder)}
                      >
                        新建子文件夹
                      </Button>
                    </div>
                  }
                />
              )}
            </div>
          </>
        )}
      </section>

      <Modal
        open={Boolean(mkdirModal)}
        size="s"
        title="新建文件夹"
        onClose={() => setMkdirModal(null)}
        testId="library-mkdir-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setMkdirModal(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={mkdirBusy}
              onClick={handleConfirmMkdir}
              data-testid="library-mkdir-confirm"
            >
              确认新建
            </Button>
          </>
        }
      >
        <form onSubmit={handleConfirmMkdir}>
          <Field
            label="文件夹名称"
            required
            hint={`所在上级位置：${(mkdirModal && mkdirModal.parentPath) || '根目录'}（支持输入「父目录/子目录」一次创建多级）`}
          >
            <Input
              autoFocus
              value={mkdirName}
              onChange={(e) => setMkdirName(e.target.value)}
              placeholder="例如：年度重点专项汇报"
              data-testid="library-mkdir-input"
            />
          </Field>
        </form>
      </Modal>

      <Modal
        open={Boolean(createDocModal)}
        size="s"
        title={createSpec ? createSpec.modalTitle : '新建文档'}
        onClose={() => setCreateDocModal(null)}
        testId="library-create-doc-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateDocModal(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={createDocBusy}
              onClick={handleConfirmCreateDoc}
              data-testid="library-create-doc-confirm"
            >
              创建并打开
            </Button>
          </>
        }
      >
        <form onSubmit={handleConfirmCreateDoc}>
          <Field
            label="文档名称"
            required
            hint={`将保存至「${effectiveUploadFolderLabel}」文件夹`}
          >
            <Input
              autoFocus
              value={createDocTitle}
              onChange={(e) => setCreateDocTitle(e.target.value)}
              placeholder="请输入文档名称"
              data-testid="library-create-doc-input"
            />
          </Field>
        </form>
      </Modal>

      <Modal
        open={Boolean(renameTarget)}
        size="s"
        title={renameTarget && renameTarget.is_folder ? '重命名文件夹' : '重命名文件'}
        onClose={() => setRenameTarget(null)}
        testId="library-rename-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRenameTarget(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={renameBusy}
              onClick={handleConfirmRename}
              data-testid="library-rename-confirm"
            >
              保存名称
            </Button>
          </>
        }
      >
        <form onSubmit={handleConfirmRename}>
          <Field
            label="新名称"
            required
            hint={renameTarget && !renameTarget.is_folder ? '若省略后缀名，将自动保留原文件扩展名' : undefined}
          >
            <Input
              autoFocus
              value={renameTitle}
              onChange={(e) => setRenameTitle(e.target.value)}
              data-testid="library-rename-input"
            />
          </Field>
        </form>
      </Modal>

      <Modal
        open={Boolean(moveTarget)}
        size="s"
        title={moveTarget ? `移动「${moveTarget.title}」` : '移动位置'}
        onClose={() => setMoveTarget(null)}
        testId="library-move-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setMoveTarget(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={moveBusy}
              onClick={handleConfirmMove}
              data-testid="library-move-confirm"
            >
              移动到此处
            </Button>
          </>
        }
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 320, overflowY: 'auto' }}>
          {validMoveDestinations.map((opt) => {
            const active = moveDestDir === opt.relPath;
            return (
              <button
                key={opt.relPath || '__root__'}
                type="button"
                onClick={() => setMoveDestDir(opt.relPath)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 10px',
                  paddingLeft: 10 + opt.depth * 12,
                  borderRadius: 'var(--q-r-md)',
                  border: active ? '1px solid var(--q-brand)' : '1px solid var(--q-line)',
                  background: active ? 'var(--q-brand-subtle)' : 'var(--q-surface-1)',
                  color: active ? 'var(--q-brand-text)' : 'var(--q-text-1)',
                  fontFamily: 'var(--q-font-sans)',
                  fontSize: 13.5,
                  fontWeight: active ? 600 : 500,
                  textAlign: 'left',
                  cursor: 'pointer',
                }}
              >
                <Icon name={opt.relPath ? 'folder' : 'layers'} size={15} />
                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {opt.label}
                </span>
              </button>
            );
          })}
        </div>
      </Modal>
    </div>
  );
}

export function LibraryPage(props) {
  return (
    <QinghengRoot style={{ height: '100%' }}>
      <LibraryPageInner {...props} />
    </QinghengRoot>
  );
}
