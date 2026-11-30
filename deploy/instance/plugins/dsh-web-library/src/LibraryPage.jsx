import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  EmptyState,
  Field,
  FileDropzone,
  Input,
  Modal,
  QinghengRoot,
  SearchInput,
  Segmented,
  Tag,
  Textarea,
  platformFetch,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { DocumentPage } from './doc/DocumentPage.jsx';
import { PBASE, extBadgeText, formatKindLabel, normalizeRenamedTitle } from './libraryStyles.js';
import { DocTable } from './list/DocTable.jsx';
import { SpaceMembersDrawer } from './members/SpaceMembersDrawer.jsx';
import { SpaceNav } from './nav/SpaceNav.jsx';
import { SearchResults } from './search/SearchResults.jsx';

const CREATE_DEFAULTS = {
  docx: { modalTitle: '新建 Word 文档', defaultName: '未命名文档', ext: '.docx' },
  xlsx: { modalTitle: '新建 Excel 表格', defaultName: '未命名表格', ext: '.xlsx' },
  pptx: { modalTitle: '新建 PPT 演示', defaultName: '未命名演示文稿', ext: '.pptx' },
  md: { modalTitle: '新建在线云文档', defaultName: '未命名云文档', ext: '.md' },
  folder: { modalTitle: '新建文件夹', defaultName: '新建文件夹', ext: '' },
  team: { modalTitle: '新建项目知识库', defaultName: '', ext: '' },
};

function LibraryPageInner({ layout }) {
  const confirm = useConfirm();
  const toast = useToast();

  const [spaces, setSpaces] = useState([]);
  const [directoryUsers, setDirectoryUsers] = useState([]);
  const [navMode, setNavMode] = useState({ view: 'recent', sub: 'recent', spaceId: '' });
  const [personalSourceFilter, setPersonalSourceFilter] = useState('all'); // 'all' | 'mine' | 'artifacts'
  const [parentId, setParentId] = useState('');
  const [folderStack, setFolderStack] = useState([]);

  const [docs, setDocs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState(null);

  const [searchQ, setSearchQ] = useState('');
  const [chunkHits, setChunkHits] = useState(null);
  const [openDocId, setOpenDocId] = useState('');

  const [memberDrawerSpace, setMemberDrawerSpace] = useState(null);
  const [createModal, setCreateModal] = useState(null); // { kind: 'docx'|'xlsx'|'pptx'|'md'|'folder'|'team' }
  const [modalTitle, setModalTitle] = useState('');
  const [modalDesc, setModalDesc] = useState('');
  const [creating, setCreating] = useState(false);

  const [renameTarget, setRenameTarget] = useState(null);
  const [renameTitle, setRenameTitle] = useState('');
  const [renaming, setRenaming] = useState(false);

  const uploadInputRef = useRef(null);
  const tplUploadInputRef = useRef(null);
  const docsReqSeqRef = useRef(0);
  const searchReqSeqRef = useRef(0);
  const searchTimerRef = useRef(null);
  const scanningRef = useRef(false);
  const loadDocsRef = useRef(null);

  const loadSpaces = useCallback(async () => {
    try {
      const res = await platformFetch(PBASE, '/api/library/spaces');
      const spList = Array.isArray(res.spaces) ? res.spaces : [];
      setSpaces(spList);
      setDirectoryUsers(Array.isArray(res.directory_users) ? res.directory_users : []);
      return spList;
    } catch {
      return [];
    }
  }, []);

  const personalSpace = useMemo(() => spaces.find((s) => s.kind === 'personal') || null, [spaces]);
  const activeSpaceObj = useMemo(
    () => (navMode.view === 'space' ? spaces.find((s) => s.id === navMode.spaceId) || null : null),
    [navMode, spaces],
  );

  const isPersonalSpaceView = Boolean(activeSpaceObj && activeSpaceObj.kind === 'personal');
  const isTemplateCenterView = Boolean(activeSpaceObj && activeSpaceObj.kind === 'company_templates');
  const isTeamSpaceView = Boolean(
    activeSpaceObj && (activeSpaceObj.kind === 'dept' || activeSpaceObj.kind === 'team'),
  );
  const isWritableTeamSpace = Boolean(isTeamSpaceView && activeSpaceObj && activeSpaceObj.can_edit);

  const writableTargetSpaceId = useMemo(() => {
    if (isWritableTeamSpace && activeSpaceObj) return activeSpaceObj.id;
    return personalSpace ? personalSpace.id : '';
  }, [isWritableTeamSpace, activeSpaceObj, personalSpace]);

  const loadDocs = useCallback(async () => {
    const seq = ++docsReqSeqRef.current;
    setLoading(true);
    setLoadErr(null);
    try {
      const effectiveView = navMode.view === 'recent' ? navMode.sub || 'recent' : navMode.view;
      const qs = new URLSearchParams({ view: effectiveView });
      if (navMode.view === 'space' && navMode.spaceId) {
        qs.set('space_id', navMode.spaceId);
        qs.set('parent_id', parentId || '');
        if (personalSpace && navMode.spaceId === personalSpace.id) {
          qs.set('source_filter', personalSourceFilter || 'all');
        }
      }
      const res = await platformFetch(PBASE, `/api/library/docs?${qs.toString()}`);
      if (seq !== docsReqSeqRef.current) return;
      setDocs(Array.isArray(res.docs) ? res.docs : []);
    } catch (err) {
      if (seq !== docsReqSeqRef.current) return;
      setLoadErr(err.message || '加载资料列表失败');
    } finally {
      if (seq === docsReqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [navMode, parentId, personalSpace, personalSourceFilter]);

  loadDocsRef.current = loadDocs;

  useEffect(() => {
    void loadSpaces();
  }, [loadSpaces]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  useEffect(() => {
    return () => {
      if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    };
  }, []);

  const silentScanArtifacts = useCallback(async () => {
    if (scanningRef.current) return;
    scanningRef.current = true;
    try {
      const resp = await fetch('api/dsh-web-library/scan-artifacts', {
        method: 'POST',
        credentials: 'same-origin',
      });
      if (resp.ok) {
        const data = await resp.json().catch(() => null);
        if (data && Number(data.synced) > 0 && loadDocsRef.current) {
          await loadDocsRef.current();
        }
      }
    } catch {
      // ignore offline or mock test env
    } finally {
      scanningRef.current = false;
    }
  }, []);

  useEffect(() => {
    void silentScanArtifacts();
  }, [silentScanArtifacts]);

  useEffect(() => {
    if (isPersonalSpaceView) {
      void silentScanArtifacts();
    }
  }, [isPersonalSpaceView, silentScanArtifacts]);

  const executeSearch = useCallback(
    async (rawQuery) => {
      const q = String(rawQuery || '').trim();
      const seq = ++searchReqSeqRef.current;
      if (!q) {
        setChunkHits(null);
        return;
      }
      try {
        const sidParam =
          navMode.view === 'space' && navMode.spaceId
            ? `&space_id=${encodeURIComponent(navMode.spaceId)}`
            : '';
        const res = await platformFetch(PBASE, `/api/library/search?q=${encodeURIComponent(q)}${sidParam}`);
        if (seq !== searchReqSeqRef.current) return;
        setChunkHits(Array.isArray(res.hits) ? res.hits : []);
      } catch (err) {
        if (seq !== searchReqSeqRef.current) return;
        if (toast) toast(err.message || '全文检索失败', 'danger');
      }
    },
    [navMode, toast],
  );

  const handleSelectNav = (nextMode) => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    searchReqSeqRef.current += 1;
    setOpenDocId('');
    setParentId('');
    setFolderStack([]);
    setChunkHits(null);
    setSearchQ('');
    setPersonalSourceFilter('all');
    setNavMode(nextMode);
  };

  const handleSearchChange = (val) => {
    setSearchQ(val);
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    const trimmed = val.trim();
    if (!trimmed) {
      searchReqSeqRef.current += 1;
      setChunkHits(null);
      return;
    }
    searchTimerRef.current = setTimeout(() => {
      void executeSearch(trimmed);
    }, 300);
  };

  const handleRunSearch = async (e) => {
    if (e) e.preventDefault();
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    await executeSearch(searchQ);
  };

  const handleClearSearch = () => {
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    searchReqSeqRef.current += 1;
    setSearchQ('');
    setChunkHits(null);
  };

  const handleOpenRow = (row) => {
    if (row.is_folder) {
      setParentId(row.id);
      setFolderStack((prev) => [...prev, { id: row.id, title: row.title }]);
      return;
    }
    setOpenDocId(row.id);
  };

  const handleGoToChatForArtifact = () => {
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    } else if (layout && typeof layout.selectPanel === 'function') {
      layout.selectPanel(null);
    }
    if (typeof window !== 'undefined' && typeof window.__dshStartPresetSession === 'function') {
      void window.__dshStartPresetSession('standard');
    }
  };

  const handleDraftWithDoc = (doc) => {
    const ext = String(doc.ext || '').toLowerCase();
    const presetId =
      ext === '.docx'
        ? 'doc-writer'
        : ext === '.pptx'
          ? 'ppt-expert'
          : ext === '.xlsx' || ext === '.csv'
            ? 'data-analyst'
            : undefined;
    const displayName = doc.display_title || doc.title;
    const fromTemplate = Boolean(
      isTemplateCenterView ||
        doc.space_kind === 'company_templates' ||
        String(doc.space_id || '') === 'sp-company-templates',
    );
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    }
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('dsh:draft-with-doc', {
          detail: {
            presetId,
            fromTemplate,
            replaceTemplate: fromTemplate,
            doc: {
              id: doc.id,
              title: displayName,
              ext: doc.ext || '',
              ...(fromTemplate ? { fromTemplate: true } : {}),
            },
          },
        }),
      );
    }
    if (toast) toast(`已带入《${displayName}》，可直接输入起草要求`);
  };

  const handleCiteDoc = (doc) => {
    const displayName = doc.display_title || doc.title;
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    }
    if (typeof window !== 'undefined' && typeof window.__dshInsertLibraryCitation === 'function') {
      window.__dshInsertLibraryCitation({ id: doc.id, title: displayName, ext: doc.ext || '' });
    }
    if (toast) toast(`已将《${displayName}》带入当前对话`);
  };

  const handleAskWithSpace = (space) => {
    if (!space) return;
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    }
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('dsh:draft-with-doc', {
          detail: {
            presetId: 'kb-advisor',
            doc: {
              id: space.id,
              title: `知识库：${space.name}`,
              ext: '.kb',
              space_id: space.id,
            },
            space: { id: space.id, name: space.name },
          },
        }),
      );
    }
    if (toast) toast(`已连接「${space.name}」，可直接在对话中围绕整库资料提问`);
  };

  const handleCopyToPersonal = async (doc) => {
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}/copy`, {
        method: 'POST',
        body: {},
      });
      let targetPersonalId = (res.doc && res.doc.space_id) || (personalSpace && personalSpace.id) || '';
      if (!targetPersonalId) {
        const spList = await loadSpaces();
        const foundPersonal = spList.find((s) => s.kind === 'personal');
        targetPersonalId = foundPersonal ? foundPersonal.id : '';
      }
      if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
      searchReqSeqRef.current += 1;
      setParentId('');
      setFolderStack([]);
      setChunkHits(null);
      setSearchQ('');
      setPersonalSourceFilter('all');
      if (targetPersonalId) {
        setNavMode({ view: 'space', sub: '', spaceId: targetPersonalId });
        try {
          const qs = new URLSearchParams({
            view: 'space',
            space_id: targetPersonalId,
            parent_id: '',
            source_filter: 'all',
          });
          const listRes = await platformFetch(PBASE, `/api/library/docs?${qs.toString()}`);
          setDocs(Array.isArray(listRes.docs) ? listRes.docs : []);
        } catch {
          await loadDocs();
        }
      } else {
        await loadDocs();
      }
      if (toast) toast(`已复制到「我的空间」并打开：${res.doc.title}`);
      if (res.doc && res.doc.id) {
        setOpenDocId(res.doc.id);
      }
    } catch (err) {
      if (toast) toast(err.message || '复制文档失败', 'danger');
    }
  };

  const handleToggleStar = async (doc) => {
    const nextStar = !doc.starred;
    setDocs((prev) => prev.map((d) => (d.id === doc.id ? { ...d, starred: nextStar } : d)));
    try {
      await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}/star`, {
        method: 'POST',
        body: { starred: nextStar },
      });
    } catch {
      void loadDocs();
    }
  };

  const openRenameModal = (doc) => {
    if (!doc) return;
    setRenameTitle(doc.title || '');
    setRenameTarget(doc);
  };

  const handleConfirmRename = async (e) => {
    if (e) e.preventDefault();
    if (!renameTarget || !renameTitle.trim()) return;
    const nextTitle = normalizeRenamedTitle(renameTitle, renameTarget.title, Boolean(renameTarget.is_folder));
    if (!nextTitle || nextTitle === renameTarget.title) {
      setRenameTarget(null);
      return;
    }
    setRenaming(true);
    try {
      await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(renameTarget.id)}`, {
        method: 'PUT',
        body: { title: nextTitle, note: '重命名' },
      });
      setFolderStack((prev) => prev.map((f) => (f.id === renameTarget.id ? { ...f, title: nextTitle } : f)));
      setRenameTarget(null);
      await loadDocs();
      if (toast) toast(`已重命名为「${nextTitle}」`);
    } catch (err) {
      if (toast) toast(err.message || '重命名失败', 'danger');
    } finally {
      setRenaming(false);
    }
  };

  const handleDeleteDoc = async (doc) => {
    const ok = confirm
      ? await confirm({
          title: `删除「${doc.title}」？`,
          body: doc.is_folder
            ? '删除文件夹将同时移除其中包含的全部子文档。'
            : '删除后该文档将从当前空间列表中移除。',
          confirmText: '确认删除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`删除「${doc.title}」？`);
    if (!ok) return;

    try {
      await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}`, {
        method: 'DELETE',
      });
      await loadDocs();
      if (toast) toast(`已删除「${doc.title}」`);
    } catch (err) {
      if (toast) toast(err.message || '删除失败', 'danger');
    }
  };

  const handleUploadFileList = async (files, overrideSpaceId = '') => {
    const arr = Array.from(files || []);
    const targetSpaceId = overrideSpaceId || writableTargetSpaceId;
    if (!arr.length || !targetSpaceId) return;

    const targetParentId =
      !overrideSpaceId && (isWritableTeamSpace || isPersonalSpaceView) ? parentId : '';

    let lastDocId = '';
    for (const f of arr) {
      try {
        const buf = await f.arrayBuffer();
        const qs = new URLSearchParams({
          space_id: targetSpaceId,
          parent_id: targetParentId,
          title: f.name,
        });
        const res = await platformFetch(PBASE, `/api/library/docs?${qs.toString()}`, {
          method: 'POST',
          headers: { 'Content-Type': f.type || 'application/octet-stream' },
          body: buf,
        });
        if (res && res.doc && res.doc.id) lastDocId = res.doc.id;
        if (toast) {
          const destLabel = overrideSpaceId
            ? '模板中心'
            : isWritableTeamSpace && activeSpaceObj
              ? activeSpaceObj.name
              : '我的空间';
          toast(`已上传至「${destLabel}」：${f.name}`);
        }
      } catch (err) {
        if (toast) toast(err.message || `上传 ${f.name} 失败`, 'danger');
      }
    }
    const switchedToPersonal =
      !overrideSpaceId &&
      !isWritableTeamSpace &&
      !isPersonalSpaceView &&
      personalSpace &&
      targetSpaceId === personalSpace.id;
    if (switchedToPersonal) {
      setParentId('');
      setFolderStack([]);
      setChunkHits(null);
      setSearchQ('');
      setPersonalSourceFilter('all');
      setNavMode({ view: 'space', sub: '', spaceId: personalSpace.id });
    } else {
      await loadDocs();
    }
    if (arr.length === 1 && lastDocId && !overrideSpaceId && !isWritableTeamSpace) {
      setOpenDocId(lastDocId);
    }
  };

  const handleUploadInput = async (e) => {
    const files = Array.from((e.target && e.target.files) || []);
    e.target.value = '';
    await handleUploadFileList(files);
  };

  const handleTemplateUploadInput = async (e) => {
    const files = Array.from((e.target && e.target.files) || []);
    e.target.value = '';
    if (activeSpaceObj && activeSpaceObj.kind === 'company_templates') {
      await handleUploadFileList(files, activeSpaceObj.id);
    }
  };

  const openCreateModal = (kind) => {
    const spec = CREATE_DEFAULTS[kind] || CREATE_DEFAULTS.md;
    setModalTitle(spec.defaultName);
    setModalDesc('');
    setCreateModal({ kind });
  };

  const handleConfirmCreate = async (e) => {
    e.preventDefault();
    if (!createModal || !modalTitle.trim()) return;
    setCreating(true);
    try {
      if (createModal.kind === 'team') {
        const res = await platformFetch(PBASE, '/api/library/spaces', {
          method: 'POST',
          body: { name: modalTitle.trim(), description: modalDesc.trim() },
        });
        await loadSpaces();
        setCreateModal(null);
        if (res.space && res.space.id) {
          handleSelectNav({ view: 'space', sub: '', spaceId: res.space.id });
        }
        if (toast) toast(`已创建项目知识库「${modalTitle.trim()}」`);
      } else {
        const isFolder = createModal.kind === 'folder';
        const spec = CREATE_DEFAULTS[createModal.kind] || CREATE_DEFAULTS.md;
        const cleanTitle = modalTitle.trim();
        const targetParentId = isWritableTeamSpace || isPersonalSpaceView ? parentId : '';
        const res = await platformFetch(PBASE, '/api/library/docs', {
          method: 'POST',
          body: {
            space_id: writableTargetSpaceId,
            parent_id: targetParentId,
            is_folder: isFolder,
            title: cleanTitle,
            ext: spec.ext,
            content_text: createModal.kind === 'md' ? `# ${cleanTitle}\n\n` : '',
          },
        });
        setCreateModal(null);
        if (!isWritableTeamSpace && !isPersonalSpaceView && personalSpace && writableTargetSpaceId === personalSpace.id) {
          setParentId('');
          setFolderStack([]);
          setChunkHits(null);
          setSearchQ('');
          setPersonalSourceFilter('all');
          setNavMode({ view: 'space', sub: '', spaceId: personalSpace.id });
        } else {
          await loadDocs();
        }
        if (!isFolder && res.doc && res.doc.id) {
          setOpenDocId(res.doc.id);
        }
      }
    } catch (err) {
      if (toast) toast(err.message || '创建失败', 'danger');
    } finally {
      setCreating(false);
    }
  };

  const headingTitle =
    navMode.view === 'recent'
      ? '最近与收藏'
      : isPersonalSpaceView
        ? '我的空间'
        : isTemplateCenterView
          ? '模板中心'
          : (activeSpaceObj && activeSpaceObj.name) || '资料库';

  const modalSpec = createModal ? CREATE_DEFAULTS[createModal.kind] || CREATE_DEFAULTS.md : null;

  return (
    <div className="q-lib-shell" data-testid="dsh-library-page">
        <SpaceNav
          spaces={spaces}
          navMode={navMode}
          onSelectMode={handleSelectNav}
          isWritableTeamSpace={isWritableTeamSpace}
          canCreateFolder={Boolean(writableTargetSpaceId)}
          onNewDocx={() => openCreateModal('docx')}
          onNewXlsx={() => openCreateModal('xlsx')}
          onNewPptx={() => openCreateModal('pptx')}
          onNewMarkdown={() => openCreateModal('md')}
          onUploadClick={() => uploadInputRef.current && uploadInputRef.current.click()}
          onNewFolder={() => openCreateModal('folder')}
          onNewTeamSpace={() => openCreateModal('team')}
        />

        <input
          ref={uploadInputRef}
          type="file"
          multiple
          accept=".docx,.pptx,.xlsx,.pdf,.md,.csv,.txt,.drawio,.mm,.png,.jpg,.jpeg,.webp,.svg,.json,.py,.html,.htm"
          style={{ display: 'none' }}
          onChange={handleUploadInput}
        />
        <input
          ref={tplUploadInputRef}
          type="file"
          multiple
          accept=".docx,.pptx,.xlsx,.md"
          style={{ display: 'none' }}
          onChange={handleTemplateUploadInput}
        />

        <section className="q-lib-main">
          {openDocId ? (
            <DocumentPage
              docId={openDocId}
              onBack={() => setOpenDocId('')}
              onDraftWithDoc={handleDraftWithDoc}
              onCiteDoc={handleCiteDoc}
              onCopyToPersonal={handleCopyToPersonal}
              onRefreshList={loadDocs}
            />
          ) : (
            <>
              <header className="q-lib-topbar">
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                  <h1 style={{ margin: 0, fontSize: 18, lineHeight: '26px', fontWeight: 600 }}>
                    {headingTitle}
                  </h1>

                  {navMode.view === 'recent' ? (
                    <Segmented
                      className="q-lib-seg-prominent"
                      value={navMode.sub || 'recent'}
                      onChange={(sub) => setNavMode({ view: 'recent', sub, spaceId: '' })}
                      items={[
                        { value: 'recent', label: '最近浏览' },
                        { value: 'shared', label: '共享资料' },
                        { value: 'starred', label: '我的收藏' },
                      ]}
                    />
                  ) : null}

                  {isPersonalSpaceView ? (
                    <Segmented
                      className="q-lib-seg-prominent"
                      value={personalSourceFilter}
                      onChange={(next) => {
                        setParentId('');
                        setFolderStack([]);
                        setPersonalSourceFilter(next);
                        void silentScanArtifacts();
                      }}
                      testId="personal-source-filter"
                      items={[
                        { value: 'all', label: '全部', testId: 'personal-filter-all' },
                        { value: 'mine', label: '我创建的', testId: 'personal-filter-mine' },
                        { value: 'artifacts', label: 'AI 对话产出', testId: 'personal-filter-artifacts' },
                      ]}
                    />
                  ) : null}

                  {isTeamSpaceView ? (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <Button
                        size="sm"
                        variant="primary"
                        icon="message"
                        data-testid="space-ask-ai-btn"
                        onClick={() => handleAskWithSpace(activeSpaceObj)}
                      >
                        基于此库对话问答
                      </Button>
                      {activeSpaceObj.kind === 'team' ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          icon="users"
                          data-testid="space-members-btn"
                          onClick={() => setMemberDrawerSpace(activeSpaceObj)}
                        >
                          成员权限
                        </Button>
                      ) : null}
                      {activeSpaceObj.can_edit ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          icon="upload"
                          data-testid="space-upload-btn"
                          onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                        >
                          上传至本库
                        </Button>
                      ) : null}
                    </div>
                  ) : null}

                  {isTemplateCenterView && activeSpaceObj && activeSpaceObj.can_edit ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="upload"
                      data-testid="template-upload-btn"
                      onClick={() => tplUploadInputRef.current && tplUploadInputRef.current.click()}
                    >
                      上传公共模板
                    </Button>
                  ) : null}
                </div>

                <form onSubmit={handleRunSearch} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <SearchInput
                    value={searchQ}
                    onChange={handleSearchChange}
                    placeholder="搜索标题或文档正文关键词…"
                    style={{ width: 256 }}
                    data-testid="library-search-input"
                  />
                  <Button type="submit" size="md" variant="secondary" data-testid="library-search-submit">
                    搜索
                  </Button>
                </form>
              </header>

              <div className="q-lib-content">
                {folderStack.length > 0 && chunkHits === null ? (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      marginBottom: 12,
                      fontSize: 13,
                    }}
                  >
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setParentId('');
                        setFolderStack([]);
                      }}
                    >
                      根目录
                    </Button>
                    {folderStack.map((f, idx) => (
                      <React.Fragment key={f.id}>
                        <span className="q-sep">/</span>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setParentId(f.id);
                            setFolderStack((prev) => prev.slice(0, idx + 1));
                          }}
                        >
                          {f.title}
                        </Button>
                      </React.Fragment>
                    ))}
                  </div>
                ) : null}

                {chunkHits !== null ? (
                  <SearchResults
                    query={searchQ}
                    hits={chunkHits}
                    onOpenDocId={(did) => setOpenDocId(did)}
                    onClear={handleClearSearch}
                  />
                ) : isTemplateCenterView ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }} data-testid="library-template-gallery">
                    <div className="q-muted" style={{ fontSize: 13.5, lineHeight: '21px' }}>
                      选择常用公文、汇报演示或台账模板：点击「用它起草」直接让对话助手按此格式生成初稿，点击「复制并编辑」即可保存到我的空间在线协同修改。
                    </div>

                    {docs.filter((d) => !d.is_folder).length === 0 && !loading ? (
                      <EmptyState icon="layers" title="暂无可用模板" desc="管理员上传标准模板后将在此处展示。" />
                    ) : (
                      <div className="q-tpl-grid">
                        {docs
                          .filter((d) => !d.is_folder)
                          .map((tpl) => {
                            const badge = extBadgeText(tpl);
                            const displayName = tpl.display_title || tpl.title;
                            const usageHint =
                              tpl.description ||
                              '点击用它起草可带入对话按此版式生成内容，或复制到个人空间直接在线编辑。';
                            return (
                              <article
                                key={tpl.id}
                                className="q-tpl-card"
                                data-testid={`template-card-${tpl.id}`}
                              >
                                <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                                  <div className="q-tpl-card__head">
                                    <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                                      <span className="q-ext-badge" data-ext={badge}>
                                        {badge}
                                      </span>
                                      <Tag>{formatKindLabel(tpl)}</Tag>
                                    </div>
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      onClick={() => handleOpenRow(tpl)}
                                    >
                                      {tpl.can_edit ? '在线编辑模板' : '预览版式'}
                                    </Button>
                                  </div>
                                  <h3
                                    className="q-tpl-card__title"
                                    onClick={() => handleOpenRow(tpl)}
                                    title={tpl.title}
                                  >
                                    {displayName}
                                  </h3>
                                  <p className="q-tpl-card__desc">{usageHint}</p>
                                </div>

                                <div className="q-tpl-card__actions">
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    icon="penLine"
                                    data-testid={`doc-draft-btn-${tpl.id}`}
                                    onClick={() => handleDraftWithDoc(tpl)}
                                  >
                                    用它起草
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    icon="copy"
                                    data-testid={`tpl-copy-btn-${tpl.id}`}
                                    onClick={() => handleCopyToPersonal(tpl)}
                                  >
                                    复制并编辑
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    icon="download"
                                    data-testid={`tpl-download-btn-${tpl.id}`}
                                    onClick={() =>
                                      window.open(
                                        `${PBASE}/api/library/docs/${encodeURIComponent(tpl.id)}/raw`,
                                        '_blank',
                                        'noopener',
                                      )
                                    }
                                  >
                                    下载
                                  </Button>
                                </div>
                              </article>
                            );
                          })}
                      </div>
                    )}
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
                    {isPersonalSpaceView && personalSourceFilter === 'artifacts' && docs.length > 0 ? (
                      <div className="q-lib-artifact-strip" data-testid="personal-artifacts-guide">
                        <span>
                          在对话工作台让公文专员、PPT 专家或数据分析专家生成的文档会自动归集到这里
                        </span>
                        <Button
                          size="sm"
                          variant="secondary"
                          icon="message"
                          data-testid="goto-chat-generate-strip-btn"
                          onClick={handleGoToChatForArtifact}
                        >
                          去对话让 AI 生成文档
                        </Button>
                      </div>
                    ) : isPersonalSpaceView && personalSourceFilter !== 'artifacts' ? (
                      <FileDropzone
                        label="拖拽办公文件到此处，或点击上传至我的空间"
                        hint="支持 Word (.docx)、Excel (.xlsx)、PPT (.pptx)、PDF、图片、数据与云文档 (.md)，对话上传附件与 AI 生成交付物也会自动归集到这里"
                        accept=".docx,.pptx,.xlsx,.pdf,.md,.csv,.txt,.drawio,.mm,.png,.jpg,.jpeg,.webp,.svg,.json,.py,.html,.htm"
                        multiple
                        onFiles={(fileList) => handleUploadFileList(fileList)}
                        testId="personal-upload-dropzone"
                      />
                    ) : null}

                    <DocTable
                      docs={docs}
                      loading={loading}
                      error={loadErr}
                      hideSpaceColumn={isPersonalSpaceView || isTeamSpaceView}
                      inPersonalSpace={isPersonalSpaceView}
                      onRetry={loadDocs}
                      onOpenDoc={handleOpenRow}
                      onDraftWithDoc={handleDraftWithDoc}
                      onCiteDoc={handleCiteDoc}
                      onCopyToPersonal={handleCopyToPersonal}
                      onToggleStar={handleToggleStar}
                      onRenameDoc={openRenameModal}
                      onDeleteDoc={handleDeleteDoc}
                      emptyTitle={
                        isPersonalSpaceView && personalSourceFilter === 'artifacts'
                          ? '暂无 AI 对话产出文档'
                          : '当前列表暂无资料'
                      }
                      emptyDesc={
                        isPersonalSpaceView && personalSourceFilter === 'artifacts'
                          ? '在对话工作台让公文专员、PPT 专家或数据分析专家生成的文档会自动归集到这里'
                          : '可点击左上角新建 Word / Excel / PPT / 在线云文档，或直接拖拽上传本地办公文件。'
                      }
                      emptyAction={
                        isPersonalSpaceView && personalSourceFilter === 'artifacts' ? (
                          <Button
                            size="sm"
                            variant="primary"
                            icon="message"
                            data-testid="goto-chat-generate-btn"
                            onClick={handleGoToChatForArtifact}
                          >
                            去对话让 AI 生成文档
                          </Button>
                        ) : writableTargetSpaceId ? (
                          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
                            <Button size="sm" variant="primary" icon="plus" onClick={() => openCreateModal('docx')}>
                              新建 Word 文档
                            </Button>
                            <Button size="sm" variant="secondary" icon="penLine" onClick={() => openCreateModal('md')}>
                              新建在线云文档
                            </Button>
                            <Button
                              size="sm"
                              variant="secondary"
                              icon="upload"
                              onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                            >
                              {isWritableTeamSpace ? '上传至本库' : '上传至我的空间'}
                            </Button>
                          </div>
                        ) : null
                      }
                    />
                  </div>
                )}
              </div>
            </>
          )}
        </section>

        <SpaceMembersDrawer
          space={memberDrawerSpace}
          directoryUsers={directoryUsers}
          onClose={() => setMemberDrawerSpace(null)}
        />

        <Modal
          open={Boolean(createModal)}
          size="s"
          title={modalSpec ? modalSpec.modalTitle : ''}
          onClose={() => setCreateModal(null)}
          testId="library-create-modal"
          footer={
            <>
              <Button variant="ghost" onClick={() => setCreateModal(null)}>
                取消
              </Button>
              <Button
                variant="primary"
                busy={creating}
                onClick={handleConfirmCreate}
                data-testid="library-create-confirm-btn"
              >
                确认创建
              </Button>
            </>
          }
        >
          <form onSubmit={handleConfirmCreate} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <Field
              label="名称"
              required
              hint={
                createModal && createModal.kind !== 'team'
                  ? `保存至：${isWritableTeamSpace && activeSpaceObj ? activeSpaceObj.name : '我的空间'}`
                  : undefined
              }
            >
              <Input
                autoFocus
                value={modalTitle}
                onChange={(e) => setModalTitle(e.target.value)}
                data-testid="library-create-title-input"
                placeholder={
                  createModal && createModal.kind === 'team' ? '例如：迎峰度冬专项知识库' : '请输入名称'
                }
              />
            </Field>
            {createModal && createModal.kind === 'team' ? (
              <Field label="知识库简介">
                <Textarea
                  rows={2}
                  value={modalDesc}
                  onChange={(e) => setModalDesc(e.target.value)}
                  placeholder="可选：简要说明项目协作背景与资料范围"
                />
              </Field>
            ) : null}
          </form>
        </Modal>

        <Modal
          open={Boolean(renameTarget)}
          size="s"
          title={renameTarget && renameTarget.is_folder ? '重命名文件夹' : '重命名文档'}
          onClose={() => setRenameTarget(null)}
          testId="library-rename-modal"
          footer={
            <>
              <Button variant="ghost" onClick={() => setRenameTarget(null)}>
                取消
              </Button>
              <Button
                variant="primary"
                busy={renaming}
                onClick={handleConfirmRename}
                data-testid="library-rename-confirm-btn"
              >
                确认修改
              </Button>
            </>
          }
        >
          <form onSubmit={handleConfirmRename}>
            <Field
              label="新名称"
              required
              hint={renameTarget && !renameTarget.is_folder ? '若省略文件后缀，将自动保留原文件扩展名' : undefined}
            >
              <Input
                autoFocus
                value={renameTitle}
                onChange={(e) => setRenameTitle(e.target.value)}
                data-testid="library-rename-input"
                placeholder="请输入新名称"
              />
            </Field>
          </form>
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
