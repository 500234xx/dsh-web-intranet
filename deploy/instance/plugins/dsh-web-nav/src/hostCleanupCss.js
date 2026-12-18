// 宿主界面统一修饰与设置弹窗布局样式（全量复用青衡设计系统 var(--q-*) 语义令牌）
const HOST_CLEANUP_CSS = `
/* 锁定工作台主视口（杜绝 body 被 Portal 节点或 scrollIntoView 撑高/偏移导致 #root 偏离视口） */
html,
body {
  height: 100%;
  max-height: 100%;
  overflow: hidden !important;
  overscroll-behavior: none;
}
body > #root {
  height: 100%;
  max-height: 100%;
  overflow: hidden;
}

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
  --dsw-specific-sidebar-nav-item-active-accent: var(--q-surface-3);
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

/* 输入框底栏单行紧凑防折行护栏（1280x800 / 1440x900 严禁「内网账号」竖排断字或底栏多行堆叠，且严禁误覆盖隐藏文件选择器 input[type=file]） */
[data-composer-card] input[type="file"],
[data-composer-seat] input[type="file"],
[data-dsh-composer-toolbar="true"] input[type="file"] {
  display: none !important;
}
/* 隐藏内网统一认证在底栏的常驻文字胶囊及其插槽空壳（保留 React 实例与登录弹窗挂载，统一由「更多 → 内网统一认证」唤起，消除 + 号右侧空洞） */
#dsh-sgcc-sso-auth-btn,
[data-testid="composer-sgcc-sso-btn"],
[data-dsh-composer-left="true"] > :has(#dsh-sgcc-sso-auth-btn):not(:has([data-testid="composer-equipment-bar"])) {
  position: absolute !important;
  width: 0 !important;
  height: 0 !important;
  padding: 0 !important;
  margin: 0 !important;
  border: 0 !important;
  overflow: hidden !important;
  opacity: 0 !important;
  pointer-events: none !important;
  clip: rect(0 0 0 0) !important;
}
[data-composer-card] [class*="_modes"]:empty {
  display: none !important;
}
[data-composer-card] [class*="_tools"]:has([data-testid="composer-equipment-bar"]) {
  gap: 6px !important;
}
/* 欢迎页问候行与输入框同宽左对齐（消除原生 _heroWorkspaceRow 左右不对称内边距导致的错位） */
[class*="_heroWorkspaceRow"]:has([data-testid="digital-employee-hero-cards"]) {
  width: 100% !important;
  box-sizing: border-box !important;
  padding: 0 var(--dsh-composer-side-clearance, 32px) !important;
  margin-top: 6px !important;
  gap: 0 !important;
}
[class*="_heroWorkspaceRow"] > :has([data-testid="digital-employee-hero-cards"]) {
  flex: 1 1 100% !important;
  width: 100% !important;
  min-width: 0 !important;
}
/* 严格保留宿主原生 [hidden] 语义（例如原生 VoiceInput 展开实时声波条 [data-voice-activity] 时自动隐藏 .tools 与 .standardControls） */
[data-composer-card] [hidden],
[data-composer-seat] [hidden] {
  display: none !important;
}
[data-composer-card] :is(div, footer, section):not([hidden]):has([data-testid="composer-equipment-bar"]):not(:has([contenteditable="true"])):not(:has([role="textbox"])):not(:has(textarea)) {
  display: flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  min-width: 0 !important;
  overflow-x: auto;
  scrollbar-width: none;
}
[data-composer-card] :is(div, footer, section):not([hidden]):has([data-testid="composer-equipment-bar"]):not(:has([contenteditable="true"])):not(:has([role="textbox"])):not(:has(textarea))::-webkit-scrollbar {
  display: none;
}
[data-composer-card] :is(div, footer, section):not([hidden]):not(:has([data-voice-activity])):has([data-testid="composer-equipment-bar"]):not(:has([contenteditable="true"])):not(:has([role="textbox"])):not(:has(textarea)) > :not(input):not([hidden]):not(:empty):not([style*="display: none"]):not([style*="display:none"]):not(:has([data-testid="composer-equipment-bar"])):not(:has(#dsh-sgcc-sso-auth-btn)) {
  display: inline-flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  flex-shrink: 0 !important;
  white-space: nowrap !important;
}
[data-dsh-composer-toolbar="true"]:not([hidden]) button,
[data-dsh-composer-toolbar="true"]:not([hidden]) [role="button"] {
  white-space: nowrap !important;
  word-break: keep-all !important;
  flex-shrink: 0 !important;
}
[data-composer-card] :is(div, footer, section):not([hidden]):has([data-testid="composer-equipment-bar"]):not(:has([contenteditable="true"])):not(:has([role="textbox"])):not(:has(textarea)) button {
  white-space: nowrap !important;
  word-break: keep-all !important;
  flex-shrink: 0 !important;
}

/* 右侧分屏预览（Univer / OFD / PDF iframe）青衡流光骨架底衬，消除首次挂载 ~0.8s 白屏闪烁 */
[data-univer-iframe],
.uvf_viewerShell,
iframe.uvf_frame,
iframe[src*="/univer-viewer"],
iframe[src*="ofd-preview-pdf"],
iframe[src*="legacy-preview-pdf"],
[data-sidebar-right] iframe {
  background-color: var(--q-surface-2);
  background-image: var(--q-skeleton);
  background-size: 200% 100%;
  animation: q-shimmer 1.4s linear 8;
}
@media (prefers-reduced-motion: reduce) {
  [data-univer-iframe],
  .uvf_viewerShell,
  iframe.uvf_frame,
  iframe[src*="/univer-viewer"],
  iframe[src*="ofd-preview-pdf"],
  iframe[src*="legacy-preview-pdf"],
  [data-sidebar-right] iframe {
    animation: none;
  }
}

/* 侧栏顶部纯净品牌标识：仅保留徽标与品牌字标，零多余胶囊占位 */
[class*="_brandIdentity"] {
  display: inline-flex !important;
  align-items: center !important;
  gap: 8px !important;
  padding-left: 2px;
  min-width: 0;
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
  font-size: 16px;
  line-height: 22px;
  font-weight: 650;
  letter-spacing: 0.01em;
  color: var(--dsw-alias-label-primary, var(--q-text-1));
  cursor: default;
  user-select: none;
  white-space: nowrap;
  padding: 2px 0;
}

/* 左侧「工具箱 ›」贴边右缘外弹平铺应用浮层（零遮挡左侧栏文字、紧凑单行） */
.q-tb-flyout {
  position: fixed;
  z-index: 1200;
  width: 248px;
  max-width: calc(100vw - 24px);
  display: flex;
  flex-direction: column;
  border-radius: var(--q-r-lg);
  border: 1px solid var(--q-line);
  background: var(--q-surface-0);
  box-shadow: var(--q-shadow-elevated);
  overflow: hidden;
  font-family: var(--q-font-sans);
  color: var(--q-text-1);
}
.q-tb-flyout__list {
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-tb-flyout__row {
  display: flex;
  align-items: center;
  gap: 2px;
  height: 36px;
  padding: 0 4px 0 2px;
  border-radius: var(--q-r-md);
  transition: background-color 110ms ease;
}
.q-tb-flyout__row:hover {
  background: var(--q-surface-2);
}
.q-tb-flyout__row.is-active {
  background: var(--q-surface-3);
}
.q-tb-flyout__main {
  flex: 1 1 auto;
  min-width: 0;
  height: 100%;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 0 6px 0 8px;
  border: 0;
  background: transparent;
  color: inherit;
  font-family: var(--q-font-sans);
  text-align: left;
  cursor: pointer;
}
.q-tb-flyout__icon {
  width: 22px;
  height: 22px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  color: var(--q-text-2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.q-tb-flyout__row.is-active .q-tb-flyout__icon {
  background: var(--q-surface-0);
  color: var(--q-text-1);
}
.q-tb-flyout__badge {
  width: 22px;
  height: 22px;
  border-radius: var(--q-r-sm);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11.5px;
  line-height: 1;
  font-weight: 600;
  flex-shrink: 0;
  user-select: none;
}
.q-tb-flyout__name {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 13.5px;
  line-height: 20px;
  font-weight: 500;
  color: var(--q-text-1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-tb-flyout__dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--q-dot-active);
  flex-shrink: 0;
}
.q-tb-flyout__pin {
  flex-shrink: 0;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: var(--q-text-3);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  opacity: 0.35;
  transition: opacity 110ms ease, background-color 110ms ease, color 110ms ease;
}
.q-tb-flyout__row:hover .q-tb-flyout__pin,
.q-tb-flyout__pin:focus-visible,
.q-tb-flyout__pin.is-pinned {
  opacity: 1;
}
.q-tb-flyout__pin:hover {
  background: var(--q-surface-3);
  color: var(--q-text-1);
}
.q-tb-flyout__pin.is-pinned {
  color: var(--q-brand);
}
.q-tb-flyout__pin.is-pinned:hover {
  background: var(--q-brand-subtle);
  color: var(--q-brand-hover);
}
.q-tb-flyout__empty {
  padding: 16px 12px;
  text-align: center;
  font-size: 12.5px;
  color: var(--q-text-3);
}
.q-tb-flyout__foot {
  border-top: 1px solid var(--q-line);
  padding: 6px;
  background: var(--q-surface-1);
}
.q-tb-flyout__more {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  height: 32px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-2);
  font-family: var(--q-font-sans);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 110ms ease, color 110ms ease;
}
.q-tb-flyout__more:hover {
  background: var(--q-surface-2);
  color: var(--q-text-1);
}
.q-tb-flyout__more-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

/* 隐藏 meow-memory 在侧栏会话行注入的黄色月亮图标，并在对话流内静默隐藏「已注入记忆」胶囊与「记忆梦境任务/反思」后台卡片（后台自动记忆照常落库，统一归口「设置 → 个人记忆」查看） */
[data-meow-dreamed],
[data-meow-dreaming],
[data-meow-skip-dream],
[data-meow-memory-anchor],
[data-meow-memory-body],
[data-meow-injection-anchor],
[data-meow-injection-body],
[data-meow-injection-prompt],
[data-meow-inj-bar],
[data-meow-bar],
[data-chat-flow-key]:has(> [data-meow-inj-bar]),
[data-chat-flow-key]:has(> [data-meow-delegate-text]) {
  display: none !important;
}

/* 进行中/已完成会话单行 48px 极简顶栏：左侧仅留加粗会话标题，「对话 / 轨迹」合并至顶栏右侧紧凑胶囊切换 */
header[data-window-drag]:not([class*="_headerBlank"]) {
  min-height: 48px !important;
  padding: 0 20px !important;
  border-bottom: 0 !important;
  align-items: center !important;
}
header[data-window-drag] span[class*="_crumbCurrent"] {
  font-size: 15px !important;
  line-height: 22px !important;
  font-weight: 600 !important;
  color: var(--q-text-1) !important;
  padding-left: 2px !important;
}
header[data-window-drag]:has([data-conversation-tabs]) {
  display: flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  gap: 8px !important;
  height: 48px !important;
  min-height: 48px !important;
  padding: 0 20px !important;
  border-bottom: 0 !important;
  container-type: inline-size;
}
header[data-window-drag]:has([data-conversation-tabs]) > [data-conversation-header-leading] {
  order: 1;
  flex: none;
}
header[data-window-drag]:has([data-conversation-tabs]) [class*="_titleRow"] {
  display: contents !important;
}
header[data-window-drag]:has([data-conversation-tabs]) [class*="_titleCluster"] {
  order: 2;
  flex: 1 1 auto !important;
  min-width: 0 !important;
}
header[data-window-drag]:has([data-conversation-tabs]) [class*="_tabs"] {
  order: 3;
  flex: none !important;
  width: auto !important;
  margin: 0 !important;
  padding: 0 !important;
  align-items: center !important;
  gap: 4px !important;
}
header[data-window-drag]:has([data-conversation-tabs]) [class*="_headerUtilities"] {
  order: 4;
  flex: none !important;
  margin-left: 6px !important;
}
header[data-window-drag]:has([data-conversation-tabs]) [data-conversation-header-corner] {
  order: 5;
  flex: none !important;
  margin-left: 2px !important;
  margin-right: -8px !important;
}
header[data-window-drag] [data-conversation-tabs] {
  display: inline-flex !important;
  flex-wrap: nowrap !important;
  align-items: center !important;
  gap: 2px !important;
  min-height: 28px !important;
  padding: 2px !important;
  border-radius: var(--q-r-md) !important;
  background: var(--q-av-bg-5) !important;
}
header[data-window-drag] [data-conversation-tabs] button[role="tab"] {
  min-height: 24px !important;
  height: 24px !important;
  margin: 0 !important;
  padding: 0 10px !important;
  border-radius: var(--q-r-sm) !important;
  font-size: 12.5px !important;
  line-height: 24px !important;
  font-weight: 500 !important;
  color: var(--q-text-2) !important;
  transition: background-color 120ms ease, color 120ms ease !important;
}
header[data-window-drag] [data-conversation-tabs] button[role="tab"]::after {
  display: none !important;
}
header[data-window-drag] [data-conversation-tabs] button[role="tab"]:hover:not([aria-selected="true"]) {
  color: var(--q-text-1) !important;
}
header[data-window-drag] [data-conversation-tabs] button[role="tab"][aria-selected="true"] {
  background: var(--q-surface-0) !important;
  color: var(--q-text-1) !important;
  font-weight: 600 !important;
  box-shadow: var(--q-shadow-seg) !important;
}

/* 对话流用户提问气泡（去原生冷蓝底，改为参考图同款清晰柔和中性浅灰圆角气泡）与无通栏灰横线的紧凑耗时状态行 */
[data-chat-flow-kind="user"] [data-message-bubble],
[data-chat-flow-kind="steering"] [data-message-bubble],
[data-submission-echo] [data-message-bubble],
[data-pending-steering] [data-message-bubble] {
  background: var(--q-av-bg-5) !important;
  color: var(--q-text-1) !important;
  border-radius: 14px !important;
}
button[data-turn-process] {
  width: fit-content !important;
  height: 22px !important;
  padding: 0 !important;
  border-bottom: 0 !important;
  font-size: 12.5px !important;
  line-height: 20px !important;
  color: var(--q-text-3) !important;
}

/* 极简 4 项零横线中性左侧主导航（新会话 → 资料库 → 定时任务 → 工具箱 › + 可选「已钉选」区，全栏克制单一焦点） */
button[class*="_newSession"] {
  justify-content: flex-start !important;
  height: 34px !important;
  min-height: 34px !important;
  padding: 0 9px !important;
  gap: 9px !important;
  margin-bottom: 2px !important;
  border: 0 !important;
  box-shadow: none !important;
  border-radius: var(--q-r-md) !important;
  background: transparent !important;
  color: var(--q-text-1) !important;
  font-size: 13.5px !important;
  font-weight: 500 !important;
  transition: background-color 120ms ease, color 120ms ease !important;
}
button[class*="_newSession"]:hover {
  background: var(--q-surface-2) !important;
  color: var(--q-text-1) !important;
}
button[class*="_newSession"] [class*="_newSessionContent"] {
  justify-content: flex-start !important;
  gap: 9px !important;
}
button[class*="_newSession"] svg {
  width: 16px !important;
  height: 16px !important;
  color: var(--q-text-2) !important;
  flex-shrink: 0 !important;
}
button[class*="_newSession"]:hover svg {
  color: var(--q-text-1) !important;
}
[data-sidebar-rail="1"] button[class*="_newSession"],
[class*="_collapsed"] button[class*="_newSession"] {
  justify-content: center !important;
  padding: 0 !important;
  gap: 0 !important;
  border: 0 !important;
  box-shadow: none !important;
  border-radius: var(--q-r-md) !important;
  background: transparent !important;
  color: var(--q-text-2) !important;
}
[data-sidebar-rail="1"] button[class*="_newSession"]:hover,
[class*="_collapsed"] button[class*="_newSession"]:hover {
  background: var(--q-surface-2) !important;
  color: var(--q-text-1) !important;
}
[data-sidebar-rail="1"] button[class*="_newSession"] [class*="_newSessionContent"],
[class*="_collapsed"] button[class*="_newSession"] [class*="_newSessionContent"] {
  justify-content: center !important;
  gap: 0 !important;
}
[data-nav-group-container="1"] {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
[data-nav-group="base"][data-nav-rank="1"] {
  order: 1;
}
[data-nav-group="base"][data-nav-rank="2"] {
  order: 2;
}
[data-nav-group="base"][data-nav-rank="3"] {
  order: 3;
}
[data-nav-group="app-shelf"][data-nav-pinned="0"] {
  display: none !important;
}
[data-nav-group="app-shelf"][data-nav-pinned="1"] {
  order: 10;
}
[data-nav-pinned-first="1"] {
  position: relative;
  margin-top: 24px !important;
}
[data-nav-pinned-first="1"]::before {
  content: '已钉选';
  position: absolute;
  top: -19px;
  left: 10px;
  font-size: 11.5px;
  line-height: 16px;
  font-weight: 500;
  color: var(--q-text-3);
  pointer-events: none;
  user-select: none;
}
[data-sidebar-rail="1"] [data-nav-pinned-first="1"],
[class*="_collapsed"] [data-nav-pinned-first="1"] {
  margin-top: 6px !important;
}
[data-sidebar-rail="1"] [data-nav-pinned-first="1"]::before,
[class*="_collapsed"] [data-nav-pinned-first="1"]::before {
  display: none !important;
}
[data-nav-group-container="1"] button {
  height: 34px !important;
  min-height: 34px !important;
  padding: 0 10px !important;
  gap: 9px !important;
  border-radius: var(--q-r-md) !important;
  font-size: 13.5px !important;
  font-weight: 450 !important;
  color: var(--q-text-1) !important;
  transition: background-color 120ms ease, color 120ms ease !important;
}
[data-nav-group-container="1"] button svg {
  width: 16px !important;
  height: 16px !important;
  color: var(--q-text-2) !important;
  opacity: 0.9;
  transition: color 120ms ease, opacity 120ms ease;
}
[data-nav-group-container="1"] button:hover {
  background: var(--q-surface-2) !important;
  color: var(--q-text-1) !important;
}
[data-nav-group-container="1"] button:hover svg {
  color: var(--q-text-1) !important;
  opacity: 1;
}
[data-nav-group-container="1"] button[aria-current="page"],
[data-nav-group-container="1"] button[aria-selected="true"],
[data-nav-group-container="1"] button[data-active="true"],
[data-nav-group-container="1"] button[class*="_active"],
[data-panel-id="dsh-web-market"][data-toolbox-flyout-open="1"] > button,
[data-panel-id="dsh-web-market"][data-toolbox-shelf-active="1"] > button {
  background: var(--q-surface-3) !important;
  color: var(--q-text-1) !important;
  font-weight: 550 !important;
}
[data-nav-group-container="1"] button[aria-current="page"] svg,
[data-nav-group-container="1"] button[aria-selected="true"] svg,
[data-nav-group-container="1"] button[data-active="true"] svg,
[data-nav-group-container="1"] button[class*="_active"] svg,
[data-panel-id="dsh-web-market"][data-toolbox-flyout-open="1"] > button svg,
[data-panel-id="dsh-web-market"][data-toolbox-shelf-active="1"] > button svg {
  color: var(--q-text-1) !important;
  opacity: 1;
}
[data-panel-id="dsh-web-market"] > button::after {
  content: '';
  margin-left: auto;
  width: 5px;
  height: 5px;
  border-right: 1.4px solid var(--q-text-3);
  border-bottom: 1.4px solid var(--q-text-3);
  transform: rotate(-45deg);
  flex-shrink: 0;
  opacity: 0.72;
  transition: opacity 120ms ease, border-color 120ms ease;
}
[data-panel-id="dsh-web-market"] > button:hover::after,
[data-panel-id="dsh-web-market"][data-toolbox-flyout-open="1"] > button::after {
  opacity: 1;
  border-color: var(--q-text-1);
}
[data-sidebar-rail="1"] [data-nav-group-container="1"] button,
[class*="_collapsed"] [data-nav-group-container="1"] button {
  justify-content: center !important;
  padding: 0 !important;
  gap: 0 !important;
}
[data-sidebar-rail="1"] [data-panel-id="dsh-web-market"] > button::after,
[class*="_collapsed"] [data-panel-id="dsh-web-market"] > button::after {
  display: none !important;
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

/* 历史会话区零横线留白呼吸感与清晰嵌套缩进 */
[data-sidebar-workspace-header] {
  margin-top: 14px !important;
  padding-inline: 10px 6px !important;
}
[data-row-key^="session:"] {
  height: 31px !important;
  padding-inline: 10px 8px !important;
  gap: 6px !important;
  border-radius: var(--q-r-md) !important;
  font-size: 13px !important;
  color: var(--q-text-2) !important;
  transition: background-color 120ms ease, color 120ms ease;
}
[data-session-group-mode="employee"] [data-row-key^="session:"] {
  padding-left: 30px !important;
}
[data-row-key^="session:"]:hover:not([aria-selected="true"]) {
  background: var(--q-surface-2) !important;
  color: var(--q-text-1) !important;
}
[data-row-key^="session:"] > span:first-child:empty,
[data-row-key^="session:"] > span:first-child:not(:has(svg, [role="status"], [aria-label], [class*="spin" i], [class*="dot" i], [class*="badge" i], [class*="indicator" i])):has(> :only-child:empty) {
  display: none !important;
}
[data-row-key^="session:"] > span:first-child:empty + span,
[data-row-key^="session:"] > span:first-child:not(:has(svg, [role="status"], [aria-label], [class*="spin" i], [class*="dot" i], [class*="badge" i], [class*="indicator" i])):has(> :only-child:empty) + span {
  margin-left: 0 !important;
}
[data-row-key^="session:"][aria-selected="true"] {
  background-color: var(--q-surface-3) !important;
  color: var(--q-text-1) !important;
  font-weight: 550 !important;
}
/* 未发出首条消息的空白会话不在左侧列表重复展示（上方已有唯一「+ 新会话」按钮） */
[data-blank-session="true"] {
  display: none !important;
}
[data-row-key^="session:"]:not([data-blank-session="false"]):not(:has(> span:nth-child(3))) {
  display: none !important;
}

/* 生成文件卡片辅助说明排版微调（配合 deliverables 中文词条覆盖） */
span[class*="_hostStatus"]:has(+ [data-presented-files-row]) {
  color: var(--q-text-3) !important;
  font-size: var(--q-fs-caption) !important;
  line-height: 18px !important;
}

/* 底部连接状态与个人身份双层布局（消除顶栏重复黄条遮挡与单行双向挤压截断） */
.dsh-st-footer-stack {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  flex: none;
}
.dsh-st-footer-stack.rail {
  align-items: center;
  gap: 4px;
}
.dsh-conn-bar {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  min-height: 30px;
  padding: 5px 8px 5px 10px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line-strong);
  background: var(--q-warning-subtle);
  color: var(--q-warning);
  font-family: var(--q-font-sans);
  font-size: 12px;
  line-height: 18px;
}
.dsh-conn-bar.is-disconnected {
  background: var(--q-danger-subtle);
  color: var(--q-danger);
}
.dsh-conn-bar__dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  flex-shrink: 0;
  background: var(--q-dot-warn);
}
.dsh-conn-bar.is-disconnected .dsh-conn-bar__dot {
  background: var(--q-dot-danger);
}
.dsh-conn-bar__text {
  flex: 1;
  min-width: 0;
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.dsh-conn-bar__btn {
  flex-shrink: 0;
  height: 22px;
  padding: 0 8px;
  border-radius: var(--q-r-sm);
  border: 1px solid var(--q-line-strong);
  background: var(--q-bg);
  color: inherit;
  font-family: var(--q-font-sans);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 20px;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color var(--q-dur-1) var(--q-ease);
}
.dsh-conn-bar__btn:hover {
  background: var(--q-surface-2);
}
.dsh-conn-rail-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 30px;
  padding: 0;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line-strong);
  background: var(--q-warning-subtle);
  color: var(--q-warning);
  cursor: pointer;
}
.dsh-conn-rail-btn.is-disconnected {
  background: var(--q-danger-subtle);
  color: var(--q-danger);
}
.dsh-conn-rail-btn__dot {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 5px;
  height: 5px;
  border-radius: 999px;
  background: var(--q-dot-warn);
}
.dsh-conn-rail-btn.is-disconnected .dsh-conn-rail-btn__dot {
  background: var(--q-dot-danger);
}

.dsh-st-trigger-row {
  position: relative;
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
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
  gap: 8px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  cursor: pointer;
  padding: 0 6px;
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
  gap: 3px;
  height: 28px;
  padding: 0 7px;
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
.dsh-nav-quick-btn {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border-radius: var(--q-r-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--q-text-2);
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);
}
.dsh-nav-quick-btn:hover {
  background: var(--q-surface-2);
  border-color: var(--q-border-luminous);
  color: var(--q-brand-text);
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
  top: var(--q-top-banner-h, 0px);
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 1100;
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
  width: 820px;
  height: min(660px, calc(100vh - var(--q-top-banner-h, 0px) - 48px));
  max-width: calc(100vw - 32px);
  border-radius: var(--q-r-lg);
  overflow: hidden;
  background: var(--q-glass-bg);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid var(--q-border-luminous);
  box-shadow: var(--q-shadow-modal);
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
  overscroll-behavior: contain;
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
  overscroll-behavior: contain;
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
    height: calc(100vh - var(--q-top-banner-h, 0px) - 32px);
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

/* 对话输入框下方纯技术遥测指标（tok/s、缓存命中）防窄屏/分屏截断为单字残片，同时完整保留办公台模板等业务入口 */
[data-composer-seat] {
  width: 100%;
  container-type: inline-size;
}
[data-composer-dock] {
  flex-wrap: nowrap;
  overflow: hidden;
}
[data-composer-dock] [data-composer-stat] {
  flex-shrink: 0;
}
[data-composer-dock] [data-dsh-zero-cache="1"] {
  display: none !important;
}
@container (max-width: 620px) {
  [data-composer-dock] [data-composer-stat="activity"],
  [data-composer-dock] [data-composer-stat="usage"] {
    display: none !important;
  }
}
@media (max-width: 1366px) {
  [class*="_frame"]:not([data-rightbar-collapsed]) [data-composer-dock] [data-composer-stat="activity"],
  [class*="_frame"]:not([data-rightbar-collapsed]) [data-composer-dock] [data-composer-stat="usage"] {
    display: none !important;
  }
}

/* 顶栏通知与管理员只读巡检警示横幅：整体下移主壳层（含左侧栏 Logo、收起按钮与「新会话」按钮），严禁压盖 */
html[data-dsh-has-top-banner="true"] #root {
  padding-top: var(--q-top-banner-h, 0px) !important;
  height: 100vh !important;
  height: 100dvh !important;
  box-sizing: border-box !important;
}
.q-wb-top-banners {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 1080;
  display: flex;
  flex-direction: column;
  box-shadow: var(--q-shadow-pop);
}
.q-wb-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 36px;
  padding: 6px 16px;
  font: 500 var(--q-fs-body-sm)/20px var(--q-font);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--q-line);
}
.q-wb-banner--inspect {
  background: var(--q-warning-subtle);
  color: var(--q-warning);
  border-bottom-color: var(--q-line-strong);
}
.q-wb-banner--notice {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  background-image: var(--q-glow-ambient);
}
.q-wb-banner--notice[data-tone="warn"],
.q-wb-banner--notice[data-tone="warning"] {
  background: var(--q-warning-subtle);
  color: var(--q-warning);
}
.q-wb-banner--notice[data-tone="danger"],
.q-wb-banner--notice[data-tone="error"] {
  background: var(--q-danger-subtle);
  color: var(--q-danger);
}
.q-wb-banner__main {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}
.q-wb-banner__text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-wb-banner__pill {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: var(--q-r-pill);
  background: var(--q-surface-0);
  color: var(--q-text-1);
  font-size: var(--q-fs-caption);
  font-weight: 500;
}
.q-wb-banner__actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.q-wb-banner__link {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 10px;
  border-radius: var(--q-r-sm);
  border: 1px solid var(--q-border-luminous);
  background: var(--q-surface-0);
  color: var(--q-brand-text);
  font-size: var(--q-fs-caption);
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease);
}
.q-wb-banner__link:hover {
  background: var(--q-surface-2);
}
.q-wb-banner__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: var(--q-r-sm);
  background: transparent;
  color: currentColor;
  cursor: pointer;
  opacity: 0.78;
}
.q-wb-banner__close:hover {
  opacity: 1;
  background: var(--q-surface-2);
}

/* 管理员只读巡检态：CSS 级锁定发言框、删除会话按钮与终端入口 */
html[data-dsh-inspect-mode="true"] [data-composer-card],
html[data-dsh-inspect-mode="true"] [data-composer-seat],
html[data-dsh-inspect-mode="true"] [data-testid="composer-equipment-bar"] button {
  pointer-events: none !important;
  opacity: 0.56 !important;
  user-select: none !important;
}
html[data-dsh-inspect-mode="true"] [data-testid="session-delete-btn"],
html[data-dsh-inspect-mode="true"] [data-testid="session-row-delete-btn"],
html[data-dsh-inspect-mode="true"] [data-testid="session-menu-delete-btn"],
html[data-dsh-inspect-mode="true"] button[aria-label*="删除会话"],
html[data-dsh-inspect-mode="true"] button[aria-label*="Delete session" i],
html[data-dsh-inspect-mode="true"] button[aria-label*="终端"],
html[data-dsh-inspect-mode="true"] button[aria-label*="Terminal" i] {
  display: none !important;
}

/* 首登 30s 三步极简聚光灯漫游卡片（无遮挡悬浮） */
.q-tour-float-wrap {
  position: fixed;
  right: 24px;
  bottom: 24px;
  z-index: 1090;
  pointer-events: none;
}
.q-tour-card {
  pointer-events: auto;
  width: min(392px, calc(100vw - 32px));
  padding: 18px 20px;
  border-radius: var(--q-r-lg);
  background: var(--q-glass-bg);
  background-image: var(--q-glow-ambient);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid var(--q-border-luminous);
  box-shadow: var(--q-shadow-elevated);
  display: flex;
  flex-direction: column;
  gap: 10px;
  animation: q-zoom-in var(--q-dur-2) var(--q-ease);
}
.q-tour-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.q-tour-card__badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: var(--q-r-pill);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text);
  font: 600 var(--q-fs-caption)/18px var(--q-font);
}
.q-tour-card__skip {
  border: 0;
  background: transparent;
  color: var(--q-text-3);
  font: 500 var(--q-fs-caption)/18px var(--q-font);
  cursor: pointer;
  padding: 2px 4px;
}
.q-tour-card__skip:hover {
  color: var(--q-text-1);
}
.q-tour-card__title {
  font: 600 var(--q-fs-title-sm)/22px var(--q-font);
  color: var(--q-text-1);
}
.q-tour-card__desc {
  font: 400 var(--q-fs-body-sm)/21px var(--q-font);
  color: var(--q-text-2);
}
.q-tour-card__dots {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-top: 2px;
}
.q-tour-card__dot {
  width: 6px;
  height: 6px;
  border-radius: var(--q-r-pill);
  background: var(--q-gray-300);
  transition: width var(--q-dur-1) var(--q-ease), background-color var(--q-dur-1) var(--q-ease);
}
.q-tour-card__dot.active {
  width: 18px;
  background: var(--q-brand);
}
.q-tour-card__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 4px;
}

/* Ctrl/Cmd + K 极速毛玻璃指令面板 */
.q-cmdk-scrim {
  position: fixed;
  top: var(--q-top-banner-h, 0px);
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 1230;
  background: var(--q-scrim);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: min(12vh, 96px) 16px 24px;
  animation: q-fade var(--q-dur-1) var(--q-ease);
}
.q-cmdk-dialog {
  width: min(640px, 100%);
  max-height: min(560px, calc(100vh - var(--q-top-banner-h, 0px) - 120px));
  display: flex;
  flex-direction: column;
  border-radius: var(--q-r-lg);
  overflow: hidden;
  background: var(--q-glass-bg);
  background-image: var(--q-glow-ambient);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  border: 1px solid var(--q-border-luminous);
  box-shadow: var(--q-shadow-modal);
  animation: q-zoom-in var(--q-dur-2) var(--q-ease);
}
.q-cmdk-search {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--q-line);
}
.q-cmdk-search__icon {
  color: var(--q-brand-text);
  flex-shrink: 0;
}
.q-cmdk-search__input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--q-text-1);
  font: 400 var(--q-fs-read)/24px var(--q-font);
}
.q-cmdk-search__input::placeholder {
  color: var(--q-text-3);
}
.q-cmdk-kbd {
  flex-shrink: 0;
  padding: 2px 7px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  border: 1px solid var(--q-line);
  color: var(--q-text-3);
  font: 500 11px/16px var(--q-font-mono);
}
.q-cmdk-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scroll-padding-top: 32px;
  scroll-padding-bottom: 12px;
  padding: 8px 10px;
}
.q-cmdk-empty {
  padding: 36px 16px;
  text-align: center;
  color: var(--q-text-3);
  font: 400 var(--q-fs-body)/22px var(--q-font);
}
.q-cmdk-group {
  margin-bottom: 8px;
}
.q-cmdk-group__title {
  padding: 6px 10px 4px;
  color: var(--q-text-3);
  font: 600 var(--q-fs-caption)/18px var(--q-font);
}
.q-cmdk-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--q-r-md);
  background: transparent;
  color: var(--q-text-1);
  text-align: left;
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease), transform var(--q-dur-1) var(--q-ease);
}
.q-cmdk-item.active,
.q-cmdk-item:hover:not(:disabled) {
  background: var(--q-brand-subtle);
}
.q-cmdk-item:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}
.q-cmdk-item__icon {
  width: 28px;
  height: 28px;
  border-radius: var(--q-r-sm);
  background: var(--q-surface-2);
  color: var(--q-brand-text);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.q-cmdk-item.active .q-cmdk-item__icon {
  background: var(--q-surface-0);
}
.q-cmdk-item__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.q-cmdk-item__title {
  font: 500 var(--q-fs-body)/20px var(--q-font);
  color: var(--q-text-1);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-cmdk-item__sub {
  font: 400 var(--q-fs-caption)/17px var(--q-font);
  color: var(--q-text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.q-cmdk-item__enter {
  flex-shrink: 0;
  font: 500 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-brand-text);
  opacity: 0;
  transition: opacity var(--q-dur-1) var(--q-ease);
}
.q-cmdk-item.active .q-cmdk-item__enter {
  opacity: 1;
}
.q-cmdk-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 16px;
  border-top: 1px solid var(--q-line);
  background: var(--q-surface-1);
  color: var(--q-text-3);
  font: 400 var(--q-fs-caption)/18px var(--q-font);
}

/* 问题反馈历史列表 */
.q-fb-history-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 360px;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.q-fb-item {
  padding: 12px 14px;
  border-radius: var(--q-r-md);
  background: var(--q-surface-1);
  border: 1px solid var(--q-line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.q-fb-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.q-fb-item__content {
  font: 400 var(--q-fs-body)/22px var(--q-font);
  color: var(--q-text-1);
  white-space: pre-wrap;
}
.q-fb-item__err {
  font: 400 var(--q-fs-caption)/18px var(--q-font-mono);
  color: var(--q-text-3);
}
.q-fb-item__reply {
  margin-top: 4px;
  padding: 8px 10px;
  border-radius: var(--q-r-sm);
  background: var(--q-brand-subtle);
  color: var(--q-text-1);
  font: 400 var(--q-fs-body-sm)/20px var(--q-font);
}
.q-fb-item__reply-label {
  font-weight: 600;
  color: var(--q-brand-text);
}

/* 对话回答与宿主 Markdown 表格统一对齐基线（消除浏览器默认 th 居中偏斜、表头竖排折行与数字错位，保留显式 align） */
[data-chat-group-part="response"] table:not(.q-table),
[class*="_markdown"] table:not(.q-table),
[class*="_prose"] table:not(.q-table) {
  border-collapse: collapse;
  border-spacing: 0;
  font-variant-numeric: tabular-nums;
}
[data-chat-group-part="response"] table:not(.q-table) th,
[data-chat-group-part="response"] table:not(.q-table) td,
[class*="_markdown"] table:not(.q-table) th,
[class*="_markdown"] table:not(.q-table) td,
[class*="_prose"] table:not(.q-table) th,
[class*="_prose"] table:not(.q-table) td {
  vertical-align: middle;
  box-sizing: border-box;
}
[data-chat-group-part="response"] table:not(.q-table) th:not([align]):not([style*="text-align"]),
[data-chat-group-part="response"] table:not(.q-table) td:not([align]):not([style*="text-align"]),
[class*="_markdown"] table:not(.q-table) th:not([align]):not([style*="text-align"]),
[class*="_markdown"] table:not(.q-table) td:not([align]):not([style*="text-align"]),
[class*="_prose"] table:not(.q-table) th:not([align]):not([style*="text-align"]),
[class*="_prose"] table:not(.q-table) td:not([align]):not([style*="text-align"]) {
  text-align: left;
}
[data-chat-group-part="response"] table:not(.q-table) th,
[class*="_markdown"] table:not(.q-table) th,
[class*="_prose"] table:not(.q-table) th {
  white-space: nowrap;
}

/* 设置弹窗：账号级个人长期记忆管理视图（青衡令牌体系，支持深浅双主题） */
.q-mem-root {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.q-mem-subtitle {
  font: 400 var(--q-fs-body-sm)/20px var(--q-font);
  color: var(--q-text-2);
}
.q-mem-tabs-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid var(--q-line);
}
.q-mem-tabs {
  display: flex;
  align-items: center;
  gap: 20px;
}
.q-mem-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 2px 10px;
  border: 0;
  background: transparent;
  color: var(--q-text-2);
  font: 500 var(--q-fs-body)/20px var(--q-font);
  cursor: pointer;
  transition: color var(--q-dur-1) var(--q-ease);
}
.q-mem-tab:hover {
  color: var(--q-text-1);
}
.q-mem-tab.active {
  color: var(--q-brand-text, var(--q-brand));
  font-weight: 600;
}
.q-mem-tab.active::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: -1px;
  height: 2px;
  border-radius: var(--q-r-pill);
  background: var(--q-brand);
}
.q-mem-tab__count {
  padding: 0 6px;
  border-radius: var(--q-r-pill);
  background: var(--q-surface-2);
  color: var(--q-text-2);
  font-size: 11px;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
}
.q-mem-tab.active .q-mem-tab__count {
  background: var(--q-brand-subtle);
  color: var(--q-brand-text, var(--q-brand));
}
.q-mem-tabs-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding-bottom: 6px;
}
.q-mem-panel,
.q-mem-timeline-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.q-mem-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.q-mem-search-wrap {
  flex: 1;
  min-width: 200px;
}
.q-mem-filter-select,
.q-mem-select,
.q-mem-input,
.q-mem-textarea {
  height: 34px;
  padding: 0 10px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line-strong);
  background: var(--q-surface-0);
  color: var(--q-text-1);
  font: 400 var(--q-fs-body-sm)/20px var(--q-font);
  box-sizing: border-box;
  outline: none;
  transition: border-color var(--q-dur-1) var(--q-ease);
}
.q-mem-filter-select:focus,
.q-mem-select:focus,
.q-mem-input:focus,
.q-mem-textarea:focus {
  border-color: var(--q-brand);
}
.q-mem-filter-select {
  min-width: 144px;
}
.q-mem-textarea {
  height: auto;
  min-height: 92px;
  padding: 9px 11px;
  line-height: 1.6;
  resize: vertical;
}
.q-mem-cat-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.q-mem-cat-pill {
  height: 26px;
  padding: 0 10px;
  border-radius: var(--q-r-pill);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  color: var(--q-text-2);
  font: 500 var(--q-fs-caption)/18px var(--q-font);
  cursor: pointer;
  transition: background-color var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);
}
.q-mem-cat-pill:hover {
  border-color: var(--q-line-strong);
  color: var(--q-text-1);
}
.q-mem-cat-pill.active {
  background: var(--q-brand-subtle);
  border-color: var(--q-brand);
  color: var(--q-brand-text, var(--q-brand));
  font-weight: 600;
}
.q-mem-skeletons {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.q-mem-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.q-mem-card {
  border-radius: var(--q-r-lg);
  border: 1px solid var(--q-line);
  background: var(--q-surface-0);
  overflow: hidden;
  transition: border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);
}
.q-mem-card:hover {
  border-color: var(--q-line-strong);
}
.q-mem-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-bottom: 1px solid var(--q-line);
  background: var(--q-surface-1);
}
.q-mem-card__tags {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.q-mem-card__meta-right {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
}
.q-mem-card__time {
  font: 400 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-text-3);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.q-mem-card__ops {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.q-mem-card__body {
  padding: 12px 14px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.q-mem-card__title {
  font: 600 var(--q-fs-body)/22px var(--q-font);
  color: var(--q-text-1);
}
.q-mem-card__content {
  font: 400 var(--q-fs-body-sm)/22px var(--q-font);
  color: var(--q-text-1);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.q-mem-card__goal {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: var(--q-r-sm);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text, var(--q-brand));
  font: 500 var(--q-fs-caption)/18px var(--q-font);
}
.q-mem-card__kws {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 2px;
}
.q-mem-kw {
  padding: 1px 8px;
  border-radius: var(--q-r-pill);
  background: var(--q-surface-2);
  color: var(--q-text-2);
  font: 400 11.5px/18px var(--q-font);
}
.q-mem-form {
  border-radius: var(--q-r-lg);
  border: 1px solid var(--q-brand);
  background: var(--q-surface-0);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  box-shadow: var(--q-shadow-card);
}
.q-mem-form__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.q-mem-form__title {
  font: 600 var(--q-fs-body)/22px var(--q-font);
  color: var(--q-text-1);
}
.q-mem-form__hint {
  font: 400 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-text-3);
}
.q-mem-form__grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 640px) {
  .q-mem-form__grid {
    grid-template-columns: 1fr;
  }
}
.q-mem-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.q-mem-field__label {
  font: 500 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-text-2);
}
.q-mem-static-val {
  height: 34px;
  padding: 0 10px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-1);
  color: var(--q-text-2);
  display: flex;
  align-items: center;
  font: 400 var(--q-fs-body-sm)/20px var(--q-font);
}
.q-mem-chips-editor {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  min-height: 34px;
  padding: 4px 8px;
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line-strong);
  background: var(--q-surface-0);
}
.q-mem-chip-edit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border-radius: var(--q-r-pill);
  background: var(--q-brand-subtle);
  color: var(--q-brand-text, var(--q-brand));
  font: 500 12px/20px var(--q-font);
}
.q-mem-chip-edit__rm {
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  padding: 0 2px;
  font-size: 13px;
  line-height: 1;
}
.q-mem-chip-input {
  flex: 1;
  min-width: 120px;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--q-text-1);
  font: 400 var(--q-fs-body-sm)/20px var(--q-font);
}
.q-mem-form__actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 2px;
}
.q-mem-timeline {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-left: 18px;
}
.q-mem-timeline::before {
  content: '';
  position: absolute;
  top: 8px;
  bottom: 8px;
  left: 5px;
  width: 1px;
  background: var(--q-line-strong);
}
.q-mem-tl-item {
  position: relative;
}
.q-mem-tl-dot {
  position: absolute;
  left: -17px;
  top: 14px;
  width: 9px;
  height: 9px;
  border-radius: var(--q-r-pill);
  background: var(--q-brand);
  border: 2px solid var(--q-surface-0);
  box-shadow: 0 0 0 1px var(--q-brand);
}
.q-mem-tl-item[data-kind="dream"] .q-mem-tl-dot {
  background: var(--q-text-3);
  box-shadow: 0 0 0 1px var(--q-line-strong);
}
.q-mem-tl-card {
  border-radius: var(--q-r-md);
  border: 1px solid var(--q-line);
  background: var(--q-surface-0);
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.q-mem-tl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.q-mem-tl-summary {
  font: 400 var(--q-fs-body-sm)/21px var(--q-font);
  color: var(--q-text-1);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.q-mem-tl-foot {
  font: 400 var(--q-fs-caption)/18px var(--q-font);
  color: var(--q-text-3);
}

button:disabled,
button[aria-disabled="true"],
[role="button"][aria-disabled="true"] {
  cursor: not-allowed;
  opacity: 0.5;
  filter: grayscale(0.35);
}

/* 静默隐藏插件后台内部排队消息（如 meow-memory-reflect / meow-memory-dream），100% 保留用户真实排队消息 */
[data-queue-dock] li[data-dsh-internal-queue="1"],
[data-queue-dock][data-dsh-queue-all-internal="1"] {
  display: none !important;
}
[data-composer-placeholder][data-dsh-mask-internal-queue="1"]:not([data-scene-placeholder]) {
  color: transparent !important;
}
[data-composer-placeholder][data-dsh-mask-internal-queue="1"]:not([data-scene-placeholder])::before {
  content: attr(data-dsh-fallback-placeholder);
  position: absolute;
  inset: 0;
  color: var(--q-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
}

/* 默认单行动态折叠思考抬头：不论流式思考中或已完成态，未展开时始终显示单行当前思考步骤摘要，点击展开后完整展示并保持手动展开态 */
[data-variant="think"] {
  max-width: 100%;
}
[data-variant="think"]:not([data-expanded]) [class*="_thinkBody"] {
  display: none !important;
}
/* 简洁模式下隐藏例行系统上下文注入行（如 time-context / 工作区约定 / 单独已注入上下文），保留跨会话召回、工具变更与「轨迹/详细」完整视图 */
html[data-dsh-transcript-view="compact"] [data-dsh-routine-ctx="1"] {
  display: none !important;
}
/* React 安全的中文化标签与错误文案替换（不修改 React 管理的文本节点） */
[data-dsh-source-zh] {
  font-size: 0 !important;
  line-height: 0 !important;
}
[data-dsh-source-zh]::before {
  content: attr(data-dsh-source-zh);
  font-size: 12px;
  line-height: 18px;
}
[data-dsh-err-zh] {
  font-size: 0 !important;
  line-height: 0 !important;
}
[data-dsh-err-zh]::before {
  content: attr(data-dsh-err-zh);
  font-size: 12.5px;
  line-height: 19px;
}
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_separator"] {
  display: inline-block !important;
  opacity: 0.45;
  flex-shrink: 0;
}
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summary"] {
  display: inline-flex !important;
  align-items: center !important;
  min-width: 0 !important;
  max-width: min(560px, 65vw) !important;
  color: var(--q-text-3) !important;
}
[data-variant="think"][data-state="running"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summary"] {
  color: var(--q-text-2) !important;
}
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summaryText"] {
  display: inline-block !important;
  overflow: hidden !important;
  text-overflow: ellipsis !important;
  white-space: nowrap !important;
  max-width: 100% !important;
}
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summaryText"][data-dsh-clean-headline],
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summary"][data-dsh-clean-headline] {
  font-size: 0 !important;
  line-height: 0 !important;
  max-width: 100% !important;
  overflow: hidden !important;
}
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summaryText"][data-dsh-clean-headline]::before,
[data-variant="think"]:not([data-expanded])[data-dsh-think-has-summary="1"] [class*="_summary"][data-dsh-clean-headline]::before {
  content: attr(data-dsh-clean-headline);
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  font-size: 12.5px;
  line-height: 20px;
}

/* 约束对话流超长本轮运行失败报错（如上游 MALFORMED_RESPONSE），防止撑破气泡或遮挡底部统计栏 */
[class*="_turnErrorRow"] {
  max-width: 100% !important;
  overflow: hidden !important;
  box-sizing: border-box !important;
  align-items: flex-start !important;
}
[class*="_turnErrorCopy"] {
  min-width: 0 !important;
  flex: 1 1 auto !important;
  overflow: hidden !important;
}
[class*="_turnErrorMessage"] {
  display: block !important;
  max-height: 120px !important;
  overflow-y: auto !important;
  overflow-wrap: anywhere !important;
  word-break: break-word !important;
  white-space: pre-wrap !important;
  padding-right: 4px;
}
`;

const INTERNAL_QUEUE_MARKERS = ['[meow-memory-reflect]', '[meow-memory-dream]'];
const DEFAULT_CLEAN_COMPOSER_PLACEHOLDER = '发消息或交代任务，/ 调用指令，@ 引用资料或对话';

function isInternalQueueText(raw) {
  const txt = String(raw || '');
  for (const marker of INTERNAL_QUEUE_MARKERS) {
    if (txt.includes(marker)) return true;
  }
  return false;
}

function scrubInternalQueueDock() {
  const docks = document.querySelectorAll('[data-queue-dock]');
  let pureInternalQueueActive = false;
  for (const dock of docks) {
    const rows = dock.querySelectorAll('li');
    if (rows.length > 0) {
      let internalCount = 0;
      let userCount = 0;
      for (const li of rows) {
        if (isInternalQueueText(li.textContent)) {
          internalCount += 1;
          if (li.getAttribute('data-dsh-internal-queue') !== '1') {
            li.setAttribute('data-dsh-internal-queue', '1');
          }
        } else {
          userCount += 1;
          if (li.hasAttribute('data-dsh-internal-queue')) {
            li.removeAttribute('data-dsh-internal-queue');
          }
        }
      }
      if (internalCount > 0 && userCount === 0) {
        pureInternalQueueActive = true;
        if (dock.getAttribute('data-dsh-queue-all-internal') !== '1') {
          dock.setAttribute('data-dsh-queue-all-internal', '1');
        }
      } else if (dock.hasAttribute('data-dsh-queue-all-internal')) {
        dock.removeAttribute('data-dsh-queue-all-internal');
      }
    } else if (isInternalQueueText(dock.textContent)) {
      pureInternalQueueActive = true;
      if (dock.getAttribute('data-dsh-queue-all-internal') !== '1') {
        dock.setAttribute('data-dsh-queue-all-internal', '1');
      }
    } else if (dock.hasAttribute('data-dsh-queue-all-internal')) {
      dock.removeAttribute('data-dsh-queue-all-internal');
    }
  }

  const placeholders = document.querySelectorAll('[data-composer-placeholder]');
  for (const ph of placeholders) {
    const txt = String(ph.textContent || '');
    const shouldMask = pureInternalQueueActive && (txt.includes('插话') || txt.includes('排队'));
    if (shouldMask) {
      if (ph.getAttribute('data-dsh-mask-internal-queue') !== '1') {
        ph.setAttribute('data-dsh-mask-internal-queue', '1');
      }
      if (ph.getAttribute('data-dsh-fallback-placeholder') !== DEFAULT_CLEAN_COMPOSER_PLACEHOLDER) {
        ph.setAttribute('data-dsh-fallback-placeholder', DEFAULT_CLEAN_COMPOSER_PLACEHOLDER);
      }
    } else {
      if (ph.hasAttribute('data-dsh-mask-internal-queue')) {
        ph.removeAttribute('data-dsh-mask-internal-queue');
      }
      if (ph.hasAttribute('data-dsh-fallback-placeholder')) {
        ph.removeAttribute('data-dsh-fallback-placeholder');
      }
    }
  }
}

function cleanThinkingHeadline(raw) {
  const cleaned = String(raw || '')
    .replace(/[\r\n]+/g, ' ')
    .replace(/^\s*(?:#{1,6}\s+|[-*+•]\s+|>\s+|\d+[.)、]\s+)+/, '')
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/__(.+?)__/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
  if (!cleaned) return '';
  return cleaned.length > 72 ? `${cleaned.slice(0, 71)}…` : cleaned;
}

export function enhanceThinkingHeaders(root = null) {
  if (typeof document === 'undefined') return;
  const scope = root && typeof root.querySelectorAll === 'function' ? root : document;
  const rows = [];
  if (root && root.nodeType === 1 && typeof root.matches === 'function') {
    if (root.matches('[data-variant="think"]')) {
      rows.push(root);
    } else {
      const ancestor = typeof root.closest === 'function' ? root.closest('[data-variant="think"]') : null;
      if (ancestor) rows.push(ancestor);
    }
  }
  const found = scope.querySelectorAll ? scope.querySelectorAll('[data-variant="think"]') : [];
  for (const el of found) rows.push(el);
  if (rows.length === 0) return;

  const seen = new Set();
  for (const row of rows) {
    if (!row || seen.has(row)) continue;
    seen.add(row);
    const summaryTextEl = row.querySelector('[class*="_summaryText"]') || row.querySelector('[class*="_summary"]');
    const raw = (summaryTextEl && summaryTextEl.textContent ? summaryTextEl.textContent : '').trim();
    if (!raw) {
      if (row.hasAttribute('data-dsh-think-has-summary')) {
        row.removeAttribute('data-dsh-think-has-summary');
      }
      if (summaryTextEl && summaryTextEl.hasAttribute('data-dsh-clean-headline')) {
        summaryTextEl.removeAttribute('data-dsh-clean-headline');
      }
      continue;
    }
    if (row.getAttribute('data-dsh-think-has-summary') !== '1') {
      row.setAttribute('data-dsh-think-has-summary', '1');
    }
    const headline = cleanThinkingHeadline(raw);
    if (headline && headline !== raw) {
      if (summaryTextEl.getAttribute('data-dsh-clean-headline') !== headline) {
        summaryTextEl.setAttribute('data-dsh-clean-headline', headline);
      }
    } else if (summaryTextEl.hasAttribute('data-dsh-clean-headline')) {
      summaryTextEl.removeAttribute('data-dsh-clean-headline');
    }
  }
}

const CONTEXT_SOURCE_ZH_MAP = {
  'time-context': '当前时间',
  instructions: '工作区约定',
  'workspace-instructions': '工作区约定',
  skills: '可用技能',
  'available-skills': '可用技能',
  'ptc-mode': '代码编排',
  'runtime-context': '运行环境',
  'system-reminder': '系统约定',
  memory: '个人记忆',
  'meow-memory': '个人记忆',
};

const ROUTINE_CONTEXT_SOURCES = new Set([
  'time-context',
  'instructions',
  'workspace-instructions',
  'skills',
  'available-skills',
  'runtime-context',
  'system-reminder',
]);

function isInsideTrajectoryView(el) {
  if (!el || typeof el.closest !== 'function') return false;
  return Boolean(
    el.closest(
      '[data-chat-view="trajectory"], [data-trajectory], [data-view="trajectory"], [class*="Trajectory"], [class*="trajectory"]',
    ),
  );
}

function localizeTurnErrorText(raw) {
  const txt = String(raw || '').trim();
  if (!txt) return '';
  if (txt === 'ATTACHMENT_NOT_FOUND') return '附件缺失';
  if (txt === 'ATTACHMENT_CORRUPT') return '附件损坏';
  if (txt === 'ATTACHMENT_READ_FAILED') return '附件读取失败';
  if (/^Attachment object is missing\.?$/i.test(txt)) {
    return '历史图片附件原文件已缺失，已触发自动跳过保护；如本轮仍中断，请重新发送或新建会话。';
  }
  if (/^File attachment object is missing\.?$/i.test(txt)) {
    return '历史文件附件原文件已缺失，请重新上传文件后再试。';
  }
  if (/^File upload receipt is unknown for this session\.?$/i.test(txt)) {
    return '上传附件凭证已失效（可能因工作台重启），请重新选择文件上传。';
  }
  return '';
}

export function enhanceChatProcessChrome(root = null) {
  if (!root && typeof document === 'undefined') return;
  const scope = root && typeof root.querySelectorAll === 'function' ? root : document;

  // 1. 上下文注入来源标签中文化（如 time-context -> 当前时间）+ 简洁模式隐藏例行系统注入行（按行聚合判定并双向清理）
  const sourceEls = scope.querySelectorAll ? scope.querySelectorAll('[data-context-source]') : [];
  const rowStates = new Map();
  for (const srcEl of sourceEls) {
    const raw = (srcEl.textContent || '').trim();
    const key = raw.toLowerCase();
    const zh = CONTEXT_SOURCE_ZH_MAP[key] || '';
    if (zh) {
      if (srcEl.getAttribute('data-dsh-source-zh') !== zh) {
        srcEl.setAttribute('data-dsh-source-zh', zh);
      }
      if (!srcEl.getAttribute('title')) srcEl.setAttribute('title', raw);
    } else if (srcEl.hasAttribute('data-dsh-source-zh')) {
      srcEl.removeAttribute('data-dsh-source-zh');
    }
    const row = typeof srcEl.closest === 'function' ? srcEl.closest('[class*="_root"]') : null;
    if (!row) continue;
    const isRecall = Boolean(typeof row.querySelector === 'function' && row.querySelector('[data-context-recall-icon]'));
    const isRoutineSrc = !isRecall && !isInsideTrajectoryView(row) && ROUTINE_CONTEXT_SOURCES.has(key);
    const prevAllRoutine = rowStates.has(row) ? rowStates.get(row) : true;
    rowStates.set(row, prevAllRoutine && isRoutineSrc);
  }
  for (const [row, allRoutine] of rowStates.entries()) {
    if (allRoutine) {
      if (row.getAttribute('data-dsh-routine-ctx') !== '1') {
        row.setAttribute('data-dsh-routine-ctx', '1');
      }
    } else if (row.hasAttribute('data-dsh-routine-ctx')) {
      row.removeAttribute('data-dsh-routine-ctx');
    }
  }

  // 2. 折叠态单行「已注入上下文」（零工具调用且非跨会话召回）在简洁模式下静默隐藏；一旦流式出现工具调用或召回立刻恢复显示
  const processBtns = scope.querySelectorAll
    ? scope.querySelectorAll('[data-turn-process], [class*="ContextInjectionRow"], [class*="TurnProcess"]')
    : [];
  for (const el of processBtns) {
    // 若该节点已被第 1 段按 [data-context-source] 精准判定（如 ContextInjectionRow_root__xxx 同时命中两段选择器），严禁在此撤销
    if (rowStates.has(el)) continue;
    const insideTraj = isInsideTrajectoryView(el);
    const hasRecall = Boolean(el.querySelector && el.querySelector('[data-context-recall-icon]'));
    const txt = (el.textContent || '').replace(/\s+/g, ' ').trim();
    const toolCount = Number(el.getAttribute('data-turn-process-tool-calls') || 0);
    const subCount = Number(el.getAttribute('data-turn-process-subagents') || 0);
    const shouldHide =
      !insideTraj &&
      !hasRecall &&
      (txt === '已注入上下文' || txt === '上下文注入') &&
      toolCount === 0 &&
      subCount === 0;
    if (shouldHide) {
      if (el.getAttribute('data-dsh-routine-ctx') !== '1') {
        el.setAttribute('data-dsh-routine-ctx', '1');
      }
    } else if (el.hasAttribute('data-dsh-routine-ctx')) {
      el.removeAttribute('data-dsh-routine-ctx');
    }
  }

  // 3. 运行失败英文附件报错友好汉化（原文保留于 title 悬停提示；节点被 React 复用展示其他报错时立即移除旧属性防遮盖）
  const errEls = scope.querySelectorAll
    ? scope.querySelectorAll('[class*="_turnErrorMessage"], [class*="_turnErrorCode"], [class*="_turnErrorRow"] span, [class*="_turnErrorRow"] code')
    : [];
  for (const errEl of errEls) {
    if (errEl.childElementCount > 0) continue;
    const raw = (errEl.textContent || '').trim();
    const zh = localizeTurnErrorText(raw);
    if (zh) {
      if (errEl.getAttribute('data-dsh-err-zh') !== zh) {
        errEl.setAttribute('data-dsh-err-zh', zh);
      }
      if (!errEl.getAttribute('title')) errEl.setAttribute('title', raw);
    } else if (errEl.hasAttribute('data-dsh-err-zh')) {
      errEl.removeAttribute('data-dsh-err-zh');
    }
  }
}

function installWorkspaceSubtitleScrubber() {
  if (typeof document === 'undefined' || window.__dshWsSubScrubberInstalled) return;
  window.__dshWsSubScrubberInstalled = true;

  let rafId = 0;
  const scrub = () => {
    rafId = 0;
    scrubInternalQueueDock();
    enhanceThinkingHeaders(document);
    enhanceChatProcessChrome(document);
    // 内网 vLLM 未上报 prompt_tokens_details 时缓存命中恒为 0%：隐藏纯噪音「缓存命中 0%」，一旦 >0% 立即恢复显示
    const dockNodes = document.querySelectorAll('[data-composer-dock] [data-composer-stat], [data-composer-dock] span, [data-composer-dock] div');
    for (const el of dockNodes) {
      if (el.childElementCount > 2) continue;
      const txt = (el.textContent || '').replace(/\s+/g, ' ').trim();
      if (/^(?:缓存命中|cache\s*hit)\s*[:：]?\s*0(?:\.0+)?%$/i.test(txt)) {
        if (el.getAttribute('data-dsh-zero-cache') !== '1') {
          el.setAttribute('data-dsh-zero-cache', '1');
        }
      } else if (el.getAttribute('data-dsh-zero-cache') === '1') {
        el.removeAttribute('data-dsh-zero-cache');
      }
    }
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
      mo.observe(document.body, { childList: true, subtree: true, characterData: true });
    }
  };

  if (document.body) attach();
  else document.addEventListener('DOMContentLoaded', attach, { once: true });
}

function installViewportScrollClamp() {
  if (typeof window === 'undefined' || typeof document === 'undefined' || window.__dshViewportScrollClampInstalled) {
    return;
  }
  window.__dshViewportScrollClampInstalled = true;
  const clamp = () => {
    if (window.scrollY !== 0 || window.scrollX !== 0) {
      window.scrollTo(0, 0);
    }
    if (document.documentElement && document.documentElement.scrollTop !== 0) {
      document.documentElement.scrollTop = 0;
    }
    if (document.body && document.body.scrollTop !== 0) {
      document.body.scrollTop = 0;
    }
    const root = document.getElementById('root');
    if (root && root.scrollTop !== 0) {
      root.scrollTop = 0;
    }
  };
  window.addEventListener('scroll', clamp, { passive: true, capture: true });
}

const HOST_CLEANUP_VER = '24';

export function ensureHostCleanupStyles() {
  if (typeof document === 'undefined') return;
  installWorkspaceSubtitleScrubber();
  installViewportScrollClamp();
  let style = document.getElementById('dsh-web-nav-cleanup-css');
  if (!style) {
    style = document.createElement('style');
    style.id = 'dsh-web-nav-cleanup-css';
    style.dataset.ver = HOST_CLEANUP_VER;
    style.textContent = HOST_CLEANUP_CSS;
    document.head.appendChild(style);
  } else if (style.dataset.ver !== HOST_CLEANUP_VER) {
    style.dataset.ver = HOST_CLEANUP_VER;
    style.textContent = HOST_CLEANUP_CSS;
  }
}
