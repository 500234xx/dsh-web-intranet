import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, EmptyState, StatusDot } from './components.jsx';
import {
  extOfPath,
  mountOfficeBuffer,
  openDocumentSidebar,
  resolveUniverViewerUrl,
} from './officeBuffer.js';
import { ensureQinghengStyles, getInspectContext, instanceApiUrl } from './utils.js';

export { mountOfficeBuffer, openDocumentSidebar, resolveUniverViewerUrl };

const UNIVER_EXTS = new Set(['.docx', '.xlsx', '.pptx', '.csv', '.tsv', '.univer']);
const LEGACY_OFFICE_EXTS = new Set(['.doc', '.xls', '.ppt']);
const IMAGE_EXTS = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp']);
const TEXT_EXTS = new Set([
  '.md',
  '.markdown',
  '.txt',
  '.json',
  '.jsonl',
  '.yaml',
  '.yml',
  '.toml',
  '.ini',
  '.conf',
  '.log',
  '.py',
  '.js',
  '.jsx',
  '.mjs',
  '.cjs',
  '.ts',
  '.tsx',
  '.css',
  '.sql',
  '.sh',
  '.xml',
]);

/**
 * 全平台统一内嵌文档预览与在线编辑表面组件（支持工作空间相对路径模式与受控字节缓冲模式）。
 */
export function DocumentSurface({
  path: rawPath = '',
  bytes = null,
  title = '',
  readOnly = false,
  onToggleReadOnly,
  onDirty,
  onSave,
  onError,
  onConverted,
  editorRef,
  className = '',
  testId = 'q-document-surface',
}) {
  useEffect(() => {
    ensureQinghengStyles();
  }, []);

  const inspectActive = Boolean(getInspectContext()?.active);
  const effectiveReadOnly = Boolean(readOnly || inspectActive);
  const cleanPath = String(rawPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .trim();
  const displayTitle = String(title || cleanPath.split('/').pop() || '在线文稿').trim();
  const ext = useMemo(
    () => extOfPath(bytes ? displayTitle : cleanPath || displayTitle),
    [bytes, cleanPath, displayTitle],
  );

  const bufferHostRef = useRef(null);
  const [bufferErr, setBufferErr] = useState('');

  const [univerState, setUniverState] = useState(null);
  const [univerErr, setUniverErr] = useState('');
  const [univerBusy, setUniverBusy] = useState('');
  const [iframeReady, setIframeReady] = useState(false);

  const [pageBundle, setPageBundle] = useState(null);
  const [pageErr, setPageErr] = useState('');
  const [pageZoom, setPageZoom] = useState(100);

  const [legacyConvertBusy, setLegacyConvertBusy] = useState(false);
  const [legacyErr, setLegacyErr] = useState('');

  const [textContent, setTextContent] = useState(null);
  const [textErr, setTextErr] = useState('');

  useEffect(() => {
    if (!bytes || !bufferHostRef.current) return undefined;
    let cancelled = false;
    let activeHandle = null;
    setBufferErr('');
    void mountOfficeBuffer(bufferHostRef.current, {
      bytes,
      name: displayTitle,
      readOnly: effectiveReadOnly,
      onDirty,
      onSave,
      onError: (e) => {
        if (!cancelled) setBufferErr(e?.message || '文稿加载失败');
        if (onError) onError(e);
      },
    })
      .then((h) => {
        if (cancelled) {
          h.destroy();
          return;
        }
        activeHandle = h;
        if (editorRef) editorRef.current = h;
      })
      .catch((e) => {
        if (!cancelled) setBufferErr(e?.message || '文稿加载失败');
      });
    return () => {
      cancelled = true;
      if (editorRef && editorRef.current === activeHandle) editorRef.current = null;
      if (activeHandle) activeHandle.destroy();
    };
  }, [bytes, displayTitle, effectiveReadOnly, onDirty, onSave, onError, editorRef]);

  const fetchWorkspaceUniverState = useCallback(
    async (silent = false) => {
      if (!cleanPath || bytes || !UNIVER_EXTS.has(ext)) return;
      if (!silent) {
        setUniverErr('');
        setUniverState(null);
        setIframeReady(false);
      }
      try {
        const qs = new URLSearchParams({
          file: cleanPath,
          sessionId: '__workspace__',
          readonly: effectiveReadOnly ? '1' : '0',
        });
        const resp = await fetch(instanceApiUrl(`univer-api/state?${qs.toString()}`), {
          credentials: 'same-origin',
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data || data.ok === false || !data.viewerUrl) {
          throw new Error((data && data.message) || '读取在线办公文档状态失败');
        }
        setUniverState((prev) => {
          if (
            prev &&
            prev.viewerUrl === data.viewerUrl &&
            prev.officeBridge?.saveStatus === data.officeBridge?.saveStatus &&
            prev.officeBridge?.savedAt === data.officeBridge?.savedAt
          ) {
            return prev;
          }
          return data;
        });
      } catch (err) {
        if (!silent) setUniverErr((err && err.message) || '打开在线办公文档失败');
      }
    },
    [cleanPath, bytes, ext, effectiveReadOnly],
  );

  useEffect(() => {
    if (bytes || !cleanPath || !UNIVER_EXTS.has(ext)) return undefined;
    void fetchWorkspaceUniverState(false);
    if (effectiveReadOnly) return undefined;
    const t = setInterval(() => {
      void fetchWorkspaceUniverState(true);
    }, 3000);
    return () => clearInterval(t);
  }, [bytes, cleanPath, ext, effectiveReadOnly, fetchWorkspaceUniverState]);

  const fetchPagePreview = useCallback(async () => {
    if (bytes || !cleanPath || (ext !== '.ofd' && ext !== '.pdf' && !LEGACY_OFFICE_EXTS.has(ext))) {
      return;
    }
    setPageBundle(null);
    setPageErr('');
    try {
      const resp = await fetch(
        instanceApiUrl(`api/dsh-web-library/preview-pages?path=${encodeURIComponent(cleanPath)}`),
        { credentials: 'same-origin' },
      );
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data || data.ok === false || !Array.isArray(data.pages) || !data.cacheKey) {
        throw new Error((data && (data.error || data.message)) || '生成高清版式预览页面失败');
      }
      setPageBundle({
        cacheKey: String(data.cacheKey),
        pageCount: Number(data.pageCount) || data.pages.length,
        pages: data.pages,
      });
    } catch (err) {
      setPageErr((err && err.message) || '生成高清版式预览页面失败');
    }
  }, [bytes, cleanPath, ext]);

  useEffect(() => {
    if (bytes || !cleanPath || (ext !== '.ofd' && ext !== '.pdf' && !LEGACY_OFFICE_EXTS.has(ext))) {
      return undefined;
    }
    setPageZoom(100);
    void fetchPagePreview();
    return undefined;
  }, [bytes, cleanPath, ext, fetchPagePreview]);

  useEffect(() => {
    if (bytes || !cleanPath || !TEXT_EXTS.has(ext)) return undefined;
    let cancelled = false;
    setTextContent(null);
    setTextErr('');
    const run = async () => {
      try {
        const resp = await fetch(
          instanceApiUrl(`api/dsh-web-library/download?path=${encodeURIComponent(cleanPath)}`),
          { credentials: 'same-origin' },
        );
        if (!resp.ok) throw new Error('读取文本文件内容失败');
        const buf = await resp.arrayBuffer();
        const slice = buf.byteLength > 512 * 1024 ? buf.slice(0, 512 * 1024) : buf;
        const decoded = new TextDecoder('utf-8', { fatal: false }).decode(slice);
        const suffix = buf.byteLength > 512 * 1024 ? '\n\n…（文件较大，仅展示前 512 KB 内容）' : '';
        if (!cancelled) setTextContent(decoded + suffix);
      } catch (err) {
        if (!cancelled) setTextErr((err && err.message) || '读取文本失败');
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [bytes, cleanPath, ext]);

  if (bytes) {
    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        {bufferErr ? (
          <EmptyState icon="alert" title="在线文稿未能打开" desc={bufferErr} />
        ) : null}
        <div
          ref={bufferHostRef}
          className="q-doc-surface__host"
          style={bufferErr ? { display: 'none' } : undefined}
        />
      </div>
    );
  }

  if (!cleanPath) {
    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <EmptyState icon="file" title="未选择预览文档" desc="请从列表中点击需要查看或编辑的文档。" />
      </div>
    );
  }

  if (UNIVER_EXTS.has(ext)) {
    const bridge = univerState?.officeBridge || null;
    const viewerSrc = univerState?.viewerUrl ? resolveUniverViewerUrl(univerState.viewerUrl) : '';
    const saveStatus = univerBusy === 'save' ? 'saving' : bridge?.saveStatus || 'idle';
    let tone = effectiveReadOnly ? 'idle' : 'active';
    let statusLabel = effectiveReadOnly
      ? '只读预览 · 不会改动原文件'
      : '在线编辑模式 · 修改自动回写至原文件';
    if (!effectiveReadOnly) {
      if (saveStatus === 'saving') {
        tone = 'warn';
        statusLabel = '正在自动保存至原文件…';
      } else if (saveStatus === 'error') {
        tone = 'danger';
        statusLabel = `自动保存失败：${bridge?.saveError || '请点击立即保存重试'}`;
      } else if (saveStatus === 'saved' && bridge?.savedAt) {
        const dt = new Date(bridge.savedAt);
        const clock = Number.isNaN(dt.getTime())
          ? ''
          : dt.toLocaleTimeString('zh-CN', { hour12: false });
        tone = 'active';
        statusLabel = clock ? `已自动保存 · ${clock}` : '已自动保存';
      }
    }

    const handleManualSave = async () => {
      if (univerBusy || effectiveReadOnly) return;
      setUniverBusy('save');
      try {
        const resp = await fetch(instanceApiUrl('univer-api/office-save'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ file: cleanPath, sessionId: '__workspace__' }),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data && data.viewerUrl) setUniverState(data);
      } finally {
        setUniverBusy('');
      }
    };

    const handleReload = async () => {
      if (univerBusy) return;
      setUniverBusy('reload');
      setIframeReady(false);
      try {
        const resp = await fetch(instanceApiUrl('univer-api/office-reload'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            file: cleanPath,
            sessionId: '__workspace__',
            readOnly: effectiveReadOnly,
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data && data.viewerUrl) setUniverState(data);
      } finally {
        setUniverBusy('');
      }
    };

    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <div className="q-doc-bar" data-testid="q-doc-status-bar">
          <StatusDot tone={tone} label={statusLabel} />
          <div className="q-doc-bar__actions">
            {!inspectActive && typeof onToggleReadOnly === 'function' ? (
              <Button
                size="sm"
                variant={effectiveReadOnly ? 'primary' : 'secondary'}
                onClick={() => onToggleReadOnly(!effectiveReadOnly)}
                data-testid="q-doc-toggle-edit-btn"
              >
                {effectiveReadOnly ? '切换在线编辑' : '切回只读预览'}
              </Button>
            ) : null}
            {!effectiveReadOnly ? (
              <Button
                size="sm"
                variant="secondary"
                disabled={Boolean(univerBusy)}
                onClick={handleManualSave}
              >
                {univerBusy === 'save' ? '保存中…' : '立即保存'}
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="ghost"
              disabled={Boolean(univerBusy)}
              onClick={handleReload}
            >
              {univerBusy === 'reload' ? '刷新中…' : '重新加载'}
            </Button>
          </div>
        </div>
        <div className="q-doc-stage">
          {univerErr ? (
            <EmptyState
              icon="alert"
              title="在线办公组件打开失败"
              desc={univerErr}
              action={
                <Button size="sm" onClick={() => fetchWorkspaceUniverState(false)}>
                  重试
                </Button>
              }
            />
          ) : !viewerSrc ? (
            <div className="q-doc-skel">正在准备《{displayTitle}》版式视图…</div>
          ) : (
            <>
              {!iframeReady ? (
                <div className="q-doc-skel">正在渲染《{displayTitle}》…</div>
              ) : null}
              <iframe
                key={`${viewerSrc}::${effectiveReadOnly ? 'ro' : 'rw'}`}
                className={`q-doc-frame ${iframeReady ? 'q-doc-frame--ready' : 'q-doc-frame--loading'}`}
                src={viewerSrc}
                title={displayTitle}
                data-univer-iframe="workspace"
                onLoad={() => setIframeReady(true)}
              />
            </>
          )}
        </div>
      </div>
    );
  }

  if (ext === '.ofd' || ext === '.pdf' || LEGACY_OFFICE_EXTS.has(ext)) {
    const isLegacy = LEGACY_OFFICE_EXTS.has(ext);
    const targetModernExt = isLegacy ? `${ext}x` : '';
    const statusTone = legacyErr ? 'danger' : ext === '.pdf' ? 'idle' : 'active';
    const statusText = legacyErr
      ? `转换失败：${legacyErr}`
      : ext === '.ofd'
        ? '电子公文 / 数电发票高保真版式预览（保留红头与签章）'
        : isLegacy
          ? '旧版 97-2003 原件只读保真预览（原文件零改动防篡改）'
          : 'PDF 原件高保真版式只读预览';

    const handleConvert = async () => {
      if (!isLegacy || legacyConvertBusy || inspectActive) return;
      setLegacyConvertBusy(true);
      setLegacyErr('');
      try {
        const resp = await fetch(instanceApiUrl('api/dsh-web-library/convert-legacy-office'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ path: cleanPath }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data || !data.ok || !data.file?.relPath) {
          throw new Error((data && data.error) || '转换新版格式失败');
        }
        if (onConverted) onConverted(data.file);
      } catch (err) {
        setLegacyErr((err && err.message) || '转换新版格式失败');
      } finally {
        setLegacyConvertBusy(false);
      }
    };

    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <div className="q-doc-bar" data-testid="q-doc-status-bar">
          <StatusDot tone={statusTone} label={statusText} />
          <div className="q-doc-bar__actions">
            {pageBundle ? (
              <>
                <span className="q-doc-zoom-meta">共 {pageBundle.pageCount} 页</span>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={pageZoom <= 60}
                  onClick={() => setPageZoom((z) => Math.max(60, z - 20))}
                >
                  缩小
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setPageZoom(100)}
                >
                  {pageZoom}%
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={pageZoom >= 200}
                  onClick={() => setPageZoom((z) => Math.min(200, z + 20))}
                >
                  放大
                </Button>
              </>
            ) : null}
            {isLegacy && !inspectActive ? (
              <Button
                size="sm"
                variant="primary"
                disabled={legacyConvertBusy}
                onClick={handleConvert}
              >
                {legacyConvertBusy ? '正在转换…' : `转为可编辑新版（${targetModernExt}）`}
              </Button>
            ) : null}
          </div>
        </div>
        <div className="q-doc-stage q-doc-stage--pages">
          {pageErr ? (
            <EmptyState
              icon="alert"
              title="版式预览渲染失败"
              desc={pageErr}
              action={
                <Button size="sm" onClick={() => fetchPagePreview()}>
                  重试
                </Button>
              }
            />
          ) : !pageBundle ? (
            <div className="q-doc-skel">正在生成《{displayTitle}》高清版式预览…</div>
          ) : (
            <div className="q-doc-pages" data-testid="q-doc-pages">
              {pageBundle.pages.map((p) => {
                const pageUrl = instanceApiUrl(
                  `api/dsh-web-library/preview-page-image?key=${encodeURIComponent(pageBundle.cacheKey)}&page=${p.page}`,
                );
                const cardWidthPx = Math.round(780 * (pageZoom / 100));
                return (
                  <figure
                    key={p.page}
                    className="q-doc-page-card"
                    style={{ width: `min(100%, ${cardWidthPx}px)` }}
                  >
                    <img
                      className="q-doc-page-img"
                      src={pageUrl}
                      alt={`${displayTitle} 第 ${p.page} 页`}
                      loading={p.page <= 2 ? 'eager' : 'lazy'}
                    />
                    <figcaption className="q-doc-page-no">
                      第 {p.page} / {pageBundle.pageCount} 页
                    </figcaption>
                  </figure>
                );
              })}
            </div>
          )}
        </div>
      </div>
    );
  }

  if (IMAGE_EXTS.has(ext)) {
    const imgSrc = instanceApiUrl(
      `api/dsh-web-library/download?path=${encodeURIComponent(cleanPath)}&inline=1`,
    );
    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <div className="q-doc-stage q-doc-stage--image">
          <img className="q-doc-image" src={imgSrc} alt={displayTitle} />
        </div>
      </div>
    );
  }

  if (TEXT_EXTS.has(ext)) {
    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <div className="q-doc-bar" data-testid="q-doc-status-bar">
          <StatusDot tone="idle" label="纯文本只读预览" />
        </div>
        <div className="q-doc-stage q-doc-stage--scroll">
          {textErr ? (
            <EmptyState icon="alert" title="读取文本失败" desc={textErr} />
          ) : textContent === null ? (
            <div className="q-doc-skel">正在读取《{displayTitle}》…</div>
          ) : (
            <pre className="q-doc-text">{textContent}</pre>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
      <EmptyState
        icon="file"
        title={`《${displayTitle}》暂不支持在线直接渲染`}
        desc="您可以点击右上角「下载原件」在本地专用工具中打开，或将其挂载至对话让智能体辅助解析。"
      />
    </div>
  );
}
