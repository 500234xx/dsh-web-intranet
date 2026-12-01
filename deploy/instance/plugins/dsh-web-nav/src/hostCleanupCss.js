// 宿主界面统一修饰与设置弹窗布局样式（全量复用青衡设计系统 var(--q-*) 语义令牌）
const HOST_CLEANUP_CSS = `
/* 统一宿主主操作按钮（对话发送 ↑ 按钮）、链接与交互高亮至青衡品牌色体系（浅色/深色双主题） */
html body,
html body[data-ds-dark-theme] {
  --dsw-alias-button-info-fill: var(--q-brand);
  --dsw-alias-button-info-hover: var(--q-brand-hover);
  --dsw-alias-state-business-primary: var(--q-brand);
  --dsw-alias-state-business-tertiary: var(--q-brand-subtle);
  --dsw-alias-link: var(--q-brand-text);
  --dsw-alias-toast-action: var(--q-brand-text);
  --dsw-alias-brand-primary-new-colorprimary-new-color: var(--q-brand);
  --dsw-specific-sidebar-nav-item-active-accent: var(--q-brand-subtle);
}
[data-composer-card] button[class*="_primary"] {
  background: var(--q-brand) !important;
  color: var(--q-text-on-brand) !important;
}
[data-composer-card] button[class*="_primary"]:hover:not(:disabled) {
  background: var(--q-brand-hover) !important;
}
[data-composer-card] button[class*="_primary"]:active:not(:disabled) {
  background: var(--q-brand-press) !important;
}

/* 侧栏顶部静态品牌标识：纯排版锚点，挂载渝电光明徽标与品牌字标，不与「+ 新会话」按钮重复竞争 */
[class*="_brandIdentity"] {
  display: inline-flex !important;
  align-items: center !important;
  gap: 8px !important;
  padding-left: 2px;
}
[class*="_brandMark"] {
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  flex-shrink: 0 !important;
}
.q-brand-logo {
  display: block;
  object-fit: contain;
  user-select: none;
  -webkit-user-drag: none;
}
[class*="_fishHitbox"] {
  display: inline-flex !important;
  align-items: center !important;
  justify-content: center !important;
  cursor: default !important;
}
[class*="_fishHitbox"]:hover .q-brand-logo {
  animation: none !important;
  transform: none !important;
}
.q-nav-brand {
  display: inline-flex;
  align-items: center;
  font-size: 16.5px;
  line-height: 24px;
  font-weight: 650;
  letter-spacing: 0.015em;
  color: var(--dsw-alias-label-primary, var(--q-text-1));
  cursor: default;
  user-select: none;
  padding: 2px 2px 2px 0;
}

/* 单一事实源清零开发态角标与宿主备用静态水印（严禁触碰 .widthHandle 与「对话 | 轨迹」栏） */
[class*="_previewBadge"],
[data-home-whale] {
  display: none !important;
}

/* 隐藏宿主多工作区选择器与欢迎页原生静态副标题，以及「搜索会话」结果裸露的底层目录名「工作空间」 */
[data-sidebar-workspace-header] > span,
[data-sidebar-workspace-header] button[aria-label*="工作区"],
[data-sidebar-workspace-header] button[aria-label*="workspace" i],
button[aria-label="选择工作区"],
button[aria-label="Choose workspace"],
[data-raw-ws-sub="1"],
aside [class*="_workspaceName"],
nav [class*="_workspaceName"],
[role="dialog"]:not(.q-drawer):not(.q-modal) [class*="_workspaceName"] {
  display: none !important;
}

[data-row-key^="session:"] {
  height: 34px !important;
  padding-inline: 10px !important;
  border-radius: var(--q-r-md) !important;
  font-size: 13.5px !important;
  transition: background-color 120ms ease, color 120ms ease;
}
[data-row-key^="session:"] > span:first-child:empty {
  display: none !important;
}
[data-row-key^="session:"] > span:first-child:empty + span {
  margin-left: 0 !important;
}
[data-row-key^="session:"][aria-selected="true"] {
  background-color: var(--q-brand-subtle) !important;
  color: var(--q-brand) !important;
  font-weight: 500;
}
/* 未发出首条消息的空白会话不在左侧列表重复展示（上方已有唯一「+ 新会话」按钮） */
[data-blank-session="true"],
[data-row-key^="session:"]:not([data-blank-session="false"]):not(:has(> span:nth-child(3))) {
  display: none !important;
}

/* 生成文件卡片辅助说明排版微调（配合 deliverables 中文词条覆盖） */
span[class*="_hostStatus"]:has(+ [data-presented-files-row]) {
  color: var(--q-text-3) !important;
  font-size: var(--q-fs-caption) !important;
  line-height: 18px !important;
}

/* 底部个人身份入口 */
.dsh-st-trigger-row {
  position: relative;
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  margin: 4px 0;
}
.dsh-st-trigger-row.rail {
  width: 36px;
  margin: 8px auto 10px;
  justify-content: center;
}
.dsh-nav-launcher {
  display: flex;
  align-items: center;
  gap: 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  cursor: pointer;
  padding: 0 10px;
  height: 40px;
  flex: 1;
  min-width: 0;
  color: var(--dsw-alias-label-primary, var(--q-text-1));
  font-family: var(--q-font-sans);
  transition: background-color 120ms ease;
}
.dsh-nav-launcher:hover {
  background: var(--q-surface-2);
}
.dsh-nav-launcher.rail {
  flex: none;
  width: 36px;
  height: 36px;
  padding: 0;
  justify-content: center;
  gap: 0;
}
.dsh-nav-ops-link {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 9px;
  border-radius: var(--q-r-sm);
  border: 1px solid var(--q-line-strong);
  background: var(--q-surface-1);
  color: var(--q-brand-text, var(--q-brand));
  font-family: var(--q-font-sans);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
  transition: background-color 120ms ease, border-color 120ms ease;
}
.dsh-nav-ops-link:hover {
  background: var(--q-brand-subtle);
  border-color: var(--q-brand);
}
.dsh-nav-name {
  font-size: 13.5px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  flex: 1;
  text-align: left;
  color: var(--dsw-alias-label-primary, var(--q-text-1));
}

/* 设置弹窗两栏骨架 */
.dsh-st-overlay {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
}
.dsh-st-mask {
  position: absolute;
  inset: 0;
  background: var(--q-scrim);
}
.dsh-st-panel {
  position: relative;
  z-index: 1;
  display: grid;
  grid-template-columns: 196px minmax(0, 1fr);
  grid-template-rows: 52px minmax(0, 1fr);
  grid-template-areas:
    'title header'
    'nav options';
  width: 720px;
  height: min(600px, calc(100vh - 56px));
  max-width: calc(100vw - 32px);
  border-radius: var(--q-r-lg);
  overflow: hidden;
  background: var(--q-surface-0);
  border: 1px solid var(--q-line);
  box-shadow: var(--q-shadow-pop);
}
.dsh-st-panel:focus {
  outline: none;
}
.dsh-st-nav-title {
  grid-area: title;
  display: flex;
  align-items: center;
  padding: 0 20px;
  font-size: 16px;
  font-weight: 600;
  color: var(--q-text-1);
  background: var(--q-surface-1);
  border-right: 1px solid var(--q-line);
}
.dsh-st-nav {
  grid-area: nav;
  padding: 8px 10px 16px;
  overflow-y: auto;
  background: var(--q-surface-1);
  border-right: 1px solid var(--q-line);
}
.dsh-st-nav-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.dsh-st-nav-btn {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  height: 36px;
  padding: 0 12px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-2);
  font-family: var(--q-font-sans);
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  text-align: left;
  transition: background-color 120ms ease, color 120ms ease;
}
.dsh-st-nav-btn:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.dsh-st-nav-btn.active {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
  font-weight: 600;
}
.dsh-st-header {
  grid-area: header;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px 0 28px;
  border-bottom: 1px solid var(--q-line);
}
.dsh-st-sec-heading {
  font-size: 15px;
  font-weight: 600;
  color: var(--q-text-1);
}
.dsh-st-options {
  grid-area: options;
  overflow-y: auto;
  padding: 20px 28px 28px;
  min-width: 0;
}
.dsh-st-general {
  display: flex;
  flex-direction: column;
  width: 100%;
}
.dsh-st-appearance-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 52px;
  padding: 12px 0;
  border-bottom: 1px solid var(--q-line);
}
.dsh-st-appearance-label {
  font-size: var(--q-fs-body);
  font-weight: 500;
  color: var(--q-text-1);
}
.dsh-st-pref-row {
  align-items: center;
}
.dsh-st-pref-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.dsh-st-pref-hint {
  font-size: var(--q-fs-caption);
  line-height: 18px;
  color: var(--q-text-3);
}
.dsh-st-item-group[data-general-item='font-size'] button[aria-controls] {
  display: none !important;
}
.dsh-st-item-group[data-general-item='transcript-view'] div:has(> [class*='_rowText']) ~ div:has(> [class*='_rowText']) {
  display: none !important;
}
.dsh-st-item-group:last-child > div:last-child,
.dsh-st-item-group:last-child > div > div:last-child {
  border-bottom: none !important;
}

.q-kv-list {
  display: flex;
  flex-direction: column;
}
.q-kv-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  min-height: 44px;
  padding: 10px 0;
  border-bottom: 1px solid var(--q-line);
  font-size: 13.5px;
}
.q-kv-row:last-child {
  border-bottom: 0;
}
.q-kv-label {
  color: var(--q-text-2);
  flex-shrink: 0;
}
.q-kv-val {
  color: var(--q-text-1);
  font-weight: 500;
  text-align: right;
  min-width: 0;
  overflow-wrap: anywhere;
}

@media (max-width: 720px) {
  .dsh-st-panel {
    grid-template-columns: 1fr;
    grid-template-rows: auto auto minmax(0, 1fr);
    grid-template-areas: 'header' 'nav' 'options';
    width: calc(100vw - 24px);
    height: calc(100vh - 32px);
  }
  .dsh-st-nav-title {
    display: none;
  }
  .dsh-st-nav {
    border-right: 0;
    border-bottom: 1px solid var(--q-line);
    padding: 8px 14px;
  }
  .dsh-st-nav-list {
    flex-direction: row;
    overflow-x: auto;
  }
  .dsh-st-nav-btn {
    width: auto;
    white-space: nowrap;
  }
}
`;

function installWorkspaceSubtitleScrubber() {
  if (typeof document === 'undefined' || window.__dshWsSubScrubberInstalled) return;
  window.__dshWsSubScrubberInstalled = true;

  let rafId = 0;
  const scrub = () => {
    rafId = 0;
    const scopes = document.querySelectorAll(
      'aside, nav, [role="dialog"]:not(.q-drawer):not(.q-modal), [role="listbox"]:not(.q-pop)',
    );
    for (const scope of scopes) {
      if (scope.closest('main, .dsh-st-overlay')) continue;
      const leaves = scope.querySelectorAll('span, div, small');
      for (const el of leaves) {
        if (el.childElementCount !== 0 || el.getAttribute('data-raw-ws-sub') === '1') continue;
        const txt = (el.textContent || '').trim();
        if (txt !== '工作空间' && txt !== '· 工作空间' && txt !== '/home/dsh/工作空间') continue;
        const row = el.closest('button, a, [role="option"], [data-row-key]');
        if (!row) continue;
        const rowTxt = (row.textContent || '').trim();
        if (
          rowTxt !== txt ||
          el.previousElementSibling !== null ||
          /(workspace|subtitle|sub|meta|path|desc)/i.test(String(el.className || ''))
        ) {
          el.setAttribute('data-raw-ws-sub', '1');
          const prev = el.previousElementSibling;
          if (prev && prev.childElementCount === 0 && /^[·•|/-]$/.test((prev.textContent || '').trim())) {
            prev.setAttribute('data-raw-ws-sub', '1');
          }
        }
      }
    }
  };

  const schedule = () => {
    if (rafId) return;
    rafId = requestAnimationFrame(scrub);
  };

  const attach = () => {
    if (!document.body) return;
    scrub();
    if (typeof MutationObserver !== 'undefined') {
      const mo = new MutationObserver(schedule);
      mo.observe(document.body, { childList: true, subtree: true });
    }
  };

  if (document.body) attach();
  else document.addEventListener('DOMContentLoaded', attach, { once: true });
}

export function ensureHostCleanupStyles() {
  if (typeof document === 'undefined') return;
  installWorkspaceSubtitleScrubber();
  if (document.getElementById('dsh-web-nav-cleanup-css')) return;
  const style = document.createElement('style');
  style.id = 'dsh-web-nav-cleanup-css';
  style.textContent = HOST_CLEANUP_CSS;
  document.head.appendChild(style);
}
