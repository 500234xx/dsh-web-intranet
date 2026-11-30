export const PANEL_ID = 'dsh-web-library';
export const NS = 'dsh-web-library';

export { formatBytes } from '@dsh-web/ui';

export function extBadgeText(doc) {
  if (!doc) return 'FILE';
  if (doc.is_folder) return 'DIR';
  const raw = String(doc.ext || '').replace(/^\./, '').toUpperCase();
  return raw || 'FILE';
}

export function normalizeRenamedTitle(rawInput, prevTitle, isFolder = false) {
  const clean = String(rawInput || '').trim();
  if (!clean || isFolder) return clean;
  const m = String(prevTitle || '').match(/(\.[a-z0-9]{1,8})$/i);
  if (!m) return clean;
  const ext = m[1];
  if (clean.toLowerCase().endsWith(ext.toLowerCase())) return clean;
  return `${clean}${ext}`;
}

export function workbenchButtonLabel(ext) {
  const e = String(ext || '').toLowerCase();
  if (e === '.xlsx' || e === '.xls' || e === '.docx' || e === '.pptx') {
    return '在工作台 Univer 中深度编辑';
  }
  if (e === '.md' || e === '.markdown') {
    return '在工作台编辑器中深度编辑';
  }
  if (e === '.csv' || e === '.txt' || e === '.json' || e === '.py' || e === '.yml' || e === '.yaml') {
    return '在工作台审阅器中深度编辑';
  }
  return '在工作台侧栏中打开';
}

export async function libraryFetch(subPath, init = {}) {
  const cleanSub = String(subPath || '').replace(/^\/+/, '');
  const headers = { ...(init.headers || {}) };
  let body = init.body;
  if (
    body !== undefined &&
    body !== null &&
    !(body instanceof ArrayBuffer) &&
    !ArrayBuffer.isView(body) &&
    typeof body !== 'string'
  ) {
    headers['content-type'] = headers['content-type'] || 'application/json';
    body = JSON.stringify(body);
  }
  const resp = await fetch(`api/dsh-web-library/${cleanSub}`, {
    ...init,
    headers,
    body,
    credentials: 'same-origin',
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data?.ok === false) {
    const err = new Error((data && data.error) || `资料库请求失败（HTTP ${resp.status}）`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

function encodeFileUriSegment(seg) {
  return encodeURIComponent(seg).replace(/%3A/gi, ':');
}

export function buildSessionFileResourceUri(sessionId, relPath) {
  const cleanRel = String(relPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '');
  const encodedRel = cleanRel.split('/').map(encodeFileUriSegment).join('/');
  return `dsh-resource://file/session/${encodeFileUriSegment(sessionId)}/${encodedRel}`;
}

async function waitForMountedRightSidebarSession(sidebarRight, sessions, timeoutMs = 3000) {
  const readNow = () => {
    const mounted =
      sidebarRight &&
      sidebarRight.mounted &&
      typeof sidebarRight.mounted.getSnapshot === 'function'
        ? sidebarRight.mounted.getSnapshot()
        : undefined;
    if (mounted) return String(mounted);
    const byId =
      sessions && sessions.list && typeof sessions.list.getSnapshot === 'function'
        ? sessions.list.getSnapshot().byId || {}
        : {};
    for (const s of Object.values(byId)) {
      if (s && s.id && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0) {
        return String(s.id);
      }
    }
    return '';
  };

  const immediate = readNow();
  if (immediate) return immediate;

  return new Promise((resolve) => {
    const started = Date.now();
    const timer = setInterval(() => {
      const hit = readNow();
      if (hit || Date.now() - started >= timeoutMs) {
        clearInterval(timer);
        resolve(hit || '');
      }
    }, 35);
  });
}

const UNIVER_WORKBENCH_EXTS = new Set(['.xlsx', '.xls', '.csv', '.tsv', '.docx', '.pptx']);

export async function openFileInWorkbench(workbenchCtx, relPath) {
  const cleanRel = String(relPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '');
  if (!cleanRel) return false;

  let targetRel = cleanRel;
  const extMatch = cleanRel.match(/(\.[a-z0-9]+)$/i);
  const ext = extMatch ? extMatch[1].toLowerCase() : '';
  if (UNIVER_WORKBENCH_EXTS.has(ext) && ext !== '.xls') {
    try {
      const conv = await libraryFetch('open-univer', {
        method: 'POST',
        body: { path: cleanRel },
      });
      if (conv && conv.univerRelPath) {
        targetRel = String(conv.univerRelPath).replace(/^\/+/, '');
      }
    } catch {
      // 若伴生转换不可用，平滑回退至内置文档预览器
    }
  }

  const { layout, sidebarRight, sessions, uiWorkspace } = workbenchCtx || {};

  if (layout && typeof layout.closePanel === 'function') {
    layout.closePanel();
  } else if (layout && typeof layout.selectPanel === 'function') {
    layout.selectPanel(null);
  }

  let sid = await waitForMountedRightSidebarSession(sidebarRight, sessions, 120);
  if (!sid) {
    if (typeof window !== 'undefined' && typeof window.__dshStartPresetSession === 'function') {
      try {
        sid = (await window.__dshStartPresetSession('standard')) || '';
      } catch {}
    } else if (uiWorkspace && typeof uiWorkspace.startSession === 'function') {
      try {
        uiWorkspace.startSession();
      } catch {}
    }
    if (!sid) {
      sid = await waitForMountedRightSidebarSession(sidebarRight, sessions, 3000);
    } else {
      await waitForMountedRightSidebarSession(sidebarRight, sessions, 600);
    }
  }

  if (sidebarRight && typeof sidebarRight.openResource === 'function' && sid) {
    const uri = buildSessionFileResourceUri(sid, targetRel);
    try {
      sidebarRight.openResource(uri, { destination: 'sidebar' });
      return true;
    } catch {
      // 若某个生僻扩展名暂无专用预览器认领，降级打开工作台右侧文件树定位查看
    }
  }
  if (sidebarRight && typeof sidebarRight.openTab === 'function') {
    try {
      sidebarRight.openTab('files');
      return true;
    } catch {}
  }
  return false;
}

const LIBRARY_CSS = `
.q-lib-shell {
  display: grid;
  grid-template-columns: 264px minmax(0, 1fr);
  height: 100%;
  background: var(--q-canvas);
  color: var(--q-text-1);
}
.q-lib-nav {
  background: var(--q-surface-1);
  border-right: 1px solid var(--q-line);
  padding: 14px 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
}
.q-lib-nav-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 34px;
  padding: 0 6px 0 10px;
  font-size: 14px;
  font-weight: 600;
  color: var(--q-text-1);
}
.q-lib-tree-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
.q-lib-tree-row {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: 34px;
  padding: 0 6px;
  border-radius: var(--q-r-md);
  color: var(--q-text-2);
  transition: background-color 120ms ease, color 120ms ease;
}
.q-lib-tree-row:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-lib-tree-row.is-active {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  font-weight: 600;
}
.q-lib-tree-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: inherit;
  cursor: pointer;
  flex-shrink: 0;
}
.q-lib-tree-toggle:hover {
  background: var(--q-surface-3);
}
.q-lib-tree-label {
  display: flex;
  align-items: center;
  gap: 7px;
  flex: 1;
  min-width: 0;
  height: 32px;
  padding: 0 4px;
  border: 0;
  background: transparent;
  color: inherit;
  font-family: var(--q-font-sans);
  font-size: 13.5px;
  font-weight: inherit;
  text-align: left;
  cursor: pointer;
}
.q-lib-tree-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.q-lib-tree-count {
  font-size: 11.5px;
  color: var(--q-text-3);
  font-family: var(--q-font-mono);
  flex-shrink: 0;
}
.q-lib-tree-add {
  display: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-3);
  cursor: pointer;
  flex-shrink: 0;
}
.q-lib-tree-row:hover .q-lib-tree-add,
.q-lib-tree-row.is-active .q-lib-tree-add {
  display: inline-flex;
}
.q-lib-tree-add:hover {
  background: var(--q-surface-3);
  color: var(--q-brand);
}
.q-lib-nav-foot {
  padding: 10px 10px 4px;
  border-top: 1px solid var(--q-line);
  font-size: 12px;
  line-height: 18px;
  color: var(--q-text-3);
}
.q-lib-main {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  overflow-y: auto;
  background: var(--q-surface-0);
}
.q-lib-drop-overlay {
  position: sticky;
  top: 0;
  left: 0;
  right: 0;
  z-index: 40;
  margin: 12px 24px 0;
  padding: 14px 18px;
  border-radius: var(--q-r-lg);
  border: 2px solid var(--q-brand);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font-size: 14px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 10px;
}
.q-lib-topbar {
  position: sticky;
  top: 0;
  z-index: 15;
  min-height: 56px;
  padding: 10px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  background: var(--q-surface-0);
  border-bottom: 1px solid var(--q-line);
}
.q-lib-crumbs {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  min-width: 0;
}
.q-lib-crumb-btn {
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-2);
  font-family: var(--q-font-sans);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
}
.q-lib-crumb-btn:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-lib-crumb-btn.is-current {
  color: var(--q-text-1);
  font-weight: 600;
}
.q-lib-content {
  padding: 20px 24px 48px;
  flex: 1;
}
.q-lib-more-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 28px;
  padding: 0;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-sm);
  background: var(--q-surface-1);
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 16px;
  font-weight: 700;
  line-height: 1;
  cursor: pointer;
  flex-shrink: 0;
}
.q-lib-more-btn:hover {
  background: var(--q-surface-2);
  border-color: var(--q-line-strong);
  color: var(--q-brand);
}
.q-ext-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 42px;
  height: 20px;
  padding: 0 6px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  color: var(--q-text-3);
  font-family: var(--q-font-mono);
  font-size: 11.5px;
  font-weight: 500;
  flex-shrink: 0;
}
.q-ext-badge[data-ext="DOCX"],
.q-ext-badge[data-ext="XLSX"],
.q-ext-badge[data-ext="XLS"],
.q-ext-badge[data-ext="PPTX"] {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
}
.q-doc-toolbar {
  position: sticky;
  top: 0;
  z-index: 20;
  min-height: 52px;
  padding: 8px 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  background: var(--q-surface-0);
  border-bottom: 1px solid var(--q-line);
}
.q-doc-stage {
  flex: 1;
  padding: 24px 24px 64px;
  overflow-y: auto;
  background: var(--q-surface-0);
}
.q-doc-canvas {
  max-width: 760px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.q-doc-canvas--wide {
  max-width: 1080px;
}
.q-doc-paper {
  padding: 32px 40px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-lg);
  background: var(--q-surface-0);
  color: var(--q-text-1);
  font-size: 15px;
  line-height: 27px;
}
.q-doc-preview-frame-wrap {
  max-width: 1040px;
  margin: 0 auto;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-lg);
  overflow: hidden;
  background: var(--q-surface-1);
}
.q-doc-preview-iframe {
  display: block;
  width: 100%;
  height: calc(100vh - 150px);
  min-height: 540px;
  border: 0;
  background: var(--q-surface-0);
}
.q-rich-editor {
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-lg);
  background: var(--q-surface-0);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.q-rich-editor:focus-within {
  border-color: var(--q-brand);
  box-shadow: var(--q-focus);
}
.q-rich-toolbar {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  padding: 8px 12px;
  background: var(--q-surface-1);
  border-bottom: 1px solid var(--q-line);
}
.q-rich-tool-btn {
  height: 28px;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-2);
  font-size: 12.5px;
  font-weight: 500;
  font-family: var(--q-font-sans);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.q-rich-tool-btn:hover:not(:disabled) {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-rich-tool-btn.is-active {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  border-color: var(--q-line);
  font-weight: 600;
}
.q-rich-tool-btn:disabled {
  color: var(--q-text-disabled);
  cursor: not-allowed;
}
.q-rich-tool-sep {
  width: 1px;
  height: 16px;
  background: var(--q-line);
  margin: 0 4px;
  flex-shrink: 0;
}
.q-rich-body {
  padding: 28px 36px 40px;
  min-height: 420px;
}
.q-rich-body .ProseMirror {
  outline: none;
  min-height: 360px;
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 15px;
  line-height: 1.75;
}
.q-rich-body .ProseMirror p.is-editor-empty:first-child::before {
  content: attr(data-placeholder);
  float: left;
  color: var(--q-text-3);
  pointer-events: none;
  height: 0;
}
.q-rich-body .ProseMirror h1 {
  font-size: 24px;
  line-height: 1.35;
  font-weight: 700;
  margin: 20px 0 12px;
  color: var(--q-text-1);
}
.q-rich-body .ProseMirror h1:first-child {
  margin-top: 0;
}
.q-rich-body .ProseMirror h2 {
  font-size: 19px;
  line-height: 1.4;
  font-weight: 600;
  margin: 18px 0 10px;
  color: var(--q-text-1);
}
.q-rich-body .ProseMirror h3 {
  font-size: 16px;
  line-height: 1.45;
  font-weight: 600;
  margin: 14px 0 8px;
  color: var(--q-text-1);
}
.q-rich-body .ProseMirror p {
  margin: 0 0 10px;
}
.q-rich-body .ProseMirror ul,
.q-rich-body .ProseMirror ol {
  margin: 8px 0 12px;
  padding-left: 24px;
}
.q-rich-body .ProseMirror ul[data-type="taskList"] {
  list-style: none;
  padding-left: 4px;
}
.q-rich-body .ProseMirror ul[data-type="taskList"] li {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 6px 0;
}
.q-rich-body .ProseMirror blockquote {
  margin: 12px 0;
  padding: 8px 14px;
  border-left: 3px solid var(--q-brand);
  background: var(--q-surface-1);
  color: var(--q-text-2);
  border-radius: 0 var(--q-r-sm) var(--q-r-sm) 0;
}
.q-rich-body .ProseMirror pre {
  margin: 12px 0;
  padding: 12px 14px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  font-family: var(--q-font-mono);
  font-size: 13px;
  line-height: 1.6;
  overflow-x: auto;
}
.q-rich-body .ProseMirror code {
  font-family: var(--q-font-mono);
  font-size: 0.9em;
  padding: 1px 5px;
  border-radius: var(--q-radius-xs);
  background: var(--q-surface-2);
}
.q-rich-body .ProseMirror pre code {
  padding: 0;
  background: transparent;
}
.q-rich-body .ProseMirror table {
  border-collapse: collapse;
  width: 100%;
  margin: 14px 0;
  table-layout: fixed;
}
.q-rich-body .ProseMirror th,
.q-rich-body .ProseMirror td {
  border: 1px solid var(--q-line-strong);
  padding: 8px 10px;
  vertical-align: top;
  text-align: left;
}
.q-rich-body .ProseMirror th {
  background: var(--q-surface-1);
  font-weight: 600;
}
.q-rich-body .ProseMirror img.q-rich-img {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 12px 0 16px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  cursor: zoom-in;
}
.q-rich-zoom-img {
  display: block;
  max-width: 100%;
  max-height: 76vh;
  margin: 0 auto;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
}
.q-search-mark {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  padding: 0 2px;
  border-radius: 2px;
}
@media (max-width: 820px) {
  .q-lib-shell {
    grid-template-columns: minmax(0, 1fr);
  }
  .q-lib-nav {
    border-right: 0;
    border-bottom: 1px solid var(--q-line);
    max-height: 240px;
  }
  .q-rich-body,
  .q-doc-paper {
    padding: 18px 16px 28px;
  }
}
`;

export function ensureLibraryStyles() {
  if (typeof document === 'undefined') return;
  const existing = document.getElementById('dsh-web-library-css');
  if (existing) {
    existing.textContent = LIBRARY_CSS;
    return;
  }
  const el = document.createElement('style');
  el.id = 'dsh-web-library-css';
  el.textContent = LIBRARY_CSS;
  document.head.appendChild(el);
}
