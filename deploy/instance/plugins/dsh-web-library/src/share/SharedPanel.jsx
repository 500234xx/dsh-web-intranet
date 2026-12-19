import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, DataTable, Icon, Input, Modal, Tag, fmtTime, platformFetch, useConfirm, useToast } from '@dsh-web/ui';
import { extBadgeText, formatBytes } from '../libraryStyles.js';

/**
 * 资料库「共享协同」面板（我共享的 / 与我共享 + 共享文件夹协同上传/新建/打开/另存）。
 */
export function SharedPanel({
  scope = 'owned', // 'owned' | 'shared_with_me'
  sharesData = { owned: [], shared_with_me: [] },
  loading = false,
  readOnly = false,
  onReloadShares,
  onEditShareAcl,
  onOpenCollab,
  onSavedToPersonal,
}) {
  const confirm = useConfirm();
  const toast = useToast();
  const [activeFolder, setActiveFolder] = useState(null);
  const [folderFiles, setFolderFiles] = useState([]);
  const [folderRole, setFolderRole] = useState('viewer');
  const [filesLoading, setFilesLoading] = useState(false);
  const [filesErr, setFilesErr] = useState('');

  const [newDocModal, setNewDocModal] = useState(null); // { docType: 'docx' | 'xlsx' }
  const [newDocTitle, setNewDocTitle] = useState('');
  const [newDocBusy, setNewDocBusy] = useState(false);
  const [uploadBusy, setUploadBusy] = useState(false);
  const fileInputRef = useRef(null);

  useEffect(() => {
    setActiveFolder(null);
    setFolderFiles([]);
    setFilesErr('');
  }, [scope]);

  const loadFolderFiles = useCallback(async (share) => {
    if (!share?.share_id) return;
    setFilesLoading(true);
    setFilesErr('');
    try {
      const res = await platformFetch(
        '/services/platform',
        `/api/library/shares/${encodeURIComponent(share.share_id)}/files`,
      );
      setFolderFiles(Array.isArray(res?.files) ? res.files : []);
      setFolderRole(res?.my_role || share.my_role || 'viewer');
    } catch (err) {
      setFilesErr(err?.message || '读取共享文件夹内容失败');
    } finally {
      setFilesLoading(false);
    }
  }, []);

  const handleOpenShare = (share) => {
    if (share.kind === 'folder') {
      setActiveFolder(share);
      void loadFolderFiles(share);
      return;
    }
    if (share.collab_id) {
      onOpenCollab({
        collabId: share.collab_id,
        title: share.title,
        readOnly: readOnly || share.my_role === 'viewer',
        shareId: share.share_id,
      });
      return;
    }
    // 非办公单文件直接打开受控共享文件流
    void loadFolderFiles(share).then(() => setActiveFolder(share));
  };

  const handleRevoke = async (share) => {
    const ok = await confirm({
      title: `收回「${share.title}」的共享？`,
      body: '收回后其他协作成员将立即失去访问权限，已产生的文档与编辑成果继续完整保留在您的个人资料中。',
      confirmText: '确认收回',
      danger: true,
    });
    if (!ok) return;
    try {
      await platformFetch(
        '/services/platform',
        `/api/library/shares/${encodeURIComponent(share.share_id)}`,
        { method: 'DELETE' },
      );
      toast?.('已收回共享权限');
      if (activeFolder?.share_id === share.share_id) setActiveFolder(null);
      if (onReloadShares) await onReloadShares();
    } catch (err) {
      toast?.(err?.message || '收回共享失败', 'danger');
    }
  };

  const handleSaveCollabToLibrary = async (collabId, title) => {
    try {
      const res = await platformFetch(
        '/services/platform',
        `/api/open/v1/collab/docs/${encodeURIComponent(collabId)}/save-to-library`,
        { method: 'POST', body: { filename: title } },
      );
      toast?.(`已另存副本至个人资料库：${res?.rel_path || title}`);
      if (onSavedToPersonal) onSavedToPersonal();
    } catch (err) {
      toast?.(err?.message || '另存个人资料库失败', 'danger');
    }
  };

  const handleSaveShareFileToLibrary = async (shareId, fileRec) => {
    try {
      const res = await platformFetch(
        '/services/platform',
        `/api/library/shares/${encodeURIComponent(shareId)}/files/${encodeURIComponent(fileRec.file_id)}/save-to-library`,
        { method: 'POST', body: { filename: fileRec.title } },
      );
      toast?.(`已另存副本至个人资料库：${res?.rel_path || fileRec.title}`);
      if (onSavedToPersonal) onSavedToPersonal();
    } catch (err) {
      toast?.(err?.message || '另存个人资料库失败', 'danger');
    }
  };

  const handleUploadToSharedFolder = async (ev) => {
    const files = Array.from(ev?.target?.files || []);
    if (ev?.target) ev.target.value = '';
    if (!files.length || !activeFolder) return;
    setUploadBusy(true);
    try {
      for (const f of files) {
        const fd = new FormData();
        fd.append('file', f);
        fd.append('filename', f.name);
        await platformFetch(
          '/services/platform',
          `/api/library/shares/${encodeURIComponent(activeFolder.share_id)}/files`,
          { method: 'POST', body: fd },
        );
      }
      toast?.(`已上传 ${files.length} 个文件至共享文件夹`);
      await loadFolderFiles(activeFolder);
      if (onReloadShares) void onReloadShares();
    } catch (err) {
      toast?.(err?.message || '上传共享文件失败', 'danger');
    } finally {
      setUploadBusy(false);
    }
  };

  const handleCreateBlankDoc = async (ev) => {
    if (ev) ev.preventDefault();
    if (!activeFolder || !newDocModal || newDocBusy) return;
    const clean = newDocTitle.trim();
    if (!clean) return;
    setNewDocBusy(true);
    try {
      const res = await platformFetch(
        '/services/platform',
        `/api/library/shares/${encodeURIComponent(activeFolder.share_id)}/files`,
        {
          method: 'POST',
          body: {
            mode: 'create_blank',
            doc_type: newDocModal.docType,
            title: clean,
          },
        },
      );
      setNewDocModal(null);
      setNewDocTitle('');
      await loadFolderFiles(activeFolder);
      if (res?.file?.collab_id) {
        onOpenCollab({
          collabId: res.file.collab_id,
          title: res.file.title,
          readOnly: false,
          shareId: activeFolder.share_id,
        });
      }
    } catch (err) {
      toast?.(err?.message || '新建协同文档失败', 'danger');
    } finally {
      setNewDocBusy(false);
    }
  };

  const handleDeleteSharedFile = async (fileRec) => {
    if (!activeFolder) return;
    const ok = await confirm({
      title: `移除共享文件「${fileRec.title}」？`,
      body: '移除后该文件将不再展示于共享文件夹内。',
      confirmText: '确认移除',
      danger: true,
    });
    if (!ok) return;
    try {
      await platformFetch(
        '/services/platform',
        `/api/library/shares/${encodeURIComponent(activeFolder.share_id)}/files/${encodeURIComponent(fileRec.file_id)}`,
        { method: 'DELETE' },
      );
      toast?.('已移除共享文件');
      await loadFolderFiles(activeFolder);
    } catch (err) {
      toast?.(err?.message || '移除共享文件失败', 'danger');
    }
  };

  if (activeFolder) {
    const canWrite = !readOnly && (folderRole === 'owner' || folderRole === 'editor');
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="shared-folder-detail">
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            flexWrap: 'wrap',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Button size="sm" variant="ghost" onClick={() => setActiveFolder(null)}>
              ← 返回列表
            </Button>
            <Icon name="folder" size={16} style={{ color: 'var(--q-brand)' }} />
            <strong>{activeFolder.title}</strong>
            <Tag>{canWrite ? '可协同编辑' : '仅查看'}</Tag>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {canWrite ? (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  style={{ display: 'none' }}
                  onChange={handleUploadToSharedFolder}
                />
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setNewDocTitle('');
                    setNewDocModal({ docType: 'docx' });
                  }}
                  data-testid="shared-folder-new-docx-btn"
                >
                  新建协同文档
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setNewDocTitle('');
                    setNewDocModal({ docType: 'xlsx' });
                  }}
                  data-testid="shared-folder-new-xlsx-btn"
                >
                  新建协同表格
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  icon="upload"
                  busy={uploadBusy}
                  onClick={() => fileInputRef.current?.click()}
                  data-testid="shared-folder-upload-btn"
                >
                  上传文件
                </Button>
              </>
            ) : null}
            {!readOnly && folderRole === 'owner' ? (
              <Button size="sm" variant="ghost" onClick={() => onEditShareAcl?.(activeFolder)}>
                调整成员
              </Button>
            ) : null}
          </div>
        </div>

        <DataTable
          rowKey="file_id"
          loading={filesLoading}
          error={filesErr || null}
          onRetry={() => void loadFolderFiles(activeFolder)}
          rows={folderFiles}
          emptyTitle="该共享文件夹暂无文件"
          emptyDesc={canWrite ? '可点击上方「新建协同文档」「新建协同表格」或「上传文件」与大家共同沉淀。' : '当前尚无已上传文件。'}
          ariaLabel="共享文件夹文件列表"
          testId="shared-folder-files-table"
          columns={[
            {
              key: 'title',
              title: '名称',
              render: (row) => {
                const badge = extBadgeText(row);
                return (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span className="q-ext-badge" data-ext={badge}>
                      {badge}
                    </span>
                    <span style={{ fontWeight: 500 }}>{row.title}</span>
                    {row.is_collab ? <Tag tone="brand">多人实时协同</Tag> : null}
                  </div>
                );
              },
            },
            {
              key: 'size_bytes',
              title: '大小',
              width: '104px',
              align: 'right',
              render: (row) => <span className="q-subtle">{formatBytes(row.size_bytes)}</span>,
            },
            {
              key: 'updated_by',
              title: '最近修改人',
              width: '120px',
              render: (row) => <span className="q-muted">{row.updated_by || row.uploaded_by || '—'}</span>,
            },
            {
              key: 'updated_at',
              title: '更新时间',
              width: '148px',
              render: (row) => <span className="q-subtle">{fmtTime(row.updated_at)}</span>,
            },
            {
              key: 'actions',
              title: '操作',
              isActions: true,
              alwaysShowActions: true,
              render: (row) => {
                const dlUrl = `/services/platform/api/library/shares/${encodeURIComponent(activeFolder.share_id)}/files/${encodeURIComponent(row.file_id)}/download`;
                return (
                  <div className="q-actions">
                    {row.collab_id ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() =>
                          onOpenCollab({
                            collabId: row.collab_id,
                            title: row.title,
                            readOnly: !canWrite,
                            shareId: activeFolder.share_id,
                          })
                        }
                      >
                        {canWrite ? '协同编辑' : '只读查看'}
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => window.open(`${dlUrl}?inline=1`, '_blank', 'noopener')}
                      >
                        预览/下载
                      </Button>
                    )}
                    {!readOnly ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => void handleSaveShareFileToLibrary(activeFolder.share_id, row)}
                      >
                        另存个人库
                      </Button>
                    ) : null}
                    {canWrite ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => void handleDeleteSharedFile(row)}
                      >
                        移除
                      </Button>
                    ) : null}
                  </div>
                );
              },
            },
          ]}
        />

        <Modal
          open={Boolean(newDocModal)}
          size="s"
          title={newDocModal?.docType === 'xlsx' ? '新建多人协同表格（.xlsx）' : '新建多人协同文档（.docx）'}
          onClose={() => setNewDocModal(null)}
          footer={
            <>
              <Button variant="ghost" onClick={() => setNewDocModal(null)}>
                取消
              </Button>
              <Button variant="primary" busy={newDocBusy} onClick={handleCreateBlankDoc}>
                新建并打开
              </Button>
            </>
          }
        >
          <form onSubmit={handleCreateBlankDoc}>
            <Input
              autoFocus
              value={newDocTitle}
              onChange={(e) => setNewDocTitle(e.target.value)}
              placeholder={newDocModal?.docType === 'xlsx' ? '例如：班组任务分工表' : '例如：专题汇报材料'}
            />
          </form>
        </Modal>
      </div>
    );
  }

  const rows = scope === 'owned' ? sharesData.owned || [] : sharesData.shared_with_me || [];
  return (
    <DataTable
      rowKey="share_id"
      loading={loading}
      rows={rows}
      onRowClick={handleOpenShare}
      emptyTitle={scope === 'owned' ? '您暂未发起任何共享' : '暂无他人与您共享的资料'}
      emptyDesc={
        scope === 'owned'
          ? '可在「我的资料」中对任意办公文档（.docx/.xlsx）或文件夹点击「发起共享」，实时协同编辑。'
          : '同事向您或您所在部门共享文档或文件夹后，将自动出现在这里。'
      }
      ariaLabel={scope === 'owned' ? '我共享的列表' : '与我共享的列表'}
      testId={scope === 'owned' ? 'library-shares-owned-table' : 'library-shares-received-table'}
      columns={[
        {
          key: 'title',
          title: '名称',
          render: (row) => (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Icon name={row.kind === 'folder' ? 'folder' : 'file'} size={15} style={{ color: 'var(--q-brand)' }} />
              <span style={{ fontWeight: 500 }}>{row.title}</span>
              <Tag>{row.kind === 'folder' ? `共享文件夹 · ${row.file_count || 0} 项` : '协同文档'}</Tag>
            </div>
          ),
        },
        {
          key: 'owner_username',
          title: scope === 'owned' ? '已授权人数' : '属主 / 我的权限',
          width: '180px',
          render: (row) =>
            scope === 'owned' ? (
              <span className="q-muted">{`${(row.acl || []).length} 人`}</span>
            ) : (
              <span className="q-muted">
                {row.owner_username} · {row.my_role === 'editor' ? '可协同编辑' : '仅查看'}
              </span>
            ),
        },
        {
          key: 'updated_at',
          title: '最近更新',
          width: '148px',
          render: (row) => <span className="q-subtle">{fmtTime(row.updated_at)}</span>,
        },
        {
          key: 'actions',
          title: '操作',
          isActions: true,
          alwaysShowActions: true,
          render: (row) => (
            <div className="q-actions" onClick={(e) => e.stopPropagation()}>
              <Button size="sm" variant="secondary" onClick={() => handleOpenShare(row)}>
                {row.kind === 'folder' ? '打开文件夹' : readOnly || row.my_role === 'viewer' ? '只读查看' : '协同编辑'}
              </Button>
              {!readOnly && row.collab_id ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => void handleSaveCollabToLibrary(row.collab_id, row.title)}
                >
                  另存个人库
                </Button>
              ) : null}
              {!readOnly && scope === 'owned' ? (
                <>
                  <Button size="sm" variant="ghost" onClick={() => onEditShareAcl?.(row)}>
                    成员
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => void handleRevoke(row)}>
                    收回
                  </Button>
                </>
              ) : null}
            </div>
          ),
        },
      ]}
    />
  );
}
