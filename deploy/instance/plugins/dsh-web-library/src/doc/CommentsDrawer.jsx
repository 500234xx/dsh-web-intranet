import React, { useEffect, useState } from 'react';
import {
  Button,
  Drawer,
  EmptyState,
  Field,
  InlineNotice,
  StatusDot,
  Tabs,
  Tag,
  Textarea,
  fmtTime,
} from '@dsh-web/ui';
import { formatBytes, formatEditorLabel } from '../libraryStyles.js';

export function CommentsDrawer({
  open,
  initialTab = 'comments',
  isOfficeDoc = false,
  doc,
  selectedQuote = '',
  onClose,
  onAddComment,
  onResolveComment,
  onRollbackVersion,
}) {
  const [tab, setTab] = useState(initialTab || 'comments');
  const [commentBody, setCommentBody] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (open) setTab(isOfficeDoc ? 'versions' : initialTab || 'comments');
  }, [open, initialTab, isOfficeDoc]);

  if (!doc) return null;
  const comments = Array.isArray(doc.comments) ? doc.comments : [];
  const versions = Array.isArray(doc.versions) ? doc.versions : [];
  const activeTab = isOfficeDoc ? 'versions' : tab;

  const handleSubmitComment = async (e) => {
    e.preventDefault();
    if (!commentBody.trim()) return;
    setSubmitting(true);
    try {
      await onAddComment({ quote_text: selectedQuote, comment_text: commentBody.trim() });
      setCommentBody('');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Drawer
      open={open}
      size="s"
      title={activeTab === 'versions' ? '历史版本' : '文档批注'}
      onClose={onClose}
      testId="library-doc-side-drawer"
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {!isOfficeDoc ? (
          <Tabs
            size="sm"
            value={activeTab}
            onChange={setTab}
            items={[
              { value: 'comments', label: '批注', count: comments.length },
              { value: 'versions', label: '历史版本', count: versions.length },
            ]}
          />
        ) : null}

        {activeTab === 'comments' ? (
          <>
            <form onSubmit={handleSubmitComment} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {selectedQuote ? (
                <div
                  className="q-subtle"
                  style={{
                    padding: '6px 10px',
                    borderRadius: 'var(--q-r-sm)',
                    background: 'var(--q-surface-1)',
                    borderLeft: '2px solid var(--q-brand)',
                  }}
                >
                  {`摘引：${selectedQuote.slice(0, 120)}`}
                </div>
              ) : null}
              <Field label="新增批注">
                <Textarea
                  rows={3}
                  value={commentBody}
                  onChange={(e) => setCommentBody(e.target.value)}
                  data-testid="doc-comment-input"
                  placeholder="输入审阅意见或修订建议…"
                />
              </Field>
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <Button type="submit" size="sm" variant="primary" busy={submitting} data-testid="doc-comment-submit">
                  添加批注
                </Button>
              </div>
            </form>

            {comments.length === 0 ? (
              <EmptyState icon="message" title="暂无批注" desc="审阅意见与讨论记录将在此处集中展示。" />
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column' }}>
                {comments.map((cm) => (
                  <div
                    key={cm.id}
                    style={{
                      padding: '12px 0',
                      borderBottom: '1px solid var(--q-line)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 6,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontWeight: 600, fontSize: 13 }}>{cm.author}</span>
                      <span className="q-subtle">{fmtTime(cm.created_at)}</span>
                    </div>
                    {cm.quote_text ? (
                      <div
                        className="q-subtle"
                        style={{
                          padding: '4px 8px',
                          background: 'var(--q-surface-1)',
                          borderLeft: '2px solid var(--q-line-strong)',
                        }}
                      >
                        {cm.quote_text}
                      </div>
                    ) : null}
                    <div style={{ fontSize: 13.5, lineHeight: '21px', color: 'var(--q-text-1)' }}>
                      {cm.comment_text}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <StatusDot tone={cm.resolved ? 'idle' : 'warn'} label={cm.resolved ? '已处理' : '待处理'} />
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => onResolveComment(cm.id, !cm.resolved)}
                      >
                        {cm.resolved ? '重新打开' : '标记已处理'}
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {isOfficeDoc ? (
              <InlineNotice tone="info" testId="oo-native-comment-hint">
                正文划词批注请直接使用编辑器上方『协作 → 批注』工具栏，自动随新版本保存
              </InlineNotice>
            ) : null}

            {versions.length === 0 ? (
              <EmptyState icon="history" title="暂无历史版本" desc="保存或在线协同修订后将自动生成版本快照。" />
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column' }}>
                {versions.map((v) => {
                  const isCurrent = v.version_no === doc.version_no;
                  return (
                    <div
                      key={v.version_no}
                      data-testid={`doc-version-row-${v.version_no}`}
                      style={{
                        padding: '12px 0',
                        borderBottom: '1px solid var(--q-line)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 10,
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span style={{ fontWeight: 600, fontSize: 13 }}>
                            {`v${v.version_no} · ${v.note || '保存记录'}`}
                          </span>
                          {isCurrent ? (
                            <Tag className="q-ver-current-tag" data-testid="doc-version-current-badge">
                              当前版本
                            </Tag>
                          ) : null}
                        </div>
                        <div className="q-subtle" style={{ marginTop: 2 }}>
                          {`${formatEditorLabel(v.editor)} · ${fmtTime(v.created_at)} · ${formatBytes(v.size_bytes)}`}
                        </div>
                      </div>
                      {doc.can_edit && !isCurrent ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          icon="history"
                          data-testid={`doc-rollback-btn-${v.version_no}`}
                          onClick={() => onRollbackVersion(v.version_no)}
                        >
                          恢复此版本
                        </Button>
                      ) : null}
                    </div>
                  );
                })}

                {!isOfficeDoc && versions.length <= 1 ? (
                  <div
                    className="q-subtle"
                    data-testid="doc-version-single-hint"
                    style={{
                      marginTop: 12,
                      padding: '10px 12px',
                      borderRadius: 'var(--q-r-md)',
                      background: 'var(--q-surface-1)',
                      border: '1px solid var(--q-line)',
                      lineHeight: '20px',
                    }}
                  >
                    编辑保存正文或采纳智能润色后，系统将自动生成新版本供随时恢复回滚
                  </div>
                ) : null}
              </div>
            )}
          </div>
        )}
      </div>
    </Drawer>
  );
}
