// 全平台统一零框架依赖文档缓冲挂载与侧栏桥接模块（供 React 组件及原生 DOM 插件同源复用）

export function extOfPath(nameOrPath) {
  const s = String(nameOrPath || '').trim();
  const base = s.split('/').pop() || s;
  const idx = base.lastIndexOf('.');
  return idx < 0 ? '' : base.slice(idx).toLowerCase();
}

export function formatBytes(bytes, { emptyOnZero = false } = {}) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return emptyOnZero ? '' : '0 B';
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function resolveJhubSubpath(loc = typeof window !== 'undefined' ? window.location : null) {
  if (!loc) return '';
  const m = String(loc.pathname || '').match(/^\/user\/[^/]+/);
  return m ? m[0] : '';
}

export function resolveInstanceEndpoint(subPath, loc = typeof window !== 'undefined' ? window.location : null) {
  const clean = String(subPath || '').replace(/^\/+/, '');
  const prefix = resolveJhubSubpath(loc);
  return prefix ? `${prefix}/${clean}` : `/${clean}`;
}

export function resolveUniverViewerUrl(rawUrl, locale = 'zh-CN', loc) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return '';
  const prefix = resolveJhubSubpath(loc);
  let url = rawUrl.trim();
  if (prefix && url.startsWith('/univer-viewer')) {
    url = `${prefix}${url}`;
  }
  if (!/[?&]lang=/i.test(url)) {
    url += `${url.includes('?') ? '&' : '?'}lang=${encodeURIComponent(locale)}`;
  }
  return url;
}

function isInspectReadOnlyActive() {
  return Boolean(globalThis.__dshInspectContext && globalThis.__dshInspectContext.active);
}

/**
 * 在指定 DOM 容器内挂载受控字节缓冲办公编辑器（底层复用底座 dsh-univer-office@0.6.2）。
 * 缓冲文件隔离于宿主瞬态目录，仅在调用 flush()/save() 时导出最新字节流，完整支撑 ETag/If-Match 乐观锁保存与历史只读查看。
 */
export async function mountOfficeBuffer(
  container,
  {
    bytes,
    name = '文稿.docx',
    readOnly = false,
    sheet = '',
    range = '',
    onDirty = () => {},
    onSave,
    onError = () => {},
    pollIntervalMs = 1500,
    timeoutMs = 30000,
    fetchImpl = typeof fetch === 'function' ? fetch.bind(globalThis) : null,
  } = {},
) {
  if (!container || typeof container.appendChild !== 'function') {
    throw new TypeError('文档编辑器需要有效的 HTML 容器节点');
  }
  const normalizedBytes =
    bytes instanceof Uint8Array
      ? bytes
      : bytes instanceof ArrayBuffer
        ? new Uint8Array(bytes)
        : null;
  const ext = extOfPath(name) || '.docx';
  const needsPkHeader = ext === '.docx' || ext === '.xlsx' || ext === '.pptx';
  const minLen = ext === '.csv' || ext === '.tsv' ? 1 : 4;
  if (
    !normalizedBytes ||
    normalizedBytes.length < minLen ||
    (needsPkHeader && (normalizedBytes[0] !== 0x50 || normalizedBytes[1] !== 0x4b))
  ) {
    throw new TypeError('文档编辑器需要有效的 Office 文稿字节流');
  }
  if (typeof fetchImpl !== 'function') {
    throw new Error('当前运行环境缺少 fetch 接口');
  }

  const effectiveReadOnly = Boolean(readOnly || isInspectReadOnlyActive());
  const original = normalizedBytes.slice();
  const doc = container.ownerDocument || document;

  const wrapper = doc.createElement('section');
  wrapper.className = 'q-doc-buffer audit-word-editor';
  wrapper.setAttribute('data-readonly', effectiveReadOnly ? 'true' : 'false');

  const skel = doc.createElement('div');
  skel.className = 'q-doc-skel';
  skel.setAttribute('aria-hidden', 'true');
  skel.textContent = '正在加载在线文稿界面…';

  const iframe = doc.createElement('iframe');
  iframe.className = 'q-doc-frame q-doc-frame--loading';
  iframe.title = String(name || '在线文稿');
  iframe.setAttribute('data-univer-iframe', 'buffer');

  wrapper.appendChild(skel);
  wrapper.appendChild(iframe);
  container.appendChild(wrapper);

  let disposed = false;
  let bufferId = '';
  let savedHeadRev = 0;
  let currentHeadRev = 0;
  let lastNotifiedDirty = false;
  let savedBytes = original.slice();
  let queue = Promise.resolve();
  let pollTimer = null;
  let bootTimer = null;

  const reportError = (err) => {
    const wrapped = err instanceof Error ? err : new Error(String(err || '在线文稿操作异常'));
    onError(wrapped);
    return wrapped;
  };

  const notifyDirtyIfChanged = () => {
    if (disposed || effectiveReadOnly) return;
    const isDirty = currentHeadRev !== savedHeadRev;
    if (isDirty !== lastNotifiedDirty) {
      lastNotifiedDirty = isDirty;
      onDirty(isDirty);
    }
  };

  const refreshStateOnce = async () => {
    if (disposed || !bufferId) return currentHeadRev;
    const stUrl = resolveInstanceEndpoint(`univer-api/buffer-state?id=${encodeURIComponent(bufferId)}`);
    const resp = await fetchImpl(stUrl, { credentials: 'same-origin' });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data || data.ok === false) {
      throw new Error((data && data.message) || '读取在线文稿修订状态失败');
    }
    if (typeof data.headRev === 'number' && !Number.isNaN(data.headRev)) {
      currentHeadRev = data.headRev;
      notifyDirtyIfChanged();
    }
    return currentHeadRev;
  };

  const destroy = () => {
    if (disposed) return;
    disposed = true;
    if (bootTimer) {
      clearTimeout(bootTimer);
      bootTimer = null;
    }
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    try {
      wrapper.remove();
    } catch {
      if (wrapper.parentNode) wrapper.parentNode.removeChild(wrapper);
    }
    if (bufferId) {
      const closeUrl = resolveInstanceEndpoint(`univer-api/buffer-close?id=${encodeURIComponent(bufferId)}`);
      void fetchImpl(closeUrl, {
        method: 'POST',
        credentials: 'same-origin',
        keepalive: true,
      }).catch(() => {});
    }
  };

  try {
    const cleanSheet = String(sheet || '').trim();
    const cleanRange = String(range || '').trim();
    const openQs = new URLSearchParams({
      name: String(name || '文稿.docx'),
      editable: effectiveReadOnly ? 'false' : 'true',
    });
    if (cleanSheet) openQs.set('sheet', cleanSheet);
    if (cleanRange) openQs.set('range', cleanRange);
    const openUrl = resolveInstanceEndpoint(`univer-api/buffer-open?${openQs.toString()}`);
    const openResp = await fetchImpl(openUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/octet-stream' },
      body: original,
    });
    const openData = await openResp.json().catch(() => ({}));
    if (!openResp.ok || !openData || !openData.ok || !openData.bufferId || !openData.viewerUrl) {
      throw new Error(
        (openData && openData.message) ||
          (openResp.status === 404
            ? '当前环境尚未启用离线办公套件（dsh-univer-office），仍可直接导出原文件查看'
            : '打开在线文稿失败'),
      );
    }
    if (disposed) {
      const staleUrl = resolveInstanceEndpoint(
        `univer-api/buffer-close?id=${encodeURIComponent(openData.bufferId)}`,
      );
      void fetchImpl(staleUrl, { method: 'POST', credentials: 'same-origin' }).catch(() => {});
      throw new Error('文稿编辑器已关闭');
    }

    bufferId = String(openData.bufferId);
    savedHeadRev = Number(openData.headRev || 0);
    currentHeadRev = savedHeadRev;

    let viewerSrc = resolveUniverViewerUrl(openData.viewerUrl);
    if (cleanSheet && !/[?&]sheet=/i.test(viewerSrc)) {
      viewerSrc += `${viewerSrc.includes('?') ? '&' : '?'}sheet=${encodeURIComponent(cleanSheet)}`;
    }
    if (cleanRange && !/[?&]range=/i.test(viewerSrc)) {
      viewerSrc += `${viewerSrc.includes('?') ? '&' : '?'}range=${encodeURIComponent(cleanRange)}`;
    }
    await new Promise((resolve, reject) => {
      bootTimer = setTimeout(() => {
        reject(new Error('在线文稿界面加载超时'));
      }, timeoutMs);
      const onLoad = () => {
        if (bootTimer) {
          clearTimeout(bootTimer);
          bootTimer = null;
        }
        iframe.removeEventListener('load', onLoad);
        skel.style.display = 'none';
        iframe.className = 'q-doc-frame q-doc-frame--ready';
        resolve();
      };
      iframe.addEventListener('load', onLoad);
      iframe.src = viewerSrc;
    });

    if (!effectiveReadOnly && pollIntervalMs > 0) {
      pollTimer = setInterval(() => {
        void refreshStateOnce().catch(() => {});
      }, pollIntervalMs);
    }
  } catch (err) {
    const wrapped = reportError(err);
    destroy();
    throw wrapped;
  }

  async function capture() {
    if (disposed) throw new Error('文稿编辑器已关闭');
    if (effectiveReadOnly) {
      return { bytes: savedBytes.slice(), headRev: savedHeadRev };
    }
    await refreshStateOnce();
    if (disposed) throw new Error('文稿编辑器已关闭');
    if (currentHeadRev === savedHeadRev) {
      return { bytes: savedBytes.slice(), headRev: savedHeadRev };
    }
    const expUrl = resolveInstanceEndpoint(`univer-api/buffer-export?id=${encodeURIComponent(bufferId)}`);
    const expResp = await fetchImpl(expUrl, {
      method: 'POST',
      credentials: 'same-origin',
    });
    if (!expResp.ok) {
      const errBody = await expResp.json().catch(() => ({}));
      throw new Error((errBody && errBody.message) || '导出在线文稿字节流失败');
    }
    const exported = new Uint8Array(await expResp.arrayBuffer());
    if (disposed) throw new Error('文稿编辑器已关闭');
    if (!exported.length) {
      throw new Error('在线文稿未返回有效文件内容');
    }
    const headerRev = Number(expResp.headers.get('x-univer-head-rev'));
    const resolvedRev = Number.isFinite(headerRev) ? headerRev : currentHeadRev;
    currentHeadRev = resolvedRev;
    return { bytes: exported, headRev: resolvedRev };
  }

  function serialize(task) {
    const next = queue.then(task);
    queue = next.catch(() => {});
    return next;
  }

  return {
    get dirty() {
      return !effectiveReadOnly && currentHeadRev !== savedHeadRev;
    },
    flush() {
      return serialize(async () => (await capture()).bytes);
    },
    save() {
      if (effectiveReadOnly) {
        return Promise.reject(new Error('历史或已完成文稿仅供查看，请切换可编辑文稿后保存'));
      }
      if (typeof onSave !== 'function') {
        return Promise.reject(new Error('文稿保存接口未配置'));
      }
      return serialize(async () => {
        const captured = await capture();
        await onSave(captured.bytes.slice());
        if (!disposed) {
          savedBytes = captured.bytes.slice();
          savedHeadRev = captured.headRev;
          lastNotifiedDirty = currentHeadRev !== savedHeadRev;
          onDirty(lastNotifiedDirty);
        }
        return captured.bytes;
      });
    },
    destroy,
  };
}

/**
 * 将 .pdf / .ofd / .pptx / .doc / .xls / .ppt 原始字节流提交至宿主瞬态页图渲染接口，返回免 PDFium 高清 PNG 页图列表与 URL 构造器。
 */
export async function renderOfficeBufferPages(
  bytes,
  {
    name = '原件.pdf',
    signal,
    fetchImpl = typeof fetch === 'function' ? fetch.bind(globalThis) : null,
    loc,
  } = {},
) {
  const normalizedBytes =
    bytes instanceof Uint8Array
      ? bytes
      : bytes instanceof ArrayBuffer
        ? new Uint8Array(bytes)
        : null;
  if (!normalizedBytes || normalizedBytes.length < 4) {
    throw new TypeError('版式预览需要有效的文档字节流');
  }
  if (typeof fetchImpl !== 'function') {
    throw new Error('当前运行环境缺少 fetch 接口');
  }
  const qs = new URLSearchParams({ name: String(name || '原件.pdf') });
  const url = resolveInstanceEndpoint(`univer-api/buffer-pages?${qs.toString()}`, loc);
  const resp = await fetchImpl(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'content-type': 'application/octet-stream' },
    body: normalizedBytes,
    ...(signal ? { signal } : {}),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || !data || data.ok === false || !Array.isArray(data.pages) || !data.cacheKey) {
    throw new Error((data && (data.message || data.error)) || '生成原件高清版式页图失败');
  }
  const cacheKey = String(data.cacheKey);
  return {
    cacheKey,
    pageCount: Number(data.pageCount) || data.pages.length,
    pages: data.pages,
    pageImageUrl(pageNo) {
      return resolveInstanceEndpoint(
        `univer-api/buffer-page-image?key=${encodeURIComponent(cacheKey)}&page=${Number(pageNo) || 1}`,
        loc,
      );
    },
  };
}

/**
 * 在对话会话视图中唤起右侧栏原生文档预览面板（自动路由 .ofd 与新旧 Office）。
 */
export async function openDocumentSidebar(relPath, options = {}) {
  const cleanRel = String(relPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .trim();
  if (!cleanRel || typeof window === 'undefined') return false;
  if (extOfPath(cleanRel) === '.ofd' && typeof window.__dshPreviewOfdInSidebar === 'function') {
    return Boolean(await window.__dshPreviewOfdInSidebar(cleanRel));
  }
  if (typeof window.__dshOpenNativeFilePreview === 'function') {
    return Boolean(await window.__dshOpenNativeFilePreview(cleanRel, options));
  }
  return false;
}
