import React, { useEffect, useRef, useState } from 'react';
import { InlineNotice, Skeleton, platformFetch } from '@dsh-web/ui';
import { PBASE } from '../libraryStyles.js';

const scriptPromiseCache = new Map();

function loadOnlyOfficeScript(apiJsUrl) {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return Promise.reject(new Error('浏览器环境不可用'));
  }
  if (window.DocsAPI && typeof window.DocsAPI.DocEditor === 'function') {
    return Promise.resolve(window.DocsAPI);
  }
  const src = apiJsUrl || '/services/onlyoffice/web-apps/apps/api/documents/api.js';
  if (scriptPromiseCache.has(src)) {
    return scriptPromiseCache.get(src);
  }
  const p = new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[data-oo-api="${src}"]`);
    if (existing && window.DocsAPI && typeof window.DocsAPI.DocEditor === 'function') {
      resolve(window.DocsAPI);
      return;
    }
    const script = document.createElement('script');
    script.src = src;
    script.async = true;
    script.setAttribute('data-oo-api', src);

    const timeoutId = setTimeout(() => {
      scriptPromiseCache.delete(src);
      reject(new Error('加载在线编辑组件超时'));
    }, 10000);

    script.onload = () => {
      clearTimeout(timeoutId);
      if (window.DocsAPI && typeof window.DocsAPI.DocEditor === 'function') {
        resolve(window.DocsAPI);
      } else {
        scriptPromiseCache.delete(src);
        reject(new Error('在线编辑组件未就绪'));
      }
    };

    script.onerror = () => {
      clearTimeout(timeoutId);
      scriptPromiseCache.delete(src);
      try {
        script.remove();
      } catch {
        // ignore
      }
      reject(new Error('在线编辑服务连接失败'));
    };

    document.head.appendChild(script);
  });

  scriptPromiseCache.set(src, p);
  return p;
}

export function OnlyOfficeEditor({ doc, onSavedStateChange }) {
  const hostRef = useRef(null);
  const editorRef = useRef(null);
  const savedCbRef = useRef(onSavedStateChange);
  savedCbRef.current = onSavedStateChange;
  const [phase, setPhase] = useState('loading'); // 'loading' | 'ready' | 'fallback'

  const docId = doc ? doc.id : '';
  const previewHref = `${PBASE}/api/library/docs/${encodeURIComponent(docId)}/preview?v=${encodeURIComponent(
    (doc && doc.version_no) || 1,
  )}`;

  useEffect(() => {
    if (!docId) return undefined;
    let cancelled = false;
    let readyReached = false;
    setPhase('loading');

    const cleanupEditor = () => {
      if (editorRef.current && typeof editorRef.current.destroyEditor === 'function') {
        try {
          editorRef.current.destroyEditor();
        } catch {
          // ignore
        }
      }
      editorRef.current = null;
      if (hostRef.current) {
        hostRef.current.replaceChildren();
      }
    };

    (async () => {
      try {
        const cfgData = await platformFetch(
          PBASE,
          `/api/library/docs/${encodeURIComponent(docId)}/onlyoffice-config`,
        );
        if (cancelled) return;
        const DocsAPI = await loadOnlyOfficeScript(cfgData.api_js);
        if (cancelled || !hostRef.current) return;

        cleanupEditor();
        const targetId = `q-oo-frame-${docId.replace(/[^a-zA-Z0-9_-]/g, '')}-${Date.now()}`;
        const mountEl = document.createElement('div');
        mountEl.id = targetId;
        mountEl.style.width = '100%';
        mountEl.style.height = '100%';
        hostRef.current.appendChild(mountEl);

        const fullConfig = {
          ...cfgData.config,
          width: '100%',
          height: '100%',
          events: {
            onAppReady() {
              readyReached = true;
              if (!cancelled) setPhase('ready');
            },
            onDocumentStateChange(ev) {
              if (savedCbRef.current && ev && typeof ev.data === 'boolean') {
                savedCbRef.current(ev.data);
              }
            },
            onError() {
              if (!cancelled && !readyReached) {
                cleanupEditor();
                setPhase('fallback');
              }
            },
          },
        };

        editorRef.current = new DocsAPI.DocEditor(targetId, fullConfig);
        setPhase('ready');
      } catch {
        if (!cancelled) {
          cleanupEditor();
          setPhase('fallback');
        }
      }
    })();

    return () => {
      cancelled = true;
      cleanupEditor();
    };
  }, [docId]);

  if (phase === 'fallback') {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }} data-testid="doc-onlyoffice-fallback">
        <InlineNotice tone="info" testId="doc-onlyoffice-fallback-notice">
          在线协同编辑服务暂未就绪，已自动切换为高清阅读预览视图；您仍可直接下载原件或在对话中引用该文档。
        </InlineNotice>
        <div className="q-doc-preview-scroll" data-testid="doc-office-preview-wrap">
          <iframe title={`${doc.title} 预览`} src={previewHref} className="q-doc-preview-iframe" />
        </div>
      </div>
    );
  }

  return (
    <div
      className="q-oo-wrap"
      style={{ minHeight: 'calc(100vh - 120px)', position: 'relative' }}
      data-testid="doc-onlyoffice-editor"
    >
      {phase === 'loading' ? (
        <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Skeleton width="36%" height={20} />
          <Skeleton width="100%" height={420} />
        </div>
      ) : null}
      <div
        ref={hostRef}
        className="q-oo-host"
        style={{
          minHeight: 'calc(100vh - 120px)',
          display: phase === 'loading' ? 'none' : 'block',
        }}
      />
    </div>
  );
}
