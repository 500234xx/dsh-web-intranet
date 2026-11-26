export const PBASE = '/services/platform';
export const PANEL_ID = 'dsh-web-library';
export const NS = 'dsh-web-library';

export function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (!n || n < 1024) return `${n || 0} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function extBadgeText(doc) {
  if (!doc) return 'FILE';
  if (doc.is_folder) return 'DIR';
  const raw = String(doc.ext || '').replace(/^\./, '').toUpperCase();
  return raw || 'FILE';
}

export const LIBRARY_CSS = `
.q-lib-shell {
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  height: 100%;
  background: var(--q-canvas);
  color: var(--q-text-1);
}
.q-lib-nav {
  background: var(--q-surface-1);
  border-right: 1px solid var(--q-line);
  padding: 16px 12px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  overflow-y: auto;
}
.q-lib-nav-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-lib-nav-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 8px;
  font-size: 12px;
  font-weight: 500;
  color: var(--q-text-3);
}
.q-lib-nav-btn {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-2);
  font-size: 13.5px;
  font-weight: 500;
  font-family: var(--q-font-sans);
  cursor: pointer;
  text-align: left;
  transition: background-color 120ms ease, color 120ms ease;
}
.q-lib-nav-btn:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-lib-nav-btn.active {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  font-weight: 600;
}
.q-lib-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  overflow-y: auto;
  background: var(--q-surface-0);
}
.q-lib-topbar {
  position: sticky;
  top: 0;
  z-index: 15;
  min-height: 52px;
  padding: 8px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  background: var(--q-surface-0);
  border-bottom: 1px solid var(--q-line);
}
.q-lib-content {
  padding: 20px 24px 48px;
  flex: 1;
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
.q-doc-toolbar {
  position: sticky;
  top: 0;
  z-index: 20;
  height: 48px;
  padding: 0 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  background: var(--q-surface-0);
  border-bottom: 1px solid var(--q-line);
}
.q-doc-stage {
  flex: 1;
  padding: 28px 24px 64px;
  overflow-y: auto;
  background: var(--q-surface-0);
}
.q-doc-canvas {
  max-width: 720px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.q-doc-preview-scroll {
  max-width: 920px;
  margin: 0 auto;
  overflow-x: auto;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-lg);
  background: var(--q-surface-1);
}
.q-doc-preview-iframe {
  display: block;
  width: 100%;
  min-width: 640px;
  height: calc(100vh - 140px);
  min-height: 520px;
  border: 0;
  background: var(--q-surface-0);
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
  }
}
`;

export function ensureLibraryStyles() {
  if (typeof document === 'undefined') return;
  if (document.getElementById('dsh-web-library-css')) return;
  const el = document.createElement('style');
  el.id = 'dsh-web-library-css';
  el.textContent = LIBRARY_CSS;
  document.head.appendChild(el);
}
