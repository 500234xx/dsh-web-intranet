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
  align-items: stretch;
}
@media (min-width: 821px) {
  .q-hero-grid[data-count="4"] {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .q-hero-grid[data-count="5"],
  .q-hero-grid[data-count="7"],
  .q-hero-grid[data-count="8"] {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }
  .q-hero-grid[data-count="5"] > .q-hero-card:nth-child(-n+3),
  .q-hero-grid[data-count="7"] > .q-hero-card:nth-child(-n+3),
  .q-hero-grid[data-count="8"] > .q-hero-card:nth-child(-n+6) {
    grid-column: span 2;
  }
  .q-hero-grid[data-count="5"] > .q-hero-card:nth-child(n+4),
  .q-hero-grid[data-count="7"] > .q-hero-card:nth-child(n+4),
  .q-hero-grid[data-count="8"] > .q-hero-card:nth-child(n+7) {
    grid-column: span 3;
  }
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
  height: 100%;
  box-sizing: border-box;
  padding: 12px 14px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-0);
  text-align: left;
  cursor: pointer;
  font-family: var(--q-font-sans);
  transition: background-color 120ms ease, border-color 120ms ease;
}
.q-hero-card > .q-avatar {
  margin-top: 2px;
  flex-shrink: 0;
}
.q-hero-card:hover {
  background: var(--q-surface-1);
  border-color: var(--q-line-strong);
}
.q-hero-card[aria-pressed="true"] {
  background: var(--q-brand-subtle);
  border-color: var(--q-teal-300);
}
.q-hero-card__body {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.q-hero-card__title {
  font-size: 14px;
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
  font-size: 12px;
  line-height: 17px;
  color: var(--q-text-2);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: normal;
  word-break: break-word;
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
  min-width: 0;
  min-height: 76px;
  padding: 11px 13px 9px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  color: var(--q-text-2);
  font-family: var(--q-font-sans);
  text-align: left;
  white-space: normal !important;
  overflow: hidden;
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
  width: 100%;
  min-width: 0;
  font-size: 12.5px;
  line-height: 19px;
  color: inherit;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: normal !important;
  overflow-wrap: anywhere;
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

/* 输入框底部单行紧凑装备栏（1280x800 / 1440x900 严格单行不折行） */
[data-dsh-composer-toolbar="true"] {
  display: flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  min-width: 0 !important;
  overflow-x: auto;
  scrollbar-width: none;
}
[data-dsh-composer-toolbar="true"]::-webkit-scrollbar {
  display: none;
}
[data-dsh-composer-left="true"] {
  display: flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  flex: 1 1 auto !important;
  min-width: 0 !important;
  overflow-x: auto;
  scrollbar-width: none;
}
[data-dsh-composer-left="true"]::-webkit-scrollbar {
  display: none;
}
[data-dsh-composer-right="true"]:not(input) {
  display: inline-flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  flex-shrink: 0 !important;
  white-space: nowrap !important;
}
.q-equip-bar input[type="file"],
[data-dsh-composer-left="true"] input[type="file"],
[data-dsh-composer-right="true"] input[type="file"] {
  display: none !important;
}
.q-equip-root {
  width: auto !important;
  max-width: 100%;
  min-width: 0;
  min-height: 0 !important;
  background: transparent !important;
  display: inline-flex;
  align-items: center;
}
.q-equip-bar {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 4px;
  min-width: 0;
  max-width: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}
.q-equip-bar::-webkit-scrollbar {
  display: none;
}
.q-equip-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 15px;
  height: 15px;
  padding: 0 4px;
  border-radius: var(--q-r-pill);
  background: var(--q-brand);
  color: var(--q-text-on-brand);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1;
  flex-shrink: 0;
}
@media (max-width: 1366px) {
  .q-equip-bar {
    gap: 3px;
  }
}

/* 「技能与连接器」二级勾选清单 */
.q-equip-menu__sec + .q-equip-menu__sec {
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px solid var(--q-line);
}
.q-equip-menu__hd {
  padding: 4px 8px;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--q-text-3);
}
.q-equip-menu__item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 30px;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}
.q-equip-menu__item:hover {
  background: var(--q-surface-2);
}
.q-equip-menu__item.is-checked {
  color: var(--q-brand-text);
  font-weight: 500;
}
.q-equip-menu__box {
  width: 15px;
  height: 15px;
  border-radius: var(--q-radius-xs);
  border: 1px solid var(--q-line-strong);
  background: var(--q-surface-0);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--q-text-on-brand);
}
.q-equip-menu__item.is-checked .q-equip-menu__box {
  background: var(--q-brand);
  border-color: var(--q-brand);
}
.q-equip-menu__name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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
  row-gap: 4px;
  align-items: stretch;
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
  align-items: stretch;
  gap: 12px;
  min-height: 92px;
  height: 100%;
  box-sizing: border-box;
  padding: 14px 12px;
  border-bottom: 1px solid var(--q-line);
  cursor: pointer;
  transition: background-color 120ms ease;
}
.q-tb-item > .q-avatar,
.q-tb-item > .q-switch,
.q-tb-item > button {
  align-self: center;
  flex-shrink: 0;
}
.q-tb-item__body {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 3px;
}
.q-tb-item__head {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.q-tb-item__title {
  font-size: 14.5px;
  line-height: 20px;
  font-weight: 600;
  color: var(--q-text-1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-tb-item__desc {
  font-size: 13px;
  line-height: 20px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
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

/* 「极速 | 思考」双态胶囊与语音录入控制条 */
.q-mode-trigger {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 9px 0 8px;
  border-radius: var(--q-r-pill);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  color: var(--q-text-1);
  font: 600 12.5px/1 var(--q-font);
  white-space: nowrap !important;
  flex-shrink: 0;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-mode-trigger:hover,
.q-mode-trigger.is-open {
  background: var(--q-surface-2);
  border-color: var(--q-line-strong);
}
.q-mode-trigger.is-thinking {
  background: var(--q-brand-subtle);
  border-color: var(--q-border-luminous);
  color: var(--q-brand-text);
}
.q-mode-trigger__chev {
  color: var(--q-text-3);
  transition: transform var(--q-dur-1) var(--q-ease);
}
.q-mode-trigger.is-open .q-mode-trigger__chev {
  transform: rotate(-90deg);
}
.q-equip-divider {
  width: 1px;
  height: 16px;
  background: var(--q-line-strong);
  margin: 0 3px 0 1px;
  flex-shrink: 0;
}
.q-scene-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border-radius: var(--q-r-pill);
  border: 1px solid var(--q-line);
  background: var(--q-surface-0);
  color: var(--q-text-2);
  font: 500 12.5px/1 var(--q-font);
  white-space: nowrap !important;
  flex-shrink: 0;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-scene-pill:hover {
  background: var(--q-surface-2);
  border-color: var(--q-line-strong);
  color: var(--q-text-1);
}
.q-scene-pill.is-active {
  background: var(--q-brand-subtle);
  border-color: var(--q-border-luminous);
  color: var(--q-brand-text);
  font-weight: 600;
}
@media (max-width: 1366px) {
  .q-mode-trigger {
    padding: 0 7px;
    gap: 3px;
    font-size: 12px;
  }
  .q-scene-pill {
    padding: 0 8px;
    gap: 4px;
    font-size: 12px;
  }
}

/* 向上圆角弹出浮层卡片（极速/思考卡片 + 更多菜单 + 短语音提示） */
.q-composer-pop {
  border-radius: var(--q-r-lg);
  background: var(--q-glass-bg);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
  border: 1px solid var(--q-border-luminous);
  box-shadow: var(--q-shadow-elevated);
  font-family: var(--q-font);
  color: var(--q-text-1);
}
.q-mode-pop {
  width: 264px;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-mode-pop__opt {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-1);
  text-align: left;
  cursor: pointer;
  font-family: var(--q-font);
  transition: background-color var(--q-dur-1) var(--q-ease);
}
.q-mode-pop__opt:hover {
  background: var(--q-surface-2);
}
.q-mode-pop__opt.is-selected {
  background: var(--q-brand-subtle);
}
.q-mode-pop__icon {
  width: 28px;
  height: 28px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  color: var(--q-text-2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.q-mode-pop__opt.is-selected .q-mode-pop__icon {
  background: var(--q-surface-0);
  color: var(--q-brand-text);
}
.q-mode-pop__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-mode-pop__title {
  font: 600 13.5px/18px var(--q-font);
  color: var(--q-text-1);
}
.q-mode-pop__opt.is-selected .q-mode-pop__title {
  color: var(--q-brand-text);
}
.q-mode-pop__desc {
  font: 400 11.5px/16px var(--q-font);
  color: var(--q-text-3);
}
.q-mode-pop__check {
  width: 18px;
  height: 18px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--q-brand-text);
  flex-shrink: 0;
}

.q-more-pop {
  width: 256px;
  max-height: 368px;
  overflow-y: auto;
  padding: 6px;
}
.q-more-pop__sec + .q-more-pop__sec {
  margin-top: 5px;
  padding-top: 5px;
  border-top: 1px solid var(--q-line);
}
.q-more-pop__item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 34px;
  padding: 6px 10px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-1);
  font: 500 13px/18px var(--q-font);
  text-align: left;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-more-pop__item:hover:not(:disabled) {
  background: var(--q-surface-2);
}
.q-more-pop__item.is-active {
  color: var(--q-brand-text);
  background: var(--q-brand-subtle);
}
.q-more-pop__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-more-pop__meta {
  font: 400 11.5px/16px var(--q-font);
  color: var(--q-text-3);
  white-space: nowrap;
  flex-shrink: 0;
}
.q-more-pop__right {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--q-text-3);
  flex-shrink: 0;
}
.q-sso-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--q-r-pill);
  background: var(--q-dot-idle);
}
.q-sso-dot.is-on {
  background: var(--q-dot-active);
}
.q-more-pop__back-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 6px 6px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--q-line);
}
.q-more-pop__back {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 6px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-brand-text);
  font: 500 12px/16px var(--q-font);
  cursor: pointer;
}
.q-more-pop__back:hover {
  background: var(--q-surface-2);
}
.q-more-pop__sub-title {
  font: 600 12px/16px var(--q-font);
  color: var(--q-text-3);
}

/* 右下角独立圆形麦克风（纯对话语音转文字） */
.q-dictation-host,
.q-dictation-wrap {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}
.q-dictation-btn {
  width: 32px;
  height: 32px;
  padding: 0;
  border-radius: var(--q-r-pill);
  border: 1px solid var(--q-line-strong);
  background: var(--q-surface-0);
  color: var(--q-text-2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-dictation-btn:hover {
  background: var(--q-brand-subtle);
  border-color: var(--q-brand);
  color: var(--q-brand-text);
}
.q-dictation-live {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 6px 0 10px;
  border-radius: var(--q-r-pill);
  border: 1px solid var(--q-border-luminous);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font: 500 12px/1 var(--q-font);
  white-space: nowrap;
}
.q-dictation-live--busy {
  padding: 0 10px;
}
.q-dictation-pulse {
  width: 8px;
  height: 8px;
  border-radius: var(--q-r-pill);
  background: var(--q-danger);
  animation: q-dict-pulse 1.1s ease-in-out infinite;
}
@keyframes q-dict-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(0.82); }
}
.q-dictation-timer {
  font-family: var(--q-font-mono);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--q-text-1);
}
.q-dictation-act {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  height: 22px;
  padding: 0 7px;
  border: 0;
  border-radius: var(--q-r-pill);
  font: 600 11.5px/1 var(--q-font);
  cursor: pointer;
}
.q-dictation-act--done {
  background: var(--q-brand);
  color: var(--q-text-on-brand);
}
.q-dictation-act--done:hover {
  background: var(--q-brand-hover);
}
.q-dictation-act--cancel {
  padding: 0 5px;
  background: transparent;
  color: var(--q-text-2);
}
.q-dictation-act--cancel:hover {
  background: var(--q-surface-0);
  color: var(--q-danger);
}
.q-dict-pop {
  width: 272px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.q-dict-pop__msg {
  font: 400 12px/18px var(--q-font);
  color: var(--q-text-2);
  padding: 0 2px;
}
.q-tb-guide-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  color: var(--q-text-2);
  font: 400 13px/20px var(--q-font);
}
.q-tb-guide-banner .q-icon {
  color: var(--q-brand-text);
  flex-shrink: 0;
}
.q-skill-md-fold {
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-0);
  padding: 8px 12px;
}
.q-skill-md-fold__sum {
  font: 600 13px/20px var(--q-font);
  color: var(--q-brand-text);
  cursor: pointer;
  user-select: none;
}

/* 智能会议纪要抽屉面板 */
.q-minutes-card {
  padding: 16px 18px;
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.q-minutes-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.q-minutes-card__title {
  font: 600 var(--q-fs-body)/20px var(--q-font);
  color: var(--q-text-1);
}
.q-minutes-status-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding: 6px 10px;
  border-radius: var(--q-r-sm);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font: 500 var(--q-fs-caption)/18px var(--q-font);
}
.q-minutes-speaker-bar {
  padding: 10px 12px;
  border-radius: var(--q-r-sm);
  background: var(--q-bg);
  border: 1px solid var(--q-line);
}
.q-minutes-speaker-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 8px;
}
.q-minutes-speaker-chip {
  display: flex;
  align-items: center;
  gap: 6px;
}
.q-minutes-speaker-orig {
  font: 600 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-text-2);
  white-space: nowrap;
}
.q-minutes-dialogue-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 360px;
  overflow-y: auto;
}
.q-minutes-seg {
  padding: 10px 12px;
  border-radius: var(--q-r-sm);
  background: var(--q-bg);
  border: 1px solid var(--q-line);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.q-minutes-seg__meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.q-minutes-seg__speaker {
  font: 600 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-brand-text);
}
.q-minutes-seg__time {
  font: 400 11px/16px var(--q-font-mono);
  color: var(--q-text-3);
}
.q-minutes-seg__text {
  font: 400 var(--q-fs-body)/22px var(--q-font);
  color: var(--q-text-1);
  white-space: pre-wrap;
}

/* 工具箱旁路展陈：归口标签、流式视频、操作手册与截图画廊 */
.q-tb-video-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: var(--q-r-sm);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  flex-shrink: 0;
}
.q-tb-meta-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: auto;
  padding-top: 4px;
  min-height: 22px;
  flex-wrap: wrap;
}
.q-tb-dept-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  color: var(--q-text-2);
  font: 500 11.5px/17px var(--q-font);
}
.q-tb-count-text {
  font: 400 11.5px/17px var(--q-font);
  color: var(--q-text-3);
  font-variant-numeric: tabular-nums;
}
.q-tb-demo-video {
  width: 100%;
  max-height: 320px;
  border-radius: var(--q-r-md);
  background: var(--q-gray-900);
  border: 1px solid var(--q-line);
  display: block;
}
.q-tb-manual-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 14px;
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
}
.q-tb-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 10px;
}
.q-tb-gallery__card {
  display: block;
  border-radius: var(--q-r-md);
  overflow: hidden;
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  transition: transform var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);
}
.q-tb-gallery__card:hover {
  transform: translateY(-1px);
  box-shadow: var(--q-shadow-elevated);
}
.q-tb-gallery__img {
  width: 100%;
  height: 118px;
  object-fit: cover;
  display: block;
}

/* 我的工坊：未提交本地草稿恢复横幅与兼容性自测 7 项准入清单 */
.q-ws-drafts-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border-radius: var(--q-r-lg);
  border: 1px solid var(--q-border-luminous);
  background: var(--q-brand-subtle);
}
.q-ws-drafts-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  color: var(--q-brand-text);
}
.q-ws-drafts-title {
  font-size: var(--q-fs-body);
  line-height: 22px;
  font-weight: 600;
  color: var(--q-text-1);
}
.q-ws-drafts-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.q-ws-draft-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 8px 12px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-0);
}
.q-ws-draft-name {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--q-text-1);
  max-width: 340px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-preflight-checks-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
@media (max-width: 640px) {
  .q-preflight-checks-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
.q-preflight-check-pill {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 10px;
  border-radius: var(--q-r-sm);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  color: var(--q-text-1);
  font-size: 12.5px;
  line-height: 18px;
  font-weight: 500;
}
.q-preflight-check-pill .q-icon {
  color: var(--q-brand-text);
}
`;

const MARKET_CSS_VER = '3';

export function ensureMarketStyles() {
  if (typeof document === 'undefined') return;
  let el = document.getElementById('dsh-web-market-css');
  if (!el) {
    el = document.createElement('style');
    el.id = 'dsh-web-market-css';
    el.dataset.ver = MARKET_CSS_VER;
    el.textContent = MARKET_CSS;
    document.head.appendChild(el);
  } else if (el.dataset.ver !== MARKET_CSS_VER) {
    el.dataset.ver = MARKET_CSS_VER;
    el.textContent = MARKET_CSS;
  }
}
