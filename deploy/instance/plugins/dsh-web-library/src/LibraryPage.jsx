import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  DataTable,
  DocumentSurface,
  Drawer,
  DropdownMenu,
  Field,
  Icon,
  InlineNotice,
  Input,
  Modal,
  QinghengRoot,
  SearchInput,
  Tag,
  fillComposerInput,
  fmtTime,
  getInspectContext,
  instanceApiUrl,
  mutateSwrCache,
  peekSwrCache,
  platformFetch,
  swrFetch,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import {
  extBadgeText,
  formatBytes,
  libraryDownloadUrl,
  libraryFetch,
  normalizeRenamedTitle,
} from './libraryStyles.js';
import { trashMoveLabel, trashNavLabel } from './libraryCopy.js';
import { DocTable } from './list/DocTable.jsx';
import { FolderTreeNav } from './nav/FolderTreeNav.jsx';
import { SearchResults } from './search/SearchResults.jsx';
import { ShareDialog } from './share/ShareDialog.jsx';
import { SharedPanel } from './share/SharedPanel.jsx';
import { CompanyKbPanel } from './kb/CompanyKbPanel.jsx';
import { isArchiveFileRow } from './toolbox/DocToolboxModal.jsx';
import {
  extractDropUploadBatch,
  extractPickerUploadBatch,
  uploadFolderBatchToLibrary,
} from './folderUpload.js';

const SWR_TREE_KEY = 'library:tree';
const SWR_QUOTA_KEY = 'library:quota';
const SWR_TRASH_KEY = 'library:trash';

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

function LibraryPageInner({ layout, onOpenNativePreview }) {
  const confirm = useConfirm();
  const toast = useToast();
  const inspectActive = Boolean(getInspectContext().active);

  const initialTree = peekSwrCache(SWR_TREE_KEY);
  const [treeRoot, setTreeRoot] = useState(() => initialTree?.root || null);
  const [allFolders, setAllFolders] = useState(() =>
    Array.isArray(initialTree?.folders) ? initialTree.folders : [],
  );
  const [selectedFolder, setSelectedFolder] = useState('');
  const [viewMode, setViewMode] = useState('files'); // 'files' | 'trash'
  const [expandedFolders, setExpandedFolders] = useState(() => new Set());

  const [trashItems, setTrashItems] = useState(() => {
    const cachedTrash = peekSwrCache(SWR_TRASH_KEY);
    return Array.isArray(cachedTrash?.items) ? cachedTrash.items : [];
  });
  const [trashLoading, setTrashLoading] = useState(false);
  const [quota, setQuota] = useState(() => peekSwrCache(SWR_QUOTA_KEY) || null);

  const [loading, setLoading] = useState(() => !initialTree?.root);
  const [loadErr, setLoadErr] = useState(null);
  const [tidying, setTidying] = useState(false);
  const [draggingOver, setDraggingOver] = useState(false);

  const [searchQ, setSearchQ] = useState('');
  const [searchHits, setSearchHits] = useState(null);

  const [mkdirModal, setMkdirModal] = useState(null);
  const [mkdirName, setMkdirName] = useState('');
  const [mkdirBusy, setMkdirBusy] = useState(false);

  const [renameTarget, setRenameTarget] = useState(null);
  const [renameTitle, setRenameTitle] = useState('');
  const [renameBusy, setRenameBusy] = useState(false);

  const [moveTarget, setMoveTarget] = useState(null);
  const [moveDestDir, setMoveDestDir] = useState('');
  const [moveBusy, setMoveBusy] = useState(false);
  const [checkedPaths, setCheckedPaths] = useState(() => new Set());
  const [batchDeleting, setBatchDeleting] = useState(false);
  const [previewDrawer, setPreviewDrawer] = useState(null);

  const [sharesData, setSharesData] = useState({ owned: [], shared_with_me: [] });
  const [sharesLoading, setSharesLoading] = useState(false);
  const [shareModal, setShareModal] = useState(null); // { mode: 'create'|'edit', target }
  const [collabDrawer, setCollabDrawer] = useState(null); // { collabId, title, readOnly, shareId }
  const [indexStatusMap, setIndexStatusMap] = useState({});
  const [indexingBusy, setIndexingBusy] = useState(false);
  const [indexDetailDrawer, setIndexDetailDrawer] = useState(null); // { relPath, title }
  const [indexDetailData, setIndexDetailData] = useState(null);
  const [indexDetailLoading, setIndexDetailLoading] = useState(false);
  const [indexDetailErr, setIndexDetailErr] = useState('');
  const [companyKbCount, setCompanyKbCount] = useState(0);

  const loadIndexStatus = useCallback(async () => {
    try {
      const res = await platformFetch('/services/platform', '/api/library/index/status');
      const m = {};
      for (const it of res?.items || []) {
        if (it && it.rel_path) m[it.rel_path] = it;
      }
      setIndexStatusMap(m);
    } catch {
      // ignore initial warm error
    }
  }, []);

  const loadIndexDetail = useCallback(async (relPath) => {
    if (!relPath) return;
    setIndexDetailLoading(true);
    setIndexDetailErr('');
    try {
      const res = await platformFetch(
        '/services/platform',
        `/api/library/index/detail?rel_path=${encodeURIComponent(relPath)}`,
      );
      setIndexDetailData(res || null);
    } catch (err) {
      setIndexDetailErr(err?.message || '读取文档索引详情失败');
    } finally {
      setIndexDetailLoading(false);
    }
  }, []);

  const handleInspectIndex = useCallback(
    (fileRow) => {
      if (!fileRow || fileRow.is_folder) return;
      const rel = fileRow.relPath || fileRow.rel_path || fileRow.id || '';
      if (!rel) return;
      setIndexDetailData(null);
      setIndexDetailDrawer({ relPath: rel, title: fileRow.title || rel.split('/').pop() || rel });
      void loadIndexDetail(rel);
    },
    [loadIndexDetail],
  );

  const handleTriggerIndex = useCallback(
    async (targetRow = null) => {
      if (indexingBusy) return;
      setIndexingBusy(true);
      try {
        const body = targetRow
          ? { folder_path: targetRow.relPath, force: true }
          : { folder_path: selectedFolder || '', force: true };
        const res = await platformFetch('/services/platform', '/api/library/index/trigger', {
          method: 'POST',
          body,
        });
        toast?.(
          `索引更新完成：处理 ${res?.processed || 0} 篇（成功 ${res?.succeeded || 0}，失败 ${res?.failed || 0}）`,
          (res?.failed || 0) > 0 ? 'warn' : undefined,
        );
        await loadIndexStatus();
        if (targetRow && indexDetailDrawer && indexDetailDrawer.relPath === targetRow.relPath) {
          await loadIndexDetail(targetRow.relPath);
        }
      } catch (err) {
        toast?.(err?.message || '触发索引更新失败', 'danger');
      } finally {
        setIndexingBusy(false);
      }
    },
    [indexingBusy, selectedFolder, loadIndexStatus, loadIndexDetail, indexDetailDrawer, toast],
  );

  const loadShares = useCallback(async () => {
    setSharesLoading(true);
    try {
      const res = await platformFetch('/services/platform', '/api/library/shares');
      setSharesData({
        owned: Array.isArray(res?.owned) ? res.owned : [],
        shared_with_me: Array.isArray(res?.shared_with_me) ? res.shared_with_me : [],
      });
    } catch {
      // ignore initial session warm failure; manual switch retries
    } finally {
      setSharesLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadShares();
    void loadIndexStatus();
    platformFetch('/services/platform', '/api/library/kb/spaces')
      .then((res) => {
        if (Array.isArray(res?.spaces)) setCompanyKbCount(res.spaces.length);
      })
      .catch(() => {});
  }, [loadShares, loadIndexStatus]);

  const handleSelectCompanyKb = () => {
    setViewMode('company-kb');
    setSearchHits(null);
  };

  const handleCiteKbSpace = useCallback(
    (sp) => {
      if (!sp || !sp.space_id) return;
      if (layout && typeof layout.closePanel === 'function') {
        layout.closePanel();
      }
      if (typeof window !== 'undefined' && typeof window.__dshInsertLibraryCitation === 'function') {
        const isPersonal = sp.source === 'personal';
        window.__dshInsertLibraryCitation({
          id: `__public_kb__:${sp.space_id}`,
          scope: 'public_kb',
          spaceId: sp.space_id,
          title: `${isPersonal ? '专属知识库' : '公司知识库'}：${sp.name}`,
        });
      }
      toast?.(`已将「${sp.name}」挂载至当前对话引用条带`);
    },
    [layout, toast],
  );

  const handleAskWithKbSnippet = useCallback(
    (hit) => {
      if (!hit || inspectActive) return;
      if (layout && typeof layout.closePanel === 'function') {
        layout.closePanel();
      }
      if (
        hit.public_space_id &&
        typeof window !== 'undefined' &&
        typeof window.__dshInsertLibraryCitation === 'function'
      ) {
        window.__dshInsertLibraryCitation({
          id: `__public_kb__:${hit.public_space_id}`,
          scope: 'public_kb',
          spaceId: hit.public_space_id,
          title: `${hit.scope === 'personal' ? '专属知识库' : '公司知识库'}：${hit.public_space_name || hit.title}`,
        });
      }
      const snippetText = String(hit.snippet || '').trim().slice(0, 360);
      const citeLabel = String(hit.citation || hit.title || '公司知识库').trim();
      const draftPrompt = snippetText
        ? `请结合以下制度规程片段解答：\n> ${snippetText}\n（出处：${citeLabel}）\n\n我的问题是：`
        : `请结合《${citeLabel}》解答：`;
      setTimeout(() => {
        fillComposerInput(draftPrompt, { onlyIfEmpty: true });
      }, 90);
      toast?.('已带入知识空间引用与条文摘录，请补充问题发送');
    },
    [inspectActive, layout, toast],
  );

  const handleSelectSharedScope = (nextMode) => {
    setViewMode(nextMode);
    setSearchHits(null);
    void loadShares();
  };

  const handleOpenShareCreate = (row) => {
    if (!row) return;
    setShareModal({
      mode: 'create',
      target: {
        kind: row.is_folder ? 'folder' : 'file',
        relPath: row.relPath,
        title: row.title || row.name,
        downloadUrl: row.is_folder ? '' : libraryDownloadUrl(row.relPath),
      },
    });
  };

  const uploadInputRef = useRef(null);
  const uploadFolderInputRef = useRef(null);
  const uploadBusyRef = useRef(false);
  const [uploadProgress, setUploadProgress] = useState(null);
  const dragDepthRef = useRef(0);

  useEffect(() => {
    const el = uploadFolderInputRef.current;
    if (el) {
      el.setAttribute('webkitdirectory', '');
      el.setAttribute('directory', '');
    }
  }, []);
  const treeSeqRef = useRef(0);
  const searchSeqRef = useRef(0);
  const searchTimerRef = useRef(null);

  const loadQuotaAndTrashSummary = useCallback(async (force = false) => {
    try {
      const [qData, tData] = await Promise.all([
        swrFetch(
          SWR_QUOTA_KEY,
          () => libraryFetch(force ? 'quota?refresh=1' : 'quota'),
          30000,
          { force, onRevalidate: setQuota },
        ),
        swrFetch(
          SWR_TRASH_KEY,
          () => libraryFetch('trash'),
          15000,
          {
            force,
            onRevalidate: (fresh) => {
              if (fresh && Array.isArray(fresh.items)) setTrashItems(fresh.items);
            },
          },
        ),
      ]);
      if (qData) setQuota(qData);
      if (tData && Array.isArray(tData.items)) setTrashItems(tData.items);
    } catch {
      // ignore background quota/trash summary errors
    }
  }, []);

  const loadTree = useCallback(
    async (silent = false, forceNetwork = false) => {
      const seq = ++treeSeqRef.current;
      const hasWarm = Boolean(peekSwrCache(SWR_TREE_KEY)?.root);
      if (!silent && !hasWarm) setLoading(true);
      setLoadErr(null);
      try {
        const applyTreeData = (d) => {
          if (!d) return;
          setTreeRoot(d.root || null);
          setAllFolders(Array.isArray(d.folders) ? d.folders : []);
        };
        const data = await swrFetch(
          SWR_TREE_KEY,
          () => libraryFetch('tree'),
          20000,
          {
            force: forceNetwork || silent,
            revalidateOnMount: true,
            onRevalidate: applyTreeData,
          },
        );
        if (seq !== treeSeqRef.current) return null;
        applyTreeData(data);
        void loadQuotaAndTrashSummary(Boolean(forceNetwork || silent));
        return data;
      } catch (err) {
        if (seq !== treeSeqRef.current) return null;
        setLoadErr(err.message || '加载个人资料库目录失败');
        return null;
      } finally {
        if (seq === treeSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [loadQuotaAndTrashSummary],
  );

  useEffect(() => {
    void loadTree(false, false);
    if (typeof window === 'undefined') return undefined;
    const onChanged = () => void loadTree(true, true);
    window.addEventListener('dsh:library-files-changed', onChanged);
    return () => window.removeEventListener('dsh:library-files-changed', onChanged);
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
      setViewMode('files');
      setSearchQ('');
      setSearchHits(null);
      setSelectedFolder(folderRel);
      if (folderRel) ensureExpandedTo(folderRel);
    },
    [ensureExpandedTo],
  );

  const handleSelectTrashView = useCallback(async () => {
    setViewMode('trash');
    setSearchQ('');
    setSearchHits(null);
    if (!peekSwrCache(SWR_TRASH_KEY)) setTrashLoading(true);
    try {
      const res = await swrFetch(
        SWR_TRASH_KEY,
        () => libraryFetch('trash'),
        10000,
        {
          revalidateOnMount: true,
          onRevalidate: (fresh) => {
            if (fresh && Array.isArray(fresh.items)) setTrashItems(fresh.items);
          },
        },
      );
      if (res && Array.isArray(res.items)) setTrashItems(res.items);
    } catch (err) {
      if (toast) toast(err.message || '加载回收站失败', 'danger');
    } finally {
      setTrashLoading(false);
    }
  }, [toast]);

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
    }, 150);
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

  const openInPageDrawer = useCallback((fileOrRel, { readOnly = false } = {}) => {
    const rel =
      typeof fileOrRel === 'string'
        ? fileOrRel
        : (fileOrRel && (fileOrRel.relPath || fileOrRel.rel_path || fileOrRel.id)) || '';
    const cleanRel = String(rel || '')
      .replace(/\\/g, '/')
      .replace(/^\/+/, '')
      .trim();
    if (!cleanRel) return false;
    const title =
      (typeof fileOrRel === 'object' && fileOrRel && fileOrRel.title) ||
      cleanRel.split('/').pop() ||
      '在线文档';
    const parentLabel = cleanRel.includes('/')
      ? cleanRel.split('/').slice(0, -1).join(' / ')
      : '资料库根目录';
    setPreviewDrawer({
      relPath: cleanRel,
      title,
      parentLabel,
      readOnly: Boolean(readOnly),
    });
    return true;
  }, []);

  const handleOpenNativeSidebar = useCallback(
    async (fileOrRel, options = {}) => {
      const readOnly = Boolean(options.readOnly);
      if (openInPageDrawer(fileOrRel, { readOnly })) return;
      const rel =
        typeof fileOrRel === 'string'
          ? fileOrRel
          : (fileOrRel && (fileOrRel.relPath || fileOrRel.rel_path || fileOrRel.id)) || '';
      if (!rel) return;
      const opener =
        onOpenNativePreview ||
        (typeof window !== 'undefined' && window.__dshOpenNativeFilePreview) ||
        null;
      if (typeof opener === 'function') {
        const opened = await opener(rel, options);
        if (opened) return;
      }
      window.open(libraryDownloadUrl(rel), '_blank', 'noopener');
    },
    [openInPageDrawer, onOpenNativePreview],
  );

  const handleConvertLegacyRow = useCallback(
    async (fileRow) => {
      if (!fileRow || !fileRow.relPath) return;
      try {
        if (toast) toast(`正在将《${fileRow.title}》转换为新版可编辑副本（原件保持不变）…`);
        const res = await libraryFetch('convert-legacy-office', {
          method: 'POST',
          body: { path: fileRow.relPath },
        });
        await loadTree(true);
        if (res && res.file && res.file.relPath) {
          if (toast) toast(`已生成《${res.file.title}》，正在打开在线编辑`);
          await handleOpenNativeSidebar(res.file, { readOnly: false });
        }
      } catch (err) {
        if (toast) toast(err.message || '转换新版格式失败', 'danger');
      }
    },
    [loadTree, handleOpenNativeSidebar, toast],
  );

  const handlePreviewOfd = useCallback(
    async (fileOrRel) => {
      if (openInPageDrawer(fileOrRel, { readOnly: true })) return;
      const rel =
        typeof fileOrRel === 'string'
          ? fileOrRel
          : (fileOrRel && (fileOrRel.relPath || fileOrRel.rel_path || fileOrRel.id)) || '';
      if (!rel) return;
      window.open(
        instanceApiUrl(`api/dsh-web-library/ofd-preview-pdf?path=${encodeURIComponent(rel)}`),
        '_blank',
        'noopener',
      );
    },
    [openInPageDrawer],
  );

  const handleOpenRow = (row) => {
    if (!row) return;
    if (row.is_folder) {
      handleSelectFolder(row.relPath);
      return;
    }
    if (String(row.ext || '').toLowerCase() === '.ofd') {
      void handlePreviewOfd(row);
      return;
    }
    void handleOpenNativeSidebar(row, { readOnly: inspectActive });
  };

  const attachScopeOnFreshSession = useCallback(
    async (citationOrList) => {
      const list = (Array.isArray(citationOrList) ? citationOrList : [citationOrList]).filter(Boolean);
      if (!list.length) return;
      let sessionId = '';
      if (typeof window !== 'undefined' && typeof window.__dshStartPresetSession === 'function') {
        sessionId = (await window.__dshStartPresetSession('standard')) || '';
      }
      if (typeof window !== 'undefined' && typeof window.__dshInsertLibraryCitation === 'function') {
        window.__dshInsertLibraryCitation(list, sessionId || undefined);
      }
      if (typeof document !== 'undefined') {
        setTimeout(() => {
          const ce = document.querySelector(
            '[data-composer-seat] [contenteditable="true"], [contenteditable="true"][role="textbox"], [data-composer-card] textarea',
          );
          if (ce && typeof ce.focus === 'function') ce.focus();
        }, 90);
      }
      if (toast) {
        let label = '已在新会话关联「全量个人资料库」';
        if (list.length > 1) {
          label = `已在新会话关联 ${list.length} 项资料`;
        } else {
          const single = list[0];
          if (single.scope === 'folder') {
            label = `已在新会话关联「${single.title || single.relPath}」`;
          } else if (single.scope === 'public_kb') {
            label = `已在新会话关联「${single.title || '公司知识库'}」`;
          } else if (single.scope === 'file' || (single.relPath && single.scope !== 'all')) {
            label = `已在新会话关联文件「${single.title || single.relPath}」`;
          }
        }
        toast(label);
      }
    },
    [toast],
  );

  const handleCiteScope = useCallback(
    (folderRel = '') => {
      const cleanFolder = String(folderRel || '').trim();
      if (
        !cleanFolder &&
        typeof window !== 'undefined' &&
        typeof window.__dshLibraryPickModal === 'function'
      ) {
        window.__dshLibraryPickModal((picked) => {
          const items = (Array.isArray(picked) ? picked : [picked]).filter(Boolean);
          if (!items.length) return;
          void attachScopeOnFreshSession(items);
        });
        return;
      }
      const citation = cleanFolder
        ? {
            id: `__folder__:${cleanFolder}`,
            scope: 'folder',
            relPath: cleanFolder,
            title: `文件夹：${cleanFolder}`,
          }
        : {
            id: '__library_all__',
            scope: 'all',
            title: '全量个人资料库',
          };
      void attachScopeOnFreshSession(citation);
    },
    [attachScopeOnFreshSession],
  );

  const handleCiteFolderRow = useCallback(
    (folderRow) => {
      if (!folderRow || !folderRow.relPath) return;
      handleCiteScope(folderRow.relPath);
    },
    [handleCiteScope],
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
      if (typeof document !== 'undefined') {
        setTimeout(() => {
          const ce = document.querySelector(
            '[data-composer-seat] [contenteditable="true"], [contenteditable="true"][role="textbox"], [data-composer-card] textarea',
          );
          if (ce && typeof ce.focus === 'function') ce.focus();
        }, 90);
      }
      if (toast) toast(`已将《${displayName}》挂载至当前对话引用条带`);
    },
    [layout, toast],
  );

  const handleOpenDocToolbox = useCallback(
    (fileRow = null, initialTab = '') => {
      if (typeof window !== 'undefined' && typeof window.__dshOpenDocToolboxModal === 'function') {
        window.__dshOpenDocToolboxModal({
          initialFile: fileRow || null,
          initialTab,
          defaultTargetDir: selectedFolder || '',
          onCompleted: () => void loadTree(true, true),
          onOpenFile: (outRow) => openInPageDrawer(outRow, { readOnly: false }),
          onCiteFile: handleCiteFile,
        });
      }
    },
    [selectedFolder, loadTree, openInPageDrawer, handleCiteFile],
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
      }
      if (toast) toast(`已新建文件夹「${res.name}」`);
    } catch (err) {
      if (toast) toast(err.message || '新建文件夹失败', 'danger');
    } finally {
      setMkdirBusy(false);
    }
  };

  const handleUploadBatch = useCallback(
    async (batch) => {
      if (uploadBusyRef.current) {
        if (toast) toast('当前已有上传任务在进行中，请稍候完成后再试', 'warn');
        return;
      }
      uploadBusyRef.current = true;
      let res = null;
      try {
        res = await uploadFolderBatchToLibrary(batch, {
          baseFolder: selectedFolder || '',
          libraryFetchFn: libraryFetch,
          confirmFn: confirm,
          formatBytesFn: formatBytes,
          onProgress: (p) => setUploadProgress(p),
        });
      } finally {
        uploadBusyRef.current = false;
        setUploadProgress(null);
      }

      if (!res || res.cancelled) return;
      if (res.empty) {
        if (res.ignoredCount > 0 && toast) {
          toast('所选文件夹内仅包含系统隐藏或临时文件，未上传任何文档', 'warn');
        }
        return;
      }

      await loadTree(true, true);

      const {
        uploadedCount,
        createdEmptyDirs,
        ignoredCount,
        failedNames,
        firstErrorMsg,
        lastFile,
        targetFolderRel,
        topFolderName,
        isFolderBatch,
      } = res;

      if ((uploadedCount > 0 || createdEmptyDirs > 0) && targetFolderRel) {
        ensureExpandedTo(targetFolderRel);
        if ((isFolderBatch || !selectedFolder) && viewMode !== 'trash') {
          setSelectedFolder(targetFolderRel);
        }
        if (viewMode === 'trash') setViewMode('files');
      }

      if (toast) {
        if (uploadedCount === 0 && createdEmptyDirs === 0 && failedNames.length > 0) {
          toast(firstErrorMsg || `上传失败（共 ${failedNames.length} 项）`, 'danger');
        } else if (isFolderBatch) {
          const skipSuffix = ignoredCount > 0 ? `，已跳过 ${ignoredCount} 项系统隐藏文件` : '';
          const failSuffix = failedNames.length > 0 ? `，${failedNames.length} 项失败（${firstErrorMsg}）` : '';
          const folderDisplay = topFolderName ? `「${topFolderName}」` : '';
          toast(
            `已上传文件夹${folderDisplay}（${uploadedCount} 个文件${createdEmptyDirs > 0 ? `、${createdEmptyDirs} 个空目录` : ''}，保留原目录结构${skipSuffix}${failSuffix}）`,
            failedNames.length > 0 ? 'warn' : undefined,
          );
        } else if (lastFile && uploadedCount > 0) {
          const failSuffix = failedNames.length > 0 ? `，${failedNames.length} 个失败（${firstErrorMsg}）` : '';
          toast(
            uploadedCount === 1
              ? `已上传至「${lastFile.parentPath}」：${lastFile.title}${failSuffix}`
              : `已上传 ${uploadedCount} 个文件至「${lastFile.parentPath}」${failSuffix}`,
            failedNames.length > 0 ? 'warn' : undefined,
          );
        }
      }
    },
    [selectedFolder, viewMode, loadTree, ensureExpandedTo, confirm, toast],
  );

  const handleUploadInput = async (e) => {
    const batch = extractPickerUploadBatch(e.target && e.target.files);
    e.target.value = '';
    await handleUploadBatch(batch);
  };

  const handleUploadFolderInput = async (e) => {
    const batch = extractPickerUploadBatch(e.target && e.target.files);
    e.target.value = '';
    await handleUploadBatch(batch);
  };

  const handleTidyNow = async () => {
    let preview = null;
    try {
      preview = await libraryFetch('tidy', { method: 'POST', body: { dryRun: true } });
    } catch (err) {
      if (toast) toast(err.message || '读取整理预览失败', 'danger');
      return;
    }
    const moves = Array.isArray(preview.moved) ? preview.moved : [];
    const cleanedCount = Number(preview.cleanedTempCount || 0);
    const syncedAtt = Number(preview.syncedAttachments || 0);
    const prunedFolders = Array.isArray(preview.prunedEmptyFolders) ? preview.prunedEmptyFolders : [];
    if (moves.length === 0 && cleanedCount === 0 && syncedAtt === 0 && prunedFolders.length === 0) {
      if (toast) toast('当前资料库目录整洁，无散落文件、临时残留或退役空目录需整理');
      return;
    }
    const previewLines = moves
      .slice(0, 6)
      .map((m) => `${m.from} → ${m.to}`)
      .join('\n');
    const more = moves.length > 6 ? `\n等共 ${moves.length} 项` : '';
    const prunedNote = prunedFolders.length
      ? `清理已退役/无用空目录 ${prunedFolders.length} 个（${prunedFolders.slice(0, 4).join('、')}${prunedFolders.length > 4 ? ' 等' : ''}）。`
      : '';
    const body = [
      `将归整散落文件 ${moves.length} 项，同步对话附件 ${syncedAtt} 项，清理临时残留 ${cleanedCount} 项。`,
      prunedNote,
      previewLines ? `预览：\n${previewLines}${more}` : '',
      '已在子文件夹中的文件及您手动新建的文件夹均不会被移动或删除。',
    ]
      .filter(Boolean)
      .join('\n');
    const ok = confirm
      ? await confirm({
          title: '整理资料库？',
          body,
          confirmText: '开始整理',
          cancelText: '取消',
        })
      : window.confirm(body);
    if (!ok) return;
    setTidying(true);
    try {
      const res = await libraryFetch('tidy', { method: 'POST', body: {} });
      await loadTree(true);
      const movedCount = Number(res.movedCount || 0);
      const cleanedDone = Number(res.cleanedTempCount || 0);
      const syncedDone = Number(res.syncedAttachments || 0);
      const prunedDone = Number(res.prunedEmptyCount || (Array.isArray(res.prunedEmptyFolders) ? res.prunedEmptyFolders.length : 0));
      if (movedCount === 0 && cleanedDone === 0 && syncedDone === 0 && prunedDone === 0) {
        if (toast) toast('整理完成，没有需要移动的文件或空目录');
      } else if (toast) {
        const extraPruned = prunedDone > 0 ? `，清理退役空目录 ${prunedDone} 个` : '';
        toast(
          `整理完成：归整散落文件 ${movedCount} 项，同步附件 ${syncedDone} 项，清理临时残留 ${cleanedDone} 项${extraPruned}`,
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
      if (res && res.relPath) {
        if (selectedFolder === renameTarget.relPath) {
          setSelectedFolder(res.relPath);
          ensureExpandedTo(res.relPath);
        } else if (
          renameTarget.is_folder &&
          selectedFolder.startsWith(`${renameTarget.relPath}/`)
        ) {
          const nextSel = `${res.relPath}${selectedFolder.slice(renameTarget.relPath.length)}`;
          setSelectedFolder(nextSel);
          ensureExpandedTo(nextSel);
        }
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
      if (moveTarget.is_folder && res && res.relPath) {
        if (selectedFolder === moveTarget.relPath) {
          setSelectedFolder(res.relPath);
          ensureExpandedTo(res.relPath);
        } else if (selectedFolder.startsWith(`${moveTarget.relPath}/`)) {
          const nextSel = `${res.relPath}${selectedFolder.slice(moveTarget.relPath.length)}`;
          setSelectedFolder(nextSel);
          ensureExpandedTo(nextSel);
        }
      } else if (moveDestDir) {
        ensureExpandedTo(moveDestDir);
      }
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
    const displayTitle = item.title || item.name || item.relPath;
    const ok = confirm
      ? await confirm({
          title: `将「${displayTitle}」移入回收站？`,
          body: item.is_folder
            ? '移入回收站后，该文件夹及内部全部文件将保留 7 天，期间可随时一键原位恢复。'
            : '移入回收站后将保留 7 天，期间可随时一键原位恢复，到期自动清理。',
          confirmText: '移入回收站',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认将「${displayTitle}」移入回收站？`);
    if (!ok) return;

    try {
      await libraryFetch('delete', {
        method: 'POST',
        body: { path: item.relPath },
      });
      if (
        item.is_folder &&
        selectedFolder &&
        (selectedFolder === item.relPath || selectedFolder.startsWith(`${item.relPath}/`))
      ) {
        setSelectedFolder('');
      }
      setCheckedPaths((prev) => {
        if (!prev.has(item.relPath)) return prev;
        const next = new Set(prev);
        next.delete(item.relPath);
        return next;
      });
      await Promise.all([loadTree(true, true), loadQuotaAndTrashSummary(true)]);
      if (toast) toast(`已移入回收站：「${displayTitle}」（保留 7 天）`);
    } catch (err) {
      if (toast) toast(err.message || '移入回收站失败', 'danger');
    }
  };

  useEffect(() => {
    setCheckedPaths(new Set());
  }, [selectedFolder, viewMode]);

  const handleToggleSelectRow = useCallback((relPath) => {
    if (!relPath) return;
    setCheckedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(relPath)) next.delete(relPath);
      else next.add(relPath);
      return next;
    });
  }, []);

  const handleToggleSelectAll = useCallback((allPaths, checked) => {
    if (!checked) {
      setCheckedPaths(new Set());
      return;
    }
    setCheckedPaths(new Set(Array.isArray(allPaths) ? allPaths.filter(Boolean) : []));
  }, []);

  const handleBatchDelete = async () => {
    const targets = [...checkedPaths];
    if (!targets.length || batchDeleting) return;
    const ok = confirm
      ? await confirm({
          title: `批量将选中的 ${targets.length} 项移入回收站？`,
          body: '所选文件与文件夹将移入回收站并保留 7 天，期间可随时一键原位恢复。',
          confirmText: `移入回收站 (${targets.length})`,
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认将选中的 ${targets.length} 项移入回收站？`);
    if (!ok) return;
    setBatchDeleting(true);
    try {
      const res = await libraryFetch('batch-delete', {
        method: 'POST',
        body: { paths: targets },
      });
      setCheckedPaths(new Set());
      await Promise.all([loadTree(true, true), loadQuotaAndTrashSummary(true)]);
      const count = Number(res && res.count ? res.count : 0);
      const failedList = Array.isArray(res && res.failed) ? res.failed : [];
      if (toast) {
        if (failedList.length > 0 && count > 0) {
          toast(`已移入回收站 ${count} 项，另有 ${failedList.length} 项失败（${failedList[0].error || '请检查权限'}）`, 'danger');
        } else if (failedList.length > 0) {
          toast(failedList[0].error || '批量移入回收站失败', 'danger');
        } else {
          toast(`已批量移入回收站 ${count} 项（保留 7 天）`);
        }
      }
    } catch (err) {
      if (toast) toast(err.message || '批量移入回收站失败', 'danger');
    } finally {
      setBatchDeleting(false);
    }
  };

  const handleRestoreTrashItem = async (trashRow) => {
    if (!trashRow || !trashRow.id) return;
    try {
      const res = await libraryFetch('trash/restore', {
        method: 'POST',
        body: { id: trashRow.id },
      });
      const nextTrash = trashItems.filter((it) => it.id !== trashRow.id);
      setTrashItems(nextTrash);
      mutateSwrCache(SWR_TRASH_KEY, { ok: true, items: nextTrash, retention_days: 7 });
      await loadTree(true, true);
      if (toast) toast(`已原位恢复至「${res.restoredPath || trashRow.origPath}」`);
    } catch (err) {
      if (toast) toast(err.message || '恢复文件失败', 'danger');
    }
  };

  const handlePermanentDeleteTrashItem = async (trashRow) => {
    if (!trashRow || !trashRow.id) return;
    const ok = confirm
      ? await confirm({
          title: `彻底删除「${trashRow.origName}」？`,
          body: '彻底删除后将立即释放存储空间，且无法再恢复。',
          confirmText: '彻底删除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认彻底删除「${trashRow.origName}」？`);
    if (!ok) return;
    try {
      await libraryFetch('trash/empty', {
        method: 'POST',
        body: { id: trashRow.id },
      });
      const nextTrash = trashItems.filter((it) => it.id !== trashRow.id);
      setTrashItems(nextTrash);
      mutateSwrCache(SWR_TRASH_KEY, { ok: true, items: nextTrash, retention_days: 7 });
      void loadQuotaAndTrashSummary(true);
      if (toast) toast(`已彻底删除「${trashRow.origName}」`);
    } catch (err) {
      if (toast) toast(err.message || '彻底删除失败', 'danger');
    }
  };

  const handleEmptyAllTrash = async () => {
    if (!trashItems.length) return;
    const ok = confirm
      ? await confirm({
          title: '清空回收站？',
          body: `将永久移除回收站内的全部 ${trashItems.length} 个项目并释放个人存储空间，此操作不可恢复。`,
          confirmText: '确认清空',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认清空回收站？');
    if (!ok) return;
    try {
      await libraryFetch('trash/empty', {
        method: 'POST',
        body: {},
      });
      setTrashItems([]);
      mutateSwrCache(SWR_TRASH_KEY, { ok: true, items: [], retention_days: 7 });
      void loadQuotaAndTrashSummary(true);
      if (toast) toast('回收站已清空');
    } catch (err) {
      if (toast) toast(err.message || '清空回收站失败', 'danger');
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
    if (inspectActive) return;
    try {
      const batch = await extractDropUploadBatch(e.dataTransfer);
      if ((batch.entries && batch.entries.length > 0) || (batch.emptyDirs && batch.emptyDirs.length > 0) || batch.ignoredCount > 0) {
        await handleUploadBatch(batch);
      }
    } catch (err) {
      if (toast) toast(err?.message || '读取拖拽文件或文件夹失败', 'danger');
    }
  };

  const currentFolderItem = useMemo(() => {
    if (!selectedFolder) return null;
    const found = findFolderNode(treeRoot, selectedFolder);
    const slashIdx = selectedFolder.lastIndexOf('/');
    const leaf = selectedFolder.slice(slashIdx + 1);
    return {
      ...(found || {}),
      relPath: selectedFolder,
      name: (found && (found.name || found.title)) || leaf,
      title: (found && (found.title || found.name)) || leaf,
      parentPath: slashIdx >= 0 ? selectedFolder.slice(0, slashIdx) : '',
      is_folder: true,
    };
  }, [treeRoot, selectedFolder]);

  return (
    <div className="q-lib-shell" data-testid="dsh-library-page">
      <FolderTreeNav
        rootNode={treeRoot}
        loading={loading}
        readOnly={inspectActive}
        selectedPath={selectedFolder}
        viewMode={viewMode}
        trashActive={viewMode === 'trash'}
        trashCount={trashItems.length}
        sharedOwnedCount={(sharesData.owned || []).length}
        sharedReceivedCount={(sharesData.shared_with_me || []).length}
        companyKbCount={companyKbCount}
        quota={quota}
        expandedSet={expandedFolders}
        onToggleExpand={handleToggleExpand}
        onSelectFolder={handleSelectFolder}
        onSelectSharedScope={handleSelectSharedScope}
        onSelectCompanyKb={handleSelectCompanyKb}
        onOpenDocBatch={inspectActive ? undefined : () => handleOpenDocToolbox(null, '')}
        onSelectTrash={handleSelectTrashView}
        onNewSubfolder={inspectActive ? undefined : (parentRel) => openMkdirModal(parentRel)}
        onShareFolder={inspectActive ? undefined : handleOpenShareCreate}
        onRenameFolder={inspectActive ? undefined : openRenameModal}
        onMoveFolder={inspectActive ? undefined : openMoveModal}
        onDeleteFolder={inspectActive ? undefined : handleDeleteItem}
      />

      <input
        ref={uploadInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadInput}
      />
      <input
        ref={uploadFolderInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadFolderInput}
      />

      <section
        className="q-lib-main"
        onDragEnter={inspectActive ? undefined : onDragEnter}
        onDragOver={inspectActive ? undefined : onDragOver}
        onDragLeave={inspectActive ? undefined : onDragLeave}
        onDrop={inspectActive ? undefined : onDrop}
      >
        {!inspectActive && draggingOver ? (
          <div className="q-lib-drop-overlay" data-testid="library-drop-overlay">
            <Icon name="upload" size={18} />
            <span>
              {selectedFolder
                ? `松开鼠标即可上传文件或文件夹至「${selectedFolder}」`
                : '松开鼠标即可上传文件（存入个人上传与笔记）或整套文件夹至资料库'}
            </span>
          </div>
        ) : null}

        <header className="q-lib-topbar">
          {viewMode === 'trash' ? (
            <nav className="q-lib-crumbs" aria-label="回收站视图" data-testid="library-trash-header">
              <span className="q-lib-crumb-btn is-current">{trashNavLabel}</span>
            </nav>
          ) : viewMode === 'shared-owned' || viewMode === 'shared-received' ? (
            <nav className="q-lib-crumbs" aria-label="共享协同视图" data-testid="library-shared-header">
              <span className="q-lib-crumb-btn is-current">
                {viewMode === 'shared-owned' ? '共享协同 · 我共享的' : '共享协同 · 与我共享'}
              </span>
            </nav>
          ) : viewMode === 'company-kb' ? (
            <nav className="q-lib-crumbs" aria-label="公司知识库视图" data-testid="library-company-kb-header">
              <span className="q-lib-crumb-btn is-current">公司知识库 · 制度规程与专属空间</span>
            </nav>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', minWidth: 0 }}>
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
              {!inspectActive && currentFolderItem ? (
                <DropdownMenu
                  label={`当前目录操作 ${currentFolderItem.title}`}
                  testId="library-current-folder-more"
                  trigger={
                    <Button size="sm" variant="ghost">
                      当前目录 ⋯
                    </Button>
                  }
                  items={[
                    {
                      key: 'rename',
                      icon: 'pencil',
                      label: '重命名目录',
                      onClick: () => openRenameModal(currentFolderItem),
                    },
                    {
                      key: 'move',
                      icon: 'folder',
                      label: '移动目录',
                      onClick: () => openMoveModal(currentFolderItem),
                    },
                    { divider: true },
                    {
                      key: 'delete',
                      icon: 'trash',
                      label: trashMoveLabel,
                      tone: 'danger',
                      onClick: () => handleDeleteItem(currentFolderItem),
                    },
                  ]}
                />
              ) : null}
            </div>
          )}

          {viewMode === 'trash' ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <Button
                size="sm"
                variant="secondary"
                icon="refresh"
                onClick={() => void handleSelectTrashView()}
              >
                刷新
              </Button>
              {!inspectActive ? (
                <Button
                  size="sm"
                  variant="danger"
                  icon="trash"
                  disabled={!trashItems.length}
                  data-testid="lib-empty-trash-btn"
                  onClick={handleEmptyAllTrash}
                >
                  清空回收站
                </Button>
              ) : null}
            </div>
          ) : viewMode === 'shared-owned' || viewMode === 'shared-received' ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <Button
                size="sm"
                variant="secondary"
                icon="refresh"
                busy={sharesLoading}
                onClick={() => void loadShares()}
              >
                刷新共享列表
              </Button>
            </div>
          ) : viewMode === 'company-kb' ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="q-subtle" style={{ fontSize: 12.5 }}>
                只读直连公司知识服务底座（个人草稿不外推）
              </span>
            </div>
          ) : (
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

              {!inspectActive ? (
                <>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="message"
                    data-testid="lib-ask-scope-btn"
                    onClick={() => handleCiteScope(selectedFolder)}
                  >
                    {selectedFolder ? '基于本目录提问' : '基于全库提问'}
                  </Button>

                  <Button
                    size="sm"
                    variant="secondary"
                    icon="plus"
                    data-testid="lib-mkdir-btn"
                    onClick={() => openMkdirModal(selectedFolder)}
                  >
                    新建文件夹
                  </Button>

                  {uploadProgress ? (
                    <Button
                      size="sm"
                      variant="primary"
                      icon="upload"
                      busy
                      disabled
                      data-testid="lib-upload-btn"
                    >
                      {`上传中 ${uploadProgress.done}/${uploadProgress.total}…`}
                    </Button>
                  ) : (
                    <div className="q-split-btn" data-testid="lib-upload-split">
                      <Button
                        size="sm"
                        variant="primary"
                        icon="upload"
                        className="q-split-btn__main"
                        data-testid="lib-upload-btn"
                        title="上传文件（点击右侧箭头可上传整个文件夹）"
                        onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                      >
                        上传
                      </Button>
                      <DropdownMenu
                        label="更多上传方式"
                        testId="lib-upload-menu"
                        footer="支持直接拖拽文件或文件夹"
                        trigger={
                          <Button
                            size="sm"
                            variant="primary"
                            className="q-split-btn__caret"
                            aria-label="选择上传文件或文件夹"
                            title="上传文件或文件夹"
                            data-testid="lib-upload-more-btn"
                          >
                            <Icon name="chevronDown" size={14} />
                          </Button>
                        }
                        items={[
                          {
                            key: 'upload-files',
                            icon: 'file',
                            label: '上传文件',
                            onClick: () => uploadInputRef.current && uploadInputRef.current.click(),
                          },
                          {
                            key: 'upload-folder',
                            icon: 'folder',
                            label: '上传文件夹',
                            onClick: () => uploadFolderInputRef.current && uploadFolderInputRef.current.click(),
                          },
                        ]}
                      />
                    </div>
                  )}

                  <DropdownMenu
                    label="资料库维护操作"
                    testId="lib-maint-more-btn"
                    trigger={
                      <Button
                        size="sm"
                        variant="ghost"
                        busy={indexingBusy || tidying}
                        title="手动刷新语义摘要索引或一键归整根目录散落文件"
                      >
                        ⋯
                      </Button>
                    }
                    items={[
                      {
                        key: 'reindex',
                        icon: 'refresh',
                        label: '立即更新语义索引',
                        onClick: () => void handleTriggerIndex(null),
                      },
                      {
                        key: 'tidy',
                        icon: 'folder',
                        label: '一键整理',
                        onClick: () => void handleTidyNow(),
                      },
                    ]}
                  />
                </>
              ) : (
                <Tag>只读巡检视图</Tag>
              )}
            </div>
          )}
        </header>

        <div className="q-lib-content">
          {viewMode === 'trash' ? (
            <>
              <InlineNotice tone="brand" title="防误删保护已开启">
                移入回收站的文件与文件夹自删除起保留 7 天，期间点击「原位恢复」即可无冲突还原至原目录（若原路径已有同名新文件将自动编号保留双份）。
              </InlineNotice>
              <DataTable
                rowKey="id"
                loading={trashLoading}
                rows={trashItems}
                emptyTitle="回收站为空"
                emptyDesc="近 7 天内没有删除的文件或文件夹。"
                ariaLabel="资料库回收站列表"
                testId="library-trash-table"
                columns={[
                  {
                    key: 'origName',
                    title: '原名称',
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
                              fontWeight: 500,
                              color: 'var(--q-text-1)',
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                            title={row.origName}
                          >
                            {row.origName}
                          </span>
                          {row.is_folder ? <Tag>文件夹</Tag> : null}
                        </div>
                      );
                    },
                  },
                  {
                    key: 'origPath',
                    title: '原所在位置',
                    priority: '2',
                    width: '220px',
                    maxWidth: '220px',
                    render: (row) => (
                      <span
                        className="q-muted q-nowrap"
                        style={{
                          display: 'inline-block',
                          maxWidth: '196px',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          verticalAlign: 'middle',
                        }}
                        title={row.origPath}
                      >
                        {row.parentPath || '根目录'}
                      </span>
                    ),
                  },
                  {
                    key: 'size_bytes',
                    title: '大小',
                    align: 'right',
                    priority: '3',
                    width: '112px',
                    render: (row) => <span className="q-subtle q-nowrap">{formatBytes(row.size_bytes)}</span>,
                  },
                  {
                    key: 'deletedAt',
                    title: '删除时间',
                    className: 'q-nowrap',
                    priority: '2',
                    width: '152px',
                    render: (row) => <span className="q-subtle q-nowrap">{fmtTime(row.deletedAt)}</span>,
                  },
                  {
                    key: 'actions',
                    title: '操作',
                    width: '188px',
                    minWidth: '172px',
                    isActions: true,
                    alwaysShowActions: true,
                    render: (row) =>
                      inspectActive ? (
                        <span className="q-subtle">只读巡检</span>
                      ) : (
                        <div className="q-actions">
                          <Button
                            size="sm"
                            variant="secondary"
                            data-testid={`trash-restore-btn-${row.id}`}
                            onClick={() => void handleRestoreTrashItem(row)}
                          >
                            原位恢复
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            data-testid={`trash-purge-btn-${row.id}`}
                            onClick={() => void handlePermanentDeleteTrashItem(row)}
                          >
                            彻底删除
                          </Button>
                        </div>
                      ),
                  },
                ]}
              />
            </>
          ) : viewMode === 'shared-owned' || viewMode === 'shared-received' ? (
            <SharedPanel
              scope={viewMode === 'shared-owned' ? 'owned' : 'shared_with_me'}
              sharesData={sharesData}
              loading={sharesLoading}
              readOnly={inspectActive}
              onReloadShares={loadShares}
              onEditShareAcl={inspectActive ? undefined : (share) => setShareModal({ mode: 'edit', target: share })}
              onOpenCollab={(item) => setCollabDrawer({ ...item, readOnly: inspectActive || Boolean(item.readOnly) })}
              onSavedToPersonal={() => void loadTree(true, true)}
            />
          ) : viewMode === 'company-kb' ? (
            <CompanyKbPanel
              readOnly={inspectActive}
              onCiteSpace={inspectActive ? undefined : handleCiteKbSpace}
              onAskWithSnippet={inspectActive ? undefined : handleAskWithKbSnippet}
              onSpacesCountChange={setCompanyKbCount}
            />
          ) : searchHits !== null ? (
            <SearchResults
              query={searchQ}
              hits={searchHits}
              onOpenRelPath={(rel) =>
                String(rel || '').toLowerCase().endsWith('.ofd')
                  ? void handlePreviewOfd(rel)
                  : void handleOpenNativeSidebar(rel)
              }
              onCiteHit={handleCiteFile}
              onClear={handleClearSearch}
            />
          ) : (
            <>
              {!inspectActive && checkedPaths.size > 0 ? (
                <div
                  data-testid="library-batch-bar"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    padding: '8px 14px',
                    marginBottom: 8,
                    borderRadius: 'var(--q-r-md)',
                    border: '1px solid var(--q-brand)',
                    background: 'var(--q-brand-subtle)',
                  }}
                >
                  <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--q-text-1)' }}>
                    {`已选 ${checkedPaths.size} 项`}
                  </span>
                  <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={batchDeleting}
                      onClick={() => setCheckedPaths(new Set())}
                    >
                      取消选择
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      icon="trash"
                      busy={batchDeleting}
                      data-testid="lib-batch-delete-btn"
                      onClick={() => void handleBatchDelete()}
                    >
                      批量移入回收站
                    </Button>
                  </div>
                </div>
              ) : null}
              <DocTable
                items={currentItems}
                loading={loading}
                error={loadErr}
                readOnly={inspectActive}
                onRetry={() => void loadTree(false, true)}
                onOpenRow={(row) =>
                  !inspectActive && isArchiveFileRow(row)
                    ? handleOpenDocToolbox(row, 'archive')
                    : handleOpenRow(row)
                }
                onOpenToolbox={inspectActive ? undefined : (row, tab) => handleOpenDocToolbox(row, tab)}
                onCiteFolder={inspectActive ? undefined : handleCiteFolderRow}
                onCiteFile={inspectActive ? undefined : handleCiteFile}
                onConvertLegacyFile={inspectActive ? undefined : handleConvertLegacyRow}
                onPreviewOfd={handlePreviewOfd}
                onNewSubfolder={inspectActive ? undefined : (parentRel) => openMkdirModal(parentRel)}
                onShareItem={inspectActive ? undefined : handleOpenShareCreate}
                onTriggerIndex={inspectActive ? undefined : (row) => void handleTriggerIndex(row)}
                onInspectIndex={handleInspectIndex}
                indexStatusMap={indexStatusMap}
                onMoveItem={inspectActive ? undefined : openMoveModal}
                onRenameItem={inspectActive ? undefined : openRenameModal}
                onDeleteItem={inspectActive ? undefined : handleDeleteItem}
                selectedPaths={inspectActive ? null : checkedPaths}
                onToggleSelect={inspectActive ? undefined : handleToggleSelectRow}
                onToggleSelectAll={inspectActive ? undefined : handleToggleSelectAll}
                emptyAction={
                inspectActive ? undefined : (
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                  {uploadProgress ? (
                    <Button variant="primary" icon="upload" busy disabled>
                      {`上传中 ${uploadProgress.done}/${uploadProgress.total}…`}
                    </Button>
                  ) : (
                    <div className="q-split-btn">
                      <Button
                        variant="primary"
                        icon="upload"
                        className="q-split-btn__main"
                        title="上传文件（点击右侧箭头可上传整个文件夹）"
                        onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                      >
                        上传
                      </Button>
                      <DropdownMenu
                        label="更多上传方式"
                        align="right"
                        footer="支持直接拖拽文件或文件夹"
                        trigger={
                          <Button
                            variant="primary"
                            className="q-split-btn__caret"
                            aria-label="选择上传文件或文件夹"
                            title="上传文件或文件夹"
                          >
                            <Icon name="chevronDown" size={14} />
                          </Button>
                        }
                        items={[
                          {
                            key: 'empty-upload-files',
                            icon: 'file',
                            label: '上传文件',
                            onClick: () => uploadInputRef.current && uploadInputRef.current.click(),
                          },
                          {
                            key: 'empty-upload-folder',
                            icon: 'folder',
                            label: '上传文件夹',
                            onClick: () => uploadFolderInputRef.current && uploadFolderInputRef.current.click(),
                          },
                        ]}
                      />
                    </div>
                  )}
                  <Button
                    variant="secondary"
                    icon="plus"
                    onClick={() => openMkdirModal(selectedFolder)}
                  >
                    新建子文件夹
                  </Button>
                </div>
                )
              }
            />
            </>
          )}
        </div>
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

      <ShareDialog
        open={Boolean(shareModal)}
        mode={shareModal?.mode || 'create'}
        target={shareModal?.target || null}
        onClose={() => setShareModal(null)}
        onSaved={(createdShare) => {
          void loadShares();
          toast?.(
            shareModal?.mode === 'edit'
              ? '已更新共享成员与权限'
              : `已发起共享「${createdShare?.title || shareModal?.target?.title || ''}」`,
          );
          if (shareModal?.mode === 'create') {
            setViewMode('shared-owned');
          }
        }}
      />

      <Drawer
        open={Boolean(collabDrawer)}
        size="xl"
        bodyFlush
        eyebrow="共享协同 · 实时多人编辑"
        title={collabDrawer ? collabDrawer.title : '协同文档'}
        onClose={() => setCollabDrawer(null)}
        testId="library-collab-drawer"
        tools={
          collabDrawer ? (
            <>
              {!inspectActive ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={async () => {
                    try {
                      const res = await platformFetch(
                        '/services/platform',
                        `/api/open/v1/collab/docs/${encodeURIComponent(collabDrawer.collabId)}/save-to-library`,
                        { method: 'POST', body: { filename: collabDrawer.title } },
                      );
                      toast?.(`已另存副本至个人资料库：${res?.rel_path || collabDrawer.title}`);
                      void loadTree(true, true);
                    } catch (err) {
                      toast?.(err?.message || '另存个人资料库失败', 'danger');
                    }
                  }}
                >
                  另存到我的资料库
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                icon="download"
                onClick={() => {
                  window.open(
                    `/services/platform/api/open/v1/collab/docs/${encodeURIComponent(collabDrawer.collabId)}/export`,
                    '_blank',
                    'noopener',
                  );
                }}
              >
                导出原件
              </Button>
            </>
          ) : null
        }
      >
        {collabDrawer ? (
          <DocumentSurface
            collabId={collabDrawer.collabId}
            title={collabDrawer.title}
            readOnly={Boolean(collabDrawer.readOnly)}
            testId="library-collab-surface"
          />
        ) : null}
      </Drawer>

      <Drawer
        open={Boolean(previewDrawer)}
        size="xl"
        bodyFlush
        eyebrow={previewDrawer ? `个人资料库 · ${previewDrawer.parentLabel}` : undefined}
        title={previewDrawer ? previewDrawer.title : '在线文档'}
        onClose={() => {
          const wasWritable = Boolean(previewDrawer && !previewDrawer.readOnly && !inspectActive);
          setPreviewDrawer(null);
          if (wasWritable) void loadTree(true, true);
        }}
        testId="library-document-drawer"
        tools={
          previewDrawer ? (
            <>
              {!inspectActive ? (
                <Button
                  size="sm"
                  variant="secondary"
                  icon="message"
                  onClick={() => {
                    const target = previewDrawer;
                    setPreviewDrawer(null);
                    handleCiteFile({
                      relPath: target.relPath,
                      title: target.title,
                      ext: target.relPath.includes('.')
                        ? `.${target.relPath.split('.').pop()}`
                        : '',
                    });
                  }}
                >
                  引用提问
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                icon="download"
                onClick={() => {
                  window.open(libraryDownloadUrl(previewDrawer.relPath), '_blank', 'noopener');
                }}
              >
                下载原件
              </Button>
            </>
          ) : null
        }
      >
        {previewDrawer ? (
          <DocumentSurface
            path={previewDrawer.relPath}
            title={previewDrawer.title}
            readOnly={inspectActive || Boolean(previewDrawer.readOnly)}
            onConverted={async (newFile) => {
              await loadTree(true, true);
              if (newFile && newFile.relPath) {
                if (toast) toast(`已生成可编辑新版《${newFile.title}》`);
                openInPageDrawer(newFile, { readOnly: false });
              }
            }}
            testId="library-document-surface"
          />
        ) : null}
      </Drawer>

      <Drawer
        open={Boolean(indexDetailDrawer)}
        size="l"
        eyebrow={indexDetailDrawer ? `三层树状检索索引 · ${indexDetailDrawer.relPath}` : undefined}
        title={indexDetailDrawer ? `${indexDetailDrawer.title} — 索引结构详情` : '文档索引详情'}
        onClose={() => setIndexDetailDrawer(null)}
        testId="library-index-detail-drawer"
        tools={
          !inspectActive && indexDetailDrawer ? (
            <Button
              size="sm"
              variant="secondary"
              icon="refresh"
              busy={indexingBusy}
              data-testid="library-index-detail-refresh-btn"
              onClick={() =>
                void handleTriggerIndex({
                  relPath: indexDetailDrawer.relPath,
                  title: indexDetailDrawer.title,
                })
              }
            >
              重新生成摘要索引
            </Button>
          ) : null
        }
      >
        {indexDetailLoading ? (
          <div className="q-subtle" style={{ padding: '24px 0' }}>
            正在读取三层树状索引结构…
          </div>
        ) : indexDetailErr ? (
          <InlineNotice tone="danger" title="读取索引失败">
            {indexDetailErr}
          </InlineNotice>
        ) : indexDetailData ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <Tag
                tone={
                  indexDetailData.index_status === 'ready'
                    ? 'success'
                    : indexDetailData.index_status === 'failed'
                      ? 'danger'
                      : 'neutral'
                }
              >
                {indexDetailData.index_status === 'ready'
                  ? 'L1 语义摘要与切片已就绪'
                  : indexDetailData.index_status === 'failed'
                    ? '语义摘要生成失败'
                    : indexDetailData.index_status === 'skipped'
                      ? '非文本附件（免全文索引）'
                      : indexDetailData.synced === false
                        ? '等待后台首次同步'
                        : '标题目录与全文切片已就绪'}
              </Tag>
              {typeof indexDetailData.char_count === 'number' ? (
                <Tag>{`提取正文 ${indexDetailData.char_count} 字`}</Tag>
              ) : null}
              <Tag>{`章节 ${(indexDetailData.outline || []).length} 节`}</Tag>
              <Tag>{`检索切片 ${indexDetailData.total_chunks || 0} 段`}</Tag>
              {indexDetailData.indexed_at ? (
                <span className="q-subtle" style={{ fontSize: 12 }}>
                  {`最近更新：${fmtTime(indexDetailData.indexed_at)}`}
                </span>
              ) : null}
            </div>

            {indexDetailData.index_error ? (
              <InlineNotice tone="danger" title="索引异常原因">
                {indexDetailData.index_error}
              </InlineNotice>
            ) : null}

            {indexDetailData.folder_guide && indexDetailData.folder_guide.summary ? (
              <div
                style={{
                  padding: '10px 12px',
                  borderRadius: 'var(--q-r-md)',
                  border: '1px solid var(--q-line)',
                  background: 'var(--q-surface-1)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 6,
                }}
              >
                <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                  {`L0 所在文件夹导览（${indexDetailData.folder_guide.folder_path}）`}
                </span>
                <div style={{ fontSize: 13, lineHeight: 1.6, color: 'var(--q-text-1)' }}>
                  {indexDetailData.folder_guide.summary}
                </div>
              </div>
            ) : null}

            <div
              style={{
                padding: '12px 14px',
                borderRadius: 'var(--q-r-md)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
              data-testid="library-index-l1-summary"
            >
              <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-1)' }}>
                L1 文档全文核心摘要
              </span>
              {indexDetailData.summary ? (
                <div style={{ fontSize: 13.5, lineHeight: 1.65, color: 'var(--q-text-1)' }}>
                  {indexDetailData.summary}
                </div>
              ) : (
                <div className="q-subtle" style={{ fontSize: 13, lineHeight: 1.6 }}>
                  当前已完成标题层级结构与全文检索切片（零延迟可检索）；夜间空闲窗口将自动补全大模型摘要，也可点击右上角「重新生成摘要索引」立即生成。
                </div>
              )}
              {Array.isArray(indexDetailData.keywords) && indexDetailData.keywords.length > 0 ? (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {indexDetailData.keywords.map((kw) => (
                    <Tag key={kw}>{kw}</Tag>
                  ))}
                </div>
              ) : null}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} data-testid="library-index-l1-outline">
              <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-1)' }}>
                {`L1 章节目录树（${(indexDetailData.outline || []).length} 节）`}
              </span>
              {(indexDetailData.outline || []).length === 0 ? (
                <span className="q-subtle" style={{ fontSize: 13 }}>
                  暂无提取到的章节结构
                </span>
              ) : (
                <div
                  style={{
                    border: '1px solid var(--q-line)',
                    borderRadius: 'var(--q-r-md)',
                    overflow: 'hidden',
                  }}
                >
                  {(indexDetailData.outline || []).map((sec, idx) => (
                    <div
                      key={sec.section_id || idx}
                      style={{
                        padding: '8px 12px',
                        paddingLeft: `${12 + Math.max(0, (Number(sec.level) || 1) - 1) * 16}px`,
                        borderTop: idx > 0 ? '1px solid var(--q-line)' : 'none',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 3,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                        <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-1)' }}>
                          {sec.title || sec.section_path || `第 ${idx + 1} 节`}
                        </span>
                        <span className="q-subtle" style={{ fontSize: 11.5, fontFamily: 'var(--q-font-mono)' }}>
                          {`字偏移 ${sec.start_char}–${sec.end_char}`}
                        </span>
                      </div>
                      {sec.brief ? (
                        <span className="q-subtle" style={{ fontSize: 12.5 }}>
                          {sec.brief}
                        </span>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} data-testid="library-index-l2-chunks">
              <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-1)' }}>
                {`L2 章节检索切片（共 ${indexDetailData.total_chunks || 0} 段）`}
              </span>
              {(indexDetailData.chunks || []).length === 0 ? (
                <span className="q-subtle" style={{ fontSize: 13 }}>
                  暂无文本切片
                </span>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {(indexDetailData.chunks || []).map((ch) => (
                    <div
                      key={ch.chunk_index}
                      style={{
                        padding: '10px 12px',
                        borderRadius: 'var(--q-r-md)',
                        border: '1px solid var(--q-line)',
                        background: 'var(--q-surface-0)',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: 6,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--q-brand-text)' }}>
                          {`#${ch.chunk_index + 1} · ${ch.section_path || '正文'}`}
                        </span>
                        <span className="q-subtle" style={{ fontSize: 11.5 }}>
                          {`${(ch.chunk_text || '').length} 字`}
                        </span>
                      </div>
                      <pre
                        style={{
                          margin: 0,
                          whiteSpace: 'pre-wrap',
                          wordBreak: 'break-word',
                          fontSize: 12.5,
                          lineHeight: 1.6,
                          fontFamily: 'var(--q-font)',
                          color: 'var(--q-text-1)',
                        }}
                      >
                        {ch.chunk_text}
                      </pre>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : null}
      </Drawer>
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
