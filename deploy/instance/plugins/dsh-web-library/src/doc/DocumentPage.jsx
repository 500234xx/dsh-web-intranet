import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  DropdownMenu,
  Field,
  Icon,
  InlineNotice,
  Input,
  Modal,
  PolishDiffView,
  Skeleton,
  Tag,
  fmtTime,
  platformFetch,
  useConfirm,
  useDirtyGuard,
  useToast,
} from '@dsh-web/ui';
import { PBASE, extBadgeText, formatBytes, normalizeRenamedTitle } from '../libraryStyles.js';
import { CommentsDrawer } from './CommentsDrawer.jsx';
import { CsvEditor } from './CsvEditor.jsx';
import { OnlyOfficeEditor } from './OnlyOfficeEditor.jsx';
import { RichMarkdownEditor } from './RichMarkdownEditor.jsx';

function nowHHmm() {
  const parts = {};
  for (const p of new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(new Date())) {
    parts[p.type] = p.value;
  }
  return `${parts.hour === '24' ? '00' : parts.hour}:${parts.minute}`;
}

export function DocumentPage({
  docId,
  onBack,
  onDraftWithDoc,
  onCiteDoc,
  onCopyToPersonal,
  onRefreshList,
}) {
  const confirm = useConfirm();
  const toast = useToast();

  const [doc, setDoc] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState('');

  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [dirty, setDirty] = useState(false);
  const [autoSaveAt, setAutoSaveAt] = useState('');
  const [lastSavedVer, setLastSavedVer] = useState(null);
  const [saving, setSaving] = useState(false);
  const [conflictVer, setConflictVer] = useState(null);

  const [polishPrompt, setPolishPrompt] = useState('');
  const [polishing, setPolishing] = useState(false);
  const [polishDiff, setPolishDiff] = useState(null);
  const [polishErr, setPolishErr] = useState('');

  const [drawerState, setDrawerState] = useState({ open: false, tab: 'comments' });
  const [selectedQuote, setSelectedQuote] = useState('');
  const [ooReloadSeq, setOoReloadSeq] = useState(0);
  const [renameOpen, setRenameOpen] = useState(false);
  const [renameVal, setRenameVal] = useState('');
  const [renaming, setRenaming] = useState(false);
  const ooSyncTimerRef = useRef(null);

  useDirtyGuard(dirty);

  useEffect(() => {
    return () => {
      if (ooSyncTimerRef.current) clearTimeout(ooSyncTimerRef.current);
    };
  }, []);

  const draftKey = `dsh.lib.draft.${docId}`;

  const refreshMetadataSilently = useCallback(async () => {
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(docId)}`);
      if (res && res.doc) {
        setDoc(res.doc);
      }
    } catch {
      // ignore
    }
  }, [docId]);

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setLoadErr('');
    setConflictVer(null);
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(docId)}`);
      const d = res.doc;
      setDoc(d);
      setTitle(d.title || '');
      let restored = false;
      const extLow = String(d.ext || '').toLowerCase();
      const isLocalDraftDoc = extLow === '.md' || extLow === '.txt' || extLow === '.csv';
      if (d.can_edit && isLocalDraftDoc && typeof localStorage !== 'undefined') {
        try {
          const raw = localStorage.getItem(draftKey);
          if (raw) {
            const parsed = JSON.parse(raw);
            if (parsed && parsed.baseVersion === d.version_no && typeof parsed.content === 'string') {
              setContent(parsed.content);
              if (parsed.title) setTitle(parsed.title);
              setDirty(true);
              restored = true;
            }
          }
        } catch {
          // ignore
        }
      }
      if (!restored) {
        setContent(d.content_text || '');
        setDirty(false);
      }
    } catch (err) {
      setLoadErr(err.message || '读取文档失败');
    } finally {
      setLoading(false);
    }
  }, [docId, draftKey]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  const mountedRef = useRef(false);
  useEffect(() => {
    if (!doc || !doc.can_edit) return undefined;
    if (!mountedRef.current) {
      mountedRef.current = true;
      return undefined;
    }
    if (!dirty) return undefined;
    const timer = setTimeout(() => {
      try {
        localStorage.setItem(
          draftKey,
          JSON.stringify({
            baseVersion: doc.version_no,
            title,
            content,
          }),
        );
        setAutoSaveAt(nowHHmm());
      } catch {
        // ignore
      }
    }, 2000);
    return () => clearTimeout(timer);
  }, [doc, dirty, title, content, draftKey]);

  const handleOoStateChange = useCallback(
    (hasUnsavedChanges) => {
      if (hasUnsavedChanges === false) {
        if (ooSyncTimerRef.current) clearTimeout(ooSyncTimerRef.current);
        ooSyncTimerRef.current = setTimeout(() => {
          void refreshMetadataSilently();
          if (onRefreshList) onRefreshList();
        }, 800);
      }
    },
    [refreshMetadataSilently, onRefreshList],
  );

  const handleRenameBinaryDoc = async (e) => {
    if (e) e.preventDefault();
    if (!doc || !doc.can_edit || !renameVal.trim()) return;
    const nextTitle = normalizeRenamedTitle(renameVal, doc.title, false);
    if (!nextTitle || nextTitle === doc.title) {
      setRenameOpen(false);
      return;
    }
    setRenaming(true);
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}`, {
        method: 'PUT',
        body: { title: nextTitle, note: '重命名文档' },
      });
      if (res && res.doc) {
        setDoc(res.doc);
        setTitle(res.doc.title || nextTitle);
      }
      setRenameOpen(false);
      if (toast) toast(`已重命名为「${nextTitle}」`);
      if (onRefreshList) onRefreshList();
    } catch (err) {
      if (toast) toast(err.message || '重命名失败', 'danger');
    } finally {
      setRenaming(false);
    }
  };

  const handleBackClick = async () => {
    if (dirty) {
      const ok = confirm
        ? await confirm({
            title: '放弃尚未正式提交的修改？',
            body: '当前文档有未提交的修改，返回列表后将仅保留本地草稿。',
            confirmText: '确认返回',
            cancelText: '继续编辑',
            tone: 'danger',
          })
        : window.confirm('确认返回列表？');
      if (!ok) return;
    }
    if (onRefreshList) onRefreshList();
    onBack();
  };

  const handleSave = async (overrideContent, customNote) => {
    if (!doc || !doc.can_edit) return;
    const nextContent = typeof overrideContent === 'string' ? overrideContent : content;
    const saveNote = typeof customNote === 'string' && customNote ? customNote : '在线编辑保存';
    setSaving(true);
    setConflictVer(null);
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}`, {
        method: 'PUT',
        body: {
          title: title.trim() || doc.title,
          content_text: nextContent,
          base_version: doc.version_no,
          note: saveNote,
        },
      });
      setDoc(res.doc);
      setTitle(res.doc.title);
      setContent(res.doc.content_text || '');
      setDirty(false);
      setLastSavedVer(res.doc.version_no);
      try {
        localStorage.removeItem(draftKey);
      } catch {
        // ignore
      }
      if (toast) {
        toast(`已保存版本 v${res.doc.version_no}，可在「历史版本」随时恢复回滚`);
      }
      if (onRefreshList) onRefreshList();
    } catch (err) {
      if (err.status === 409) {
        setConflictVer(err.message || '检测到团队成员刚保存了新版本，请刷新核对后再提交');
      } else if (toast) {
        toast(err.message || '保存失败', 'danger');
      }
    } finally {
      setSaving(false);
    }
  };

  const handleRunPolish = async () => {
    if (!content.trim()) return;
    setPolishing(true);
    setPolishErr('');
    try {
      const res = await platformFetch(PBASE, '/api/library/ai-polish', {
        method: 'POST',
        body: {
          doc_id: doc ? doc.id : '',
          text: content,
          instruction: polishPrompt.trim() || '请按严谨精炼的公文与企业书面语润色，保持事实数据不变',
        },
      });
      setPolishDiff({
        originalText: content,
        suggestedText: res.text,
      });
    } catch (err) {
      setPolishErr(err.message || '智能润色服务调用失败');
    } finally {
      setPolishing(false);
    }
  };

  const handleAddComment = async ({ quote_text, comment_text }) => {
    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}/comments`, {
        method: 'POST',
        body: { quote_text, comment_text },
      });
      setDoc((prev) => ({
        ...prev,
        comments: [...(prev.comments || []), res.comment],
      }));
      setSelectedQuote('');
    } catch (err) {
      if (toast) toast(err.message || '发表批注失败', 'danger');
      throw err;
    }
  };

  const handleResolveComment = async (commentId, resolved) => {
    try {
      await platformFetch(PBASE, `/api/library/comments/${commentId}`, {
        method: 'PATCH',
        body: { resolved },
      });
      setDoc((prev) => ({
        ...prev,
        comments: (prev.comments || []).map((c) => (c.id === commentId ? { ...c, resolved } : c)),
      }));
    } catch (err) {
      if (toast) toast(err.message || '更新批注状态失败', 'danger');
    }
  };

  const handleRollback = async (verNo) => {
    const ok = confirm
      ? await confirm({
          title: `恢复至历史版本 v${verNo}？`,
          body: '系统将基于该历史版本生成最新一版记录，原历史记录不会丢失。',
          confirmText: '确认恢复',
          cancelText: '取消',
        })
      : window.confirm(`恢复至 v${verNo}？`);
    if (!ok) return;

    try {
      const res = await platformFetch(PBASE, `/api/library/docs/${encodeURIComponent(doc.id)}/rollback`, {
        method: 'POST',
        body: { version_no: verNo },
      });
      setDoc(res.doc);
      setTitle(res.doc.title || '');
      setContent(res.doc.content_text || '');
      setDirty(false);
      setOoReloadSeq((n) => n + 1);
      try {
        localStorage.removeItem(draftKey);
      } catch {
        // ignore
      }
      setDrawerState({ open: false, tab: 'versions' });
      if (toast) toast(`已恢复至 v${verNo}`);
      if (onRefreshList) onRefreshList();
    } catch (err) {
      if (toast) toast(err.message || '恢复失败', 'danger');
    }
  };

  if (loading) {
    return (
      <div className="q-doc-stage">
        <div className="q-doc-canvas">
          <Skeleton width="42%" height={22} />
          <Skeleton width="100%" height={320} />
        </div>
      </div>
    );
  }

  if (loadErr || !doc) {
    return (
      <div className="q-doc-stage">
        <div className="q-doc-canvas">
          <InlineNotice
            tone="danger"
            action={
              <Button size="sm" variant="secondary" onClick={onBack}>
                返回列表
              </Button>
            }
          >
            {loadErr || '未找到该文档'}
          </InlineNotice>
        </div>
      </div>
    );
  }

  const ext = String(doc.ext || '').toLowerCase();
  const isHtmlCard = ext === '.html' || ext === '.htm' || doc.preview_mode === 'card_only';
  const isOfficeDoc = ext === '.docx' || ext === '.xlsx' || ext === '.pptx';
  const isTextDoc = ext === '.md' || ext === '.txt';
  const isCsvDoc = ext === '.csv';
  const isEditableSurface = doc.can_edit && (isTextDoc || isCsvDoc);
  const rawDownloadHref = `${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/raw`;
  const previewHref = `${PBASE}/api/library/docs/${encodeURIComponent(doc.id)}/preview?v=${encodeURIComponent(doc.version_no || 1)}`;
  const commentCount = Array.isArray(doc.comments) ? doc.comments.filter((c) => !c.resolved).length : 0;
  const badge = extBadgeText(doc);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', minHeight: '100%' }} data-testid="library-document-page">
      <header className="q-doc-toolbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flex: 1 }}>
          <Button variant="ghost" size="sm" icon="chevronLeft" onClick={handleBackClick} data-testid="doc-back-btn">
            返回
          </Button>
          <span className="q-ext-badge" data-ext={badge}>
            {badge}
          </span>
          {isEditableSurface ? (
            <Input
              size="sm"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                setDirty(true);
              }}
              style={{ maxWidth: 320, fontWeight: 600 }}
            />
          ) : (
            <span
              style={{
                fontWeight: 600,
                fontSize: 14.5,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={doc.title}
            >
              {doc.title}
            </span>
          )}
          {isOfficeDoc ? (
            <Tag tone={doc.can_edit ? 'brand' : undefined}>
              {doc.can_edit ? '多人实时协同 · 自动保存' : '只读预览'}
            </Tag>
          ) : !doc.can_edit ? (
            <Tag>只读</Tag>
          ) : null}
          <Tag>{`v${doc.version_no}`}</Tag>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
          {autoSaveAt && dirty ? (
            <span className="q-subtle">{`草稿已暂存 ${autoSaveAt}`}</span>
          ) : !dirty && lastSavedVer ? (
            <Tag className="q-ver-current-tag" data-testid="doc-saved-version-feedback">
              {`已保存 v${lastSavedVer}`}
            </Tag>
          ) : null}

          <Button
            size="sm"
            variant="secondary"
            icon="penLine"
            data-testid="doc-toolbar-draft-btn"
            onClick={() => onDraftWithDoc(doc)}
          >
            用它起草
          </Button>

          {!doc.can_edit ? (
            <Button
              size="sm"
              variant="secondary"
              icon="copy"
              data-testid="doc-toolbar-copy-btn"
              onClick={() => onCopyToPersonal(doc)}
            >
              复制并编辑
            </Button>
          ) : null}

          {!isOfficeDoc ? (
            <Button
              size="sm"
              variant="ghost"
              icon="message"
              data-testid="doc-comments-btn"
              onClick={() => {
                void refreshMetadataSilently();
                setDrawerState({ open: true, tab: 'comments' });
              }}
            >
              {commentCount > 0 ? `批注 (${commentCount})` : '批注'}
            </Button>
          ) : null}

          <Button
            size="sm"
            variant="ghost"
            icon="history"
            data-testid="doc-versions-btn"
            onClick={() => {
              void refreshMetadataSilently();
              setDrawerState({ open: true, tab: 'versions' });
            }}
          >
            历史版本
          </Button>

          <DropdownMenu
            label="更多文档操作"
            trigger={
              <button
                type="button"
                className="q-lib-more-btn"
                aria-label="更多文档操作"
                title="更多文档操作"
              >
                ⋯
              </button>
            }
            items={[
              {
                key: 'cite',
                icon: 'message',
                label: '在对话中引用',
                onClick: () => onCiteDoc(doc),
              },
              doc.can_edit && !isEditableSurface
                ? {
                    key: 'rename',
                    icon: 'pencil',
                    label: '重命名',
                    onClick: () => {
                      setRenameVal(doc.title || '');
                      setRenameOpen(true);
                    },
                  }
                : null,
              doc.can_edit
                ? {
                    key: 'copy',
                    icon: 'copy',
                    label: '复制副本到我的空间',
                    onClick: () => onCopyToPersonal(doc),
                  }
                : null,
              {
                key: 'download',
                icon: 'download',
                label: '下载原件',
                onClick: () => window.open(rawDownloadHref, '_blank', 'noopener'),
              },
            ]}
          />

          {isEditableSurface ? (
            <Button
              size="sm"
              variant="primary"
              busy={saving}
              onClick={() => handleSave()}
              data-testid="doc-save-btn"
            >
              保存版本
            </Button>
          ) : null}
        </div>
      </header>

      <div className={`q-doc-stage ${isOfficeDoc ? 'q-doc-stage--flush' : ''}`.trim()}>
        {conflictVer ? (
          <div className="q-doc-canvas" style={{ marginBottom: 16 }}>
            <InlineNotice
              tone="warn"
              testId="doc-conflict-notice"
              action={
                <Button size="sm" variant="secondary" onClick={loadDetail}>
                  刷新加载最新版
                </Button>
              }
            >
              {conflictVer}
            </InlineNotice>
          </div>
        ) : null}

        {isHtmlCard ? (
          <div className="q-doc-canvas" data-testid="html-file-card">
            <div
              style={{
                padding: '28px 28px',
                borderRadius: 'var(--q-r-lg)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                display: 'flex',
                flexDirection: 'column',
                gap: 16,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                <Icon name="file" size={22} />
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--q-text-1)' }}>{doc.title}</div>
                  <div className="q-subtle">
                    {`网页文件 · ${formatBytes(doc.size_bytes)} · 更新于 ${fmtTime(doc.updated_at)}`}
                  </div>
                </div>
              </div>
              <div className="q-muted" style={{ fontSize: 13.5, lineHeight: '22px' }}>
                为保障工作台安全与阅读体验，网页格式文件不在页内直接展开代码。您可以下载原件在本地浏览器查看，或直接在对话中引用其提取正文。
              </div>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                <Button
                  variant="primary"
                  icon="download"
                  data-testid="html-card-download-btn"
                  onClick={() => window.open(rawDownloadHref, '_blank', 'noopener')}
                >
                  下载文件
                </Button>
                <Button
                  variant="secondary"
                  icon="message"
                  data-testid="html-card-cite-btn"
                  onClick={() => onCiteDoc(doc)}
                >
                  在对话中引用
                </Button>
              </div>
            </div>
          </div>
        ) : isOfficeDoc ? (
          <OnlyOfficeEditor key={`${doc.id}-r${ooReloadSeq}`} doc={doc} onSavedStateChange={handleOoStateChange} />
        ) : isTextDoc ? (
          <div className="q-doc-canvas">
            {doc.can_edit ? (
              <>
                <div
                  style={{
                    display: 'flex',
                    gap: 8,
                    alignItems: 'center',
                    flexWrap: 'wrap',
                  }}
                >
                  <Input
                    size="sm"
                    value={polishPrompt}
                    onChange={(e) => setPolishPrompt(e.target.value)}
                    data-testid="doc-polish-instruction"
                    placeholder="输入改稿要求（如：改为正式通知文风、精简冗余表述、补充条理序号）…"
                    style={{ flex: 1, minWidth: 220 }}
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    busy={polishing}
                    onClick={handleRunPolish}
                    data-testid="doc-polish-run-btn"
                  >
                    智能润色对比
                  </Button>
                </div>

                {polishErr ? (
                  <InlineNotice tone="danger" testId="doc-polish-error">
                    {polishErr}
                  </InlineNotice>
                ) : null}

                {polishDiff ? (
                  <div data-testid="doc-polish-diff">
                    <PolishDiffView
                      originalText={polishDiff.originalText}
                      suggestedText={polishDiff.suggestedText}
                      onAdopt={(nextText) => {
                        setContent(nextText);
                        setPolishDiff(null);
                        void handleSave(nextText, '采纳智能润色');
                      }}
                      onDiscard={() => setPolishDiff(null)}
                    />
                  </div>
                ) : null}

                <RichMarkdownEditor
                  value={content}
                  readOnly={false}
                  onChange={(nextMd) => {
                    setContent(nextMd);
                    setDirty(true);
                  }}
                  onSelectQuote={setSelectedQuote}
                  testId="doc-markdown-editor"
                />
              </>
            ) : (
              <div data-testid="doc-readonly-prose">
                <RichMarkdownEditor
                  value={doc.content_text || '（空白文档）'}
                  readOnly
                  onSelectQuote={setSelectedQuote}
                  testId="doc-markdown-readonly"
                />
              </div>
            )}
          </div>
        ) : isCsvDoc ? (
          <div style={{ maxWidth: 960, margin: '0 auto' }}>
            <CsvEditor
              value={content}
              readOnly={!doc.can_edit}
              onChange={(nextCsv) => {
                setContent(nextCsv);
                setDirty(true);
              }}
            />
          </div>
        ) : (
          <div className="q-doc-preview-scroll" data-testid="doc-office-preview-wrap">
            <iframe title={`${doc.title} 预览`} src={previewHref} className="q-doc-preview-iframe" />
          </div>
        )}
      </div>

      <CommentsDrawer
        open={drawerState.open}
        initialTab={drawerState.tab}
        isOfficeDoc={isOfficeDoc}
        doc={doc}
        selectedQuote={selectedQuote}
        onClose={() => setDrawerState((prev) => ({ ...prev, open: false }))}
        onAddComment={handleAddComment}
        onResolveComment={handleResolveComment}
        onRollbackVersion={handleRollback}
      />

      <Modal
        open={renameOpen}
        size="s"
        title="重命名文档"
        onClose={() => setRenameOpen(false)}
        testId="doc-rename-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRenameOpen(false)}>
              取消
            </Button>
            <Button variant="primary" busy={renaming} onClick={handleRenameBinaryDoc} data-testid="doc-rename-confirm">
              确认修改
            </Button>
          </>
        }
      >
        <form onSubmit={handleRenameBinaryDoc}>
          <Field label="文档名称" required hint="若省略文件后缀，将自动保留原文件扩展名">
            <Input
              autoFocus
              value={renameVal}
              onChange={(e) => setRenameVal(e.target.value)}
              data-testid="doc-rename-input"
              placeholder="请输入文档名称"
            />
          </Field>
        </form>
      </Modal>
    </div>
  );
}
