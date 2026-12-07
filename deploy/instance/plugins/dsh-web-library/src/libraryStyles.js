export const PANEL_ID = 'dsh-web-library';
export const NS = 'dsh-web-library';

import { formatBytes, instanceApiUrl } from '@dsh-web/ui';

export { formatBytes };

export function libraryDownloadUrl(relPath, { inline = false } = {}) {
  const qs = `path=${encodeURIComponent(String(relPath || ''))}${inline ? '&inline=1' : ''}`;
  return instanceApiUrl(`api/dsh-web-library/download?${qs}`);
}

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

function encodeResourceSegment(segment) {
  return encodeURIComponent(String(segment || '')).replace(/%3A/gi, ':');
}

export function buildSessionFileResourceUri(sessionId, relPath) {
  const sid = String(sessionId || '').trim();
  const cleanRel = String(relPath || '')
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .trim();
  if (!sid || !cleanRel) return '';
  const encodedPath = cleanRel
    .split('/')
    .filter(Boolean)
    .map(encodeResourceSegment)
    .join('/');
  return `dsh-resource://file/session/${encodeResourceSegment(sid)}/${encodedPath}`;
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
    !(typeof Blob !== 'undefined' && body instanceof Blob) &&
    !(typeof FormData !== 'undefined' && body instanceof FormData) &&
    !(typeof ReadableStream !== 'undefined' && body instanceof ReadableStream) &&
    typeof body !== 'string'
  ) {
    headers['content-type'] = headers['content-type'] || 'application/json';
    body = JSON.stringify(body);
  }
  const resp = await fetch(instanceApiUrl(`api/dsh-web-library/${cleanSub}`), {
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

const LIBRARY_CSS = `
.q-lib-shell {
  display: grid;
  grid-template-columns: 264px minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  height: 100%;
  min-height: 0;
  overflow: hidden;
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
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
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
  overscroll-behavior: contain;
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
.q-lib-tree-actions {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  opacity: 0;
  transition: opacity 120ms ease;
}
.q-lib-tree-row:hover .q-lib-tree-actions,
.q-lib-tree-row.is-active .q-lib-tree-actions,
.q-lib-tree-row:focus-within .q-lib-tree-actions {
  opacity: 1;
}
.q-lib-tree-more {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-3);
  font-family: var(--q-font-sans);
  font-size: 14px;
  font-weight: 700;
  line-height: 1;
  cursor: pointer;
  flex-shrink: 0;
}
.q-lib-tree-more:hover {
  background: var(--q-surface-3);
  color: var(--q-brand);
}
.q-lib-bottom-dock {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--q-line);
}
.q-lib-trash-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-2);
  font-family: var(--q-font-sans);
  font-size: 13.5px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color 120ms ease, color 120ms ease;
}
.q-lib-trash-btn:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-lib-trash-btn.is-active {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  font-weight: 600;
}
.q-lib-quota-card {
  padding: 8px 10px;
  border-radius: var(--q-r-md);
  background: var(--q-surface-2);
  border: 1px solid var(--q-line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.q-lib-quota-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11.5px;
  color: var(--q-text-2);
}
.q-lib-quota-nums {
  font-family: var(--q-font-mono);
  font-size: 11px;
  color: var(--q-text-3);
}
.q-lib-quota-track {
  width: 100%;
  height: 5px;
  border-radius: var(--q-r-pill);
  background: var(--q-surface-3);
  overflow: hidden;
}
.q-lib-quota-fill {
  height: 100%;
  border-radius: var(--q-r-pill);
  background: var(--q-brand);
  transition: width 240ms var(--q-ease);
}
.q-lib-quota-fill[data-tone="warn"] {
  background: var(--q-warning);
}
.q-lib-quota-fill[data-tone="danger"] {
  background: var(--q-danger);
}
.q-lib-nav-foot {
  padding: 4px 6px 2px;
  font-size: 12px;
  line-height: 18px;
  color: var(--q-text-3);
}
.q-lib-main {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  height: 100%;
  overflow-y: auto;
  overscroll-behavior: contain;
  background: var(--q-surface-0);
}
.q-lib-main .q-table th,
.q-lib-main .q-table th.q-col-actions,
.q-lib-main .q-table td.q-col-actions {
  background: var(--q-surface-0);
}
.q-lib-main .q-row:hover td,
.q-lib-main .q-row:hover td.q-col-actions {
  background: var(--q-surface-1);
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
.q-ext-badge[data-ext="PPTX"],
.q-ext-badge[data-ext="OFD"],
.q-ext-badge[data-ext="UNIVER"] {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
}
.q-search-mark {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  padding: 0 2px;
  border-radius: 2px;
}
/* 资料库触发右侧分屏文档预览时的青衡流光底衬兜底 */
.q-lib-preview-shimmer,
.uvf_fileView > .uvf_viewerShell {
  background-color: var(--q-surface-2);
  background-image: var(--q-skeleton);
  background-size: 200% 100%;
  animation: q-shimmer 1.4s linear 8;
}
@media (max-width: 820px) {
  .q-lib-shell {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr);
  }
  .q-lib-nav {
    border-right: 0;
    border-bottom: 1px solid var(--q-line);
    max-height: 240px;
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
