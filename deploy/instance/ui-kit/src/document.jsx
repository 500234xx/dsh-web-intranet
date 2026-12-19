import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, EmptyState, InlineNotice, StatusDot } from './components.jsx';
import {
  extOfPath,
  mountOfficeBuffer,
  openDocumentSidebar,
  renderOfficeBufferPages,
  resolveUniverViewerUrl,
} from './officeBuffer.js';
import { ensureQinghengStyles, getInspectContext, instanceApiUrl, warmSession } from './utils.js';

export { mountOfficeBuffer, openDocumentSidebar, renderOfficeBufferPages, resolveUniverViewerUrl };

const UNIVER_EXTS = new Set(['.docx', '.xlsx', '.csv', '.tsv', '.univer']);
const PAGE_PREVIEW_EXTS = new Set(['.ofd', '.pdf', '.pptx', '.doc', '.xls', '.ppt']);
const LEGACY_OFFICE_EXTS = new Set(['.doc', '.xls', '.ppt']);
const IMAGE_EXTS = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp']);
const HTML_EXTS = new Set(['.html', '.htm']);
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
 * 全平台统一内嵌文档预览与在线编辑表面组件（支持工作空间相对路径模式、受控字节缓冲模式与平台级多人实时协同模式）。
 */
export function DocumentSurface({
  path: rawPath = '',
  bytes = null,
  collabId = '',
  collabBaseUrl = '/services/platform',
  title = '',
  readOnly = false,
  sheet = '',
  range = '',
  initialPage = 1,
  onCollabPresence,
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
  const cleanCollabId = String(collabId || '').trim();
  const cleanCollabBase = String(collabBaseUrl || '/services/platform').replace(/\/+$/, '');
  const cleanPath = String(rawPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .trim();
  const displayTitle = String(title || cleanPath.split('/').pop() || '在线文稿').trim();
  const ext = useMemo(
    () => extOfPath(bytes ? displayTitle : cleanPath || displayTitle),
    [bytes, cleanPath, displayTitle],
  );
  const isPagePreviewExt = !cleanCollabId && PAGE_PREVIEW_EXTS.has(ext);
  const isUniverBytes = !cleanCollabId && Boolean(bytes && (!ext || UNIVER_EXTS.has(ext)));

  const bufferHostRef = useRef(null);
  const pagesContainerRef = useRef(null);
  const univerHaltedRef = useRef(false);
  const onCollabPresenceRef = useRef(onCollabPresence);
  const onDirtyRef = useRef(onDirty);
  const onSaveRef = useRef(onSave);
  const onErrorRef = useRef(onError);
  onCollabPresenceRef.current = onCollabPresence;
  onDirtyRef.current = onDirty;
  onSaveRef.current = onSave;
  onErrorRef.current = onError;
  const pagePreviewSeqRef = useRef(0);
  const pagePreviewAbortRef = useRef(null);
  const [bufferErr, setBufferErr] = useState('');

  const [collabSessionReady, setCollabSessionReady] = useState(false);
  const [collabReloadKey, setCollabReloadKey] = useState(0);
  const [collabIframeReady, setCollabIframeReady] = useState(false);
  const [collabErr, setCollabErr] = useState('');
  const [collabMeta, setCollabMeta] = useState({ users: [], rev: 1, locked: false });

  useEffect(() => {
    if (!cleanCollabId) {
      setCollabSessionReady(false);
      setCollabIframeReady(false);
      setCollabErr('');
      return undefined;
    }
    let cancelled = false;
    setCollabErr('');
    setCollabIframeReady(false);
    Promise.resolve(warmSession(cleanCollabBase))
      .then(() => {
        if (!cancelled) setCollabSessionReady(true);
      })
      .catch(() => {
        if (!cancelled) setCollabSessionReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [cleanCollabId, cleanCollabBase, collabReloadKey]);

  useEffect(() => {
    if (!cleanCollabId || typeof window === 'undefined') return undefined;
    const onMsg = (ev) => {
      const data = ev?.data;
      if (!data || data.source !== 'dsh-univer-collab' || data.collabId !== cleanCollabId) return;
      if (data.type === 'collab-presence') {
        const users = Array.isArray(data.users) ? data.users : [];
        const rev = Number(data.rev || 1);
        const locked = Boolean(data.locked);
        setCollabMeta({ users, rev, locked });
        if (onCollabPresenceRef.current) onCollabPresenceRef.current(users, { rev, locked });
      } else if (data.type === 'collab-dirty') {
        if (onDirtyRef.current) onDirtyRef.current(Boolean(data.dirty));
      } else if (data.type === 'collab-error') {
        const msg = String(data.message || '协同文档同步异常');
        setCollabErr(msg);
        if (onErrorRef.current) onErrorRef.current(new Error(msg));
      }
    };
    window.addEventListener('message', onMsg);
    return () => window.removeEventListener('message', onMsg);
  }, [cleanCollabId]);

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
  const [htmlViewMode, setHtmlViewMode] = useState('preview');
  const [htmlTruncated, setHtmlTruncated] = useState(false);
  const [blobImgUrl, setBlobImgUrl] = useState('');

  useEffect(() => {
    if (!isUniverBytes || !bufferHostRef.current) return undefined;
    let cancelled = false;
    let activeHandle = null;
    setBufferErr('');
    void mountOfficeBuffer(bufferHostRef.current, {
      bytes,
      name: displayTitle,
      readOnly: effectiveReadOnly,
      sheet,
      range,
      onDirty: (dirty) => {
        if (onDirtyRef.current) onDirtyRef.current(dirty);
      },
      onSave: (...args) => {
        if (typeof onSaveRef.current !== 'function') {
          return Promise.reject(new Error('文稿保存接口未配置'));
        }
        return onSaveRef.current(...args);
      },
      onError: (e) => {
        if (!cancelled) setBufferErr(e?.message || '文稿加载失败');
        if (onErrorRef.current) onErrorRef.current(e);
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
  }, [isUniverBytes, bytes, displayTitle, effectiveReadOnly, sheet, range, editorRef]);

  const fetchWorkspaceUniverState = useCallback(
    async (silent = false) => {
      if (!cleanPath || bytes || !UNIVER_EXTS.has(ext)) return;
      if (silent && univerHaltedRef.current) return;
      if (!silent) {
        univerHaltedRef.current = false;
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
          if (resp.status >= 400 && resp.status < 500) {
            univerHaltedRef.current = true;
          }
          throw new Error((data && data.message) || '读取在线办公文档状态失败');
        }
        univerHaltedRef.current = false;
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
    const IDLE_PAUSE_MS = 5 * 60 * 1000;
    let lastActiveAt = Date.now();
    let pausedForIdle = false;
    const markActive = () => {
      const wasPaused = pausedForIdle;
      lastActiveAt = Date.now();
      if (wasPaused && (typeof document === 'undefined' || !document.hidden)) {
        pausedForIdle = false;
        void fetchWorkspaceUniverState(true);
      }
    };
    const onFocus = () => {
      lastActiveAt = Date.now();
      if (typeof document === 'undefined' || !document.hidden) {
        pausedForIdle = false;
        void fetchWorkspaceUniverState(true);
      }
    };
    const onVisibility = () => {
      if (typeof document !== 'undefined' && !document.hidden) {
        lastActiveAt = Date.now();
        pausedForIdle = false;
        void fetchWorkspaceUniverState(true);
      }
    };
    const activityEvents = ['pointerdown', 'keydown', 'wheel', 'touchstart'];
    if (typeof window !== 'undefined') {
      for (const ev of activityEvents) {
        window.addEventListener(ev, markActive, { passive: true, capture: true });
      }
      window.addEventListener('focus', onFocus);
    }
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibility);
    }
    const t = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) {
        pausedForIdle = true;
        return;
      }
      if (Date.now() - lastActiveAt >= IDLE_PAUSE_MS) {
        pausedForIdle = true;
        return;
      }
      void fetchWorkspaceUniverState(true);
    }, 3000);
    return () => {
      clearInterval(t);
      if (typeof window !== 'undefined') {
        for (const ev of activityEvents) {
          window.removeEventListener(ev, markActive, true);
        }
        window.removeEventListener('focus', onFocus);
      }
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', onVisibility);
      }
    };
  }, [bytes, cleanPath, ext, effectiveReadOnly, fetchWorkspaceUniverState]);

  const fetchPagePreview = useCallback(async () => {
    if (!isPagePreviewExt || (!bytes && !cleanPath)) {
      return;
    }
    if (pagePreviewAbortRef.current) {
      try {
        pagePreviewAbortRef.current.abort();
      } catch {}
      pagePreviewAbortRef.current = null;
    }
    const seq = ++pagePreviewSeqRef.current;
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    pagePreviewAbortRef.current = ctrl;
    setPageBundle(null);
    setPageErr('');
    try {
      if (bytes) {
        const bundle = await renderOfficeBufferPages(bytes, { name: displayTitle });
        if (seq !== pagePreviewSeqRef.current || ctrl?.signal?.aborted) return;
        setPageBundle({
          cacheKey: bundle.cacheKey,
          pageCount: bundle.pageCount,
          pages: bundle.pages,
          pageImageUrl: bundle.pageImageUrl,
        });
        return;
      }
      const resp = await fetch(
        instanceApiUrl(`api/dsh-web-library/preview-pages?path=${encodeURIComponent(cleanPath)}`),
        { credentials: 'same-origin', ...(ctrl ? { signal: ctrl.signal } : {}) },
      );
      const data = await resp.json().catch(() => ({}));
      if (seq !== pagePreviewSeqRef.current || ctrl?.signal?.aborted) return;
      if (!resp.ok || !data || data.ok === false || !Array.isArray(data.pages) || !data.cacheKey) {
        throw new Error((data && (data.error || data.message)) || '生成高清版式预览页面失败');
      }
      const ck = String(data.cacheKey);
      setPageBundle({
        cacheKey: ck,
        pageCount: Number(data.pageCount) || data.pages.length,
        pages: data.pages,
        pageImageUrl: (pageNo) =>
          instanceApiUrl(
            `api/dsh-web-library/preview-page-image?key=${encodeURIComponent(ck)}&page=${pageNo}`,
          ),
      });
    } catch (err) {
      if (seq !== pagePreviewSeqRef.current || ctrl?.signal?.aborted || err?.name === 'AbortError') {
        return;
      }
      setPageErr((err && err.message) || '生成高清版式预览页面失败');
    } finally {
      if (pagePreviewAbortRef.current === ctrl) {
        pagePreviewAbortRef.current = null;
      }
    }
  }, [bytes, cleanPath, displayTitle, isPagePreviewExt]);

  useEffect(() => {
    if (!isPagePreviewExt || (!bytes && !cleanPath)) {
      return undefined;
    }
    setPageZoom(100);
    void fetchPagePreview();
    return () => {
      pagePreviewSeqRef.current += 1;
      if (pagePreviewAbortRef.current) {
        try {
          pagePreviewAbortRef.current.abort();
        } catch {}
        pagePreviewAbortRef.current = null;
      }
    };
  }, [bytes, cleanPath, isPagePreviewExt, fetchPagePreview]);

  useEffect(() => {
    const targetNo = Number(initialPage) || 1;
    const container = pagesContainerRef.current;
    if (!pageBundle || targetNo <= 1 || !container) return;
    const node = container.querySelector(`[data-page="${targetNo}"]`);
    if (node) {
      const cRect = container.getBoundingClientRect();
      const nRect = node.getBoundingClientRect();
      container.scrollTop += nRect.top - cRect.top - 12;
    }
  }, [pageBundle, initialPage]);

  useEffect(() => {
    if (!bytes || !IMAGE_EXTS.has(ext) || typeof URL === 'undefined' || !URL.createObjectURL) {
      setBlobImgUrl('');
      return undefined;
    }
    const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const url = URL.createObjectURL(new Blob([u8]));
    setBlobImgUrl(url);
    return () => {
      try {
        URL.revokeObjectURL(url);
      } catch {}
    };
  }, [bytes, ext]);

  useEffect(() => {
    const isHtml = HTML_EXTS.has(ext);
    if ((!TEXT_EXTS.has(ext) && !isHtml) || (!bytes && !cleanPath)) return undefined;
    let cancelled = false;
    setTextContent(null);
    setTextErr('');
    setHtmlTruncated(false);
    if (isHtml) setHtmlViewMode('preview');
    const maxBytes = isHtml ? 2 * 1024 * 1024 : 512 * 1024;
    const run = async () => {
      try {
        let buf;
        if (bytes) {
          const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
          buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
        } else {
          const resp = await fetch(
            instanceApiUrl(`api/dsh-web-library/download?path=${encodeURIComponent(cleanPath)}`),
            { credentials: 'same-origin' },
          );
          if (!resp.ok) throw new Error(isHtml ? '读取 HTML 网页文件失败' : '读取文本文件内容失败');
          buf = await resp.arrayBuffer();
        }
        const slice = buf.byteLength > maxBytes ? buf.slice(0, maxBytes) : buf;
        const decoded = new TextDecoder('utf-8', { fatal: false }).decode(slice);
        const suffix =
          buf.byteLength > maxBytes && !isHtml
            ? `\n\n…（文件较大，仅展示前 ${Math.round(maxBytes / 1024)} KB 内容）`
            : '';
        if (!cancelled) {
          setHtmlTruncated(isHtml && buf.byteLength > maxBytes);
          setTextContent(decoded + suffix);
        }
      } catch (err) {
        if (!cancelled) setTextErr((err && err.message) || '读取文本失败');
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [bytes, cleanPath, ext]);

  if (cleanCollabId) {
    const collabSrc = `${cleanCollabBase}/collab/view/${encodeURIComponent(cleanCollabId)}?readOnly=${effectiveReadOnly ? '1' : '0'}&embedded=1`;
    const isReadOnlyCollab = effectiveReadOnly || collabMeta.locked;
    const collabTone = collabErr ? 'danger' : isReadOnlyCollab ? 'idle' : 'active';
    const onlineCount = collabMeta.users.length;
    const collabStatusText = collabErr
      ? collabErr
      : isReadOnlyCollab
        ? `只读协同视图 · 版本 v${collabMeta.rev}${onlineCount > 0 ? ` · ${onlineCount} 人在线` : ''}`
        : `多人实时协同中 · 版本 v${collabMeta.rev}${onlineCount > 0 ? ` · ${onlineCount} 人在线` : ''}`;

    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId} data-collab-id={cleanCollabId}>
        <div className="q-doc-bar" data-testid="q-doc-status-bar">
          <StatusDot tone={collabTone} label={collabStatusText} />
          <div className="q-doc-bar__actions">
            {onlineCount > 0 ? (
              <div
                style={{ display: 'inline-flex', alignItems: 'center', gap: 6, marginRight: 6, flexWrap: 'wrap' }}
                data-testid="q-collab-presence-list"
              >
                {collabMeta.users.slice(0, 6).map((u, idx) => (
                  <span
                    key={`${u.username || idx}-${idx}`}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 4,
                      fontSize: 12,
                      padding: '1px 7px',
                      borderRadius: 999,
                      background: 'var(--q-surface-2)',
                      border: '1px solid var(--q-line)',
                    }}
                  >
                    <span
                      style={{
                        width: 7,
                        height: 7,
                        borderRadius: '50%',
                        background: u.color || 'var(--q-brand)',
                      }}
                    />
                    {u.realName || u.username}
                  </span>
                ))}
              </div>
            ) : null}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setCollabReloadKey((k) => k + 1)}
            >
              重新连接
            </Button>
          </div>
        </div>
        <div className="q-doc-stage">
          {!collabSessionReady ? (
            <div className="q-doc-skel">正在验证协同身份并连接《{displayTitle}》…</div>
          ) : (
            <>
              {!collabIframeReady ? (
                <div className="q-doc-skel">正在加载多人实时协同画布《{displayTitle}》…</div>
              ) : null}
              <iframe
                key={`${collabSrc}::${collabReloadKey}`}
                className={`q-doc-frame ${collabIframeReady ? 'q-doc-frame--ready' : 'q-doc-frame--loading'}`}
                src={collabSrc}
                title={displayTitle}
                data-univer-iframe="collab"
                onLoad={() => setCollabIframeReady(true)}
              />
            </>
          )}
        </div>
      </div>
    );
  }

  if (isUniverBytes) {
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

  if (!cleanPath && !bytes) {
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
        if (resp.ok && data && data.viewerUrl) {
          setUniverErr('');
          setUniverState(data);
        } else if (!resp.ok || data?.ok === false) {
          setUniverErr(data?.error || `手动保存失败（HTTP ${resp.status}），请稍后重试`);
        }
      } catch (err) {
        setUniverErr(err?.message || '手动保存请求失败，请检查网络连接');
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
        if (resp.ok && data && data.viewerUrl) {
          setUniverErr('');
          setUniverState(data);
        } else {
          setIframeReady(true);
          setUniverErr(data?.error || `重新加载失败（HTTP ${resp.status}），请稍后重试`);
        }
      } catch (err) {
        setIframeReady(true);
        setUniverErr(err?.message || '重新加载文档失败，请检查网络连接');
      } finally {
        setUniverBusy('');
      }
    };

    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <div className="q-doc-bar" data-testid="q-doc-status-bar">
          <StatusDot tone={tone} label={statusLabel} />
          <div className="q-doc-bar__actions">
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

  if (isPagePreviewExt) {
    const isLegacy = LEGACY_OFFICE_EXTS.has(ext);
    const targetModernExt = isLegacy ? `${ext}x` : '';
    const statusTone = legacyErr ? 'danger' : ext === '.pdf' ? 'idle' : 'active';
    const statusText = legacyErr
      ? `转换失败：${legacyErr}`
      : ext === '.ofd'
        ? '电子公文 / 数电发票高保真版式预览（保留红头与签章）'
        : ext === '.pptx'
          ? '演示文稿逐页高清版式预览'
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
            {isLegacy && !bytes && !inspectActive ? (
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
            <div className="q-doc-pages" data-testid="q-doc-pages" ref={pagesContainerRef}>
              {pageBundle.pages.map((p) => {
                const pageUrl =
                  typeof pageBundle.pageImageUrl === 'function'
                    ? pageBundle.pageImageUrl(p.page)
                    : instanceApiUrl(
                        `api/dsh-web-library/preview-page-image?key=${encodeURIComponent(pageBundle.cacheKey)}&page=${p.page}`,
                      );
                const cardWidthPx = Math.round(780 * (pageZoom / 100));
                const imgWidth = Number(p.width) || 1240;
                const imgHeight = Number(p.height) || 1754;
                return (
                  <figure
                    key={p.page}
                    data-page={p.page}
                    className="q-doc-page-card"
                    style={{ width: `min(100%, ${cardWidthPx}px)` }}
                  >
                    <img
                      className="q-doc-page-img"
                      src={pageUrl}
                      alt={`${displayTitle} 第 ${p.page} 页`}
                      width={imgWidth}
                      height={imgHeight}
                      style={{ aspectRatio: `${imgWidth} / ${imgHeight}` }}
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
    const imgSrc = bytes
      ? blobImgUrl
      : instanceApiUrl(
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

  if (HTML_EXTS.has(ext)) {
    return (
      <div className={`q-doc-surface ${className}`.trim()} data-testid={testId}>
        <div className="q-doc-bar" data-testid="q-doc-status-bar">
          <StatusDot
            tone="active"
            label={htmlViewMode === 'preview' ? '沙箱网页预览 · 隔离运行脚本' : 'HTML 源码只读视图'}
          />
          <div className="q-doc-bar__actions">
            <Button
              size="sm"
              variant={htmlViewMode === 'preview' ? 'primary' : 'ghost'}
              onClick={() => setHtmlViewMode('preview')}
              data-testid="q-doc-html-preview-btn"
            >
              网页预览
            </Button>
            <Button
              size="sm"
              variant={htmlViewMode === 'source' ? 'primary' : 'ghost'}
              onClick={() => setHtmlViewMode('source')}
              data-testid="q-doc-html-source-btn"
            >
              查看源码
            </Button>
          </div>
        </div>
        {htmlTruncated ? (
          <InlineNotice
            tone="warn"
            title="网页体积超过 2 MB，已截断显示前 2 MB 内容，完整查看请点击下载后本地打开。"
          />
        ) : null}
        <div className={`q-doc-stage ${htmlViewMode === 'source' ? 'q-doc-stage--scroll' : ''}`.trim()}>
          {textErr ? (
            <EmptyState icon="alert" title="读取 HTML 文件失败" desc={textErr} />
          ) : textContent === null ? (
            <div className="q-doc-skel">正在加载网页《{displayTitle}》…</div>
          ) : htmlViewMode === 'source' ? (
            <pre className="q-doc-text" data-testid="q-doc-html-source-pre">
              {textContent}
            </pre>
          ) : (
            <iframe
              className="q-doc-frame q-doc-frame--ready"
              sandbox="allow-scripts"
              referrerPolicy="no-referrer"
              srcDoc={textContent}
              title={displayTitle}
              data-testid="q-doc-html-sandbox-iframe"
              style={{ background: 'var(--q-bg)', colorScheme: 'light' }}
            />
          )}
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
