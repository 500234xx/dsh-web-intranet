import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  Field,
  Input,
  Modal,
  QinghengRoot,
  SearchInput,
  Segmented,
  Textarea,
  platformFetch,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { DocumentPage } from './doc/DocumentPage.jsx';
import { PBASE } from './libraryStyles.js';
import { DocTable } from './list/DocTable.jsx';
import { SpaceMembersDrawer } from './members/SpaceMembersDrawer.jsx';
import { SpaceNav } from './nav/SpaceNav.jsx';
import { SearchResults } from './search/SearchResults.jsx';

export function LibraryPage({ layout }) {
  const confirm = useConfirm();
  const toast = useToast();

  const [spaces, setSpaces] = useState([]);
  const [directoryUsers, setDirectoryUsers] = useState([]);
  const [navMode, setNavMode] = useState({ view: 'recent', sub: 'recent', spaceId: '' });
  const [parentId, setParentId] = useState('');
  const [folderStack, setFolderStack] = useState([]); // [{ id, title }]

  const [docs, setDocs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState(null);

  const [searchQ, setSearchQ] = useState('');
  const [chunkHits, setChunkHits] = useState(null);
  const [openDocId, setOpenDocId] = useState('');

  const [memberDrawerSpace, setMemberDrawerSpace] = useState(null);
  const [createModal, setCreateModal] = useState(null); // { kind: 'md'|'csv'|'folder'|'team' }
  const [modalTitle, setModalTitle] = useState('');
  const [modalDesc, setModalDesc] = useState('');
  const [creating, setCreating] = useState(false);

  const uploadInputRef = useRef(null);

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

  const loadDocs = useCallback(async () => {
    setLoading(true);
    setLoadErr(null);
    try {
      const effectiveView = navMode.view === 'recent' ? navMode.sub || 'recent' : navMode.view;
      const qs = new URLSearchParams({ view: effectiveView });
      if (navMode.view === 'space' && navMode.spaceId) {
        qs.set('space_id', navMode.spaceId);
        qs.set('parent_id', parentId || '');
      }
      const res = await platformFetch(PBASE, `/api/library/docs?${qs.toString()}`);
      setDocs(Array.isArray(res.docs) ? res.docs : []);
    } catch (err) {
      setLoadErr(err.message || '加载资料列表失败');
    } finally {
      setLoading(false);
    }
  }, [navMode, parentId]);

  useEffect(() => {
    void loadSpaces();
  }, [loadSpaces]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  const personalSpace = useMemo(() => spaces.find((s) => s.kind === 'personal') || null, [spaces]);
  const activeSpaceObj = useMemo(
    () => (navMode.view === 'space' ? spaces.find((s) => s.id === navMode.spaceId) || null : null),
    [navMode, spaces],
  );

  const writableTargetSpaceId = useMemo(() => {
    if (activeSpaceObj && activeSpaceObj.can_edit) return activeSpaceObj.id;
    return personalSpace ? personalSpace.id : '';
  }, [activeSpaceObj, personalSpace]);

  const handleSelectNav = (nextMode) => {
    setOpenDocId('');
    setParentId('');
    setFolderStack([]);
    setChunkHits(null);
    setSearchQ('');
    setNavMode(nextMode);
  };

  const handleSearchChange = (val) => {
    setSearchQ(val);
    if (!val.trim()) {
      setChunkHits(null);
    }
  };

  const handleRunSearch = async (e) => {
    if (e) e.preventDefault();
    const q = searchQ.trim();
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
      setChunkHits(Array.isArray(res.hits) ? res.hits : []);
    } catch (err) {
      if (toast) toast(err.message || '全文检索失败', 'danger');
    }
  };

  const handleClearSearch = () => {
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

  const handleDraftWithDoc = (doc) => {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('dsh:draft-with-doc', {
          detail: {
            doc: { id: doc.id, title: doc.title, ext: doc.ext || '' },
          },
        }),
      );
    }
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    }
  };

  const handleCiteDoc = (doc) => {
    if (typeof window !== 'undefined' && typeof window.__dshInsertLibraryCitation === 'function') {
      window.__dshInsertLibraryCitation({ id: doc.id, title: doc.title, ext: doc.ext || '' });
    }
    if (layout && typeof layout.closePanel === 'function') {
      layout.closePanel();
    }
    if (toast) toast(`已将《${doc.title}》附着到当前对话`);
  };

  const handleCopyToPersonal = async (doc) => {
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}/copy`, {
        method: 'POST',
        body: {},
      });
      await loadDocs();
      if (toast) toast(`已复制到「我的资料」：${res.doc.title}`);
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

  const handleUploadFiles = async (e) => {
    const files = Array.from((e.target && e.target.files) || []);
    e.target.value = '';
    if (!files.length || !writableTargetSpaceId) return;

    for (const f of files) {
      try {
        const buf = await f.arrayBuffer();
        const qs = new URLSearchParams({
          space_id: writableTargetSpaceId,
          parent_id: activeSpaceObj && activeSpaceObj.can_edit ? parentId : '',
          title: f.name,
        });
        await platformFetch(PBASE, `/api/library/docs?${qs.toString()}`, {
          method: 'POST',
          headers: { 'Content-Type': f.type || 'application/octet-stream' },
          body: buf,
        });
        if (toast) toast(`已上传：${f.name}`);
      } catch (err) {
        if (toast) toast(err.message || `上传 ${f.name} 失败`, 'danger');
      }
    }
    await loadDocs();
  };

  const handleSyncArtifacts = async () => {
    try {
      await fetch('api/dsh-web-library/scan-artifacts', {
        method: 'POST',
        credentials: 'same-origin',
      });
      await loadDocs();
      if (toast) toast('已同步工作空间最新产物');
    } catch {
      // ignore
    }
  };

  const openCreateModal = (kind) => {
    setModalTitle(
      kind === 'md'
        ? '新建在线文档'
        : kind === 'csv'
          ? '新建数据台账'
          : kind === 'folder'
            ? '新建文件夹'
            : '',
    );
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
        if (toast) toast(`已创建团队空间「${modalTitle.trim()}」`);
      } else {
        const isFolder = createModal.kind === 'folder';
        const ext = createModal.kind === 'csv' ? '.csv' : createModal.kind === 'md' ? '.md' : '';
        const res = await platformFetch(PBASE, '/api/library/docs', {
          method: 'POST',
          body: {
            space_id: writableTargetSpaceId,
            parent_id: activeSpaceObj && activeSpaceObj.can_edit ? parentId : '',
            is_folder: isFolder,
            title: modalTitle.trim(),
            ext,
            content_text:
              createModal.kind === 'csv'
                ? '事项名称,责任部门,当前进展,计划节点\n'
                : createModal.kind === 'md'
                  ? `# ${modalTitle.trim()}\n\n`
                  : '',
          },
        });
        setCreateModal(null);
        await loadDocs();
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
      : navMode.view === 'artifacts'
        ? '对话产物'
        : (activeSpaceObj && activeSpaceObj.name) || '资料库';

  return (
    <QinghengRoot style={{ height: '100%' }}>
      <div className="q-lib-shell" data-testid="dsh-library-page">
        <SpaceNav
          spaces={spaces}
          navMode={navMode}
          onSelectMode={handleSelectNav}
          canCreateInCurrent={Boolean(activeSpaceObj && activeSpaceObj.can_edit)}
          onNewMarkdown={() => openCreateModal('md')}
          onNewCsv={() => openCreateModal('csv')}
          onUploadClick={() => uploadInputRef.current && uploadInputRef.current.click()}
          onNewFolder={() => openCreateModal('folder')}
          onNewTeamSpace={() => openCreateModal('team')}
        />

        <input
          ref={uploadInputRef}
          type="file"
          multiple
          accept=".docx,.pptx,.xlsx,.pdf,.md,.csv,.txt,.html,.htm"
          style={{ display: 'none' }}
          onChange={handleUploadFiles}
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
                      value={navMode.sub || 'recent'}
                      onChange={(sub) => setNavMode({ view: 'recent', sub, spaceId: '' })}
                      items={[
                        { value: 'recent', label: '最近浏览' },
                        { value: 'shared', label: '共享资料' },
                        { value: 'starred', label: '我的收藏' },
                      ]}
                    />
                  ) : null}

                  {navMode.view === 'artifacts' ? (
                    <Button size="sm" variant="secondary" icon="refresh" onClick={handleSyncArtifacts}>
                      同步最新产物
                    </Button>
                  ) : null}

                  {activeSpaceObj && activeSpaceObj.kind === 'team' ? (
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
                </div>

                <form onSubmit={handleRunSearch} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <SearchInput
                    value={searchQ}
                    onChange={handleSearchChange}
                    placeholder="检索文档标题或正文内容…"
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
                ) : (
                  <DocTable
                    docs={docs}
                    loading={loading}
                    error={loadErr}
                    onRetry={loadDocs}
                    onOpenDoc={handleOpenRow}
                    onDraftWithDoc={handleDraftWithDoc}
                    onCiteDoc={handleCiteDoc}
                    onCopyToPersonal={handleCopyToPersonal}
                    onToggleStar={handleToggleStar}
                    onDeleteDoc={handleDeleteDoc}
                    emptyAction={
                      writableTargetSpaceId ? (
                        <div style={{ display: 'flex', gap: 8 }}>
                          <Button size="sm" variant="primary" icon="plus" onClick={() => openCreateModal('md')}>
                            新建文档
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            icon="upload"
                            onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
                          >
                            上传文件
                          </Button>
                        </div>
                      ) : null
                    }
                  />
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
          title={
            !createModal
              ? ''
              : createModal.kind === 'team'
                ? '新建团队空间'
                : createModal.kind === 'folder'
                  ? '新建文件夹'
                  : createModal.kind === 'csv'
                    ? '新建在线表格'
                    : '新建在线文档'
          }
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
            <Field label="名称" required>
              <Input
                autoFocus
                value={modalTitle}
                onChange={(e) => setModalTitle(e.target.value)}
                data-testid="library-create-title-input"
                placeholder={createModal && createModal.kind === 'team' ? '例如：季度专项推进组' : '请输入名称'}
              />
            </Field>
            {createModal && createModal.kind === 'team' ? (
              <Field label="空间说明">
                <Textarea
                  rows={2}
                  value={modalDesc}
                  onChange={(e) => setModalDesc(e.target.value)}
                  placeholder="可选：简要说明协作目标与归档范围"
                />
              </Field>
            ) : null}
          </form>
        </Modal>
      </div>
    </QinghengRoot>
  );
}
