import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  DropdownMenu,
  Icon,
  InlineNotice,
  Segmented,
  Skeleton,
  Tag,
  Textarea,
  fmtTime,
  useConfirm,
  useDirtyGuard,
  useToast,
} from '@dsh-web/ui';
import {
  extBadgeText,
  formatBytes,
  libraryFetch,
  workbenchButtonLabel,
} from '../libraryStyles.js';
import { CsvEditor } from './CsvEditor.jsx';
import { RichMarkdownEditor } from './RichMarkdownEditor.jsx';

function XlsxStructuredPreview({ sheets = [] }) {
  const [sheetIdx, setSheetIdx] = useState(0);
  const active = sheets[sheetIdx] || sheets[0];

  if (!sheets.length || !active) {
    return <div className="q-subtle">该工作簿暂无可展示的数据单元格。</div>;
  }

  const rows = active.rows || [];
  const header = rows[0] || [];
  const body = rows.slice(1);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }} data-testid="doc-xlsx-preview">
      {sheets.length > 1 ? (
        <div>
          <Segmented
            value={String(sheetIdx)}
            onChange={(v) => setSheetIdx(Number(v))}
            items={sheets.map((s, idx) => ({
              value: String(idx),
              label: s.name || `工作表 ${idx + 1}`,
            }))}
          />
        </div>
      ) : null}

      {rows.length === 0 ? (
        <div className="q-subtle">{`工作表「${active.name}」当前为空。点击右上角「在工作台 Univer 中深度编辑」可直接填写表格与公式。`}</div>
      ) : (
        <div className="q-table-wrap">
          <table className="q-table q-table--compact">
            <thead>
              <tr>
                {header.map((cell, cIdx) => (
                  <th key={cIdx}>{cell || `列 ${cIdx + 1}`}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {body.map((r, rIdx) => (
                <tr key={rIdx} className="q-row">
                  {r.map((cell, cIdx) => (
                    <td key={cIdx}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {active.truncated ? (
        <div className="q-subtle">
          快速预览展示前 160 行数据；如需完整编辑、筛选或公式重算，请点击右上角「在工作台 Univer 中深度编辑」。
        </div>
      ) : null}
    </div>
  );
}

function DocxStructuredPreview({ blocks = [] }) {
  if (!blocks.length) {
    return (
      <div className="q-doc-paper" data-testid="doc-docx-preview">
        <div className="q-subtle">当前文档尚无正文段落，点击右上角「在工作台 Univer 中深度编辑」即可排版撰写。</div>
      </div>
    );
  }

  return (
    <article className="q-doc-paper" data-testid="doc-docx-preview">
      {blocks.map((b, idx) => {
        if (b.kind === 'heading') {
          if (b.level === 1) {
            return (
              <h1 key={idx} style={{ fontSize: 22, lineHeight: '32px', margin: '0 0 14px', fontWeight: 700 }}>
                {b.text}
              </h1>
            );
          }
          if (b.level === 2) {
            return (
              <h2 key={idx} style={{ fontSize: 18, lineHeight: '28px', margin: '18px 0 10px', fontWeight: 600 }}>
                {b.text}
              </h2>
            );
          }
          return (
            <h3 key={idx} style={{ fontSize: 16, lineHeight: '26px', margin: '14px 0 8px', fontWeight: 600 }}>
              {b.text}
            </h3>
          );
        }
        if (b.kind === 'table' && Array.isArray(b.rows) && b.rows.length > 0) {
          const head = b.rows[0] || [];
          const rest = b.rows.slice(1);
          return (
            <div key={idx} className="q-table-wrap" style={{ margin: '14px 0' }}>
              <table className="q-table q-table--compact">
                <thead>
                  <tr>
                    {head.map((c, ci) => (
                      <th key={ci}>{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rest.map((r, ri) => (
                    <tr key={ri} className="q-row">
                      {r.map((c, ci) => (
                        <td key={ci}>{c}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        return (
          <p key={idx} style={{ margin: '0 0 12px', whiteSpace: 'pre-wrap' }}>
            {b.text}
          </p>
        );
      })}
    </article>
  );
}

function PptxStructuredPreview({ slides = [] }) {
  if (!slides.length) {
    return <div className="q-subtle">该演示文稿暂无幻灯片内容。</div>;
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }} data-testid="doc-pptx-preview">
      {slides.map((s) => (
        <section
          key={s.index}
          style={{
            padding: '22px 26px',
            borderRadius: 'var(--q-r-lg)',
            border: '1px solid var(--q-line)',
            background: 'var(--q-surface-1)',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Tag>{`第 ${s.index} 页`}</Tag>
            <span style={{ fontSize: 16, fontWeight: 600, color: 'var(--q-text-1)' }}>{s.title}</span>
          </div>
          {Array.isArray(s.bullets) && s.bullets.length > 0 ? (
            <ul style={{ margin: 0, paddingLeft: 20, lineHeight: '25px', fontSize: 14.5, color: 'var(--q-text-2)' }}>
              {s.bullets.map((line, li) => (
                <li key={li}>{line}</li>
              ))}
            </ul>
          ) : null}
          {Array.isArray(s.tables) &&
            s.tables.map((tbl, ti) => (
              <div key={ti} className="q-table-wrap">
                <table className="q-table q-table--compact">
                  <tbody>
                    {tbl.map((r, ri) => (
                      <tr key={ri} className="q-row">
                        {r.map((c, ci) => (
                          <td key={ci}>{c}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
        </section>
      ))}
    </div>
  );
}

export function DocumentPage({
  relPath,
  onBack,
  onOpenWorkbench,
  onCiteFile,
  onDraftWithFile,
  onMoveItem,
  onRenameItem,
  onDeleteItem,
  onSaved,
}) {
  const confirm = useConfirm();
  const toast = useToast();

  const [doc, setDoc] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadErr, setLoadErr] = useState('');

  const [content, setContent] = useState('');
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  useDirtyGuard(dirty);

  const loadFile = useCallback(async () => {
    setLoading(true);
    setLoadErr('');
    try {
      const data = await libraryFetch(`read?path=${encodeURIComponent(relPath)}`);
      setDoc(data);
      setContent(typeof data.content === 'string' ? data.content : '');
      setDirty(false);
    } catch (err) {
      setLoadErr(err.message || '读取文件失败');
    } finally {
      setLoading(false);
    }
  }, [relPath]);

  useEffect(() => {
    void loadFile();
  }, [loadFile]);

  const handleBackClick = async () => {
    if (dirty) {
      const ok = confirm
        ? await confirm({
            title: '放弃尚未保存的修改？',
            body: '当前文本修改尚未点击「保存修改」写入资料库，确认直接返回列表吗？',
            confirmText: '确认返回',
            cancelText: '继续编辑',
            tone: 'danger',
          })
        : window.confirm('放弃未保存的修改并返回？');
      if (!ok) return;
    }
    onBack();
  };

  const handleSave = async () => {
    if (!doc || !doc.editable) return;
    setSaving(true);
    try {
      const res = await libraryFetch('write', {
        method: 'PUT',
        body: { path: doc.relPath, content },
      });
      if (res && res.file) {
        setDoc((prev) => ({ ...prev, ...res.file }));
      }
      setDirty(false);
      if (toast) toast('已保存修改');
      if (onSaved) onSaved();
    } catch (err) {
      if (toast) toast(err.message || '保存失败', 'danger');
    } finally {
      setSaving(false);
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
                返回目录
              </Button>
            }
          >
            {loadErr || '未找到该文件'}
          </InlineNotice>
        </div>
      </div>
    );
  }

  const badge = extBadgeText(doc);
  const downloadHref = `api/dsh-web-library/download?path=${encodeURIComponent(doc.relPath)}`;
  const inlineMediaHref = `${downloadHref}&inline=1`;
  const isWideMode = doc.mode === 'xlsx' || doc.mode === 'csv' || doc.mode === 'pptx';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', minHeight: '100%' }} data-testid="library-document-page">
      <header className="q-doc-toolbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flex: 1 }}>
          <Button
            variant="ghost"
            size="sm"
            icon="chevronLeft"
            onClick={handleBackClick}
            data-testid="doc-back-btn"
          >
            返回列表
          </Button>
          <span className="q-ext-badge" data-ext={badge}>
            {badge}
          </span>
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
          {doc.parentPath ? <Tag icon="folder">{doc.parentPath}</Tag> : null}
          <span className="q-subtle q-nowrap">{formatBytes(doc.size_bytes)}</span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0, flexWrap: 'wrap' }}>
          <Button
            size="sm"
            variant={doc.editable ? 'secondary' : 'primary'}
            icon="external"
            data-testid="doc-open-workbench-btn"
            onClick={() => onOpenWorkbench(doc)}
          >
            {workbenchButtonLabel(doc.ext)}
          </Button>

          <Button
            size="sm"
            variant="secondary"
            icon="message"
            data-testid="doc-cite-btn"
            onClick={() => onCiteFile(doc)}
          >
            在对话中引用
          </Button>

          {doc.editable ? (
            <Button
              size="sm"
              variant="primary"
              busy={saving}
              disabled={!dirty}
              onClick={handleSave}
              data-testid="doc-save-btn"
            >
              保存修改
            </Button>
          ) : null}

          <DropdownMenu
            label="更多文件操作"
            trigger={
              <button
                type="button"
                className="q-lib-more-btn"
                aria-label="更多文件操作"
                title="更多文件操作"
              >
                ⋯
              </button>
            }
            items={[
              {
                key: 'draft',
                icon: 'penLine',
                label: '带入对话起草加工',
                onClick: () => onDraftWithFile(doc),
              },
              {
                key: 'move',
                icon: 'folder',
                label: '移动位置',
                onClick: () => onMoveItem(doc),
              },
              {
                key: 'rename',
                icon: 'pencil',
                label: '重命名',
                onClick: () => onRenameItem(doc),
              },
              {
                key: 'download',
                icon: 'download',
                label: '下载文件',
                onClick: () => window.open(downloadHref, '_blank', 'noopener'),
              },
              { divider: true },
              {
                key: 'delete',
                icon: 'trash',
                label: '删除文件',
                tone: 'danger',
                onClick: () => onDeleteItem(doc),
              },
            ]}
          />
        </div>
      </header>

      <div className="q-doc-stage">
        {doc.mode === 'markdown' ? (
          <div className="q-doc-canvas">
            <RichMarkdownEditor
              value={content}
              readOnly={false}
              onChange={(nextMd) => {
                setContent(nextMd);
                setDirty(true);
              }}
              testId="doc-markdown-editor"
            />
          </div>
        ) : doc.mode === 'csv' ? (
          <div className="q-doc-canvas q-doc-canvas--wide">
            <CsvEditor
              value={content}
              readOnly={false}
              onChange={(nextCsv) => {
                setContent(nextCsv);
                setDirty(true);
              }}
            />
          </div>
        ) : doc.mode === 'text' ? (
          <div className="q-doc-canvas q-doc-canvas--wide" data-testid="doc-text-editor">
            <Textarea
              rows={22}
              value={content}
              onChange={(e) => {
                setContent(e.target.value);
                setDirty(true);
              }}
              style={{
                fontFamily: 'var(--q-font-mono)',
                fontSize: 13.5,
                lineHeight: '22px',
              }}
            />
          </div>
        ) : doc.mode === 'xlsx' ? (
          <div className="q-doc-canvas q-doc-canvas--wide">
            <XlsxStructuredPreview sheets={doc.sheets || []} />
          </div>
        ) : doc.mode === 'docx' ? (
          <div className="q-doc-canvas">
            <DocxStructuredPreview blocks={doc.blocks || []} />
          </div>
        ) : doc.mode === 'pptx' ? (
          <div className="q-doc-canvas q-doc-canvas--wide">
            <PptxStructuredPreview slides={doc.slides || []} />
          </div>
        ) : doc.mode === 'pdf' ? (
          <div className="q-doc-preview-frame-wrap" data-testid="doc-pdf-preview">
            <iframe title={`${doc.title} PDF 预览`} src={inlineMediaHref} className="q-doc-preview-iframe" />
          </div>
        ) : doc.mode === 'image' && doc.ext !== '.svg' ? (
          <div
            className="q-doc-canvas q-doc-canvas--wide"
            style={{ alignItems: 'center' }}
            data-testid="doc-image-preview"
          >
            <img
              src={inlineMediaHref}
              alt={doc.title}
              style={{
                maxWidth: '100%',
                maxHeight: '76vh',
                borderRadius: 'var(--q-r-lg)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
              }}
            />
          </div>
        ) : (
          <div className={`q-doc-canvas${isWideMode ? ' q-doc-canvas--wide' : ''}`} data-testid="doc-file-card">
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
                    {`${formatBytes(doc.size_bytes)} · 更新于 ${fmtTime(doc.updated_at)}`}
                  </div>
                </div>
              </div>
              <div className="q-muted" style={{ fontSize: 13.5, lineHeight: '22px' }}>
                可点击「在工作台侧栏中打开」使用工作台预览插件查看，或下载原件、带入对话引用分析。
              </div>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                <Button variant="primary" icon="external" onClick={() => onOpenWorkbench(doc)}>
                  {workbenchButtonLabel(doc.ext)}
                </Button>
                <Button
                  variant="secondary"
                  icon="download"
                  onClick={() => window.open(downloadHref, '_blank', 'noopener')}
                >
                  下载文件
                </Button>
                <Button variant="secondary" icon="message" onClick={() => onCiteFile(doc)}>
                  在对话中引用
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
