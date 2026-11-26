// deploy/instance/ui-kit/src/icons.js
import React from "react";
var ICONS = {
  x: ["M18 6 6 18", "m6 6 12 12"],
  check: ["M20 6 9 17l-5-5"],
  checkCircle: ["M22 11.08V12a10 10 0 1 1-5.93-9.14", "m9 11 3 3L22 4"],
  plus: ["M12 5v14", "M5 12h14"],
  minus: ["M5 12h14"],
  chevronDown: ["m6 9 6 6 6-6"],
  chevronUp: ["m18 15-6-6-6 6"],
  chevronRight: ["m9 18 6-6-6-6"],
  chevronLeft: ["m15 18-6-6 6-6"],
  arrowLeft: ["m12 19-7-7 7-7", "M19 12H5"],
  arrowUp: ["m5 12 7-7 7 7", "M12 19V5"],
  more: ["M12 12h.01", "M19 12h.01", "M5 12h.01"],
  search: ["m21 21-4.3-4.3", "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14Z"],
  book: ["M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"],
  layers: ["m12 2 10 5-10 5L2 7l10-5Z", "m2 17 10 5 10-5", "m2 12 10 5 10-5"],
  plug: ["M12 22v-5", "M9 8V2", "M15 8V2", "M18 8v5a6 6 0 0 1-12 0V8h12Z"],
  globe: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M2 12h20", "M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z"],
  alert: ["M12 9v4", "M12 17h.01", "M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"],
  info: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 16v-4", "M12 8h.01"],
  help: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3", "M12 17h.01"],
  link: ["M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71", "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"],
  unlink: ["m18.84 12.25 1.72-1.71a5 5 0 0 0-7.07-7.07l-1.72 1.71", "m5.17 11.75-1.71 1.71a5 5 0 0 0 7.07 7.07l1.71-1.71", "M8 2v3", "M2 8h3", "M16 19v3", "M19 16h3"],
  paperclip: ["m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"],
  pencil: ["M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"],
  penLine: ["M12 20h9", "M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"],
  upload: ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "m17 8-5-5-5 5", "M12 3v12"],
  download: ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "m7 10 5 5 5-5", "M12 15V3"],
  monitor: ["M2 3h20v14H2z", "M8 21h8", "M12 17v4"],
  sliders: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M1 14h6", "M9 8h6", "M17 16h6"],
  lock: ["M5 11h14v10H5z", "M7 11V7a5 5 0 0 1 10 0v4"],
  star: ["m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"],
  clock: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 6v6l4 2"],
  calendar: ["M3 4h18v18H3z", "M16 2v4", "M8 2v4", "M3 10h18"],
  user: ["M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2", "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z"],
  users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M22 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
  toolbox: ["M3 8h18v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8Z", "M8 8V5a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v3", "M3 13h18"],
  checklist: ["M9 6h11", "M9 12h11", "M9 18h11", "m3 6 1.5 1.5L7 5", "m3 12 1.5 1.5L7 11", "m3 18 1.5 1.5L7 17"],
  shield: ["M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"],
  history: ["M3 12a9 9 0 1 0 3-6.7L3 8", "M3 3v5h5", "M12 7v5l4 2"],
  trash: ["M3 6h18", "M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6", "M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"],
  copy: ["M9 9h11v11H9z", "M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"],
  send: ["m22 2-7 20-4-9-9-4Z", "M22 2 11 13"],
  refresh: ["M21 12a9 9 0 1 1-2.64-6.36L21 8", "M21 3v5h-5"],
  eye: ["M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z", "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"],
  file: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z", "M14 2v6h6"],
  fileText: ["M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z", "M14 2v6h6", "M16 13H8", "M16 17H8", "M10 9H8"],
  table: ["M3 3h18v18H3z", "M3 9h18", "M3 15h18", "M9 3v18"],
  folder: ["M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"],
  inbox: ["M22 12h-6l-2 3h-4l-2-3H2", "M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"],
  external: ["M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6", "M15 3h6v6", "M10 14 21 3"],
  filter: ["M22 3H2l8 9.46V19l4 2v-8.54L22 3z"],
  building: ["M4 22h16", "M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18", "M10 6h4", "M10 10h4", "M10 14h4", "M10 18h4"],
  message: ["M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"],
  play: ["m5 3 14 9-14 9V3z"]
};
function Icon({ name, size = 16, filled = false, className = "", title, style }) {
  const paths = ICONS[name] || ICONS.info;
  return React.createElement(
    "svg",
    {
      viewBox: "0 0 24 24",
      width: size,
      height: size,
      fill: filled ? "currentColor" : "none",
      stroke: "currentColor",
      strokeWidth: 1.5,
      strokeLinecap: "round",
      strokeLinejoin: "round",
      className: `q-icon ${className}`.trim(),
      style,
      role: title ? "img" : void 0,
      "aria-label": title || void 0,
      "aria-hidden": title ? void 0 : "true"
    },
    title ? React.createElement("title", null, title) : null,
    ...paths.map((d, i) => React.createElement("path", { key: i, d }))
  );
}

// deploy/instance/ui-kit/src/utils.js
import { useCallback, useEffect, useRef, useState } from "react";

// deploy/instance/ui-kit/src/generatedStyles.js
var QINGHENG_CSS = '/* \u9752\u8861\u8BBE\u8BA1\u7CFB\u7EDF\uFF08Qingheng DS\uFF09\u8BED\u4E49\u4EE4\u724C \u2014\u2014 \u552F\u4E00\u5141\u8BB8\u5B9A\u4E49\u8272\u503C\u7684\u6587\u4EF6 */\n:root,\n.q-root,\n[data-theme="light"] {\n  --q-gray-0: #FFFFFF;\n  --q-gray-25: #FAFBFB;\n  --q-gray-50: #F5F7F7;\n  --q-gray-100: #EEF1F1;\n  --q-gray-150: #E6EAEA;\n  --q-gray-200: #D9DFDE;\n  --q-gray-300: #C2CAC9;\n  --q-gray-400: #97A2A0;\n  --q-gray-500: #727D7B;\n  --q-gray-600: #566160;\n  --q-gray-700: #3D4746;\n  --q-gray-800: #262E2D;\n  --q-gray-900: #141A19;\n\n  --q-teal-50: #EDF6F4;\n  --q-teal-100: #D3EAE5;\n  --q-teal-300: #7FBFB2;\n  --q-teal-500: #14806E;\n  --q-teal-600: #006B5B;\n  --q-teal-700: #005A4C;\n  --q-teal-800: #00473C;\n\n  --q-red-50: #FDF3F2;\n  --q-red-600: #C8372D;\n  --q-amber-50: #FDF6EA;\n  --q-amber-600: #A8650A;\n\n  /* \u4E09\u5C42\u8868\u9762 */\n  --q-bg: var(--dsw-alias-bg-base, #FFFFFF);\n  --q-surface-1: var(--dsw-alias-bg-layer-1, #FAFBFB);\n  --q-surface-2: var(--dsw-alias-bg-layer-2, #F5F7F7);\n  --q-surface-3: var(--dsw-alias-bg-layer-3, #EEF1F1);\n  --q-overlay: #FFFFFF;\n  --q-scrim: rgba(20, 26, 25, 0.32);\n\n  /* \u6587\u5B57\u7070\u9636 */\n  --q-text-1: var(--dsw-alias-label-primary, #141A19);\n  --q-text-2: var(--dsw-alias-label-secondary, #566160);\n  --q-text-3: var(--dsw-alias-label-tertiary, #727D7B);\n  --q-text-disabled: #A9B2B0;\n  --q-text-on-brand: #FFFFFF;\n\n  /* \u7EBF\u6761 */\n  --q-line: var(--dsw-alias-border-l3, rgba(20, 26, 25, 0.08));\n  --q-line-strong: var(--dsw-alias-border-l2, rgba(20, 26, 25, 0.14));\n\n  /* \u54C1\u724C\u4E0E\u8BED\u4E49 */\n  --q-brand: #006B5B;\n  --q-brand-hover: #005A4C;\n  --q-brand-press: #00473C;\n  --q-brand-subtle: #EDF6F4;\n  --q-brand-text: #006B5B;\n  --q-focus: 0 0 0 3px rgba(0, 107, 91, 0.20);\n\n  --q-danger: #C8372D;\n  --q-danger-subtle: #FDF3F2;\n  --q-warning: #A8650A;\n  --q-warning-subtle: #FDF6EA;\n\n  /* \u72B6\u6001\u70B9 */\n  --q-dot-idle: #97A2A0;\n  --q-dot-active: #006B5B;\n  --q-dot-done: #566160;\n  --q-dot-warn: #C98A1A;\n  --q-dot-danger: #C8372D;\n\n  /* \u6D6E\u5C42\u9634\u5F71 */\n  --q-shadow-seg: 0 1px 2px rgba(20, 26, 25, 0.08);\n  --q-shadow-pop: 0 0 0 1px rgba(20, 26, 25, 0.06), 0 8px 24px rgba(20, 26, 25, 0.08);\n  --q-shadow-drawer: 0 0 0 1px rgba(20, 26, 25, 0.06), -16px 0 40px rgba(20, 26, 25, 0.10);\n  --q-shadow-modal: 0 0 0 1px rgba(20, 26, 25, 0.06), 0 24px 64px rgba(20, 26, 25, 0.16);\n\n  /* \u4F4E\u9971\u548C\u5934\u50CF 6 \u8272\u677F */\n  --q-av-bg-0: #E6F0EE; --q-av-fg-0: #0F5247;\n  --q-av-bg-1: #E8EDF2; --q-av-fg-1: #2C4863;\n  --q-av-bg-2: #F1ECE4; --q-av-fg-2: #634A26;\n  --q-av-bg-3: #EEEAF1; --q-av-fg-3: #4E3B63;\n  --q-av-bg-4: #ECEFE6; --q-av-fg-4: #3F5228;\n  --q-av-bg-5: #EEF0F0; --q-av-fg-5: #3D4746;\n\n  /* \u56FE\u8868\u8272\u677F */\n  --q-chart-1: #006B5B;\n  --q-chart-2: #4F7A8A;\n  --q-chart-3: #A88A52;\n  --q-chart-4: #7D6A8C;\n  --q-chart-5: #7F8C5A;\n  --q-chart-6: #9DB0AD;\n  --q-chart-grid: rgba(20, 26, 25, 0.06);\n\n  /* \u5B57\u4F53\u4E0E\u5B57\u9636 */\n  --q-font: "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;\n  --q-font-mono: "JetBrains Mono", "SF Mono", Consolas, "Liberation Mono", ui-monospace, monospace;\n\n  --q-fs-caption: 12px;\n  --q-fs-body-sm: 13px;\n  --q-fs-body: 14px;\n  --q-fs-title-sm: 15px;\n  --q-fs-title: 17px;\n  --q-fs-headline: 20px;\n  --q-fs-display: 28px;\n  --q-fs-read: 15px;\n  --q-fs-read-lg: 16px;\n\n  /* \u95F4\u8DDD\u4E0E\u5C3A\u5BF8 */\n  --q-space-1: 4px;\n  --q-space-2: 8px;\n  --q-space-3: 12px;\n  --q-space-4: 16px;\n  --q-space-5: 20px;\n  --q-space-6: 24px;\n  --q-space-8: 32px;\n  --q-space-10: 40px;\n  --q-space-12: 48px;\n  --q-space-16: 64px;\n\n  --q-drawer-s: 480px;\n  --q-drawer-m: 720px;\n  --q-drawer-l: 960px;\n\n  --q-radius-xs: 4px;\n  --q-radius-sm: 6px;\n  --q-radius-md: 8px;\n  --q-radius-lg: 12px;\n\n  --q-ease: cubic-bezier(0.2, 0, 0, 1);\n  --q-dur-1: 120ms;\n  --q-dur-2: 180ms;\n  --q-dur-3: 240ms;\n  color-scheme: light;\n}\n\n[data-theme="dark"] {\n  --q-bg: #111515;\n  --q-surface-1: #161B1B;\n  --q-surface-2: #1C2221;\n  --q-surface-3: #232A29;\n  --q-overlay: #1A1F1F;\n  --q-scrim: rgba(0, 0, 0, 0.56);\n\n  --q-text-1: #E7EBEA;\n  --q-text-2: #A6AFAD;\n  --q-text-3: #7D8785;\n  --q-text-disabled: #566060;\n  --q-text-on-brand: #06201B;\n\n  --q-line: rgba(255, 255, 255, 0.08);\n  --q-line-strong: rgba(255, 255, 255, 0.15);\n\n  --q-brand: #3FB29E;\n  --q-brand-hover: #5CC2B0;\n  --q-brand-press: #2E9886;\n  --q-brand-subtle: rgba(63, 178, 158, 0.14);\n  --q-brand-text: #6CCAB8;\n  --q-focus: 0 0 0 3px rgba(63, 178, 158, 0.32);\n\n  --q-danger: #F0796F;\n  --q-danger-subtle: rgba(240, 121, 111, 0.14);\n  --q-warning: #E2A54A;\n  --q-warning-subtle: rgba(226, 165, 74, 0.14);\n\n  --q-dot-idle: #6B7573;\n  --q-dot-active: #3FB29E;\n  --q-dot-done: #A6AFAD;\n  --q-dot-warn: #E2A54A;\n  --q-dot-danger: #F0796F;\n\n  --q-shadow-seg: 0 1px 2px rgba(0, 0, 0, 0.36);\n  --q-shadow-pop: 0 0 0 1px rgba(255, 255, 255, 0.08), 0 8px 24px rgba(0, 0, 0, 0.44);\n  --q-shadow-drawer: 0 0 0 1px rgba(255, 255, 255, 0.08), -16px 0 40px rgba(0, 0, 0, 0.48);\n  --q-shadow-modal: 0 0 0 1px rgba(255, 255, 255, 0.08), 0 24px 64px rgba(0, 0, 0, 0.56);\n\n  --q-av-bg-0: rgba(63, 178, 158, 0.18); --q-av-fg-0: #7AD6C5;\n  --q-av-bg-1: rgba(111, 155, 171, 0.20); --q-av-fg-1: #B4D2DE;\n  --q-av-bg-2: rgba(201, 168, 104, 0.18); --q-av-fg-2: #E2C995;\n  --q-av-bg-3: rgba(156, 136, 174, 0.20); --q-av-fg-3: #D0C2DE;\n  --q-av-bg-4: rgba(157, 170, 116, 0.18); --q-av-fg-4: #C7D4A3;\n  --q-av-bg-5: rgba(166, 175, 173, 0.16); --q-av-fg-5: #CFD6D5;\n\n  --q-chart-1: #4CC3AE;\n  --q-chart-2: #6F9BAB;\n  --q-chart-3: #C9A868;\n  --q-chart-4: #9C88AE;\n  --q-chart-5: #9DAA74;\n  --q-chart-6: #5C7470;\n  --q-chart-grid: rgba(255, 255, 255, 0.07);\n  color-scheme: dark;\n}\n\n/* \u9A7E\u9A76\u8231\u5927\u5C4F\u7EAF\u6DF1\u5E95\u4EE4\u724C \u2014\u2014 \u96F6\u6E10\u53D8\u3001\u96F6\u53D1\u5149\u3001\u96F6\u6BDB\u73BB\u7483 */\n[data-theme="command"] {\n  --q-bg: #0D1214;\n  --q-surface-1: #121A1D;\n  --q-surface-2: #172125;\n  --q-surface-3: #1E2A2F;\n  --q-overlay: #141D20;\n  --q-scrim: rgba(0, 0, 0, 0.62);\n\n  --q-text-1: #EAF2F3;\n  --q-text-2: #9FB2B6;\n  --q-text-3: #728A8F;\n  --q-text-disabled: #4D6266;\n  --q-text-on-brand: #051C18;\n\n  --q-line: rgba(255, 255, 255, 0.07);\n  --q-line-strong: rgba(255, 255, 255, 0.14);\n\n  --q-brand: #4CC3AE;\n  --q-brand-hover: #64CEBB;\n  --q-brand-press: #36A894;\n  --q-brand-subtle: rgba(76, 195, 174, 0.14);\n  --q-brand-text: #7AD6C5;\n  --q-focus: 0 0 0 3px rgba(76, 195, 174, 0.32);\n\n  --q-danger: #FF8A80;\n  --q-danger-subtle: rgba(255, 138, 128, 0.14);\n  --q-warning: #F0B45A;\n  --q-warning-subtle: rgba(240, 180, 90, 0.14);\n\n  --q-dot-idle: #677D82;\n  --q-dot-active: #4CC3AE;\n  --q-dot-done: #9FB2B6;\n  --q-dot-warn: #F0B45A;\n  --q-dot-danger: #FF8A80;\n\n  --q-chart-1: #4CC3AE;\n  --q-chart-2: #6F9BAB;\n  --q-chart-3: #C9A868;\n  --q-chart-4: #9C88AE;\n  --q-chart-5: #9DAA74;\n  --q-chart-6: #5C7470;\n  --q-chart-grid: rgba(255, 255, 255, 0.07);\n  color-scheme: dark;\n}\n\n/* \u9752\u8861\u8BBE\u8BA1\u7CFB\u7EDF\u6392\u7248\u57FA\u7EBF\u4E0E\u53CC\u6001\u5E03\u5C40\u9AA8\u67B6 */\n.q-root,\n.q-portal-root {\n  font-family: var(--q-font);\n  font-size: var(--q-fs-body);\n  line-height: 22px;\n  color: var(--q-text-1);\n  font-feature-settings: "tnum" 1;\n  -webkit-font-smoothing: antialiased;\n  box-sizing: border-box;\n}\n\n.q-root *,\n.q-root *::before,\n.q-root *::after,\n.q-portal-root *,\n.q-portal-root *::before,\n.q-portal-root *::after {\n  box-sizing: border-box;\n}\n\n.q-root {\n  width: 100%;\n  min-height: 100%;\n  background: var(--q-bg);\n}\n\n.q-page {\n  width: 100%;\n  max-width: 1440px;\n  margin: 0 auto;\n  padding: var(--q-space-6) var(--q-space-8) var(--q-space-10);\n}\n\n@media (max-width: 1024px) {\n  .q-page {\n    padding: var(--q-space-5) var(--q-space-5) var(--q-space-8);\n  }\n}\n\n/* \u9605\u8BFB\u4E0E\u521B\u4F5C\u6001\u7248\u5FC3\uFF08\u7EA6 40 \u6C49\u5B57/\u884C\uFF09 */\n.q-canvas-read {\n  width: 100%;\n  max-width: 720px;\n  margin: 0 auto;\n}\n\n.q-canvas-read--wide {\n  width: 100%;\n  max-width: 760px;\n  margin: 0 auto;\n}\n\n.q-prose {\n  font-size: var(--q-fs-read);\n  line-height: 26px;\n  color: var(--q-text-1);\n  text-wrap: pretty;\n  word-break: break-word;\n  white-space: pre-wrap;\n}\n\n.q-prose--lg {\n  font-size: var(--q-fs-read-lg);\n  line-height: 28px;\n}\n\n.q-prose p + p {\n  margin-top: var(--q-space-3);\n}\n\n.q-page-head {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-4);\n  margin-bottom: var(--q-space-5);\n  flex-wrap: wrap;\n}\n\n.q-page-title {\n  margin: 0;\n  font-size: var(--q-fs-headline);\n  line-height: 28px;\n  font-weight: 600;\n  color: var(--q-text-1);\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-2);\n}\n\n.q-page-meta {\n  margin-top: 2px;\n  font-size: var(--q-fs-caption);\n  line-height: 18px;\n  color: var(--q-text-3);\n}\n\n.q-section {\n  margin-top: var(--q-space-8);\n}\n\n.q-section:first-child {\n  margin-top: 0;\n}\n\n.q-section-head {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  margin-bottom: var(--q-space-3);\n  flex-wrap: wrap;\n}\n\n.q-section-title {\n  margin: 0;\n  font-size: var(--q-fs-title-sm);\n  line-height: 22px;\n  font-weight: 600;\n  color: var(--q-text-1);\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-2);\n}\n\n/* \u65E0\u6846\u8868\u9762\u9762\u677F \u2014\u2014 \u4EC5\u9760\u5E95\u8272\u660E\u5EA6\u5DEE\u5206\u533A\uFF0C\u4E0D\u753B\u8FB9\u6846 */\n.q-panel {\n  background: var(--q-surface-1);\n  border-radius: var(--q-radius-lg);\n  padding: var(--q-space-6);\n}\n\n.q-panel--compact {\n  padding: var(--q-space-4) var(--q-space-5);\n}\n\n.q-panel--highlight {\n  background: var(--q-brand-subtle);\n  border-radius: var(--q-radius-lg);\n  padding: var(--q-space-5);\n}\n\n.q-toolbar {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  margin-bottom: var(--q-space-4);\n  flex-wrap: wrap;\n}\n\n.q-toolbar__group {\n  display: flex;\n  align-items: center;\n  gap: var(--q-space-2);\n  flex-wrap: wrap;\n}\n\n.q-code {\n  font-family: var(--q-font-mono);\n  font-size: var(--q-fs-caption);\n  line-height: 18px;\n  color: var(--q-text-3);\n  font-weight: 400;\n  white-space: nowrap;\n}\n\n.q-sep {\n  color: var(--q-text-3);\n  margin: 0 var(--q-space-1);\n  user-select: none;\n}\n\n.q-nowrap {\n  white-space: nowrap;\n}\n\n.q-muted {\n  color: var(--q-text-2);\n}\n\n.q-subtle {\n  color: var(--q-text-3);\n  font-size: var(--q-fs-caption);\n  line-height: 18px;\n}\n\n@media (prefers-reduced-motion: reduce) {\n  .q-root *,\n  .q-portal-root * {\n    transition-duration: 0ms !important;\n    animation: none !important;\n  }\n}\n\n/* \u9752\u8861\u8BBE\u8BA1\u7CFB\u7EDF\u6838\u5FC3\u7EC4\u4EF6\u6837\u5F0F\uFF08q-* \u547D\u540D\u7A7A\u95F4\uFF0C100% \u4EE4\u724C\u9A71\u52A8\uFF09 */\n\n/* 1. Button & IconButton */\n.q-btn {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  gap: 6px;\n  font: 500 var(--q-fs-body)/22px var(--q-font);\n  border: 0;\n  border-radius: var(--q-radius-md);\n  cursor: pointer;\n  white-space: nowrap;\n  text-decoration: none;\n  flex-shrink: 0;\n  transition: background var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);\n}\n.q-btn--sm { height: 28px; padding: 0 10px; font-size: var(--q-fs-body-sm); line-height: 20px; border-radius: var(--q-radius-sm); }\n.q-btn--md { height: 32px; padding: 0 12px; }\n.q-btn--lg { height: 36px; padding: 0 16px; }\n\n.q-btn--primary { background: var(--q-brand); color: var(--q-text-on-brand); }\n.q-btn--primary:hover { background: var(--q-brand-hover); }\n.q-btn--primary:active { background: var(--q-brand-press); }\n\n.q-btn--secondary { background: var(--q-surface-2); color: var(--q-text-1); }\n.q-btn--secondary:hover { background: var(--q-surface-3); }\n\n.q-btn--ghost { background: transparent; color: var(--q-text-2); }\n.q-btn--ghost:hover { background: var(--q-surface-2); color: var(--q-text-1); }\n\n.q-btn--danger { background: transparent; color: var(--q-danger); }\n.q-btn--danger:hover { background: var(--q-danger-subtle); }\n\n.q-btn--danger-solid { background: var(--q-danger); color: var(--q-gray-0); }\n.q-btn--danger-solid:hover { opacity: 0.92; }\n\n.q-btn:focus-visible,\n.q-icon-btn:focus-visible {\n  outline: none;\n  box-shadow: var(--q-focus);\n}\n\n.q-btn[disabled],\n.q-btn[aria-busy="true"],\n.q-icon-btn[disabled] {\n  opacity: 0.48;\n  pointer-events: none;\n}\n\n.q-icon {\n  display: inline-block;\n  vertical-align: middle;\n  flex-shrink: 0;\n}\n\n.q-spin {\n  width: 14px;\n  height: 14px;\n  border: 1.75px solid currentColor;\n  border-right-color: transparent;\n  border-radius: 999px;\n  animation: q-spin 0.65s linear infinite;\n  flex-shrink: 0;\n}\n\n@keyframes q-spin {\n  to { transform: rotate(360deg); }\n}\n\n.q-icon-btn {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  width: 32px;\n  height: 32px;\n  padding: 0;\n  border: 0;\n  border-radius: var(--q-radius-md);\n  background: transparent;\n  color: var(--q-text-3);\n  cursor: pointer;\n  flex-shrink: 0;\n  transition: background var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);\n}\n.q-icon-btn--sm { width: 28px; height: 28px; border-radius: var(--q-radius-sm); }\n.q-icon-btn:hover { background: var(--q-surface-2); color: var(--q-text-1); }\n\n/* 2. Input / Search / Textarea / Field */\n.q-input {\n  height: 32px;\n  width: 100%;\n  padding: 0 12px;\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  background: var(--q-bg);\n  border: 1px solid var(--q-line-strong);\n  border-radius: var(--q-radius-md);\n  transition: border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease), width var(--q-dur-2) var(--q-ease);\n}\n.q-input--sm { height: 28px; padding: 0 10px; font-size: var(--q-fs-body-sm); border-radius: var(--q-radius-sm); }\n.q-input::placeholder,\n.q-textarea::placeholder { color: var(--q-text-3); }\n.q-input:hover,\n.q-textarea:hover { border-color: color-mix(in srgb, var(--q-text-1) 24%, transparent); }\n.q-input:focus,\n.q-textarea:focus { outline: none; border-color: var(--q-brand); box-shadow: var(--q-focus); }\n.q-input[aria-invalid="true"],\n.q-textarea[aria-invalid="true"] { border-color: var(--q-danger); }\n.q-input[readonly],\n.q-input[disabled],\n.q-textarea[readonly],\n.q-textarea[disabled] {\n  background: var(--q-surface-1);\n  color: var(--q-text-2);\n}\n\n.q-search-wrap {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  width: 240px;\n  max-width: 100%;\n  transition: width var(--q-dur-2) var(--q-ease);\n}\n.q-search-wrap:focus-within { width: 300px; }\n.q-search-wrap__icon {\n  position: absolute;\n  left: 10px;\n  color: var(--q-text-3);\n  pointer-events: none;\n}\n.q-search-wrap .q-input { padding-left: 32px; padding-right: 28px; }\n.q-search-wrap__clear {\n  position: absolute;\n  right: 4px;\n  width: 22px;\n  height: 22px;\n  border: 0;\n  border-radius: var(--q-radius-xs);\n  background: transparent;\n  color: var(--q-text-3);\n  cursor: pointer;\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n}\n.q-search-wrap__clear:hover { color: var(--q-text-1); background: var(--q-surface-2); }\n\n.q-textarea {\n  width: 100%;\n  min-height: 88px;\n  padding: 8px 12px;\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  background: var(--q-bg);\n  border: 1px solid var(--q-line-strong);\n  border-radius: var(--q-radius-md);\n  resize: vertical;\n  transition: border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);\n}\n.q-textarea--read {\n  font-size: var(--q-fs-read);\n  line-height: 26px;\n  padding: 12px 16px;\n  min-height: 160px;\n}\n.q-textarea--doc {\n  font-size: var(--q-fs-read-lg);\n  line-height: 28px;\n  padding: 16px 20px;\n  min-height: 360px;\n}\n\n.q-field { display: grid; gap: 6px; margin-bottom: var(--q-space-5); }\n.q-field:last-child { margin-bottom: 0; }\n.q-field__label {\n  font: 500 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n}\n.q-field__hint { font: 400 var(--q-fs-caption)/18px var(--q-font); color: var(--q-text-3); }\n.q-field__error { font: 400 var(--q-fs-caption)/18px var(--q-font); color: var(--q-danger); }\n\n/* 3. Popover / Combobox / DropdownMenu */\n.q-combo { position: relative; display: inline-block; width: 100%; min-width: 140px; }\n.q-combo--inline { width: auto; min-width: 148px; }\n.q-combo__trigger {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: 8px;\n  text-align: left;\n  cursor: pointer;\n}\n.q-combo__value {\n  overflow: hidden;\n  text-overflow: ellipsis;\n  white-space: nowrap;\n  flex: 1;\n  min-width: 0;\n}\n.q-combo__placeholder { color: var(--q-text-3); }\n.q-combo__meta { color: var(--q-text-3); font-size: var(--q-fs-caption); }\n\n.q-pop {\n  background: var(--q-overlay);\n  color: var(--q-text-1);\n  border-radius: var(--q-radius-md);\n  box-shadow: var(--q-shadow-pop);\n  padding: 4px;\n  max-height: 320px;\n  overflow-y: auto;\n  z-index: 1200;\n}\n.q-combo__search-box { padding: 4px 4px 6px; position: sticky; top: 0; background: var(--q-overlay); z-index: 1; }\n.q-combo__group {\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  padding: 8px 8px 4px;\n}\n.q-combo__option {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: 12px;\n  min-height: 32px;\n  padding: 4px 8px;\n  border-radius: var(--q-radius-sm);\n  font-size: var(--q-fs-body);\n  line-height: 20px;\n  color: var(--q-text-1);\n  cursor: pointer;\n  border: 0;\n  width: 100%;\n  background: transparent;\n  text-align: left;\n}\n.q-combo__option:hover,\n.q-combo__option[data-active="true"] { background: var(--q-surface-2); }\n.q-combo__option[aria-selected="true"] { color: var(--q-brand-text); font-weight: 500; background: var(--q-brand-subtle); }\n.q-combo__option-sub { font-size: var(--q-fs-caption); color: var(--q-text-3); white-space: nowrap; }\n\n.q-menu-item {\n  display: flex;\n  align-items: center;\n  gap: 8px;\n  width: 100%;\n  height: 32px;\n  padding: 0 10px;\n  border: 0;\n  border-radius: var(--q-radius-sm);\n  background: transparent;\n  color: var(--q-text-1);\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  cursor: pointer;\n  text-align: left;\n  white-space: nowrap;\n}\n.q-menu-item:hover { background: var(--q-surface-2); }\n.q-menu-item[data-tone="danger"] { color: var(--q-danger); }\n.q-menu-item[data-tone="danger"]:hover { background: var(--q-danger-subtle); }\n.q-menu-sep { height: 1px; background: var(--q-line); margin: 4px 0; }\n\n/* 4. Tabs & Segmented */\n.q-tabs {\n  display: flex;\n  align-items: center;\n  gap: var(--q-space-6);\n  border-bottom: 1px solid var(--q-line);\n  margin-bottom: var(--q-space-5);\n  overflow-x: auto;\n}\n.q-tabs--sm { gap: var(--q-space-4); margin-bottom: var(--q-space-3); }\n.q-tab {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  padding: 10px 0;\n  border: 0;\n  background: transparent;\n  font: 500 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-2);\n  cursor: pointer;\n  white-space: nowrap;\n  transition: color var(--q-dur-1) var(--q-ease);\n}\n.q-tabs--sm .q-tab { font-size: var(--q-fs-body-sm); padding: 8px 0; }\n.q-tab:hover { color: var(--q-text-1); }\n.q-tab[aria-selected="true"] { color: var(--q-text-1); font-weight: 600; }\n.q-tab[aria-selected="true"]::after {\n  content: "";\n  position: absolute;\n  left: 0;\n  right: 0;\n  bottom: -1px;\n  height: 2px;\n  background: var(--q-brand);\n  border-radius: 2px;\n}\n\n.q-seg {\n  display: inline-flex;\n  align-items: center;\n  gap: 2px;\n  padding: 2px;\n  background: var(--q-surface-2);\n  border-radius: var(--q-radius-md);\n}\n.q-seg__item {\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  height: 28px;\n  padding: 0 12px;\n  border: 0;\n  border-radius: var(--q-radius-sm);\n  background: transparent;\n  color: var(--q-text-2);\n  font: 500 var(--q-fs-body-sm)/20px var(--q-font);\n  cursor: pointer;\n  white-space: nowrap;\n  transition: background var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);\n}\n.q-seg__item:hover { color: var(--q-text-1); }\n.q-seg__item[aria-pressed="true"],\n.q-seg__item[aria-selected="true"] {\n  background: var(--q-bg);\n  color: var(--q-text-1);\n  box-shadow: var(--q-shadow-seg);\n}\n\n/* 5. StatusDot / Tag / CountBadge */\n.q-status {\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  white-space: nowrap;\n}\n.q-status__dot {\n  width: 6px;\n  height: 6px;\n  border-radius: 999px;\n  background: var(--q-dot-idle);\n  flex-shrink: 0;\n}\n.q-status[data-tone="active"] { color: var(--q-text-1); }\n.q-status[data-tone="active"] .q-status__dot { background: var(--q-dot-active); }\n.q-status[data-tone="done"] { color: var(--q-text-2); }\n.q-status[data-tone="done"] .q-status__dot { background: var(--q-dot-done); }\n.q-status[data-tone="warn"] { color: var(--q-warning); }\n.q-status[data-tone="warn"] .q-status__dot { background: var(--q-dot-warn); }\n.q-status[data-tone="danger"] { color: var(--q-danger); font-weight: 500; }\n.q-status[data-tone="danger"] .q-status__dot { background: var(--q-dot-danger); }\n\n.q-tag {\n  display: inline-flex;\n  align-items: center;\n  gap: 4px;\n  height: 22px;\n  padding: 0 8px;\n  border-radius: var(--q-radius-xs);\n  background: var(--q-surface-2);\n  color: var(--q-text-2);\n  font: 400 var(--q-fs-caption)/22px var(--q-font);\n  white-space: nowrap;\n}\n.q-tag__rm {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  width: 16px;\n  height: 16px;\n  padding: 0;\n  margin-right: -4px;\n  border: 0;\n  border-radius: var(--q-radius-xs);\n  background: transparent;\n  color: var(--q-text-3);\n  cursor: pointer;\n}\n.q-tag__rm:hover { color: var(--q-text-1); background: var(--q-surface-3); }\n\n.q-count {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  min-width: 18px;\n  height: 18px;\n  padding: 0 5px;\n  border-radius: 999px;\n  background: var(--q-surface-3);\n  color: var(--q-text-2);\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  font-variant-numeric: tabular-nums;\n}\n.q-count[data-tone="danger"] { background: var(--q-danger); color: var(--q-gray-0); }\n.q-count[data-tone="brand"] { background: var(--q-brand-subtle); color: var(--q-brand-text); }\n\n/* 6. DataTable\uFF08\u65E0\u5916\u6846\uFF0C\u56FA\u5B9A\u53F3\u4FA7\u64CD\u4F5C\u5217 + \u54CD\u5E94\u5F0F\u5217\u4F18\u5148\u7EA7\uFF09 */\n.q-table-wrap {\n  width: 100%;\n  overflow-x: auto;\n  scrollbar-gutter: stable;\n}\n.q-table {\n  width: 100%;\n  border-collapse: separate;\n  border-spacing: 0;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-1);\n}\n.q-table th {\n  position: sticky;\n  top: 0;\n  z-index: 2;\n  background: var(--q-bg);\n  height: 36px;\n  padding: 0 12px;\n  text-align: left;\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  border-bottom: 1px solid var(--q-line);\n  white-space: nowrap;\n}\n.q-table td {\n  padding: 12px;\n  border-bottom: 1px solid var(--q-line);\n  vertical-align: top;\n}\n.q-table--compact td { padding: 8px 12px; }\n.q-row { transition: background var(--q-dur-1) var(--q-ease); }\n.q-row--clickable { cursor: pointer; }\n.q-row:hover td { background: var(--q-surface-1); }\n.q-row[aria-selected="true"] td { background: var(--q-brand-subtle); }\n\n.q-cell-title {\n  font: 500 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  display: -webkit-box;\n  -webkit-line-clamp: 2;\n  -webkit-box-orient: vertical;\n  overflow: hidden;\n}\n.q-cell-meta {\n  margin-top: 2px;\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  display: flex;\n  align-items: center;\n  gap: 6px;\n  flex-wrap: wrap;\n}\n.q-col-main { min-width: 280px; }\n.q-col-person { min-width: 76px; white-space: nowrap; }\n.q-col-status { min-width: 160px; white-space: nowrap; }\n.q-col-actions {\n  position: sticky;\n  right: 0;\n  width: 1%;\n  white-space: nowrap;\n  background: var(--q-bg);\n  text-align: right;\n  vertical-align: middle !important;\n}\n.q-row:hover .q-col-actions { background: var(--q-surface-1); }\n.q-col-actions--hover .q-btn,\n.q-col-actions--hover .q-icon-btn { opacity: 0; transition: opacity var(--q-dur-1) var(--q-ease); }\n.q-row:hover .q-col-actions--hover .q-btn,\n.q-row:hover .q-col-actions--hover .q-icon-btn,\n.q-row:focus-within .q-col-actions--hover .q-btn,\n.q-row:focus-within .q-col-actions--hover .q-icon-btn,\n.q-col-actions[data-always="true"] .q-btn { opacity: 1; }\n@media (hover: none) {\n  .q-col-actions--hover .q-btn,\n  .q-col-actions--hover .q-icon-btn { opacity: 1; }\n}\n@media (max-width: 1100px) {\n  .q-table [data-pri="3"] { display: none; }\n}\n@media (max-width: 900px) {\n  .q-table [data-pri="2"] { display: none; }\n}\n\n/* \u884C\u5185\u8BA1\u6570\u7B5B\u9009\u5668\uFF08\u53F0\u8D26\u5DE5\u5177\u680F\uFF09 */\n.q-count-filters {\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-3);\n  flex-wrap: wrap;\n}\n.q-count-filter {\n  display: inline-flex;\n  align-items: center;\n  gap: 4px;\n  padding: 4px 2px;\n  border: 0;\n  background: transparent;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  cursor: pointer;\n  border-bottom: 2px solid transparent;\n}\n.q-count-filter b { font-weight: 600; color: var(--q-text-1); font-variant-numeric: tabular-nums; }\n.q-count-filter[data-tone="danger"] b { color: var(--q-danger); }\n.q-count-filter[data-tone="warn"] b { color: var(--q-warning); }\n.q-count-filter[aria-pressed="true"] {\n  color: var(--q-brand-text);\n  border-bottom-color: var(--q-brand);\n}\n\n/* 7. Drawer & Modal */\n.q-scrim {\n  position: fixed;\n  inset: 0;\n  background: var(--q-scrim);\n  z-index: 1000;\n  animation: q-fade var(--q-dur-2) var(--q-ease);\n}\n.q-drawer {\n  position: fixed;\n  top: 8px;\n  right: 8px;\n  bottom: 8px;\n  width: var(--q-drawer-m);\n  max-width: calc(100vw - 24px);\n  background: var(--q-overlay);\n  color: var(--q-text-1);\n  border-radius: var(--q-radius-lg);\n  box-shadow: var(--q-shadow-drawer);\n  display: flex;\n  flex-direction: column;\n  z-index: 1001;\n  animation: q-slide-in var(--q-dur-3) var(--q-ease);\n}\n.q-drawer--s { width: var(--q-drawer-s); }\n.q-drawer--m { width: var(--q-drawer-m); }\n.q-drawer--l { width: var(--q-drawer-l); }\n\n.q-drawer__head {\n  position: relative;\n  padding: 20px 24px 16px;\n  border-bottom: 1px solid var(--q-line);\n}\n.q-drawer__eyebrow {\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  margin-bottom: 4px;\n  display: flex;\n  align-items: center;\n  gap: 6px;\n}\n.q-drawer__title {\n  margin: 0;\n  font: 600 var(--q-fs-title)/24px var(--q-font);\n  color: var(--q-text-1);\n  padding-right: 72px;\n}\n.q-drawer__hold {\n  margin-top: 8px;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  display: flex;\n  align-items: center;\n  gap: 8px;\n  flex-wrap: wrap;\n}\n.q-drawer__hold b { font-weight: 500; color: var(--q-text-1); }\n.q-drawer__tools {\n  position: absolute;\n  top: 16px;\n  right: 16px;\n  display: flex;\n  align-items: center;\n  gap: 4px;\n}\n.q-drawer__body {\n  flex: 1;\n  overflow-y: auto;\n  padding: 24px;\n}\n.q-drawer__foot {\n  display: flex;\n  align-items: center;\n  justify-content: flex-end;\n  gap: 8px;\n  padding: 12px 24px;\n  border-top: 1px solid var(--q-line);\n  background: var(--q-overlay);\n  border-bottom-left-radius: var(--q-radius-lg);\n  border-bottom-right-radius: var(--q-radius-lg);\n}\n\n.q-modal-wrap {\n  position: fixed;\n  inset: 0;\n  display: flex;\n  align-items: center;\n  justify-content: center;\n  padding: 24px;\n  z-index: 1100;\n}\n.q-modal {\n  position: relative;\n  width: 400px;\n  max-width: calc(100vw - 32px);\n  max-height: calc(100vh - 48px);\n  background: var(--q-overlay);\n  color: var(--q-text-1);\n  border-radius: var(--q-radius-lg);\n  box-shadow: var(--q-shadow-modal);\n  display: flex;\n  flex-direction: column;\n  z-index: 1101;\n  animation: q-zoom-in var(--q-dur-2) var(--q-ease);\n}\n.q-modal--m { width: 560px; }\n.q-modal--l { width: 720px; }\n.q-modal__head {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: 12px;\n  padding: 20px 24px 12px;\n}\n.q-modal__title { margin: 0; font: 600 var(--q-fs-title)/24px var(--q-font); color: var(--q-text-1); }\n.q-modal__body { padding: 4px 24px 20px; overflow-y: auto; font: 400 var(--q-fs-read)/26px var(--q-font); color: var(--q-text-2); white-space: pre-wrap; }\n.q-modal__foot { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 24px 20px; }\n\n@keyframes q-fade { from { opacity: 0; } to { opacity: 1; } }\n@keyframes q-slide-in { from { transform: translateX(20px); opacity: 0; } to { transform: none; opacity: 1; } }\n@keyframes q-zoom-in { from { transform: scale(0.97); opacity: 0; } to { transform: none; opacity: 1; } }\n\n/* 8. AttentionStrip / InlineNotice / Toast */\n.q-strip {\n  display: flex;\n  align-items: center;\n  gap: 8px;\n  width: 100%;\n  min-height: 40px;\n  padding: 8px 16px;\n  margin-bottom: var(--q-space-4);\n  border: 0;\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  color: var(--q-text-2);\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  cursor: pointer;\n  text-align: left;\n  transition: background var(--q-dur-1) var(--q-ease);\n}\n.q-strip:hover { background: var(--q-surface-2); }\n.q-strip__go {\n  margin-left: auto;\n  color: var(--q-text-3);\n  display: inline-flex;\n  align-items: center;\n  gap: 2px;\n}\n\n.q-notice {\n  display: grid;\n  grid-template-columns: 16px 1fr auto;\n  align-items: start;\n  gap: 12px;\n  padding: 12px 16px;\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  color: var(--q-text-1);\n  margin-bottom: var(--q-space-4);\n}\n.q-notice__icon { margin-top: 3px; color: var(--q-text-2); }\n.q-notice[data-tone="danger"] { background: var(--q-danger-subtle); }\n.q-notice[data-tone="danger"] .q-notice__icon,\n.q-notice[data-tone="danger"] .q-notice__title { color: var(--q-danger); }\n.q-notice[data-tone="warn"] { background: var(--q-warning-subtle); }\n.q-notice[data-tone="warn"] .q-notice__icon,\n.q-notice[data-tone="warn"] .q-notice__title { color: var(--q-warning); }\n.q-notice[data-tone="brand"] { background: var(--q-brand-subtle); }\n.q-notice[data-tone="brand"] .q-notice__icon,\n.q-notice[data-tone="brand"] .q-notice__title { color: var(--q-brand-text); }\n.q-notice__title { font: 500 var(--q-fs-body)/22px var(--q-font); color: var(--q-text-1); }\n.q-notice__body { margin-top: 4px; font: 400 var(--q-fs-read)/26px var(--q-font); color: var(--q-text-1); white-space: pre-wrap; }\n\n.q-toast-stack {\n  position: fixed;\n  bottom: 24px;\n  left: 50%;\n  transform: translateX(-50%);\n  display: flex;\n  flex-direction: column;\n  gap: 8px;\n  z-index: 1300;\n  pointer-events: none;\n}\n.q-toast {\n  pointer-events: auto;\n  min-width: 240px;\n  max-width: 480px;\n  padding: 10px 16px;\n  border-radius: var(--q-radius-md);\n  background: var(--q-text-1);\n  color: var(--q-bg);\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  box-shadow: var(--q-shadow-pop);\n  display: flex;\n  align-items: center;\n  gap: 8px;\n}\n.q-toast[data-tone="danger"] { background: var(--q-danger); color: var(--q-gray-0); }\n\n/* 9. MetricStrip\uFF08\u53D6\u4EE3\u4E03\u5F69\u9876\u7EBF KPI \u5361\uFF09 */\n.q-metrics {\n  display: grid;\n  grid-template-columns: repeat(auto-fit, minmax(136px, 1fr));\n  gap: 12px 0;\n  padding: 4px 0 var(--q-space-5);\n}\n.q-metric {\n  display: flex;\n  flex-direction: column;\n  align-items: flex-start;\n  gap: 4px;\n  padding: 6px 24px;\n  border: 0;\n  border-left: 1px solid var(--q-line);\n  background: transparent;\n  cursor: pointer;\n  text-align: left;\n  font: inherit;\n  border-radius: 0;\n}\n.q-metric--static { cursor: default; }\n.q-metric:first-child { border-left: 0; padding-left: 0; }\n.q-metric__label { font: 400 var(--q-fs-body-sm)/20px var(--q-font); color: var(--q-text-2); }\n.q-metric__value {\n  font: 600 var(--q-fs-display)/36px var(--q-font);\n  color: var(--q-text-1);\n  font-variant-numeric: tabular-nums;\n}\n[data-theme="command"] .q-metric__value { font-size: 40px; line-height: 48px; }\n.q-metric[data-zero="true"] .q-metric__value { color: var(--q-text-3); }\n.q-metric[data-tone="danger"]:not([data-zero="true"]) .q-metric__value { color: var(--q-danger); }\n.q-metric[data-tone="warn"]:not([data-zero="true"]) .q-metric__value { color: var(--q-warning); }\n.q-metric:not(.q-metric--static):hover .q-metric__label { color: var(--q-text-1); }\n.q-metric[aria-pressed="true"] .q-metric__label { color: var(--q-brand-text); font-weight: 500; }\n.q-metric[aria-pressed="true"] .q-metric__value {\n  text-decoration: underline 2px var(--q-brand);\n  text-underline-offset: 6px;\n}\n.q-metric__sub { font: 400 var(--q-fs-caption)/18px var(--q-font); color: var(--q-text-3); }\n\n/* 10. EmptyState & Skeleton */\n.q-empty {\n  display: grid;\n  justify-items: center;\n  gap: 8px;\n  padding: 56px 24px;\n  text-align: center;\n  color: var(--q-text-3);\n}\n.q-empty__title { font: 500 var(--q-fs-body)/22px var(--q-font); color: var(--q-text-1); }\n.q-empty__desc { font: 400 var(--q-fs-body-sm)/20px var(--q-font); color: var(--q-text-2); max-width: 420px; }\n.q-empty__actions { margin-top: 8px; display: flex; gap: 8px; }\n\n.q-skel {\n  background: linear-gradient(90deg, var(--q-surface-2) 0%, var(--q-surface-3) 40%, var(--q-surface-2) 80%);\n  background-size: 200% 100%;\n  animation: q-shimmer 1.4s linear infinite;\n  border-radius: var(--q-radius-xs);\n}\n@keyframes q-shimmer { to { background-position: -200% 0; } }\n\n/* 11. Timeline\uFF08\u6536\u6298\u6D41\u8F6C\u5386\u53F2\uFF0C\u5B8C\u6574\u663E\u793A\u610F\u89C1\u5168\u6587\uFF09 */\n.q-history { margin-top: var(--q-space-6); }\n.q-history__toggle {\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  padding: 4px 0;\n  border: 0;\n  background: transparent;\n  font: 500 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  cursor: pointer;\n}\n.q-history__toggle:hover { color: var(--q-text-1); }\n.q-tl { list-style: none; margin: 12px 0 0; padding: 0; }\n.q-tl__item {\n  position: relative;\n  display: grid;\n  grid-template-columns: 96px 1fr;\n  gap: 12px;\n  padding: 0 0 16px 16px;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n}\n.q-tl__item::before {\n  content: "";\n  position: absolute;\n  left: 0;\n  top: 7px;\n  width: 6px;\n  height: 6px;\n  border-radius: 999px;\n  background: var(--q-dot-done);\n}\n.q-tl__item::after {\n  content: "";\n  position: absolute;\n  left: 2.5px;\n  top: 17px;\n  bottom: 0;\n  width: 1px;\n  background: var(--q-line);\n}\n.q-tl__item:last-child::after { display: none; }\n.q-tl__item[data-tone="active"]::before { background: var(--q-dot-active); }\n.q-tl__item[data-tone="danger"]::before { background: var(--q-dot-danger); }\n.q-tl__item[data-tone="idle"]::before { background: var(--q-dot-idle); }\n.q-tl__time { color: var(--q-text-3); font-variant-numeric: tabular-nums; font-size: var(--q-fs-caption); }\n.q-tl__main b { font-weight: 500; color: var(--q-text-1); }\n.q-tl__comment {\n  grid-column: 2;\n  margin-top: 4px;\n  font: 400 var(--q-fs-read)/26px var(--q-font);\n  color: var(--q-text-1);\n  white-space: pre-wrap;\n}\n\n/* 12. Avatar / Switch / Dropzone\uFF08\u65E0\u865A\u7EBF\uFF09 / HelpTip / Diff */\n.q-avatar {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  width: 32px;\n  height: 32px;\n  border-radius: 999px;\n  font: 600 var(--q-fs-body)/1 var(--q-font);\n  flex-shrink: 0;\n  user-select: none;\n}\n.q-avatar--employee { width: 40px; height: 40px; border-radius: 10px; font-size: var(--q-fs-title-sm); }\n.q-avatar--sm { width: 24px; height: 24px; border-radius: 6px; font-size: var(--q-fs-caption); }\n.q-avatar[data-slot="0"] { background: var(--q-av-bg-0); color: var(--q-av-fg-0); }\n.q-avatar[data-slot="1"] { background: var(--q-av-bg-1); color: var(--q-av-fg-1); }\n.q-avatar[data-slot="2"] { background: var(--q-av-bg-2); color: var(--q-av-fg-2); }\n.q-avatar[data-slot="3"] { background: var(--q-av-bg-3); color: var(--q-av-fg-3); }\n.q-avatar[data-slot="4"] { background: var(--q-av-bg-4); color: var(--q-av-fg-4); }\n.q-avatar[data-slot="5"] { background: var(--q-av-bg-5); color: var(--q-av-fg-5); }\n\n.q-switch {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  width: 28px;\n  height: 16px;\n  padding: 2px;\n  border: 0;\n  border-radius: 999px;\n  background: var(--q-gray-300);\n  cursor: pointer;\n  flex-shrink: 0;\n  transition: background var(--q-dur-1) var(--q-ease);\n}\n.q-switch[aria-checked="true"] { background: var(--q-brand); }\n.q-switch__thumb {\n  width: 12px;\n  height: 12px;\n  border-radius: 999px;\n  background: var(--q-gray-0);\n  transition: transform var(--q-dur-1) var(--q-ease);\n}\n.q-switch[aria-checked="true"] .q-switch__thumb { transform: translateX(12px); }\n.q-switch[disabled] { opacity: 0.45; pointer-events: none; }\n\n.q-check {\n  display: inline-flex;\n  align-items: center;\n  gap: 8px;\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  cursor: pointer;\n}\n.q-check input[type="checkbox"],\n.q-check input[type="radio"] {\n  width: 16px;\n  height: 16px;\n  margin: 0;\n  accent-color: var(--q-brand);\n}\n\n/* \u96F6\u865A\u7EBF\u62D6\u62FD\u4E0A\u4F20\u533A */\n.q-dropzone {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  padding: var(--q-space-4) var(--q-space-5);\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  border: 1px solid transparent;\n  cursor: pointer;\n  transition: background var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);\n}\n.q-dropzone:hover,\n.q-dropzone[data-drag="true"] {\n  background: var(--q-surface-2);\n  border-color: var(--q-brand);\n}\n\n.q-helptip {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  color: var(--q-text-3);\n  cursor: help;\n}\n.q-helptip__pop {\n  position: absolute;\n  left: 50%;\n  bottom: calc(100% + 8px);\n  transform: translateX(-50%);\n  width: max-content;\n  max-width: 280px;\n  padding: 8px 12px;\n  border-radius: var(--q-radius-md);\n  background: var(--q-overlay);\n  color: var(--q-text-2);\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  box-shadow: var(--q-shadow-pop);\n  z-index: 1250;\n  pointer-events: none;\n  white-space: normal;\n}\n\n/* \u667A\u80FD\u6DA6\u8272 / \u667A\u80FD\u6C47\u7F16 \u524D\u540E\u5BF9\u6BD4\u9762\u677F */\n.q-diff {\n  display: grid;\n  grid-template-columns: 1fr 1fr;\n  gap: var(--q-space-4);\n  padding: var(--q-space-4);\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  margin: var(--q-space-3) 0;\n}\n@media (max-width: 760px) {\n  .q-diff { grid-template-columns: 1fr; }\n}\n.q-diff__col { display: flex; flex-direction: column; gap: 6px; min-width: 0; }\n.q-diff__head { font: 500 var(--q-fs-caption)/18px var(--q-font); color: var(--q-text-3); }\n.q-diff__box {\n  padding: 12px;\n  border-radius: var(--q-radius-sm);\n  background: var(--q-bg);\n  font: 400 var(--q-fs-read)/26px var(--q-font);\n  color: var(--q-text-1);\n  white-space: pre-wrap;\n  max-height: 280px;\n  overflow-y: auto;\n}\n.q-diff__box--new { background: var(--q-brand-subtle); }\n';

// deploy/instance/ui-kit/src/utils.js
var STYLE_EL_ID = "qingheng-ds-styles";
function ensureQinghengStyles() {
  if (typeof document === "undefined") return;
  let el = document.getElementById(STYLE_EL_ID);
  if (!el) {
    el = document.createElement("style");
    el.id = STYLE_EL_ID;
    el.textContent = QINGHENG_CSS;
    document.head.appendChild(el);
  }
}
function detectHostTheme() {
  if (typeof document === "undefined") return "light";
  const html = document.documentElement;
  const body = document.body;
  const attr = html.getAttribute("data-theme") || html.getAttribute("data-color-mode") || body?.getAttribute("data-theme") || "";
  if (attr.toLowerCase().includes("dark")) return "dark";
  if (attr.toLowerCase().includes("light")) return "light";
  if (html.classList.contains("dark") || body?.classList.contains("dark")) return "dark";
  if (html.classList.contains("light") || body?.classList.contains("light")) return "light";
  try {
    const cs = getComputedStyle(html).colorScheme || getComputedStyle(body || html).colorScheme || "";
    if (cs.includes("dark") && !cs.includes("light")) return "dark";
    const bg = getComputedStyle(body || html).backgroundColor || "";
    const m = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
    if (m) {
      const lum = 0.299 * Number(m[1]) + 0.587 * Number(m[2]) + 0.114 * Number(m[3]);
      if (lum > 0 && lum < 110) return "dark";
    }
  } catch {
  }
  return "light";
}
function useHostTheme() {
  const [theme, setTheme] = useState(() => detectHostTheme());
  useEffect(() => {
    if (typeof document === "undefined") return void 0;
    const sync = () => setTheme(detectHostTheme());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "style", "data-theme", "data-color-mode"] });
    if (document.body) {
      obs.observe(document.body, { attributes: true, attributeFilter: ["class", "style", "data-theme"] });
    }
    const mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    if (mq?.addEventListener) mq.addEventListener("change", sync);
    return () => {
      obs.disconnect();
      if (mq?.removeEventListener) mq.removeEventListener("change", sync);
    };
  }, []);
  return theme;
}
function getChartTokens(theme = "light") {
  const dark = theme === "dark" || theme === "command";
  return {
    dark,
    brand: dark ? "#4CC3AE" : "#006B5B",
    coop: dark ? "#5C7470" : "#9DB0AD",
    danger: dark ? "#FF8A80" : "#C8372D",
    warning: dark ? "#F0B45A" : "#A8650A",
    text1: dark ? "#EAF2F3" : "#141A19",
    text2: dark ? "#9FB2B6" : "#566160",
    text3: dark ? "#728A8F" : "#727D7B",
    grid: dark ? "rgba(255,255,255,0.07)" : "rgba(20,26,25,0.06)",
    bg: theme === "command" ? "#121A1D" : dark ? "#161B1B" : "#FAFBFB",
    tooltipBg: theme === "command" ? "#141D20" : dark ? "#1A1F1F" : "#FFFFFF",
    series: dark ? ["#4CC3AE", "#6F9BAB", "#C9A868", "#9C88AE", "#9DAA74", "#5C6766"] : ["#006B5B", "#4F7A8A", "#A88A52", "#7D6A8C", "#7F8C5A", "#A9B2B0"]
  };
}
var _warmMap = /* @__PURE__ */ new Map();
function warmSession(serviceBase = "/services/platform", force = false) {
  const key = serviceBase.replace(/\/+$/, "");
  if (!force && _warmMap.has(key)) return _warmMap.get(key);
  const p = fetch(`${key}/oauth_login`, { credentials: "include", redirect: "follow" }).then((r) => r.ok).catch(() => false);
  _warmMap.set(key, p);
  return p;
}
function mapApiError(status, payload) {
  const rawErr = payload?.error;
  const code = typeof rawErr === "object" && rawErr?.code || payload?.code || "";
  const serverMsg = (typeof rawErr === "object" ? rawErr?.message : rawErr) || payload?.detail || payload?.message || "";
  if (status === 401) {
    return { code: code || "unauthorized", message: "\u767B\u5F55\u72B6\u6001\u5DF2\u8FC7\u671F\uFF0C\u8BF7\u91CD\u65B0\u767B\u5F55", status };
  }
  if (status === 403) {
    if (code === "forbidden_scope" || String(serverMsg).includes("\u63A5\u5165\u7EC4\u7EC7\u8303\u56F4")) {
      return { code: "forbidden_scope", message: serverMsg || "\u5F53\u524D\u8D26\u53F7\u4E0D\u5728\u4E1A\u52A1\u63A5\u5165\u7EC4\u7EC7\u8303\u56F4\u5185", status };
    }
    return { code: code || "forbidden", message: serverMsg || "\u60A8\u6CA1\u6709\u6743\u9650\u6267\u884C\u6B64\u64CD\u4F5C", status };
  }
  if (status === 404) {
    return { code: code || "not_found", message: serverMsg || "\u8BF7\u6C42\u7684\u5185\u5BB9\u4E0D\u5B58\u5728\u6216\u5DF2\u88AB\u5220\u9664", status };
  }
  if (status === 409) {
    return { code: code || "conflict", message: serverMsg || "\u6570\u636E\u5DF2\u88AB\u66F4\u65B0\u6216\u72B6\u6001\u5DF2\u53D8\u5316\uFF0C\u8BF7\u5237\u65B0\u540E\u518D\u8BD5", status };
  }
  if (status === 400 || status === 422) {
    return { code: code || "invalid", message: serverMsg || "\u586B\u5199\u5185\u5BB9\u672A\u901A\u8FC7\u6821\u9A8C\uFF0C\u8BF7\u6838\u5BF9\u540E\u91CD\u8BD5", status };
  }
  if (status >= 500) {
    const clean = serverMsg && /[\u4e00-\u9fa5]/.test(String(serverMsg)) ? String(serverMsg) : "\u670D\u52A1\u6682\u65F6\u4E0D\u53EF\u7528\uFF0C\u8BF7\u7A0D\u540E\u91CD\u8BD5";
    return { code: code || "server_error", message: clean, status };
  }
  return { code: code || "network_error", message: serverMsg || "\u7F51\u7EDC\u8BF7\u6C42\u5F02\u5E38\uFF0C\u8BF7\u7A0D\u540E\u91CD\u8BD5", status };
}
async function platformFetch(serviceBase, path, options = {}) {
  const base = serviceBase.replace(/\/+$/, "");
  await warmSession(base);
  const headers = new Headers(options.headers || {});
  let body = options.body;
  if (body && typeof body === "object" && !(body instanceof FormData) && !(body instanceof Blob) && !(body instanceof ArrayBuffer)) {
    if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    body = JSON.stringify(body);
  }
  let res = await fetch(`${base}${path}`, {
    credentials: "include",
    ...options,
    headers,
    body
  });
  if (res.status === 401) {
    await warmSession(base, true);
    res = await fetch(`${base}${path}`, {
      credentials: "include",
      ...options,
      headers,
      body
    });
  }
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json().catch(() => ({})) : await res.text().catch(() => "");
  if (!res.ok) {
    const mapped = mapApiError(res.status, typeof data === "object" ? data : { message: data });
    const err = new Error(mapped.message);
    err.status = mapped.status;
    err.code = mapped.code;
    err.payload = data;
    throw err;
  }
  return data;
}
function fmtTime(val, { dateOnly = false } = {}) {
  if (!val) return "\u2014";
  const raw = String(val).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) {
    const curYear2 = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric" }).format(/* @__PURE__ */ new Date());
    return raw.startsWith(`${curYear2}-`) && !dateOnly ? raw.slice(5) : raw;
  }
  const norm = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(raw) && !/[Z+-]\d{2}/.test(raw) ? raw.replace(" ", "T") + "+08:00" : raw;
  const d = new Date(norm);
  if (Number.isNaN(d.getTime())) return raw.slice(0, 16);
  const parts = {};
  for (const p of new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false
  }).formatToParts(d)) {
    parts[p.type] = p.value;
  }
  const curYear = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric" }).format(/* @__PURE__ */ new Date());
  if (dateOnly) return `${parts.year}-${parts.month}-${parts.day}`;
  if (parts.year === curYear) {
    return `${parts.month}-${parts.day} ${parts.hour === "24" ? "00" : parts.hour}:${parts.minute}`;
  }
  return `${parts.year}-${parts.month}-${parts.day}`;
}
function fmtDate(val) {
  return fmtTime(val, { dateOnly: true });
}
function greetingNow() {
  const h = Number(
    new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Shanghai", hour: "2-digit", hour12: false }).format(/* @__PURE__ */ new Date())
  );
  if (h >= 5 && h < 12) return "\u4E0A\u5348\u597D";
  if (h >= 12 && h < 18) return "\u4E0B\u5348\u597D";
  return "\u665A\u4E0A\u597D";
}
function avatarSlot(seed = "") {
  let h = 0;
  const s = String(seed);
  for (let i = 0; i < s.length; i += 1) {
    h = h * 31 + s.charCodeAt(i) >>> 0;
  }
  return h % 6;
}
function useAsyncAction(fn) {
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const run = useCallback(
    async (...args) => {
      if (busyRef.current) return void 0;
      busyRef.current = true;
      setBusy(true);
      try {
        return await fn(...args);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [fn]
  );
  return [run, busy];
}
function useDirtyGuard(dirty) {
  useEffect(() => {
    if (!dirty || typeof window === "undefined") return void 0;
    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);
}
function useDelayedLoading(loading, delayMs = 300) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!loading) {
      setShow(false);
      return void 0;
    }
    const t = setTimeout(() => setShow(true), delayMs);
    return () => clearTimeout(t);
  }, [loading, delayMs]);
  return show;
}
function useResizeObserver(ref, onResize) {
  const cbRef = useRef(onResize);
  cbRef.current = onResize;
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return void 0;
    const ro = new ResizeObserver((entries) => {
      if (entries[0] && cbRef.current) cbRef.current(entries[0].contentRect);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
}

// deploy/instance/ui-kit/src/components.jsx
import React2, { createContext, useCallback as useCallback2, useContext, useEffect as useEffect2, useMemo, useRef as useRef2, useState as useState2 } from "react";
import { createPortal } from "react-dom";
import { Fragment, jsx, jsxs } from "react/jsx-runtime";
var ThemeRootContext = createContext({ theme: "light", portalNode: null });
var ConfirmContext = createContext(null);
var ToastContext = createContext(null);
function QinghengRoot({ children, className = "", style, themeOverride }) {
  ensureQinghengStyles();
  const hostTheme = useHostTheme();
  const activeTheme = themeOverride || hostTheme;
  const [portalNode, setPortalNode] = useState2(null);
  useEffect2(() => {
    if (typeof document === "undefined") return void 0;
    let host = document.getElementById("q-portal-host");
    if (!host) {
      host = document.createElement("div");
      host.id = "q-portal-host";
      host.className = "q-portal-root";
      document.body.appendChild(host);
    }
    host.setAttribute("data-theme", hostTheme);
    setPortalNode(host);
    return void 0;
  }, [hostTheme]);
  const ctxVal = useMemo(() => ({ theme: hostTheme, portalNode }), [hostTheme, portalNode]);
  return /* @__PURE__ */ jsx(ThemeRootContext.Provider, { value: ctxVal, children: /* @__PURE__ */ jsx(ToastProvider, { portalNode, children: /* @__PURE__ */ jsx(ConfirmProvider, { children: /* @__PURE__ */ jsx("div", { className: `q-root ${className}`.trim(), "data-theme": activeTheme, style, children }) }) }) });
}
function Portal({ children }) {
  const { portalNode } = useContext(ThemeRootContext);
  if (typeof document === "undefined") return children;
  let target = portalNode || document.getElementById("q-portal-host");
  if (!target && document.body) {
    target = document.createElement("div");
    target.id = "q-portal-host";
    target.className = "q-portal-root";
    target.setAttribute("data-theme", "light");
    document.body.appendChild(target);
  }
  return target ? createPortal(children, target) : children;
}
function Button({
  variant = "secondary",
  size = "md",
  icon,
  busy = false,
  disabled = false,
  type = "button",
  className = "",
  children,
  ...rest
}) {
  return /* @__PURE__ */ jsxs(
    "button",
    {
      type,
      disabled: disabled || busy,
      "aria-busy": busy ? "true" : void 0,
      className: `q-btn q-btn--${variant} q-btn--${size} ${className}`.trim(),
      ...rest,
      children: [
        busy ? /* @__PURE__ */ jsx("span", { className: "q-spin", "aria-hidden": "true" }) : icon ? /* @__PURE__ */ jsx(Icon, { name: icon, size: size === "sm" ? 14 : 16 }) : null,
        children != null && /* @__PURE__ */ jsx("span", { children })
      ]
    }
  );
}
function IconButton({ icon, label, size = "md", className = "", ...rest }) {
  return /* @__PURE__ */ jsx(
    "button",
    {
      type: "button",
      className: `q-icon-btn ${size === "sm" ? "q-icon-btn--sm" : ""} ${className}`.trim(),
      "aria-label": label,
      title: label,
      ...rest,
      children: /* @__PURE__ */ jsx(Icon, { name: icon, size: 16 })
    }
  );
}
function Input({ size = "md", invalid = false, className = "", ...rest }) {
  return /* @__PURE__ */ jsx(
    "input",
    {
      "aria-invalid": invalid ? "true" : void 0,
      className: `q-input ${size === "sm" ? "q-input--sm" : ""} ${className}`.trim(),
      ...rest
    }
  );
}
function SearchInput({ value, onChange, placeholder = "\u641C\u7D22\u2026", className = "", ...rest }) {
  return /* @__PURE__ */ jsxs("div", { className: `q-search-wrap ${className}`.trim(), children: [
    /* @__PURE__ */ jsx(Icon, { name: "search", size: 16, className: "q-search-wrap__icon" }),
    /* @__PURE__ */ jsx(
      "input",
      {
        type: "search",
        className: "q-input",
        value,
        onChange: (e) => onChange(e.target.value),
        placeholder,
        ...rest
      }
    ),
    value ? /* @__PURE__ */ jsx("button", { type: "button", className: "q-search-wrap__clear", "aria-label": "\u6E05\u9664\u641C\u7D22", onClick: () => onChange(""), children: /* @__PURE__ */ jsx(Icon, { name: "x", size: 14 }) }) : null
  ] });
}
function Textarea({ mode = "default", invalid = false, className = "", ...rest }) {
  const modeCls = mode === "read" ? "q-textarea--read" : mode === "doc" ? "q-textarea--doc" : "";
  return /* @__PURE__ */ jsx(
    "textarea",
    {
      "aria-invalid": invalid ? "true" : void 0,
      className: `q-textarea ${modeCls} ${className}`.trim(),
      ...rest
    }
  );
}
function Field({ label, helpTip, hint, error, required = false, className = "", children }) {
  return /* @__PURE__ */ jsxs("div", { className: `q-field ${className}`.trim(), children: [
    label ? /* @__PURE__ */ jsxs("label", { className: "q-field__label", children: [
      /* @__PURE__ */ jsxs("span", { children: [
        label,
        required ? " *" : ""
      ] }),
      helpTip ? /* @__PURE__ */ jsx(HelpTip, { text: helpTip }) : null
    ] }) : null,
    children,
    error ? /* @__PURE__ */ jsx("div", { className: "q-field__error", children: error }) : hint ? /* @__PURE__ */ jsx("div", { className: "q-field__hint", children: hint }) : null
  ] });
}
function HelpTip({ text }) {
  const [open, setOpen] = useState2(false);
  if (!text) return null;
  return /* @__PURE__ */ jsxs(
    "span",
    {
      className: "q-helptip",
      tabIndex: 0,
      onMouseEnter: () => setOpen(true),
      onMouseLeave: () => setOpen(false),
      onFocus: () => setOpen(true),
      onBlur: () => setOpen(false),
      "aria-label": text,
      children: [
        /* @__PURE__ */ jsx(Icon, { name: "help", size: 15 }),
        open ? /* @__PURE__ */ jsx("span", { className: "q-helptip__pop", role: "tooltip", children: text }) : null
      ]
    }
  );
}
function Combobox({
  value,
  onChange,
  options = [],
  placeholder = "\u8BF7\u9009\u62E9",
  searchable = false,
  searchPlaceholder = "\u641C\u7D22\u2026",
  allowClear = false,
  inline = false,
  multiple = false,
  disabled = false,
  className = "",
  testId
}) {
  const [open, setOpen] = useState2(false);
  const [kw, setKw] = useState2("");
  const wrapRef = useRef2(null);
  useEffect2(() => {
    if (!open || typeof document === "undefined") return void 0;
    const onDoc = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const selectedSet = useMemo(() => {
    if (multiple) return new Set(Array.isArray(value) ? value.map(String) : []);
    return new Set(value != null && value !== "" ? [String(value)] : []);
  }, [value, multiple]);
  const filtered = useMemo(() => {
    const q = kw.trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) => `${o.label || ""} ${o.sub || ""} ${o.keywords || ""}`.toLowerCase().includes(q));
  }, [options, kw]);
  const grouped = useMemo(() => {
    const map = /* @__PURE__ */ new Map();
    for (const o of filtered) {
      const g = o.group || "";
      if (!map.has(g)) map.set(g, []);
      map.get(g).push(o);
    }
    return [...map.entries()];
  }, [filtered]);
  const triggerText = useMemo(() => {
    if (multiple) {
      const picked = options.filter((o) => selectedSet.has(String(o.value)));
      if (!picked.length) return null;
      return picked.map((o) => o.label).join("\u3001");
    }
    const found = options.find((o) => String(o.value) === String(value ?? ""));
    return found || null;
  }, [options, value, multiple, selectedSet]);
  const pick = (optVal) => {
    if (multiple) {
      const cur = Array.isArray(value) ? [...value] : [];
      const idx = cur.findIndex((x) => String(x) === String(optVal));
      if (idx >= 0) cur.splice(idx, 1);
      else cur.push(optVal);
      onChange(cur);
    } else {
      onChange(optVal);
      setOpen(false);
      setKw("");
    }
  };
  return /* @__PURE__ */ jsxs("div", { ref: wrapRef, className: `q-combo ${inline ? "q-combo--inline" : ""} ${className}`.trim(), "data-testid": testId, children: [
    /* @__PURE__ */ jsxs(
      "button",
      {
        type: "button",
        disabled,
        className: "q-input q-combo__trigger",
        "aria-haspopup": "listbox",
        "aria-expanded": open ? "true" : "false",
        onClick: () => setOpen((p) => !p),
        children: [
          /* @__PURE__ */ jsx("span", { className: "q-combo__value", children: triggerText ? typeof triggerText === "string" ? triggerText : /* @__PURE__ */ jsxs(Fragment, { children: [
            triggerText.label,
            triggerText.sub ? /* @__PURE__ */ jsxs("span", { className: "q-combo__meta", children: [
              " \xB7 ",
              triggerText.sub
            ] }) : null
          ] }) : /* @__PURE__ */ jsx("span", { className: "q-combo__placeholder", children: placeholder }) }),
          /* @__PURE__ */ jsx(Icon, { name: "chevronDown", size: 14 })
        ]
      }
    ),
    open ? /* @__PURE__ */ jsxs("div", { className: "q-pop", role: "listbox", style: { position: "absolute", left: 0, right: 0, minWidth: 200, top: "calc(100% + 4px)" }, children: [
      searchable || options.length > 7 ? /* @__PURE__ */ jsx("div", { className: "q-combo__search-box", children: /* @__PURE__ */ jsx(
        "input",
        {
          type: "search",
          className: "q-input q-input--sm",
          placeholder: searchPlaceholder,
          value: kw,
          onChange: (e) => setKw(e.target.value),
          autoFocus: true
        }
      ) }) : null,
      allowClear && !multiple && value !== "" && value != null ? /* @__PURE__ */ jsx("button", { type: "button", className: "q-combo__option", onClick: () => pick(""), children: /* @__PURE__ */ jsx("span", { className: "q-muted", children: "\u4E0D\u9650 / \u6E05\u7A7A" }) }) : null,
      grouped.length === 0 ? /* @__PURE__ */ jsx("div", { className: "q-subtle", style: { padding: "12px 8px", textAlign: "center" }, children: "\u65E0\u5339\u914D\u9879" }) : grouped.map(([grp, rows]) => /* @__PURE__ */ jsxs(React2.Fragment, { children: [
        grp ? /* @__PURE__ */ jsx("div", { className: "q-combo__group", children: grp }) : null,
        rows.map((o) => {
          const sel = selectedSet.has(String(o.value));
          return /* @__PURE__ */ jsxs(
            "button",
            {
              type: "button",
              role: "option",
              "aria-selected": sel ? "true" : "false",
              title: o.title || void 0,
              className: "q-combo__option",
              onClick: () => pick(o.value),
              children: [
                /* @__PURE__ */ jsx("span", { className: "q-nowrap", children: o.label }),
                o.sub ? /* @__PURE__ */ jsx("span", { className: "q-combo__option-sub", children: o.sub }) : null
              ]
            },
            String(o.value)
          );
        })
      ] }, grp || "_default"))
    ] }) : null
  ] });
}
function PersonPicker({
  users = [],
  preferDeptName = "",
  value,
  onChange,
  multiple = false,
  allowClear = true,
  placeholder = "\u9009\u62E9\u4EBA\u5458",
  disabled = false,
  testId
}) {
  const options = useMemo(() => {
    const cleanRole = (u) => {
      const parts = [u.dept_name || u.org_name || "", u.title || u.job_title || ""].map((s) => String(s || "").trim()).filter(Boolean);
      const dedup = [];
      for (const p of parts) {
        if (!dedup.some((x) => x.includes(p) || p.includes(x))) dedup.push(p);
      }
      return dedup.join(" \xB7 ");
    };
    const sorted = [...users].sort((a, b) => {
      const aPref = preferDeptName && (a.dept_name === preferDeptName || (a.dept_names || []).includes(preferDeptName)) ? 0 : 1;
      const bPref = preferDeptName && (b.dept_name === preferDeptName || (b.dept_names || []).includes(preferDeptName)) ? 0 : 1;
      if (aPref !== bPref) return aPref - bPref;
      return String(a.display_name || a.name || a.username || "").localeCompare(String(b.display_name || b.name || b.username || ""), "zh-CN");
    });
    return sorted.map((u) => {
      const uname = u.username || u.login_name;
      const isPref = preferDeptName && (u.dept_name === preferDeptName || (u.dept_names || []).includes(preferDeptName));
      return {
        value: uname,
        label: u.display_name || u.name || uname,
        sub: cleanRole(u),
        group: preferDeptName ? isPref ? `\u672C\u90E8\u95E8 \xB7 ${preferDeptName}` : "\u672C\u5355\u4F4D\u5176\u4ED6\u4EBA\u5458" : void 0,
        keywords: `${uname} ${u.dept_name || ""} ${u.title || ""}`,
        title: `${u.display_name || u.name || uname} (${uname})`
      };
    });
  }, [users, preferDeptName]);
  return /* @__PURE__ */ jsx(
    Combobox,
    {
      value,
      onChange,
      options,
      multiple,
      allowClear,
      searchable: true,
      searchPlaceholder: "\u641C\u7D22\u59D3\u540D\u6216\u90E8\u95E8\u2026",
      placeholder,
      disabled,
      testId
    }
  );
}
function DropdownMenu({ items = [], trigger, align = "right", label = "\u66F4\u591A\u64CD\u4F5C", testId }) {
  const [open, setOpen] = useState2(false);
  const wrapRef = useRef2(null);
  useEffect2(() => {
    if (!open || typeof document === "undefined") return void 0;
    const onDoc = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const visible = items.filter(Boolean);
  if (!visible.length) return null;
  return /* @__PURE__ */ jsxs("div", { ref: wrapRef, style: { position: "relative", display: "inline-flex" }, "data-testid": testId, children: [
    trigger ? /* @__PURE__ */ jsx("span", { onClick: (e) => {
      e.stopPropagation();
      setOpen((p) => !p);
    }, children: trigger }) : /* @__PURE__ */ jsx(
      IconButton,
      {
        icon: "more",
        label,
        size: "sm",
        onClick: (e) => {
          e.stopPropagation();
          setOpen((p) => !p);
        }
      }
    ),
    open ? /* @__PURE__ */ jsx(
      "div",
      {
        className: "q-pop",
        role: "menu",
        style: {
          position: "absolute",
          top: "calc(100% + 4px)",
          [align === "right" ? "right" : "left"]: 0,
          minWidth: 156
        },
        onClick: (e) => e.stopPropagation(),
        children: visible.map(
          (it, idx) => it.divider ? /* @__PURE__ */ jsx("div", { className: "q-menu-sep" }, `sep-${idx}`) : /* @__PURE__ */ jsxs(
            "button",
            {
              type: "button",
              role: "menuitem",
              "data-tone": it.tone || void 0,
              disabled: it.disabled,
              className: "q-menu-item",
              onClick: () => {
                setOpen(false);
                if (it.onClick) it.onClick();
              },
              children: [
                it.icon ? /* @__PURE__ */ jsx(Icon, { name: it.icon, size: 15 }) : null,
                /* @__PURE__ */ jsx("span", { children: it.label })
              ]
            },
            it.key || idx
          )
        )
      }
    ) : null
  ] });
}
function Tabs({ items = [], value, onChange, size = "md", className = "", testId }) {
  return /* @__PURE__ */ jsx("div", { className: `q-tabs ${size === "sm" ? "q-tabs--sm" : ""} ${className}`.trim(), role: "tablist", "data-testid": testId, children: items.map((it) => {
    const active = String(it.value) === String(value);
    return /* @__PURE__ */ jsxs(
      "button",
      {
        type: "button",
        role: "tab",
        "aria-selected": active ? "true" : "false",
        "data-testid": it.testId,
        className: "q-tab",
        onClick: () => onChange(it.value),
        children: [
          /* @__PURE__ */ jsx("span", { children: it.label }),
          it.count != null ? /* @__PURE__ */ jsx(CountBadge, { count: it.count, tone: it.countTone }) : null
        ]
      },
      String(it.value)
    );
  }) });
}
function Segmented({ items = [], value, onChange, className = "", testId }) {
  return /* @__PURE__ */ jsx("div", { className: `q-seg ${className}`.trim(), role: "group", "data-testid": testId, children: items.map((it) => {
    const active = String(it.value) === String(value);
    return /* @__PURE__ */ jsxs(
      "button",
      {
        type: "button",
        "aria-pressed": active ? "true" : "false",
        "data-testid": it.testId,
        disabled: it.disabled,
        className: "q-seg__item",
        onClick: () => onChange(it.value),
        children: [
          it.icon ? /* @__PURE__ */ jsx(Icon, { name: it.icon, size: 14 }) : null,
          /* @__PURE__ */ jsx("span", { children: it.label }),
          it.count != null ? /* @__PURE__ */ jsx("span", { className: "q-subtle", children: it.count }) : null
        ]
      },
      String(it.value)
    );
  }) });
}
function StatusDot({ tone = "idle", label, children, className = "" }) {
  return /* @__PURE__ */ jsxs("span", { className: `q-status ${className}`.trim(), "data-tone": tone, children: [
    /* @__PURE__ */ jsx("i", { className: "q-status__dot", "aria-hidden": "true" }),
    /* @__PURE__ */ jsx("span", { children: label ?? children })
  ] });
}
function Tag({ icon, onRemove, children, className = "" }) {
  return /* @__PURE__ */ jsxs("span", { className: `q-tag ${className}`.trim(), children: [
    icon ? /* @__PURE__ */ jsx(Icon, { name: icon, size: 13 }) : null,
    /* @__PURE__ */ jsx("span", { children }),
    onRemove ? /* @__PURE__ */ jsx("button", { type: "button", className: "q-tag__rm", "aria-label": "\u79FB\u9664", onClick: (e) => {
      e.stopPropagation();
      onRemove();
    }, children: /* @__PURE__ */ jsx(Icon, { name: "x", size: 12 }) }) : null
  ] });
}
function CountBadge({ count, tone, className = "" }) {
  if (count == null) return null;
  return /* @__PURE__ */ jsx("span", { className: `q-count ${className}`.trim(), "data-tone": tone || void 0, children: count });
}
function DataTable({
  columns = [],
  rows = [],
  rowKey = "id",
  compact = false,
  loading = false,
  error = null,
  onRetry,
  emptyTitle = "\u6682\u65E0\u6570\u636E",
  emptyDesc,
  emptyAction,
  onRowClick,
  selectedKey,
  ariaLabel = "\u6570\u636E\u5217\u8868",
  testId
}) {
  const showSkel = useDelayedLoading(loading, 260);
  if (error) {
    return /* @__PURE__ */ jsx(
      EmptyState,
      {
        icon: "alert",
        title: "\u52A0\u8F7D\u5931\u8D25",
        desc: error,
        action: onRetry ? /* @__PURE__ */ jsx(Button, { size: "sm", onClick: onRetry, children: "\u91CD\u8BD5" }) : null
      }
    );
  }
  if (loading && showSkel && rows.length === 0) {
    return /* @__PURE__ */ jsx(TableSkeleton, { rows: 6 });
  }
  if (!loading && rows.length === 0) {
    return /* @__PURE__ */ jsx(EmptyState, { icon: "inbox", title: emptyTitle, desc: emptyDesc, action: emptyAction });
  }
  return /* @__PURE__ */ jsx("div", { className: "q-table-wrap", role: "region", "aria-label": ariaLabel, "data-testid": testId, children: /* @__PURE__ */ jsxs("table", { className: `q-table ${compact ? "q-table--compact" : ""}`.trim(), children: [
    /* @__PURE__ */ jsx("thead", { children: /* @__PURE__ */ jsx("tr", { children: columns.map((col) => /* @__PURE__ */ jsx(
      "th",
      {
        "data-pri": col.priority || void 0,
        className: col.isActions ? "q-col-actions" : col.className || "",
        style: col.width ? { width: col.width } : void 0,
        children: col.title || ""
      },
      col.key
    )) }) }),
    /* @__PURE__ */ jsx("tbody", { children: rows.map((row, idx) => {
      const key = typeof rowKey === "function" ? rowKey(row, idx) : row[rowKey] ?? idx;
      const isSel = selectedKey != null && String(selectedKey) === String(key);
      return /* @__PURE__ */ jsx(
        "tr",
        {
          "aria-selected": isSel ? "true" : void 0,
          tabIndex: onRowClick ? 0 : void 0,
          className: `q-row ${onRowClick ? "q-row--clickable" : ""}`.trim(),
          onClick: onRowClick ? () => onRowClick(row) : void 0,
          onKeyDown: onRowClick ? (e) => {
            if (e.key === "Enter") onRowClick(row);
          } : void 0,
          children: columns.map((col) => {
            const always = typeof col.alwaysShowActions === "function" ? col.alwaysShowActions(row) : Boolean(col.alwaysShowActions);
            return /* @__PURE__ */ jsx(
              "td",
              {
                "data-pri": col.priority || void 0,
                "data-always": col.isActions && always ? "true" : void 0,
                className: col.isActions ? `q-col-actions ${always ? "" : "q-col-actions--hover"}`.trim() : col.className || "",
                onClick: col.isActions ? (e) => e.stopPropagation() : void 0,
                children: col.render ? col.render(row, idx) : row[col.key]
              },
              col.key
            );
          })
        },
        String(key)
      );
    }) })
  ] }) });
}
function Drawer({
  open = true,
  size = "m",
  eyebrow,
  title,
  holdBar,
  tools,
  footer,
  dirty = false,
  onClose,
  children,
  testId
}) {
  const confirm = useConfirm();
  const requestClose = useCallback2(
    async (fromScrim = false) => {
      if (!onClose) return;
      if (dirty) {
        if (fromScrim) return;
        const ok = confirm ? await confirm({
          title: "\u653E\u5F03\u672A\u4FDD\u5B58\u7684\u4FEE\u6539\uFF1F",
          body: "\u5F53\u524D\u8868\u5355\u5B58\u5728\u5C1A\u672A\u4FDD\u5B58\u7684\u5185\u5BB9\uFF0C\u5173\u95ED\u540E\u4FEE\u6539\u5C06\u4E22\u5931\u3002",
          confirmText: "\u653E\u5F03\u4FEE\u6539",
          cancelText: "\u7EE7\u7EED\u7F16\u8F91",
          tone: "danger"
        }) : window.confirm("\u653E\u5F03\u672A\u4FDD\u5B58\u7684\u4FEE\u6539\uFF1F");
        if (!ok) return;
      }
      onClose();
    },
    [dirty, onClose, confirm]
  );
  useEffect2(() => {
    if (!open || typeof document === "undefined") return void 0;
    const onKey = (e) => {
      if (e.key === "Escape") requestClose(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, requestClose]);
  if (!open) return null;
  return /* @__PURE__ */ jsxs(Portal, { children: [
    /* @__PURE__ */ jsx("div", { className: "q-scrim", onClick: () => requestClose(true) }),
    /* @__PURE__ */ jsxs(
      "aside",
      {
        className: `q-drawer q-drawer--${size}`,
        role: "dialog",
        "aria-modal": "true",
        "aria-label": typeof title === "string" ? title : "\u8BE6\u60C5\u9762\u677F",
        "data-testid": testId,
        children: [
          /* @__PURE__ */ jsxs("header", { className: "q-drawer__head", children: [
            eyebrow ? /* @__PURE__ */ jsx("div", { className: "q-drawer__eyebrow", children: eyebrow }) : null,
            /* @__PURE__ */ jsx("h2", { className: "q-drawer__title", children: title }),
            holdBar ? /* @__PURE__ */ jsx("div", { className: "q-drawer__hold", children: holdBar }) : null,
            /* @__PURE__ */ jsxs("div", { className: "q-drawer__tools", children: [
              tools,
              /* @__PURE__ */ jsx(IconButton, { icon: "x", label: "\u5173\u95ED", onClick: () => requestClose(false) })
            ] })
          ] }),
          /* @__PURE__ */ jsx("div", { className: "q-drawer__body", children }),
          footer ? /* @__PURE__ */ jsx("footer", { className: "q-drawer__foot", children: footer }) : null
        ]
      }
    )
  ] });
}
function Modal({
  open = true,
  size = "s",
  title,
  dismissible = true,
  onClose,
  footer,
  children,
  testId
}) {
  useEffect2(() => {
    if (!open || !dismissible || typeof document === "undefined") return void 0;
    const onKey = (e) => {
      if (e.key === "Escape" && onClose) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, dismissible, onClose]);
  if (!open) return null;
  return /* @__PURE__ */ jsxs(Portal, { children: [
    /* @__PURE__ */ jsx("div", { className: "q-scrim", onClick: () => dismissible && onClose ? onClose() : void 0 }),
    /* @__PURE__ */ jsx("div", { className: "q-modal-wrap", onClick: () => dismissible && onClose ? onClose() : void 0, children: /* @__PURE__ */ jsxs(
      "div",
      {
        className: `q-modal ${size === "m" ? "q-modal--m" : size === "l" ? "q-modal--l" : ""}`.trim(),
        role: "dialog",
        "aria-modal": "true",
        "data-testid": testId,
        onClick: (e) => e.stopPropagation(),
        children: [
          /* @__PURE__ */ jsxs("div", { className: "q-modal__head", children: [
            /* @__PURE__ */ jsx("h3", { className: "q-modal__title", children: title }),
            dismissible && onClose ? /* @__PURE__ */ jsx(IconButton, { icon: "x", label: "\u5173\u95ED", size: "sm", onClick: onClose }) : null
          ] }),
          /* @__PURE__ */ jsx("div", { className: "q-modal__body", children }),
          footer ? /* @__PURE__ */ jsx("div", { className: "q-modal__foot", children: footer }) : null
        ]
      }
    ) })
  ] });
}
function ConfirmProvider({ children }) {
  const [state, setState] = useState2(null);
  const confirm = useCallback2((opts) => {
    return new Promise((resolve) => {
      setState({
        title: opts.title || "\u8BF7\u786E\u8BA4\u64CD\u4F5C",
        body: opts.body || "",
        confirmText: opts.confirmText || "\u786E\u8BA4",
        cancelText: opts.cancelText || "\u53D6\u6D88",
        tone: opts.tone || "primary",
        dismissible: opts.dismissible !== false,
        resolve
      });
    });
  }, []);
  const finish = (ans) => {
    if (state?.resolve) state.resolve(ans);
    setState(null);
  };
  return /* @__PURE__ */ jsxs(ConfirmContext.Provider, { value: confirm, children: [
    children,
    state ? /* @__PURE__ */ jsx(
      Modal,
      {
        open: true,
        size: "s",
        title: state.title,
        dismissible: state.dismissible,
        onClose: () => finish(false),
        footer: /* @__PURE__ */ jsxs(Fragment, { children: [
          state.cancelText ? /* @__PURE__ */ jsx(Button, { variant: "ghost", onClick: () => finish(false), children: state.cancelText }) : null,
          /* @__PURE__ */ jsx(
            Button,
            {
              variant: state.tone === "danger" ? "danger-solid" : "primary",
              onClick: () => finish(true),
              children: state.confirmText
            }
          )
        ] }),
        children: state.body
      }
    ) : null
  ] });
}
function useConfirm() {
  return useContext(ConfirmContext);
}
function ToastProvider({ children, portalNode }) {
  const [items, setItems] = useState2([]);
  const toast = useCallback2((message, tone = "default") => {
    const id = `${Date.now()}-${Math.random()}`;
    setItems((prev) => [...prev, { id, message, tone }]);
    setTimeout(() => {
      setItems((prev) => prev.filter((x) => x.id !== id));
    }, 3200);
  }, []);
  const stack = items.length ? /* @__PURE__ */ jsx("div", { className: "q-toast-stack", role: "status", "aria-live": "polite", children: items.map((t) => /* @__PURE__ */ jsxs("div", { className: "q-toast", "data-tone": t.tone, children: [
    /* @__PURE__ */ jsx(Icon, { name: t.tone === "danger" ? "alert" : "check", size: 16 }),
    /* @__PURE__ */ jsx("span", { children: t.message })
  ] }, t.id)) }) : null;
  return /* @__PURE__ */ jsxs(ToastContext.Provider, { value: toast, children: [
    children,
    stack && typeof document !== "undefined" ? createPortal(stack, portalNode || document.body) : stack
  ] });
}
function useToast() {
  return useContext(ToastContext);
}
function InlineNotice({ tone = "default", title, action, children, className = "", testId }) {
  const iconName = tone === "danger" || tone === "warn" ? "alert" : "info";
  return /* @__PURE__ */ jsxs("div", { className: `q-notice ${className}`.trim(), "data-tone": tone, role: "status", "data-testid": testId, children: [
    /* @__PURE__ */ jsx(Icon, { name: iconName, size: 16, className: "q-notice__icon" }),
    /* @__PURE__ */ jsxs("div", { style: { minWidth: 0 }, children: [
      title ? /* @__PURE__ */ jsx("div", { className: "q-notice__title", children: title }) : null,
      children ? /* @__PURE__ */ jsx("div", { className: "q-notice__body", children }) : null
    ] }),
    action ? /* @__PURE__ */ jsx("div", { children: action }) : null
  ] });
}
function AttentionStrip({ segments = [], actionText = "\u67E5\u770B", onClick, testId }) {
  const valid = segments.filter(Boolean);
  if (!valid.length) return null;
  return /* @__PURE__ */ jsxs("button", { type: "button", className: "q-strip", onClick, "data-testid": testId, children: [
    valid.map((seg, i) => /* @__PURE__ */ jsxs(React2.Fragment, { children: [
      i > 0 ? /* @__PURE__ */ jsx("span", { className: "q-sep", children: "\xB7" }) : null,
      seg.tone ? /* @__PURE__ */ jsx(StatusDot, { tone: seg.tone, label: seg.label }) : /* @__PURE__ */ jsx("span", { children: seg.label })
    ] }, seg.key || i)),
    /* @__PURE__ */ jsxs("span", { className: "q-strip__go", children: [
      /* @__PURE__ */ jsx("span", { children: actionText }),
      /* @__PURE__ */ jsx(Icon, { name: "chevronRight", size: 15 })
    ] })
  ] });
}
function MetricStrip({ items = [], activeKey, onSelect, className = "", testId }) {
  return /* @__PURE__ */ jsx("div", { className: `q-metrics ${className}`.trim(), role: "group", "data-testid": testId, children: items.map((m) => {
    const isZero = m.value === 0 || m.value === "0" || m.value == null || m.value === "\u2014";
    const display = m.value == null || Number.isNaN(m.value) ? "\u2014" : m.value;
    const pressed = activeKey != null && activeKey === m.key;
    const clickable = Boolean(m.onClick || onSelect && m.filterable !== false);
    return /* @__PURE__ */ jsxs(
      "button",
      {
        type: "button",
        "aria-pressed": clickable ? pressed ? "true" : "false" : void 0,
        "data-tone": m.tone || void 0,
        "data-zero": isZero ? "true" : void 0,
        "data-testid": m.testId,
        className: `q-metric ${clickable ? "" : "q-metric--static"}`.trim(),
        onClick: () => {
          if (m.onClick) m.onClick();
          else if (clickable && onSelect) onSelect(pressed ? null : m.key);
        },
        children: [
          /* @__PURE__ */ jsx("span", { className: "q-metric__label", children: m.label }),
          /* @__PURE__ */ jsx("span", { className: "q-metric__value", children: display }),
          m.sub ? /* @__PURE__ */ jsx("span", { className: "q-metric__sub", children: m.sub }) : null
        ]
      },
      m.key
    );
  }) });
}
function EmptyState({ icon = "inbox", title, desc, action, className = "" }) {
  return /* @__PURE__ */ jsxs("div", { className: `q-empty ${className}`.trim(), children: [
    /* @__PURE__ */ jsx(Icon, { name: icon, size: 20 }),
    title ? /* @__PURE__ */ jsx("div", { className: "q-empty__title", children: title }) : null,
    desc ? /* @__PURE__ */ jsx("div", { className: "q-empty__desc", children: desc }) : null,
    action ? /* @__PURE__ */ jsx("div", { className: "q-empty__actions", children: action }) : null
  ] });
}
function Skeleton({ width = "100%", height = 14, style }) {
  return /* @__PURE__ */ jsx("div", { className: "q-skel", style: { width, height, ...style }, "aria-hidden": "true" });
}
function TableSkeleton({ rows = 6 }) {
  return /* @__PURE__ */ jsx("div", { style: { display: "grid", gap: 16, padding: "16px 0" }, "aria-hidden": "true", children: Array.from({ length: rows }).map((_, i) => /* @__PURE__ */ jsxs("div", { style: { display: "grid", gap: 6 }, children: [
    /* @__PURE__ */ jsx(Skeleton, { width: `${58 + i * 11 % 24}%`, height: 14 }),
    /* @__PURE__ */ jsx(Skeleton, { width: `${26 + i * 7 % 18}%`, height: 10 })
  ] }, i)) });
}
function Timeline({ items = [], title = "\u6D41\u8F6C\u8BB0\u5F55", defaultCount = 3, testId }) {
  const [expanded, setExpanded] = useState2(false);
  if (!items.length) return null;
  const shown = expanded ? items : items.slice(0, defaultCount);
  const hasMore = items.length > defaultCount;
  return /* @__PURE__ */ jsxs("section", { className: "q-history", "data-testid": testId, children: [
    /* @__PURE__ */ jsxs("div", { className: "q-section-head", children: [
      /* @__PURE__ */ jsxs("span", { className: "q-section-title", children: [
        title,
        " \xB7 ",
        items.length,
        " \u6761"
      ] }),
      hasMore ? /* @__PURE__ */ jsxs("button", { type: "button", className: "q-history__toggle", onClick: () => setExpanded((p) => !p), children: [
        /* @__PURE__ */ jsx("span", { children: expanded ? "\u6536\u8D77" : `\u67E5\u770B\u5168\u90E8 ${items.length} \u6761` }),
        /* @__PURE__ */ jsx(Icon, { name: expanded ? "chevronUp" : "chevronDown", size: 14 })
      ] }) : null
    ] }),
    /* @__PURE__ */ jsx("ol", { className: "q-tl", children: shown.map((it, idx) => /* @__PURE__ */ jsxs("li", { className: "q-tl__item", "data-tone": it.tone || "done", children: [
      /* @__PURE__ */ jsx("time", { className: "q-tl__time", children: it.time ? fmtTime(it.time) : "\u2014" }),
      /* @__PURE__ */ jsxs("div", { className: "q-tl__main", children: [
        it.actor ? /* @__PURE__ */ jsxs("b", { children: [
          it.actor,
          " "
        ] }) : null,
        /* @__PURE__ */ jsx("span", { children: it.summary })
      ] }),
      it.comment ? /* @__PURE__ */ jsx("div", { className: "q-tl__comment", children: it.comment }) : null
    ] }, it.id || idx)) })
  ] });
}
function Avatar({ name = "", char, seed, kind = "person", size, className = "" }) {
  const glyph = char || String(name).trim().slice(0, 1) || "\u5458";
  const slot = avatarSlot(seed || name || glyph);
  const kindCls = kind === "employee" ? "q-avatar--employee" : size === "sm" ? "q-avatar--sm" : "";
  return /* @__PURE__ */ jsx("span", { className: `q-avatar ${kindCls} ${className}`.trim(), "data-slot": slot, "aria-hidden": "true", children: glyph });
}
function Switch({ checked = false, onChange, disabled = false, label, testId }) {
  return /* @__PURE__ */ jsx(
    "button",
    {
      type: "button",
      role: "switch",
      "aria-checked": checked ? "true" : "false",
      "aria-label": label,
      disabled,
      "data-testid": testId,
      className: "q-switch",
      onClick: (e) => {
        e.stopPropagation();
        if (onChange) onChange(!checked);
      },
      children: /* @__PURE__ */ jsx("span", { className: "q-switch__thumb" })
    }
  );
}
function FileDropzone({ label = "\u70B9\u51FB\u6216\u62D6\u62FD\u6587\u4EF6\u81F3\u6B64\u5904\u4E0A\u4F20", hint, accept, multiple = false, onFiles, disabled = false, testId }) {
  const [drag, setDrag] = useState2(false);
  const inputRef = useRef2(null);
  const handle = (fileList) => {
    const arr = Array.from(fileList || []);
    if (arr.length && onFiles) onFiles(arr);
  };
  return /* @__PURE__ */ jsxs(
    "div",
    {
      className: "q-dropzone",
      "data-drag": drag ? "true" : void 0,
      "data-testid": testId,
      onClick: () => !disabled && inputRef.current?.click(),
      onDragOver: (e) => {
        e.preventDefault();
        if (!disabled) setDrag(true);
      },
      onDragLeave: () => setDrag(false),
      onDrop: (e) => {
        e.preventDefault();
        setDrag(false);
        if (!disabled) handle(e.dataTransfer?.files);
      },
      children: [
        /* @__PURE__ */ jsxs("div", { style: { display: "flex", alignItems: "center", gap: 10, minWidth: 0 }, children: [
          /* @__PURE__ */ jsx(Icon, { name: "upload", size: 18 }),
          /* @__PURE__ */ jsxs("div", { children: [
            /* @__PURE__ */ jsx("div", { style: { fontWeight: 500, fontSize: "var(--q-fs-body-sm)" }, children: label }),
            hint ? /* @__PURE__ */ jsx("div", { className: "q-subtle", children: hint }) : null
          ] })
        ] }),
        /* @__PURE__ */ jsx(Button, { size: "sm", variant: "secondary", disabled, onClick: (e) => {
          e.stopPropagation();
          inputRef.current?.click();
        }, children: "\u9009\u62E9\u6587\u4EF6" }),
        /* @__PURE__ */ jsx(
          "input",
          {
            ref: inputRef,
            type: "file",
            accept,
            multiple,
            style: { display: "none" },
            onChange: (e) => {
              handle(e.target.files);
              e.target.value = "";
            }
          }
        )
      ]
    }
  );
}
function PolishDiffView({ originalText = "", suggestedText = "", title = "\u667A\u80FD\u6DA6\u8272\u5BF9\u6BD4\u9884\u89C8", onAdopt, onDiscard }) {
  return /* @__PURE__ */ jsxs("div", { children: [
    /* @__PURE__ */ jsxs("div", { className: "q-section-head", children: [
      /* @__PURE__ */ jsx("span", { className: "q-section-title", children: title }),
      /* @__PURE__ */ jsxs("div", { style: { display: "flex", gap: 8 }, children: [
        /* @__PURE__ */ jsx(Button, { size: "sm", variant: "ghost", onClick: onDiscard, children: "\u653E\u5F03" }),
        /* @__PURE__ */ jsx(Button, { size: "sm", variant: "primary", icon: "check", onClick: () => onAdopt(suggestedText), children: "\u91C7\u7EB3\u66FF\u6362" })
      ] })
    ] }),
    /* @__PURE__ */ jsxs("div", { className: "q-diff", children: [
      /* @__PURE__ */ jsxs("div", { className: "q-diff__col", children: [
        /* @__PURE__ */ jsx("div", { className: "q-diff__head", children: "\u4FEE\u6539\u524D\u539F\u6587" }),
        /* @__PURE__ */ jsx("div", { className: "q-diff__box", children: originalText || "\uFF08\u7A7A\uFF09" })
      ] }),
      /* @__PURE__ */ jsxs("div", { className: "q-diff__col", children: [
        /* @__PURE__ */ jsx("div", { className: "q-diff__head", children: "\u667A\u80FD\u751F\u6210\u5EFA\u8BAE" }),
        /* @__PURE__ */ jsx("div", { className: "q-diff__box q-diff__box--new", children: suggestedText })
      ] })
    ] })
  ] });
}
export {
  AttentionStrip,
  Avatar,
  Button,
  Combobox,
  ConfirmProvider,
  CountBadge,
  DataTable,
  Drawer,
  DropdownMenu,
  EmptyState,
  Field,
  FileDropzone,
  HelpTip,
  ICONS,
  Icon,
  IconButton,
  InlineNotice,
  Input,
  MetricStrip,
  Modal,
  PersonPicker,
  PolishDiffView,
  Portal,
  QinghengRoot,
  SearchInput,
  Segmented,
  Skeleton,
  StatusDot,
  Switch,
  TableSkeleton,
  Tabs,
  Tag,
  Textarea,
  Timeline,
  ToastProvider,
  avatarSlot,
  detectHostTheme,
  ensureQinghengStyles,
  fmtDate,
  fmtTime,
  getChartTokens,
  greetingNow,
  mapApiError,
  platformFetch,
  useAsyncAction,
  useConfirm,
  useDelayedLoading,
  useDirtyGuard,
  useHostTheme,
  useResizeObserver,
  useToast,
  warmSession
};
