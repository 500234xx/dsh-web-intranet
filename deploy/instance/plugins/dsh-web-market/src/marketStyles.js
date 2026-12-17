const MARKET_CSS = `
/* 欢迎页左对齐问候语 + 输入框一体式数字员工顶栏（C2：保留顶部居中品牌标题，消除框外悬空重复标签） */
.q-hero-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  width: 100%;
  max-width: var(--dsh-composer-card-max-width, 768px);
  margin: 2px auto 6px;
  box-sizing: border-box;
}
.q-hero-greeting {
  font-size: 22px;
  line-height: 30px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--q-text-1);
  text-align: left;
  padding: 0 2px;
}
[data-composer-card]:has(> .q-composer-cap-mount) {
  padding-top: 0 !important;
  gap: 10px !important;
}
.q-composer-cap-mount {
  width: 100%;
  flex-shrink: 0;
}
.q-composer-cap {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  box-sizing: border-box;
  padding: 9px 14px;
  border-radius: var(--dsw-radius-panel, var(--q-r-lg)) var(--dsw-radius-panel, var(--q-r-lg)) 0 0;
  background: var(--q-brand-subtle);
  border-bottom: 1px solid var(--q-line);
  font-family: var(--q-font-sans);
}
.q-composer-cap__info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 auto;
}
.q-composer-cap__title {
  font-size: 13px;
  line-height: 20px;
  font-weight: 600;
  color: var(--q-text-1);
  white-space: nowrap;
  flex-shrink: 0;
}
.q-composer-cap__tools {
  min-width: 0;
  font-size: 12.5px;
  line-height: 18px;
  font-weight: 400;
  color: var(--q-text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 560px) {
  .q-composer-cap__tools {
    display: none;
  }
}
@container (max-width: 480px) {
  .q-composer-cap__tools {
    display: none;
  }
}
.q-hero-picker {
  position: relative;
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}
.q-composer-cap__switch {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--q-border-luminous);
  border-radius: var(--q-r-pill);
  background: var(--q-surface-0);
  color: var(--q-brand-text);
  font-family: var(--q-font-sans);
  font-size: 12.5px;
  line-height: 1;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color 120ms ease, border-color 120ms ease, color 120ms ease, box-shadow 120ms ease;
}
.q-composer-cap__switch:hover:not(:disabled),
.q-composer-cap__switch.is-open {
  border-color: var(--q-teal-300);
  box-shadow: var(--q-shadow-seg);
  color: var(--q-brand);
}
.q-composer-cap__switch:disabled {
  opacity: 0.72;
  cursor: default;
}
.q-hero-picker__caret {
  display: inline-flex;
  align-items: center;
  color: currentColor;
  transition: transform 140ms ease;
}
.q-composer-cap__switch.is-open .q-hero-picker__caret {
  transform: rotate(180deg);
}
.q-hero-picker__menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 80;
  min-width: 220px;
  max-width: 280px;
  max-height: 340px;
  overflow-y: auto;
  padding: 6px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-0);
  box-shadow: var(--q-shadow-pop);
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-hero-picker__item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 13.5px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color 110ms ease, color 110ms ease;
}
.q-hero-picker__item:hover {
  background: var(--q-surface-1);
}
.q-hero-picker__item.is-selected {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
}
.q-hero-picker__name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-hero-picker__check {
  display: inline-flex;
  align-items: center;
  color: var(--q-brand);
  flex-shrink: 0;
}
.q-hero-picker__divider {
  height: 1px;
  margin: 4px 6px;
  background: var(--q-line);
}

/* 左侧栏「+ 新会话」数字员工点选浮层 */
.q-nsp {
  position: fixed;
  z-index: 1200;
  width: 272px;
  max-width: calc(100vw - 32px);
  max-height: min(460px, calc(100vh - 32px));
  display: flex;
  flex-direction: column;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-lg);
  background: var(--q-surface-0);
  box-shadow: var(--q-shadow-elevated);
  overflow: hidden;
  font-family: var(--q-font-sans);
}
.q-nsp__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px 8px 14px;
  border-bottom: 1px solid var(--q-line);
}
.q-nsp__title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--q-text-2);
}
.q-nsp__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-3);
  cursor: pointer;
}
.q-nsp__close:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-nsp__list {
  padding: 6px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-nsp__item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 13.5px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color 110ms ease, color 110ms ease;
}
.q-nsp__item:hover {
  background: var(--q-brand-subtle);
  color: var(--q-brand);
}
.q-nsp__name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-nsp__arrow {
  display: inline-flex;
  align-items: center;
  color: var(--q-text-3);
  opacity: 0;
  transition: opacity 110ms ease, transform 110ms ease;
}
.q-nsp__item:hover .q-nsp__arrow {
  opacity: 1;
  color: var(--q-brand);
  transform: translateX(2px);
}
.q-nsp__divider {
  height: 1px;
  margin: 5px 6px;
  background: var(--q-line);
}
.q-hero-starters-mount {
  width: 100%;
}
.q-hero-starters-below {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  width: 100%;
  max-width: var(--dsh-composer-card-max-width, 768px);
  margin: 12px auto 0;
  box-sizing: border-box;
}
@media (max-width: 640px) {
  .q-hero-starters-below {
    grid-template-columns: minmax(0, 1fr);
  }
}
@container (max-width: 540px) {
  .q-hero-starters-below {
    grid-template-columns: minmax(0, 1fr);
  }
}
.q-hero-starter {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  min-width: 0;
  padding: 10px 14px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-lg);
  background: var(--q-surface-0);
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 13px;
  line-height: 20px;
  text-align: left;
  cursor: pointer;
  box-sizing: border-box;
  transition: background-color var(--q-dur-1) var(--q-ease),
              border-color var(--q-dur-1) var(--q-ease),
              box-shadow var(--q-dur-1) var(--q-ease),
              color var(--q-dur-1) var(--q-ease);
}
.q-hero-starter:hover {
  background: var(--q-surface-1);
  border-color: var(--q-border-luminous);
  box-shadow: var(--q-shadow-seg);
}
.q-hero-starter__text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-hero-starter__arrow {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--q-text-3);
  transition: transform var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-hero-starter:hover .q-hero-starter__arrow {
  color: var(--q-brand);
  transform: translate(1px, -1px);
}

/* 对话流每轮 AI 回复正上方的数字员工说话人抬头（24px 头像 + 加粗员工名，无冗余职责长签）与底部快捷追问胶囊 */
[data-chat-flow-kind="dsh-turn-speaker"] {
  --dsh-chat-flow-gap: 16px;
}
[data-chat-flow-kind="dsh-turn-speaker"] + [data-chat-flow-kind="turn-process"] {
  --dsh-chat-flow-gap: 2px !important;
}
[data-chat-flow-kind="turn-process"]:not(:empty) + [data-chat-group-part="response"] {
  --dsh-chat-flow-gap: 8px !important;
}
[data-chat-flow-kind="dsh-turn-speaker"] + [data-chat-flow-kind="turn-process"]:empty + * {
  --dsh-chat-flow-gap: 8px !important;
}
[data-chat-flow-kind="dsh-turn-speaker"] + [data-chat-flow-kind="turn-process"]:has(> [data-slot="conversation.chat.node"]:empty) + * {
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
[data-turn-tail] {
  gap: 10px !important;
}
[data-turn-tail] [data-clock="end"] {
  order: 1 !important;
}
[data-turn-tail] .q-turn-followups {
  order: 2 !important;
}
[data-turn-tail][data-dsh-latest-real-turn="true"] [data-clock="end"] {
  opacity: 1 !important;
}
.q-turn-followups {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  margin-top: 2px;
}
.q-turn-followup-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: min(560px, 100%);
  padding: 7px 14px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-pill);
  background: var(--q-av-bg-5);
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: 13px;
  line-height: 18px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease),
              border-color var(--q-dur-1) var(--q-ease),
              color var(--q-dur-1) var(--q-ease);
}
.q-turn-followup-chip:hover:not(:disabled) {
  background: var(--q-brand-subtle);
  border-color: var(--q-border-luminous);
  color: var(--q-brand-text);
}
.q-turn-followup-chip__text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-turn-followup-chip__arrow {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  color: var(--q-text-3);
  transition: transform var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-turn-followup-chip:hover:not(:disabled) .q-turn-followup-chip__arrow {
  color: var(--q-brand);
  transform: translate(1px, -1px);
}

/* 输入框底部单行紧凑装备栏（1280x800 / 1440x900 严格单行不折行，且严格保留原生 VoiceInput 展开时的 [hidden] 隐藏语义） */
[data-dsh-composer-toolbar="true"][hidden],
[data-dsh-composer-left="true"][hidden] {
  display: none !important;
}
[data-dsh-composer-toolbar="true"]:not([hidden]) {
  display: flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  min-width: 0 !important;
  overflow-x: auto;
  scrollbar-width: none;
}
[data-dsh-composer-toolbar="true"]:not([hidden])::-webkit-scrollbar {
  display: none;
}
[data-dsh-composer-left="true"]:not([hidden]) {
  display: flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  flex: 1 1 auto !important;
  min-width: 0 !important;
  overflow-x: auto;
  scrollbar-width: none;
}
[data-dsh-composer-left="true"]:not([hidden])::-webkit-scrollbar {
  display: none;
}
.q-equip-bar input[type="file"],
[data-dsh-composer-left="true"] input[type="file"] {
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

/* 输入框正上方按需附加引用与扩展能力条带（仅挂载资料库引用或临时技能/连接器时展示） */
.q-cite-strip {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  width: 100%;
  max-width: var(--dsh-composer-card-max-width, 768px);
  box-sizing: border-box;
  margin: 0 auto 10px;
  padding: 0 4px;
  border: 0;
  background: transparent;
  font-family: var(--q-font-sans);
}
.q-cite-strip__label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--q-fs-caption);
  line-height: 20px;
  font-weight: 500;
  color: var(--q-text-3);
  white-space: nowrap;
  user-select: none;
}
.q-cite-strip__items {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  flex: 0 1 auto;
  min-width: 0;
}
.q-cite-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  max-width: 240px;
  padding: 0 7px 0 9px;
  box-sizing: border-box;
  border-radius: var(--q-r-pill);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  color: var(--q-text-1);
  font-family: var(--q-font-sans);
  font-size: var(--q-fs-caption);
  line-height: 1;
  font-weight: 500;
  transition: background-color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);
}
.q-cite-chip[data-kind="citation"] {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  border-color: var(--q-line-strong);
}
.q-cite-chip__text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-cite-chip__rm {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  margin-left: 1px;
  padding: 0;
  border: 0;
  border-radius: var(--q-r-pill);
  background: transparent;
  color: var(--q-text-3);
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-cite-chip[data-kind="citation"] .q-cite-chip__rm {
  color: var(--q-brand-text);
}
.q-cite-chip__rm:hover {
  background: var(--q-surface-3);
  color: var(--q-text-1);
}
.q-cite-strip__clear {
  display: inline-flex;
  align-items: center;
  height: 24px;
  border: 0;
  background: transparent;
  padding: 0 8px;
  border-radius: var(--q-r-pill);
  font-family: var(--q-font-sans);
  font-size: var(--q-fs-caption);
  font-weight: 500;
  color: var(--q-text-3);
  cursor: pointer;
  white-space: nowrap;
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-cite-strip__clear:hover {
  background: var(--q-danger-subtle);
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
  overscroll-behavior: contain;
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
@media (max-width: 680px) {
  .q-tb-inner {
    padding: 16px 16px 36px;
  }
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

/* 工具箱 → 内网离线软件源只读视图 */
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
  min-height: 52px;
  padding: 8px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 16px;
  flex-wrap: wrap;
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
  height: 26px;
  padding: 0 6px 0 10px;
  margin: 4px 0 2px;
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
  background: var(--q-surface-3);
  color: var(--q-text-1);
}
.dsh-emp-group-more {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  height: 26px;
  padding: 0 10px;
  margin: 1px 0 4px;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-3);
  font-family: var(--q-font-sans);
  font-size: 11.5px;
  cursor: pointer;
  text-align: left;
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
[data-session-group-mode="employee"] .dsh-emp-group-more {
  padding-left: 30px;
}
.dsh-emp-group-more:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.dsh-emp-group-more__dots {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 1px;
  line-height: 1;
}
.dsh-emp-group-more__count,
.dsh-emp-group-more__label {
  font-size: 11.5px;
  font-weight: 500;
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

.q-attach-pop {
  width: 204px;
  padding: 5px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-attach-pop__item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-1);
  text-align: left;
  cursor: pointer;
  font: 500 13px/18px var(--q-font);
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);
}
.q-attach-pop__item:hover:not(:disabled) {
  background: var(--q-surface-2);
}
.q-attach-pop__item:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.q-attach-pop__item .q-icon {
  color: var(--q-text-2);
  flex-shrink: 0;
}
.q-attach-pop__item:hover:not(:disabled) .q-icon {
  color: var(--q-text-1);
}
.q-attach-pop__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-attach-pop__sep {
  height: 1px;
  background: var(--q-line);
  margin: 3px 6px;
}
.q-attach-pop__hint {
  padding: 4px 10px 2px;
  font: 400 11.5px/16px var(--q-font);
  color: var(--q-text-3);
  white-space: nowrap;
}

.q-more-pop {
  width: 256px;
  max-height: 368px;
  overflow-y: auto;
  overscroll-behavior: contain;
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
.q-scene-pill .q-sso-dot {
  width: 6px;
  height: 6px;
  flex-shrink: 0;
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
  overscroll-behavior: contain;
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
.q-tb-mine-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: var(--q-r-sm);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font: 500 11px/16px var(--q-font);
  flex-shrink: 0;
}
.q-tb-origin-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  color: var(--q-text-2);
  font: 500 11px/16px var(--q-font);
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex-shrink: 0;
}
.q-tb-core-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  color: var(--q-text-3);
  font: 500 11px/16px var(--q-font);
  flex-shrink: 0;
}
.q-tb-form-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  color: var(--q-text-2);
  font: 500 11.5px/17px var(--q-font);
}
.q-tb-fold {
  margin-top: 8px;
  border-top: 1px solid var(--q-line);
  padding-top: 12px;
}
.q-tb-fold__sum {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 0;
  background: transparent;
  cursor: pointer;
  user-select: none;
  font-size: 13px;
  font-weight: 500;
  color: var(--q-text-2);
  padding: 6px 8px;
  border-radius: var(--q-r-sm);
  transition: background-color 120ms ease, color 120ms ease;
}
.q-tb-fold__sum:hover {
  background: var(--q-surface-1);
  color: var(--q-text-1);
}
.q-tb-fold__chev {
  display: inline-flex;
  transition: transform 150ms ease;
  color: var(--q-text-3);
}
.q-tb-fold[data-open="true"] .q-tb-fold__chev {
  transform: rotate(90deg);
}
.q-tb-fold__body {
  margin-top: 8px;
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
  width: 100%;
  padding: 0;
  cursor: pointer;
  text-align: left;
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
.q-media-pdf-frame {
  width: 100%;
  height: calc(100vh - 168px);
  min-height: 560px;
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  display: block;
}
.q-media-video-modal {
  width: 100%;
  max-height: calc(100vh - 184px);
  border-radius: var(--q-r-md);
  background: var(--q-gray-900);
  border: 1px solid var(--q-line);
  display: block;
}
.q-media-lightbox {
  width: 100%;
  height: calc(100vh - 184px);
  min-height: 480px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  overflow: auto;
  border-radius: var(--q-r-md);
  background: var(--q-surface-2);
  border: 1px solid var(--q-line);
  box-sizing: border-box;
}
.q-media-lightbox--zoomed {
  align-items: flex-start;
  justify-content: flex-start;
}
.q-media-lightbox__img {
  display: block;
  border-radius: var(--q-r-sm);
  box-shadow: var(--q-shadow-card);
  transition: width var(--q-dur-1) var(--q-ease);
}
.q-media-lightbox__img--fit {
  max-width: 100%;
  max-height: 100%;
  width: auto;
  height: auto;
  object-fit: contain;
  cursor: zoom-in;
}
.q-media-lightbox__img--scaled {
  max-width: none;
  max-height: none;
  height: auto;
  margin: auto;
  cursor: zoom-out;
}
.q-media-lightbox__img--actual {
  max-width: none;
  max-height: none;
  width: auto;
  height: auto;
  margin: auto;
  cursor: zoom-out;
}
.q-media-zoom-bar {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: auto;
  flex-wrap: wrap;
}
.q-media-zoom-val {
  min-width: 48px;
  text-align: center;
  font-size: var(--q-fs-caption);
  font-weight: 500;
  color: var(--q-text-2);
  font-variant-numeric: tabular-nums;
}

/* 个人创作：未提交本地草稿恢复横幅与兼容性自测 8 项准入清单 */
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
.q-ws-starter-table-wrap {
  border: 1px solid var(--q-line);
  border-radius: var(--q-r-md);
  background: var(--q-surface-0);
  overflow: hidden;
}
.q-ws-starter-table-wrap .q-table th {
  background: var(--q-surface-1);
}
`;

const MARKET_CSS_VER = '14';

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
