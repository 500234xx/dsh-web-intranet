const MARKET_CSS = `
/* 欢迎页数字员工 3x2 无框轻网格 */
.q-hero-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
  width: 100%;
  max-width: var(--dsh-composer-card-max-width, 820px);
  margin: 0 auto 14px;
}
.q-hero-greeting {
  font-size: 20px;
  line-height: 28px;
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--q-text-1);
  padding: 0;
}
.q-hero-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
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
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 11px 14px;
  border: 1px solid transparent;
  border-radius: var(--q-r-md);
  background: transparent;
  text-align: left;
  cursor: pointer;
  font-family: var(--q-font-sans);
  transition: background-color 120ms ease, border-color 120ms ease;
}
.q-hero-card:hover {
  background: var(--q-surface-1);
  border-color: var(--q-line);
}
.q-hero-card[aria-pressed="true"] {
  background: var(--q-brand-subtle);
  border-color: var(--q-teal-100);
}
.q-hero-card__body {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-hero-card__title {
  font-size: 14.5px;
  line-height: 20px;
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
  font-size: 12.5px;
  line-height: 18px;
  color: var(--q-text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-hero-starters-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 12px;
  border-top: 1px solid var(--q-line);
}
.q-hero-starters-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.q-hero-starters-title {
  font-size: 12px;
  line-height: 18px;
  font-weight: 500;
  color: var(--q-text-3);
}
.q-hero-starters-hint {
  font-size: 11.5px;
  line-height: 18px;
  color: var(--q-text-disabled);
}
.q-hero-starters {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 680px) {
  .q-hero-starters {
    grid-template-columns: minmax(0, 1fr);
  }
}
.q-hero-starter {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  min-height: 76px;
  padding: 11px 13px 9px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  color: var(--q-text-2);
  font-family: var(--q-font-sans);
  text-align: left;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease),
              border-color var(--q-dur-1) var(--q-ease),
              color var(--q-dur-1) var(--q-ease);
}
.q-hero-starter:hover {
  background: var(--q-brand-subtle);
  border-color: var(--q-teal-300);
  color: var(--q-text-1);
}
.q-hero-starter__text {
  font-size: 12.5px;
  line-height: 19px;
  color: inherit;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}
.q-hero-starter__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  color: var(--q-text-3);
}
.q-hero-starter__idx {
  font-size: 11px;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  color: var(--q-text-disabled);
  transition: color var(--q-dur-1) var(--q-ease);
}
.q-hero-starter__arrow {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--q-text-3);
  transition: transform var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-hero-starter:hover .q-hero-starter__idx,
.q-hero-starter:hover .q-hero-starter__arrow {
  color: var(--q-brand);
}
.q-hero-starter:hover .q-hero-starter__arrow {
  transform: translateX(2px);
}

/* 会话顶栏 22px 极轻量只读专员小签（对齐上游 AgentPresetLabel，窄屏自动让位） */
.q-header-preset {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 180px;
  height: 22px;
  padding: 0 6px 0 3px;
  border: 0;
  border-radius: var(--q-radius-xs);
  background: var(--dsw-alias-fill-tsp-secondary, var(--q-surface-2));
  color: var(--q-text-3);
  font-family: var(--q-font-sans);
  font-size: var(--q-fs-caption);
  line-height: 22px;
  font-weight: 400;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  user-select: none;
}
.q-header-preset__dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 16px;
  height: 16px;
  border-radius: var(--q-radius-xs);
  font-size: 10.5px;
  line-height: 1;
  font-weight: 600;
}
.q-header-preset__dot[data-slot="0"] { background: var(--q-av-bg-0); color: var(--q-av-fg-0); }
.q-header-preset__dot[data-slot="1"] { background: var(--q-av-bg-1); color: var(--q-av-fg-1); }
.q-header-preset__dot[data-slot="2"] { background: var(--q-av-bg-2); color: var(--q-av-fg-2); }
.q-header-preset__dot[data-slot="3"] { background: var(--q-av-bg-3); color: var(--q-av-fg-3); }
.q-header-preset__dot[data-slot="4"] { background: var(--q-av-bg-4); color: var(--q-av-fg-4); }
.q-header-preset__dot[data-slot="5"] { background: var(--q-av-bg-5); color: var(--q-av-fg-5); }
.q-header-preset__name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
@container (max-width: 540px) {
  .q-header-preset {
    display: none;
  }
}

/* 对话流每轮 AI 回复正上方的数字员工说话人抬头（样式一：24px 头像 + 名称 + 浅灰职责短签） */
[data-chat-flow-kind="dsh-turn-speaker"] {
  --dsh-chat-flow-gap: 16px;
}
[data-chat-flow-kind="dsh-turn-speaker"] + [data-chat-flow-kind="turn-process"] {
  --dsh-chat-flow-gap: 4px !important;
}
[data-chat-flow-kind="dsh-turn-speaker"] + [data-chat-flow-kind="turn-process"]:is(:empty, :has(> [data-slot="conversation.chat.node"]:empty)) + * {
  --dsh-chat-flow-gap: 8px !important;
}
[data-chat-flow-kind="dsh-turn-speaker"] + [data-chat-group-part="response"] {
  --dsh-chat-flow-gap: 8px !important;
}
.q-turn-speaker {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 24px;
  max-width: 100%;
  font-family: var(--q-font-sans);
  user-select: none;
}
.q-turn-speaker__name {
  font-size: 13.5px;
  line-height: 20px;
  font-weight: 600;
  color: var(--q-text-1);
  white-space: nowrap;
}
.q-turn-speaker__role {
  font-size: var(--q-fs-caption);
  line-height: 18px;
  color: var(--q-text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 560px) {
  .q-turn-speaker__role {
    display: none;
  }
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

/* 输入框正上方显著引用与能力条带 */
.q-cite-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  width: 100%;
  box-sizing: border-box;
  margin-bottom: 8px;
  padding: 7px 12px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line-strong);
  background: var(--q-brand-subtle);
  font-family: var(--q-font-sans);
}
.q-cite-strip__label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  line-height: 20px;
  font-weight: 600;
  color: var(--q-brand-text);
  white-space: nowrap;
  user-select: none;
}
.q-cite-strip__items {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  flex: 1;
  min-width: 0;
}
.q-cite-chip {
  background: var(--q-surface-0);
  border-color: var(--q-line-strong);
  color: var(--q-text-1);
  font-weight: 500;
}
.q-cite-strip__clear {
  border: 0;
  background: transparent;
  padding: 2px 6px;
  border-radius: var(--q-r-sm);
  font-family: var(--q-font-sans);
  font-size: 12px;
  color: var(--q-text-2);
  cursor: pointer;
  white-space: nowrap;
}
.q-cite-strip__clear:hover {
  background: var(--q-surface-0);
  color: var(--q-danger);
}

/* 左侧会话菜单与悬停「删除会话」按钮 */
.q-session-menu-del {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  box-sizing: border-box;
  min-height: 30px;
  padding: 5px 10px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-danger);
  font-family: var(--q-font-sans);
  font-size: 13px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color 120ms ease;
}
.q-session-menu-del:hover,
.q-session-menu-del:focus-visible {
  background: var(--q-danger-subtle);
  outline: none;
}
.q-session-row-del {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  margin: -4px;
  padding: 0;
  border: 0;
  border-radius: var(--q-radius-xs);
  background: transparent;
  color: var(--q-text-3);
  cursor: pointer;
  transition: color 120ms ease, background-color 120ms ease;
}
.q-session-row-del:hover,
.q-session-row-del:focus-visible {
  color: var(--q-danger);
  background: var(--q-danger-subtle);
  outline: none;
}

/* 动态热挂载全栈应用网关同源容器兜底样式 */
.q-app-iframe-panel {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--q-canvas);
}
.q-app-iframe-panel__frame {
  flex: 1;
  width: 100%;
  height: 100%;
  border: 0;
  background: var(--q-canvas);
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

/* 能力广场 → 内网软件源只读视图 */
.q-mirror-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.q-mirror-subbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.q-mirror-guide {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 20px;
  border-radius: var(--q-r-lg);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
}
.q-mirror-guide__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.q-mirror-guide__title {
  font-size: var(--q-fs-title-sm);
  line-height: 22px;
  font-weight: 600;
  color: var(--q-text-1);
}
.q-mirror-cmds {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 860px) {
  .q-mirror-cmds {
    grid-template-columns: minmax(0, 1fr);
  }
}
.q-mirror-cmd-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line-strong);
  background: var(--q-bg);
  min-width: 0;
}
.q-mirror-cmd-box__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.q-mirror-cmd-box__label {
  font-size: var(--q-fs-caption);
  line-height: 18px;
  font-weight: 600;
  color: var(--q-text-2);
}
.q-mirror-cmd-box__code {
  margin: 0;
  font-family: var(--q-font-mono);
  font-size: 12.5px;
  line-height: 19px;
  color: var(--q-text-1);
  white-space: pre-wrap;
  word-break: break-all;
}
.q-mirror-catbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.q-mirror-list {
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--q-line);
}
.q-mirror-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 12px;
  border-bottom: 1px solid var(--q-line);
  transition: background-color var(--q-dur-1) var(--q-ease);
}
.q-mirror-row:hover {
  background: var(--q-surface-1);
}
.q-mirror-row__main {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.q-mirror-row__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.q-mirror-row__name {
  font-family: var(--q-font-mono);
  font-size: 14.5px;
  line-height: 22px;
  font-weight: 600;
  color: var(--q-text-1);
  word-break: break-all;
}
.q-mirror-row__desc {
  font-size: var(--q-fs-body-sm);
  line-height: 20px;
  color: var(--q-text-2);
}
.q-mirror-row__meta {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: var(--q-fs-caption);
  line-height: 18px;
  color: var(--q-text-3);
}
.q-mirror-row__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
@media (max-width: 680px) {
  .q-mirror-row {
    flex-direction: column;
    align-items: flex-start;
  }
  .q-mirror-row__actions {
    width: 100%;
    justify-content: flex-end;
  }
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
