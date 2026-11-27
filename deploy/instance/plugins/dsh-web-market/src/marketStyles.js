export const MARKET_CSS = `
/* 欢迎页数字员工 3x2 无框轻网格 */
.q-hero-wrap {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  max-width: 760px;
  margin: 0 auto 14px;
}
.q-hero-greeting {
  font-size: 20px;
  line-height: 28px;
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--q-text-1);
  padding: 0 4px;
}
.q-hero-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}
@media (max-width: 820px) {
  .q-hero-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 520px) {
  .q-hero-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
.q-hero-card {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  width: 100%;
  padding: 12px 14px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  text-align: left;
  cursor: pointer;
  font-family: var(--q-font-sans);
  transition: background-color 120ms ease;
}
.q-hero-card:hover {
  background: var(--q-surface-1);
}
.q-hero-card[aria-pressed="true"] {
  background: var(--q-brand-subtle);
}
.q-hero-card__body {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-hero-card__title {
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
  color: var(--q-text-1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-hero-card[aria-pressed="true"] .q-hero-card__title {
  color: var(--q-brand);
}
.q-hero-card__desc {
  font-size: 13px;
  line-height: 20px;
  color: var(--q-text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-hero-starters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 2px 4px 0;
}
.q-hero-starter {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 12px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-0);
  color: var(--q-text-2);
  font-size: 12.5px;
  font-family: var(--q-font-sans);
  cursor: pointer;
  max-width: 100%;
  transition: background-color 120ms ease, color 120ms ease, border-color 120ms ease;
}
.q-hero-starter:hover {
  background: var(--q-surface-1);
  color: var(--q-text-1);
  border-color: var(--q-line-strong);
}

/* 会话顶栏与回复身份徽标 */
.q-emp-badge-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.q-emp-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 10px 0 6px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-0);
  color: var(--q-text-1);
  font-size: 12.5px;
  font-weight: 500;
  font-family: var(--q-font-sans);
  cursor: pointer;
}
.q-emp-badge:hover {
  background: var(--q-surface-1);
}
.q-emp-pop {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 95;
  width: 280px;
  padding: 12px 14px;
  border-radius: var(--q-r-lg);
  background: var(--q-surface-0);
  border: 1px solid var(--q-line);
  box-shadow: var(--q-shadow-pop);
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--q-text-2);
}
.q-reply-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--q-text-3);
  padding: 2px 0;
}

/* 输入框底部装备栏 */
.q-equip-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.q-equip-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 9px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-2);
  font-size: 12.5px;
  font-weight: 500;
  font-family: var(--q-font-sans);
  cursor: pointer;
  transition: background-color 120ms ease, color 120ms ease;
}
.q-equip-btn:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-equip-btn[aria-pressed="true"],
.q-equip-btn--active {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  font-weight: 600;
}
.q-equip-btn[aria-pressed="true"]:hover,
.q-equip-btn--active:hover {
  background: var(--q-brand-subtle);
  color: var(--q-brand-hover);
}
.q-equip-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: var(--q-r-pill);
  background: var(--q-brand);
  color: var(--q-text-on-brand);
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
}
.q-equip-sep {
  width: 1px;
  height: 14px;
  background: var(--q-line);
  margin: 0 2px;
}

/* 工具箱 3 列无框分割线网格 */
.q-tb-page {
  height: 100%;
  overflow-y: auto;
  background: var(--q-canvas);
  color: var(--q-text-1);
}
.q-tb-inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: 24px 32px 48px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.q-tb-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.q-tb-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  column-gap: 24px;
}
@media (max-width: 1040px) {
  .q-tb-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 680px) {
  .q-tb-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
.q-tb-item {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 74px;
  padding: 14px 10px;
  border-bottom: 1px solid var(--q-line);
  cursor: pointer;
  transition: background-color 120ms ease;
}
.q-tb-item:hover {
  background: var(--q-surface-1);
}

/* 工坊整页编辑器与一句话智能生成栏 */
.q-ws-ai-bar {
  padding: 14px 24px;
  background: var(--q-brand-subtle);
  border-bottom: 1px solid var(--q-line);
}
.q-ws-ai-bar__inner {
  max-width: 1080px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.q-ws-ai-bar__label {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--q-brand);
  white-space: nowrap;
}
.q-ws-editor {
  min-height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--q-canvas);
}
.q-ws-topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  height: 52px;
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  background: var(--q-surface-0);
  border-bottom: 1px solid var(--q-line);
}
.q-ws-columns {
  flex: 1;
  display: grid;
  grid-template-columns: 360px minmax(0, 1fr);
  min-height: 0;
}
.q-ws-meta {
  padding: 24px;
  background: var(--q-surface-1);
  border-right: 1px solid var(--q-line);
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.q-ws-canvas {
  padding: 28px 32px 56px;
  background: var(--q-surface-0);
}
.q-ws-canvas-inner {
  max-width: 720px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
@media (max-width: 960px) {
  .q-ws-columns {
    grid-template-columns: minmax(0, 1fr);
  }
  .q-ws-meta {
    border-right: 0;
    border-bottom: 1px solid var(--q-line);
  }
}

/* 左侧栏员工分组折叠条 */
.dsh-emp-group-hd {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 28px;
  padding: 0 8px 0 10px;
  margin: 6px 0 2px;
  border-radius: var(--q-r-sm);
  font-size: 12px;
  font-weight: 500;
  color: var(--q-text-3);
  cursor: pointer;
  user-select: none;
}
.dsh-emp-group-hd:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.dsh-emp-group-add {
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-3);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.dsh-emp-group-add:hover {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
}
`;

export function ensureMarketStyles() {
  if (typeof document === 'undefined') return;
  if (document.getElementById('dsh-web-market-css')) return;
  const el = document.createElement('style');
  el.id = 'dsh-web-market-css';
  el.textContent = MARKET_CSS;
  document.head.appendChild(el);
}
