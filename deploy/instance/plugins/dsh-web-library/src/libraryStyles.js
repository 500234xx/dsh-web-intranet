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

export function formatKindLabel(doc) {
  const ext = String(doc?.ext || '').toLowerCase();
  if (ext === '.docx') return 'Word 文档';
  if (ext === '.xlsx') return 'Excel 表格';
  if (ext === '.pptx') return 'PPT 演示';
  if (ext === '.md') return '在线云文档';
  if (ext === '.csv') return '数据表格';
  if (ext === '.pdf') return 'PDF 文档';
  if (ext === '.png' || ext === '.jpg' || ext === '.jpeg' || ext === '.webp' || ext === '.svg') {
    return '图表图片';
  }
  if (ext === '.txt') return '纯文本文档';
  if (ext === '.json') return 'JSON 数据';
  if (ext === '.py') return 'Python 脚本';
  return '办公资料';
}

export function formatSpaceLabel(item) {
  if (!item) return '—';
  const kind = item.space_kind || item.kind || '';
  const raw = String(item.space_name || item.name || '').trim();
  if (kind === 'personal' || raw === '我的资料') return '我的空间';
  if (kind === 'company_templates' || raw === '公文与 PPT 母版库') return '模板中心';
  return raw || '—';
}

export function formatEditorLabel(editor) {
  const s = String(editor || '').trim();
  if (!s || s === 'system') return '系统预置';
  if (s === 'onlyoffice') return '在线协同';
  return s;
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

const LIBRARY_CSS = `
.q-lib-shell {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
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
.q-lib-nav-group--shared {
  padding-top: 10px;
  border-top: 1px solid var(--q-line);
}
.q-lib-nav-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 36px;
  padding: 0 4px 0 10px;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--q-text-1);
}
.q-lib-nav-head__title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  color: var(--q-text-1);
}
.q-lib-nav-btn {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  height: 36px;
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
.q-lib-nav-btn--sub {
  padding-left: 18px;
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
.q-lib-seg-prominent {
  padding: 3px;
  border: 1px solid var(--q-line-strong);
  background: var(--q-surface-2);
}
.q-lib-seg-prominent .q-seg__item {
  font-weight: 500;
  color: var(--q-text-2);
}
.q-lib-seg-prominent .q-seg__item[aria-pressed="true"],
.q-lib-seg-prominent .q-seg__item[aria-selected="true"] {
  background: var(--q-brand);
  color: var(--q-text-on-brand);
  font-weight: 600;
  box-shadow: var(--q-shadow-seg);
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
  letter-spacing: 1px;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color 120ms ease, color 120ms ease, border-color 120ms ease;
}
.q-lib-more-btn:hover {
  background: var(--q-surface-2);
  border-color: var(--q-line-strong);
  color: var(--q-brand);
}
.q-lib-more-btn:focus-visible {
  outline: none;
  box-shadow: var(--q-focus);
}
.q-lib-artifact-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 16px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  color: var(--q-text-2);
  font-size: 13.5px;
  line-height: 21px;
}
.q-ver-current-tag {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font-weight: 600;
}
.q-lib-space-badge {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font-weight: 500;
  flex-shrink: 0;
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
.q-ext-badge[data-ext="DOCX"],
.q-ext-badge[data-ext="XLSX"],
.q-ext-badge[data-ext="PPTX"] {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
}
.q-tpl-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(292px, 1fr));
  gap: 16px;
}
.q-tpl-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
  padding: 18px 20px;
  border-radius: var(--q-r-lg);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  transition: border-color 140ms ease, background-color 140ms ease;
}
.q-tpl-card:hover {
  border-color: var(--q-line-strong);
  background: var(--q-surface-0);
}
.q-tpl-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.q-tpl-card__title {
  margin: 0;
  font-size: 15.5px;
  line-height: 22px;
  font-weight: 600;
  color: var(--q-text-1);
  cursor: pointer;
}
.q-tpl-card__title:hover {
  color: var(--q-brand);
}
.q-tpl-card__desc {
  margin: 0;
  font-size: 13px;
  line-height: 20px;
  color: var(--q-text-2);
}
.q-tpl-card__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 4px;
}
.q-doc-toolbar {
  position: sticky;
  top: 0;
  z-index: 20;
  min-height: 48px;
  padding: 6px 20px;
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
.q-doc-stage--flush {
  padding: 12px 16px 16px;
}
.q-doc-canvas {
  max-width: 820px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.q-doc-preview-scroll {
  max-width: 980px;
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
.q-oo-wrap {
  width: 100%;
  height: calc(100vh - 112px);
  min-height: calc(100vh - 120px);
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  overflow: hidden;
  background: var(--q-surface-1);
}
.q-oo-host {
  width: 100%;
  height: 100%;
  min-height: calc(100vh - 120px);
}
.q-oo-host iframe {
  width: 100% !important;
  height: 100% !important;
  min-height: calc(100vh - 120px) !important;
  border: 0 !important;
  display: block;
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
  transition: background-color 120ms ease, color 120ms ease, border-color 120ms ease;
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
  min-height: 440px;
}
.q-rich-body .ProseMirror {
  outline: none;
  min-height: 380px;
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
.q-rich-body .ProseMirror ul[data-type="taskList"] li > label {
  margin-top: 4px;
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}
.q-rich-body .ProseMirror ul[data-type="taskList"] li > div {
  flex: 1;
  min-width: 0;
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
  min-width: 72px;
}
.q-rich-body .ProseMirror th {
  background: var(--q-surface-1);
  font-weight: 600;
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
  .q-rich-body {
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
