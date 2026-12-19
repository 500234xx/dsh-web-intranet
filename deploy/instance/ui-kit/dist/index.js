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
  arrowUpRight: ["M7 17L17 7M9 7h8v8"],
  more: ["M12 12h.01", "M19 12h.01", "M5 12h.01"],
  search: ["m21 21-4.3-4.3", "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14Z"],
  book: ["M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"],
  layers: ["m12 2 10 5-10 5L2 7l10-5Z", "m2 17 10 5 10-5", "m2 12 10 5 10-5"],
  plug: ["M12 22v-5", "M9 8V2", "M15 8V2", "M18 8v5a6 6 0 0 1-12 0V8h12Z"],
  globe: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M2 12h20", "M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z"],
  alert: ["M12 9v4", "M12 17h.01", "M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"],
  info: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 16v-4", "M12 8h.01"],
  help: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3", "M12 17h.01"],
  helpCircle: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3", "M12 17h.01"],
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
  play: ["m5 3 14 9-14 9V3z"],
  pause: ["M6 4h4v16H6z", "M14 4h4v16h-4z"],
  stop: ["M6 6h12v12H6z"],
  bolt: ["M13 2 3 14h9l-1 8 10-12h-9l1-8z"],
  spark: ["M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3L12 3z"],
  mic: ["M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z", "M19 10v2a7 7 0 0 1-14 0v-2", "M12 19v3", "M8 22h8"],
  waveform: ["M2 12h2", "M6 8v8", "M10 4v16", "M14 7v10", "M18 9v6", "M22 12h-2"],
  command: ["M18 3a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3 3 3 0 0 0 3-3 3 3 0 0 0-3-3H6a3 3 0 0 0-3 3 3 3 0 0 0 3 3 3 3 0 0 0 3-3V6a3 3 0 0 0-3-3 3 3 0 0 0-3 3 3 3 0 0 0 3 3h12a3 3 0 0 0 3-3 3 3 0 0 0-3-3z"],
  megaphone: ["m3 11 18-5v12L3 13v-2z", "M11.6 16.8a3 3 0 1 1-5.8-1.6"],
  feedback: ["M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"],
  compass: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "m16.24 7.76-2.12 6.36-6.36 2.12 2.12-6.36 6.36-2.12Z"],
  video: ["m22 8-6 4 6 4V8Z", "M2 6h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H2a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z"],
  grid: ["M3 3h7v7H3z", "M14 3h7v7h-7z", "M14 14h7v7h-7z", "M3 14h7v7H3z"],
  code: ["m16 18 6-6-6-6", "m8 6-6 6 6 6"],
  volume: ["M11 5 6 9H2v6h4l5 4V5Z", "M15.54 8.46a5 5 0 0 1 0 7.07", "M19.07 4.93a10 10 0 0 1 0 14.14"],
  recordCircle: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z", "M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z"],
  pptSlide: ["M3 4h18v12H3z", "M8 20h8", "M12 16v4", "M7 8h4", "M7 12h6", "M15 8v4h2"],
  pieChart: ["M21.21 15.89A10 10 0 1 1 8 2.83", "M22 12A10 10 0 0 0 12 2v10z"],
  mail: ["M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z", "m22 6-10 7L2 6"]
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

// deploy/instance/ui-kit/src/brand.js
var DEFAULT_PRODUCT_NAME = "渝电小信";
var BRAND_LOGO_DATA_URI = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA5NiA5NiIgZmlsbD0ibm9uZSI+CiAgPGRlZnM+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9Inl4LWJnIiB4MT0iOCIgeTE9IjYiIHgyPSI4OCIgeTI9IjkwIiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwRUE4OEQiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMDZCNUIiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjMDAzRDMzIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGxpbmVhckdyYWRpZW50IGlkPSJ5eC1yaW0iIHgxPSIxMiIgeTE9IjYiIHgyPSI4NCIgeTI9IjkwIiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNCMEZGRjAiIHN0b3Atb3BhY2l0eT0iMC40OCIvPgogICAgICA8c3RvcCBvZmZzZXQ9IjUyJSIgc3RvcC1jb2xvcj0iI0ZGRkZGRiIgc3RvcC1vcGFjaXR5PSIwLjEwIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMjgyMSIgc3RvcC1vcGFjaXR5PSIwLjM1Ii8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGxpbmVhckdyYWRpZW50IGlkPSJ5eC1wcmlzbSIgeDE9IjI2IiB5MT0iMTgiIHgyPSI3MCIgeTI9Ijc4IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiM4REZDRTYiIHN0b3Atb3BhY2l0eT0iMC4yNiIvPgogICAgICA8c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMEI4OUMiIHN0b3Atb3BhY2l0eT0iMC4wNiIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVudCBpZD0ieXgtd2F2ZSIgeDE9IjE4IiB5MT0iNDgiIHgyPSI3OCIgeTI9IjQ4IiBncmFkaWVudFVuaXRzPSJ1c2VyU3BhY2VPblVzZSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNEN0ZGRjYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSI0OCUiIHN0b3AtY29sb3I9IiNGRkZGRkYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjOUJGOEU0Ii8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8cmVjdCB4PSI0IiB5PSI0IiB3aWR0aD0iODgiIGhlaWdodD0iODgiIHJ4PSIyMiIgZmlsbD0idXJsKCN5eC1iZykiLz4KICA8cmVjdCB4PSI0Ljc1IiB5PSI0Ljc1IiB3aWR0aD0iODYuNSIgaGVpZ2h0PSI4Ni41IiByeD0iMjEuMjUiIHN0cm9rZT0idXJsKCN5eC1yaW0pIiBzdHJva2Utd2lkdGg9IjEuNSIvPgogIDxwb2x5Z29uIHBvaW50cz0iNDgsMTUgNzYsMzEuNSA3Niw2NC41IDQ4LDgxIDIwLDY0LjUgMjAsMzEuNSIgZmlsbD0idXJsKCN5eC1wcmlzbSkiIHN0cm9rZT0iIzlDRjlFNiIgc3Ryb2tlLW9wYWNpdHk9IjAuMzQiIHN0cm9rZS13aWR0aD0iMS42IiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+CiAgPGNpcmNsZSBjeD0iNDgiIGN5PSI0OCIgcj0iMjIiIHN0cm9rZT0iIzhFRjdFMiIgc3Ryb2tlLW9wYWNpdHk9IjAuMjIiIHN0cm9rZS13aWR0aD0iMS41Ii8+CiAgPHBhdGggZD0iTTE5IDUxSDMxLjVMNDEuNSAyN0w1My41IDY4TDYzIDQyTDY4LjUgNDhINzciIHN0cm9rZT0idXJsKCN5eC13YXZlKSIgc3Ryb2tlLXdpZHRoPSI2LjIiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIgc3Ryb2tlLWxpbmVqb2luPSJyb3VuZCIvPgogIDxjaXJjbGUgY3g9IjE5IiBjeT0iNTEiIHI9IjQuMiIgZmlsbD0iI0ZGRkZGRiIvPgogIDxjaXJjbGUgY3g9IjQxLjUiIGN5PSIyNyIgcj0iMy42IiBmaWxsPSIjQjhGRkYwIi8+CiAgPGNpcmNsZSBjeD0iNzciIGN5PSI0OCIgcj0iNSIgZmlsbD0iI0ZGRkZGRiIvPgogIDxjaXJjbGUgY3g9Ijc3IiBjeT0iNDgiIHI9IjguNSIgc3Ryb2tlPSIjOUVGQkU3IiBzdHJva2Utb3BhY2l0eT0iMC40NiIgc3Ryb2tlLXdpZHRoPSIxLjgiLz4KPC9zdmc+";

// deploy/instance/ui-kit/src/utils.js
import { useEffect, useRef, useState } from "react";

// deploy/instance/ui-kit/src/generatedStyles.js
var QINGHENG_CSS = '/* 青衡设计系统（Qingheng DS）语义令牌 —— 唯一允许定义色值的文件 */\n:root {\n  --q-top-banner-h: 0px;\n}\n\n:root,\nbody,\n.q-root,\n[data-theme="light"] {\n  --q-gray-0: #FFFFFF;\n  --q-gray-25: #FAFBFB;\n  --q-gray-50: #F5F7F7;\n  --q-gray-100: #EEF1F1;\n  --q-gray-150: #E6EAEA;\n  --q-gray-200: #D9DFDE;\n  --q-gray-300: #C2CAC9;\n  --q-gray-400: #97A2A0;\n  --q-gray-500: #727D7B;\n  --q-gray-600: #566160;\n  --q-gray-700: #3D4746;\n  --q-gray-800: #262E2D;\n  --q-gray-900: #141A19;\n\n  --q-teal-50: #EDF6F4;\n  --q-teal-100: #D3EAE5;\n  --q-teal-300: #7FBFB2;\n  --q-teal-500: #14806E;\n  --q-teal-600: #006B5B;\n  --q-teal-700: #005A4C;\n  --q-teal-800: #00473C;\n\n  --q-red-50: #FDF3F2;\n  --q-red-600: #C8372D;\n  --q-amber-50: #FDF6EA;\n  --q-amber-600: #A8650A;\n\n  /* 三层表面 */\n  --q-bg: var(--dsw-alias-bg-base, #FFFFFF);\n  --q-surface-1: var(--dsw-alias-bg-layer-1, #FAFBFB);\n  --q-surface-2: var(--dsw-alias-bg-layer-2, #F5F7F7);\n  --q-surface-3: var(--dsw-alias-bg-layer-3, #EEF1F1);\n  --q-overlay: #FFFFFF;\n  --q-scrim: rgba(20, 26, 25, 0.32);\n\n  /* 文字灰阶 */\n  --q-text-1: var(--dsw-alias-label-primary, #141A19);\n  --q-text-2: var(--dsw-alias-label-secondary, #566160);\n  --q-text-3: var(--dsw-alias-label-tertiary, #727D7B);\n  --q-text-disabled: #A9B2B0;\n  --q-text-on-brand: #FFFFFF;\n\n  /* 线条 */\n  --q-line: var(--dsw-alias-border-l3, rgba(20, 26, 25, 0.08));\n  --q-line-strong: var(--dsw-alias-border-l2, rgba(20, 26, 25, 0.14));\n  --q-split-divider: rgba(255, 255, 255, 0.24);\n\n  /* 品牌与语义 */\n  --q-brand: #006B5B;\n  --q-brand-hover: #005A4C;\n  --q-brand-press: #00473C;\n  --q-brand-subtle: #EDF6F4;\n  --q-brand-text: #006B5B;\n  --q-focus: 0 0 0 3px rgba(0, 107, 91, 0.20);\n\n  --q-danger: #C8372D;\n  --q-danger-subtle: #FDF3F2;\n  --q-warning: #A8650A;\n  --q-warning-subtle: #FDF6EA;\n\n  /* 状态点 */\n  --q-dot-idle: #97A2A0;\n  --q-dot-active: #006B5B;\n  --q-dot-done: #566160;\n  --q-dot-warn: #C98A1A;\n  --q-dot-danger: #C8372D;\n\n  /* 浮层阴影与青衡 2.0 毛玻璃景深令牌 */\n  --q-glass-bg: rgba(255, 255, 255, 0.84);\n  --q-glass-blur: blur(14px);\n  --q-border-luminous: rgba(0, 107, 91, 0.16);\n  --q-glow-ambient: radial-gradient(640px 140px at 14% 0%, rgba(0, 107, 91, 0.07), transparent 72%);\n  --q-shadow-elevated: 0 0 0 1px rgba(20, 26, 25, 0.06), 0 14px 36px -6px rgba(20, 26, 25, 0.12), 0 4px 12px -2px rgba(0, 107, 91, 0.06);\n  --q-shimmer-grad: linear-gradient(90deg, #F5F7F7 0%, #E6ECEB 45%, #F5F7F7 90%);\n  --q-luminous-inset: inset 0 1px 0 rgba(255, 255, 255, 0.72);\n  --q-shadow-seg: 0 1px 3px rgba(20, 26, 25, 0.09);\n  --q-shadow-pop: 0 0 0 1px rgba(20, 26, 25, 0.07), 0 10px 28px rgba(20, 26, 25, 0.10);\n  --q-shadow-drawer: 0 0 0 1px rgba(20, 26, 25, 0.07), -18px 0 44px rgba(20, 26, 25, 0.12);\n  --q-shadow-modal: 0 0 0 1px rgba(20, 26, 25, 0.08), 0 24px 68px rgba(20, 26, 25, 0.18);\n\n  /* 低饱和头像 6 色板 */\n  --q-av-bg-0: #E6F0EE; --q-av-fg-0: #0F5247;\n  --q-av-bg-1: #E8EDF2; --q-av-fg-1: #2C4863;\n  --q-av-bg-2: #F1ECE4; --q-av-fg-2: #634A26;\n  --q-av-bg-3: #EEEAF1; --q-av-fg-3: #4E3B63;\n  --q-av-bg-4: #ECEFE6; --q-av-fg-4: #3F5228;\n  --q-av-bg-5: #EEF0F0; --q-av-fg-5: #3D4746;\n\n  /* 图表色板 */\n  --q-chart-1: #006B5B;\n  --q-chart-2: #4F7A8A;\n  --q-chart-3: #A88A52;\n  --q-chart-4: #7D6A8C;\n  --q-chart-5: #7F8C5A;\n  --q-chart-6: #9DB0AD;\n  --q-chart-grid: rgba(20, 26, 25, 0.06);\n\n  /* 字体与字阶 */\n  --q-font: "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;\n  --q-font-mono: "JetBrains Mono", "SF Mono", Consolas, "Liberation Mono", ui-monospace, monospace;\n\n  --q-fs-caption: 12px;\n  --q-fs-body-sm: 13px;\n  --q-fs-body: 14px;\n  --q-fs-title-sm: 15px;\n  --q-fs-title: 17px;\n  --q-fs-headline: 20px;\n  --q-fs-display: 28px;\n  --q-fs-read: 15px;\n  --q-fs-read-lg: 16px;\n\n  /* 间距与尺寸 */\n  --q-space-1: 4px;\n  --q-space-2: 8px;\n  --q-space-3: 12px;\n  --q-space-4: 16px;\n  --q-space-5: 20px;\n  --q-space-6: 24px;\n  --q-space-8: 32px;\n  --q-space-10: 40px;\n  --q-space-12: 48px;\n  --q-space-16: 64px;\n\n  --q-drawer-s: 480px;\n  --q-drawer-m: 720px;\n  --q-drawer-l: 960px;\n\n  --q-radius-xs: 4px;\n  --q-radius-sm: 6px;\n  --q-radius-md: 8px;\n  --q-radius-lg: 12px;\n\n  --q-ease: cubic-bezier(0.2, 0, 0, 1);\n  --q-dur-1: 120ms;\n  --q-dur-2: 180ms;\n  --q-dur-3: 240ms;\n\n  /* 组件层常用同源语义映射（跟随当前主题自动派发） */\n  --q-canvas: var(--q-bg);\n  --q-surface-0: var(--q-overlay);\n  --q-font-sans: var(--q-font);\n  --q-r-sm: var(--q-radius-sm);\n  --q-r-md: var(--q-radius-md);\n  --q-r-lg: var(--q-radius-lg);\n  --q-r-pill: 999px;\n  --q-warn: var(--q-warning);\n  --q-warn-bg: var(--q-warning-subtle);\n  --q-danger-bg: var(--q-danger-subtle);\n  --q-brand-ink: var(--q-text-on-brand);\n  --q-shadow-card: var(--q-shadow-pop);\n  --q-shadow-md: var(--q-shadow-pop);\n  --q-fs-title-lg: var(--q-fs-headline);\n  --q-lh-title-lg: 28px;\n  --q-lh-title-sm: 22px;\n  --q-dur-fast: var(--q-dur-1);\n  --q-skeleton: var(--q-shimmer-grad);\n  color-scheme: light;\n}\n\n.dark,\nhtml.dark,\nhtml.dark body,\nbody.dark,\n.q-root[data-theme="dark"],\n[data-theme="dark"],\n[data-theme="dark"] body,\n[data-color-scheme="dark"],\n[data-color-scheme="dark"] body,\n[data-color-mode="dark"],\n[data-color-mode="dark"] body,\n[data-ds-theme-source="dark"],\n[data-ds-theme-source="dark"] body,\n[data-ds-dark-theme],\n[data-ds-dark-theme] body,\n:root[data-q-theme="dark"],\n:root[data-q-theme="dark"] body {\n  --q-bg: var(--dsw-alias-bg-base, #111515);\n  --q-surface-1: var(--dsw-alias-bg-layer-1, #161B1B);\n  --q-surface-2: var(--dsw-alias-bg-layer-2, #1C2221);\n  --q-surface-3: var(--dsw-alias-bg-layer-3, #232A29);\n  --q-overlay: #1A1F1F;\n  --q-scrim: rgba(0, 0, 0, 0.56);\n\n  --q-text-1: var(--dsw-alias-label-primary, #E7EBEA);\n  --q-text-2: var(--dsw-alias-label-secondary, #A6AFAD);\n  --q-text-3: var(--dsw-alias-label-tertiary, #7D8785);\n  --q-text-disabled: #566060;\n  --q-text-on-brand: #06201B;\n\n  --q-line: var(--dsw-alias-border-l3, rgba(255, 255, 255, 0.08));\n  --q-line-strong: var(--dsw-alias-border-l2, rgba(255, 255, 255, 0.15));\n  --q-split-divider: rgba(6, 32, 27, 0.22);\n\n  --q-brand: #3FB29E;\n  --q-brand-hover: #5CC2B0;\n  --q-brand-press: #2E9886;\n  --q-brand-subtle: rgba(63, 178, 158, 0.14);\n  --q-brand-text: #6CCAB8;\n  --q-focus: 0 0 0 3px rgba(63, 178, 158, 0.32);\n\n  --q-danger: #F0796F;\n  --q-danger-subtle: rgba(240, 121, 111, 0.14);\n  --q-warning: #E2A54A;\n  --q-warning-subtle: rgba(226, 165, 74, 0.14);\n\n  --q-dot-idle: #6B7573;\n  --q-dot-active: #3FB29E;\n  --q-dot-done: #A6AFAD;\n  --q-dot-warn: #E2A54A;\n  --q-dot-danger: #F0796F;\n\n  --q-glass-bg: rgba(24, 30, 30, 0.84);\n  --q-glass-blur: blur(14px);\n  --q-border-luminous: rgba(92, 194, 176, 0.24);\n  --q-glow-ambient: radial-gradient(640px 140px at 14% 0%, rgba(63, 178, 158, 0.14), transparent 72%);\n  --q-shadow-elevated: 0 0 0 1px rgba(255, 255, 255, 0.09), 0 16px 40px -6px rgba(0, 0, 0, 0.54), 0 4px 12px -2px rgba(0, 0, 0, 0.34);\n  --q-shimmer-grad: linear-gradient(90deg, #1C2221 0%, #283130 45%, #1C2221 90%);\n  --q-luminous-inset: inset 0 1px 0 rgba(255, 255, 255, 0.08);\n  --q-shadow-seg: 0 1px 3px rgba(0, 0, 0, 0.42);\n  --q-shadow-pop: 0 0 0 1px rgba(255, 255, 255, 0.09), 0 10px 28px rgba(0, 0, 0, 0.48);\n  --q-shadow-drawer: 0 0 0 1px rgba(255, 255, 255, 0.09), -18px 0 44px rgba(0, 0, 0, 0.52);\n  --q-shadow-modal: 0 0 0 1px rgba(255, 255, 255, 0.10), 0 24px 68px rgba(0, 0, 0, 0.60);\n\n  --q-av-bg-0: rgba(63, 178, 158, 0.18); --q-av-fg-0: #7AD6C5;\n  --q-av-bg-1: rgba(111, 155, 171, 0.20); --q-av-fg-1: #B4D2DE;\n  --q-av-bg-2: rgba(201, 168, 104, 0.18); --q-av-fg-2: #E2C995;\n  --q-av-bg-3: rgba(156, 136, 174, 0.20); --q-av-fg-3: #D0C2DE;\n  --q-av-bg-4: rgba(157, 170, 116, 0.18); --q-av-fg-4: #C7D4A3;\n  --q-av-bg-5: rgba(166, 175, 173, 0.16); --q-av-fg-5: #CFD6D5;\n\n  --q-chart-1: #4CC3AE;\n  --q-chart-2: #6F9BAB;\n  --q-chart-3: #C9A868;\n  --q-chart-4: #9C88AE;\n  --q-chart-5: #9DAA74;\n  --q-chart-6: #5C7470;\n  --q-chart-grid: rgba(255, 255, 255, 0.07);\n  color-scheme: dark;\n}\n\n/* 青衡设计系统排版基线与双态布局骨架 */\n.q-root,\n.q-portal-root {\n  font-family: var(--q-font);\n  font-size: var(--q-fs-body);\n  line-height: 22px;\n  color: var(--q-text-1);\n  font-feature-settings: "tnum" 1;\n  -webkit-font-smoothing: antialiased;\n  box-sizing: border-box;\n}\n\n.q-root *,\n.q-root *::before,\n.q-root *::after,\n.q-portal-root *,\n.q-portal-root *::before,\n.q-portal-root *::after {\n  box-sizing: border-box;\n}\n\n.q-root {\n  width: 100%;\n  min-height: 100%;\n  background: var(--q-bg);\n}\n\nbody:not(.q-root) > .q-root,\n.q-root--overlay,\n#q-portal-host {\n  position: static;\n  width: 0;\n  height: 0;\n  min-height: 0;\n  margin: 0;\n  padding: 0;\n  border: 0;\n  overflow: visible;\n  background: transparent;\n}\n\n.q-page {\n  width: 100%;\n  max-width: 1440px;\n  margin: 0 auto;\n  padding: var(--q-space-6) var(--q-space-8) var(--q-space-10);\n}\n\n@media (max-width: 1024px) {\n  .q-page {\n    padding: var(--q-space-5) var(--q-space-5) var(--q-space-8);\n  }\n}\n\n/* 阅读与创作态版心（约 40 汉字/行） */\n.q-canvas-read {\n  width: 100%;\n  max-width: 720px;\n  margin: 0 auto;\n}\n\n.q-canvas-read--wide {\n  width: 100%;\n  max-width: 760px;\n  margin: 0 auto;\n}\n\n.q-prose {\n  font-size: var(--q-fs-read);\n  line-height: 26px;\n  color: var(--q-text-1);\n  text-wrap: pretty;\n  word-break: break-word;\n  white-space: pre-wrap;\n}\n\n.q-prose--lg {\n  font-size: var(--q-fs-read-lg);\n  line-height: 28px;\n}\n\n.q-prose p + p {\n  margin-top: var(--q-space-3);\n}\n\n.q-prose table:not(.q-table),\n.q-modal__body table:not(.q-table),\n.q-drawer__body table:not(.q-table) {\n  width: 100%;\n  margin: var(--q-space-3) 0;\n  border-collapse: collapse;\n  border-spacing: 0;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  font-variant-numeric: tabular-nums;\n  white-space: normal;\n}\n\n.q-prose table:not(.q-table) th,\n.q-prose table:not(.q-table) td,\n.q-modal__body table:not(.q-table) th,\n.q-modal__body table:not(.q-table) td,\n.q-drawer__body table:not(.q-table) th,\n.q-drawer__body table:not(.q-table) td {\n  padding: 8px 12px;\n  border: 1px solid var(--q-line);\n  vertical-align: middle;\n  box-sizing: border-box;\n}\n\n.q-prose table:not(.q-table) th:not([align]):not([style*="text-align"]),\n.q-prose table:not(.q-table) td:not([align]):not([style*="text-align"]),\n.q-modal__body table:not(.q-table) th:not([align]):not([style*="text-align"]),\n.q-modal__body table:not(.q-table) td:not([align]):not([style*="text-align"]),\n.q-drawer__body table:not(.q-table) th:not([align]):not([style*="text-align"]),\n.q-drawer__body table:not(.q-table) td:not([align]):not([style*="text-align"]) {\n  text-align: left;\n}\n\n.q-prose table:not(.q-table) th,\n.q-modal__body table:not(.q-table) th,\n.q-drawer__body table:not(.q-table) th {\n  background: var(--q-surface-1);\n  font: 600 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-2);\n  white-space: nowrap;\n}\n\n.q-page-head {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-4);\n  margin-bottom: var(--q-space-5);\n  padding: var(--q-space-2) 0;\n  background-image: var(--q-glow-ambient);\n  flex-wrap: wrap;\n}\n\n.q-topbar-ambient {\n  background-color: var(--q-glass-bg);\n  background-image: var(--q-glow-ambient);\n  backdrop-filter: blur(14px);\n  -webkit-backdrop-filter: blur(14px);\n  border-bottom: 1px solid var(--q-border-luminous);\n}\n\n.q-page-title {\n  margin: 0;\n  font-size: var(--q-fs-headline);\n  line-height: 28px;\n  font-weight: 600;\n  color: var(--q-text-1);\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-2);\n}\n\n.q-page-meta {\n  margin-top: 2px;\n  font-size: var(--q-fs-caption);\n  line-height: 18px;\n  color: var(--q-text-3);\n}\n\n.q-section {\n  margin-top: var(--q-space-8);\n}\n\n.q-section:first-child {\n  margin-top: 0;\n}\n\n.q-section-head {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  margin-bottom: var(--q-space-3);\n  flex-wrap: wrap;\n}\n\n.q-section-title {\n  margin: 0;\n  font-size: var(--q-fs-title-sm);\n  line-height: 22px;\n  font-weight: 600;\n  color: var(--q-text-1);\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-2);\n}\n\n/* 表面面板与青衡 2.0 景深微光卡片 */\n.q-panel {\n  background: var(--q-surface-1);\n  border: 1px solid var(--q-line);\n  box-shadow: var(--q-luminous-inset);\n  border-radius: var(--q-radius-lg);\n  padding: var(--q-space-6);\n  transition: transform var(--q-dur-2) var(--q-ease), opacity var(--q-dur-2) var(--q-ease), box-shadow var(--q-dur-2) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);\n}\n\n.q-card {\n  background: var(--q-surface-0);\n  border: 1px solid var(--q-line);\n  border-radius: var(--q-radius-lg);\n  box-shadow: var(--q-luminous-inset);\n  padding: var(--q-space-4) var(--q-space-5);\n  will-change: transform, opacity;\n  transition: transform var(--q-dur-2) var(--q-ease), opacity var(--q-dur-2) var(--q-ease), box-shadow var(--q-dur-2) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);\n}\n\n.q-card--interactive:hover {\n  transform: translateY(-1px);\n  border-color: var(--q-border-luminous);\n  box-shadow: var(--q-shadow-elevated);\n}\n\n.q-panel--compact {\n  padding: var(--q-space-4) var(--q-space-5);\n}\n\n.q-panel--highlight {\n  background: var(--q-brand-subtle);\n  border: 1px solid var(--q-border-luminous);\n  border-radius: var(--q-radius-lg);\n  padding: var(--q-space-5);\n}\n\n.q-toolbar {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  margin-bottom: var(--q-space-4);\n  flex-wrap: wrap;\n}\n\n.q-toolbar__group {\n  display: flex;\n  align-items: center;\n  gap: var(--q-space-2);\n  flex-wrap: wrap;\n}\n\n.q-code {\n  font-family: var(--q-font-mono);\n  font-size: var(--q-fs-caption);\n  line-height: 18px;\n  color: var(--q-text-3);\n  font-weight: 400;\n  white-space: nowrap;\n}\n\n.q-mono {\n  font-family: var(--q-font-mono);\n  font-variant-numeric: tabular-nums;\n}\n\n.q-sep {\n  color: var(--q-text-3);\n  margin: 0 var(--q-space-1);\n  user-select: none;\n}\n\n.q-nowrap {\n  white-space: nowrap;\n}\n\n.q-muted {\n  color: var(--q-text-2);\n}\n\n.q-subtle {\n  color: var(--q-text-3);\n  font-size: var(--q-fs-caption);\n  line-height: 18px;\n}\n\n@media (prefers-reduced-motion: reduce) {\n  .q-root *,\n  .q-portal-root * {\n    transition-duration: 0ms !important;\n    animation: none !important;\n  }\n}\n\n/* 青衡设计系统核心组件样式（q-* 命名空间，100% 令牌驱动） */\n\n/* 1. Button & IconButton */\n.q-btn {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  gap: 6px;\n  font: 500 var(--q-fs-body)/22px var(--q-font);\n  border: 1px solid transparent;\n  border-radius: var(--q-radius-md);\n  cursor: pointer;\n  white-space: nowrap;\n  text-decoration: none;\n  flex-shrink: 0;\n  will-change: transform, opacity;\n  transition: transform var(--q-dur-1) var(--q-ease), opacity var(--q-dur-1) var(--q-ease), background var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);\n}\n.q-btn:active:not([disabled]):not([aria-busy="true"]) {\n  transform: scale(0.985);\n}\n.q-btn--sm { height: 28px; padding: 0 10px; font-size: var(--q-fs-body-sm); line-height: 20px; border-radius: var(--q-radius-sm); }\n.q-btn--md { height: 32px; padding: 0 12px; }\n.q-btn--lg { height: 36px; padding: 0 16px; }\n\n.q-btn--primary { background: var(--q-brand); color: var(--q-text-on-brand); border-color: var(--q-border-luminous); box-shadow: var(--q-luminous-inset); }\n.q-btn--primary:hover { background: var(--q-brand-hover); }\n.q-btn--primary:active { background: var(--q-brand-press); }\n\n.q-btn--secondary { background: var(--q-surface-2); color: var(--q-text-1); border-color: var(--q-line); box-shadow: var(--q-luminous-inset); }\n.q-btn--secondary:hover { background: var(--q-surface-3); border-color: var(--q-border-luminous); }\n\n.q-btn--ghost { background: transparent; color: var(--q-text-2); }\n.q-btn--ghost:hover { background: var(--q-surface-2); color: var(--q-text-1); }\n\n.q-btn--danger { background: transparent; color: var(--q-danger); }\n.q-btn--danger:hover { background: var(--q-danger-subtle); }\n\n.q-btn--danger-solid { background: var(--q-danger); color: var(--q-gray-0); }\n.q-btn--danger-solid:hover { opacity: 0.92; }\n\n.q-split-btn {\n  display: inline-flex;\n  align-items: stretch;\n  flex-shrink: 0;\n}\n.q-split-btn .q-btn:focus-visible {\n  position: relative;\n  z-index: 1;\n}\n.q-split-btn__main {\n  border-top-right-radius: 0 !important;\n  border-bottom-right-radius: 0 !important;\n  border-right-color: var(--q-split-divider) !important;\n}\n.q-split-btn__caret {\n  border-top-left-radius: 0 !important;\n  border-bottom-left-radius: 0 !important;\n  border-left: 0 !important;\n  padding-left: 6px !important;\n  padding-right: 7px !important;\n  min-width: 26px;\n}\n.q-split-btn__caret > span {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n}\n\n.q-btn:focus-visible,\n.q-icon-btn:focus-visible {\n  outline: none;\n  box-shadow: var(--q-focus);\n}\n\n.q-btn[disabled],\n.q-btn[aria-disabled="true"],\n.q-btn[aria-busy="true"],\n.q-icon-btn[disabled],\n.q-icon-btn[aria-disabled="true"] {\n  opacity: 0.45;\n  filter: grayscale(0.45);\n  cursor: not-allowed;\n  pointer-events: none;\n  box-shadow: none;\n}\n\n.q-icon {\n  display: inline-block;\n  vertical-align: middle;\n  flex-shrink: 0;\n}\n\n.q-spin {\n  width: 14px;\n  height: 14px;\n  border: 1.75px solid currentColor;\n  border-right-color: transparent;\n  border-radius: 999px;\n  animation: q-spin 0.65s linear infinite;\n  flex-shrink: 0;\n}\n\n@keyframes q-spin {\n  to { transform: rotate(360deg); }\n}\n\n.q-icon-btn {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  width: 32px;\n  height: 32px;\n  padding: 0;\n  border: 0;\n  border-radius: var(--q-radius-md);\n  background: transparent;\n  color: var(--q-text-3);\n  cursor: pointer;\n  flex-shrink: 0;\n  transition: background var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease);\n}\n.q-icon-btn--sm { width: 28px; height: 28px; border-radius: var(--q-radius-sm); }\n.q-icon-btn:hover { background: var(--q-surface-2); color: var(--q-text-1); }\n\n/* 2. Input / Search / Textarea / Field */\n.q-input {\n  height: 32px;\n  width: 100%;\n  padding: 0 12px;\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  background: var(--q-bg);\n  border: 1px solid var(--q-line-strong);\n  border-radius: var(--q-radius-md);\n  transition: border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease), width var(--q-dur-2) var(--q-ease);\n}\n.q-input--sm { height: 28px; padding: 0 10px; font-size: var(--q-fs-body-sm); border-radius: var(--q-radius-sm); }\nselect.q-input {\n  white-space: nowrap;\n  overflow: hidden;\n  text-overflow: ellipsis;\n  padding-right: 26px;\n  line-height: normal;\n}\n.q-input::placeholder,\n.q-textarea::placeholder { color: var(--q-text-3); }\n.q-input:hover,\n.q-textarea:hover { border-color: var(--q-border-luminous); }\n.q-input:focus,\n.q-textarea:focus { outline: none; border-color: var(--q-brand); box-shadow: var(--q-focus); }\n.q-input[aria-invalid="true"],\n.q-textarea[aria-invalid="true"] { border-color: var(--q-danger); }\n.q-input[readonly],\n.q-input[disabled],\n.q-textarea[readonly],\n.q-textarea[disabled] {\n  background: var(--q-surface-1);\n  color: var(--q-text-2);\n}\n\n.q-search-wrap {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  width: 240px;\n  max-width: 100%;\n  transition: width var(--q-dur-2) var(--q-ease);\n}\n.q-search-wrap:focus-within { width: 300px; }\n.q-search-wrap__icon {\n  position: absolute;\n  left: 10px;\n  color: var(--q-text-3);\n  pointer-events: none;\n}\n.q-search-wrap .q-input { padding-left: 32px; padding-right: 28px; }\n.q-search-wrap__clear {\n  position: absolute;\n  right: 4px;\n  width: 22px;\n  height: 22px;\n  border: 0;\n  border-radius: var(--q-radius-xs);\n  background: transparent;\n  color: var(--q-text-3);\n  cursor: pointer;\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n}\n.q-search-wrap__clear:hover { color: var(--q-text-1); background: var(--q-surface-2); }\n\n.q-textarea {\n  width: 100%;\n  min-height: 88px;\n  padding: 8px 12px;\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  background: var(--q-bg);\n  border: 1px solid var(--q-line-strong);\n  border-radius: var(--q-radius-md);\n  resize: vertical;\n  transition: border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);\n}\n.q-textarea--read {\n  font-size: var(--q-fs-read);\n  line-height: 26px;\n  padding: 12px 16px;\n  min-height: 160px;\n}\n.q-textarea--doc {\n  font-size: var(--q-fs-read-lg);\n  line-height: 28px;\n  padding: 16px 20px;\n  min-height: 360px;\n}\n\n.q-field { display: grid; gap: 6px; margin-bottom: var(--q-space-5); }\n.q-field:last-child { margin-bottom: 0; }\n.q-form-grid { display: grid; gap: 12px; align-items: end; }\n.q-form-grid > .q-field { margin-bottom: 0; }\n.q-field__label {\n  font: 500 var(--q-fs-body-sm)/20px var(--q-font);\n  min-height: 20px;\n  color: var(--q-text-2);\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n}\n.q-field__hint { font: 400 var(--q-fs-caption)/18px var(--q-font); color: var(--q-text-3); }\n.q-field__error { font: 400 var(--q-fs-caption)/18px var(--q-font); color: var(--q-danger); }\n\n/* 3. Popover / Combobox / DropdownMenu */\n.q-combo { position: relative; display: inline-block; width: 100%; min-width: 140px; }\n.q-combo--inline { width: auto; min-width: 148px; }\n.q-combo__trigger {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: 8px;\n  text-align: left;\n  cursor: pointer;\n}\n.q-combo__value {\n  overflow: hidden;\n  text-overflow: ellipsis;\n  white-space: nowrap;\n  flex: 1;\n  min-width: 0;\n}\n.q-combo__placeholder { color: var(--q-text-3); }\n.q-combo__meta { color: var(--q-text-3); font-size: var(--q-fs-caption); }\n\n.q-pop {\n  background: var(--q-glass-bg);\n  backdrop-filter: blur(14px);\n  -webkit-backdrop-filter: blur(14px);\n  border: 1px solid var(--q-border-luminous);\n  color: var(--q-text-1);\n  border-radius: var(--q-radius-md);\n  box-shadow: var(--q-shadow-elevated);\n  padding: 4px;\n  max-height: 320px;\n  overflow-y: auto;\n  overscroll-behavior: contain;\n  z-index: 1200;\n  animation: q-zoom-in var(--q-dur-1) var(--q-ease);\n}\n.q-combo__search-box { padding: 4px 4px 6px; position: sticky; top: 0; background: var(--q-glass-bg); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); z-index: 1; }\n.q-combo__group {\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  padding: 8px 8px 4px;\n}\n.q-combo__option {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: 12px;\n  min-height: 32px;\n  padding: 4px 8px;\n  border-radius: var(--q-radius-sm);\n  font-size: var(--q-fs-body);\n  line-height: 20px;\n  color: var(--q-text-1);\n  cursor: pointer;\n  border: 0;\n  width: 100%;\n  background: transparent;\n  text-align: left;\n}\n.q-combo__option:hover,\n.q-combo__option[data-active="true"] { background: var(--q-surface-2); }\n.q-combo__option[aria-selected="true"] { color: var(--q-brand-text); font-weight: 500; background: var(--q-brand-subtle); }\n.q-combo__option-sub { font-size: var(--q-fs-caption); color: var(--q-text-3); white-space: nowrap; }\n\n.q-menu-item {\n  display: flex;\n  align-items: center;\n  gap: 8px;\n  width: 100%;\n  height: 32px;\n  padding: 0 10px;\n  border: 0;\n  border-radius: var(--q-radius-sm);\n  background: transparent;\n  color: var(--q-text-1);\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  cursor: pointer;\n  text-align: left;\n  white-space: nowrap;\n}\n.q-menu-item:hover { background: var(--q-surface-2); }\n.q-menu-item[data-tone="danger"] { color: var(--q-danger); }\n.q-menu-item[data-tone="danger"]:hover { background: var(--q-danger-subtle); }\n.q-menu-sep { height: 1px; background: var(--q-line); margin: 4px 0; }\n.q-menu-footer {\n  margin-top: 4px;\n  padding: 5px 10px 3px;\n  border-top: 1px solid var(--q-line);\n  font: 400 11.5px/16px var(--q-font);\n  color: var(--q-text-3);\n  white-space: nowrap;\n}\n\n/* 4. Tabs & Segmented */\n.q-tabs {\n  display: flex;\n  align-items: center;\n  gap: var(--q-space-6);\n  border-bottom: 1px solid var(--q-line);\n  margin-bottom: var(--q-space-5);\n  overflow-x: auto;\n  overflow-y: hidden;\n  scrollbar-width: none;\n}\n.q-tabs::-webkit-scrollbar { display: none; }\n.q-tabs--sm { gap: var(--q-space-4); margin-bottom: var(--q-space-3); }\n.q-tab {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  padding: 10px 0;\n  border: 0;\n  background: transparent;\n  font: 500 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-2);\n  cursor: pointer;\n  white-space: nowrap;\n  flex-shrink: 0;\n  transition: color var(--q-dur-1) var(--q-ease);\n}\n.q-tabs--sm .q-tab { font-size: var(--q-fs-body-sm); padding: 8px 0; }\n.q-tab:hover { color: var(--q-text-1); }\n.q-tab[aria-selected="true"] { color: var(--q-text-1); font-weight: 600; }\n.q-tab[aria-selected="true"]::after {\n  content: "";\n  position: absolute;\n  left: 0;\n  right: 0;\n  bottom: 0;\n  height: 2px;\n  background: var(--q-brand);\n  border-radius: 2px;\n}\n\n.q-seg {\n  display: inline-flex;\n  align-items: center;\n  gap: 2px;\n  padding: 2px;\n  background: var(--q-surface-2);\n  border: 1px solid var(--q-line);\n  border-radius: var(--q-radius-md);\n}\n.q-seg__item {\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  height: 28px;\n  padding: 0 12px;\n  border: 1px solid transparent;\n  border-radius: var(--q-radius-sm);\n  background: transparent;\n  color: var(--q-text-2);\n  font: 500 var(--q-fs-body-sm)/20px var(--q-font);\n  cursor: pointer;\n  white-space: nowrap;\n  will-change: transform, opacity;\n  transition: transform var(--q-dur-1) var(--q-ease), opacity var(--q-dur-1) var(--q-ease), background var(--q-dur-1) var(--q-ease), color var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease), box-shadow var(--q-dur-1) var(--q-ease);\n}\n.q-seg__item:hover { color: var(--q-text-1); }\n.q-seg__item[aria-pressed="true"],\n.q-seg__item[aria-selected="true"] {\n  background: var(--q-bg);\n  color: var(--q-brand-text);\n  border-color: var(--q-border-luminous);\n  box-shadow: var(--q-shadow-seg), var(--q-luminous-inset);\n}\n\n/* 5. StatusDot / Tag / CountBadge */\n.q-status {\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  white-space: nowrap;\n}\n.q-status__dot {\n  width: 6px;\n  height: 6px;\n  border-radius: 999px;\n  background: var(--q-dot-idle);\n  flex-shrink: 0;\n}\n.q-status[data-tone="active"],\n.q-status[data-tone="ok"] { color: var(--q-text-1); }\n.q-status[data-tone="active"] .q-status__dot,\n.q-status[data-tone="ok"] .q-status__dot { background: var(--q-dot-active); }\n.q-status[data-tone="done"] { color: var(--q-text-2); }\n.q-status[data-tone="done"] .q-status__dot { background: var(--q-dot-done); }\n.q-status[data-tone="warn"] { color: var(--q-warning); }\n.q-status[data-tone="warn"] .q-status__dot { background: var(--q-dot-warn); }\n.q-status[data-tone="danger"] { color: var(--q-danger); font-weight: 500; }\n.q-status[data-tone="danger"] .q-status__dot { background: var(--q-dot-danger); }\n\n.q-tag {\n  display: inline-flex;\n  align-items: center;\n  gap: 4px;\n  height: 22px;\n  padding: 0 8px;\n  border-radius: var(--q-radius-xs);\n  background: var(--q-surface-2);\n  color: var(--q-text-2);\n  font: 400 var(--q-fs-caption)/22px var(--q-font);\n  white-space: nowrap;\n}\n.q-tag[data-tone="brand"],\n.q-tag[data-tone="ok"],\n.q-tag[data-tone="active"] {\n  background: var(--q-brand-subtle);\n  color: var(--q-brand-text);\n}\n.q-tag[data-tone="warn"] {\n  background: var(--q-warning-subtle);\n  color: var(--q-warning);\n}\n.q-tag[data-tone="danger"] {\n  background: var(--q-danger-subtle);\n  color: var(--q-danger);\n}\n.q-tag__rm {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  width: 16px;\n  height: 16px;\n  padding: 0;\n  margin-right: -4px;\n  border: 0;\n  border-radius: var(--q-radius-xs);\n  background: transparent;\n  color: var(--q-text-3);\n  cursor: pointer;\n}\n.q-tag__rm:hover { color: var(--q-text-1); background: var(--q-surface-3); }\n\n.q-count {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  min-width: 18px;\n  height: 18px;\n  padding: 0 5px;\n  border-radius: 999px;\n  background: var(--q-surface-3);\n  color: var(--q-text-2);\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  font-variant-numeric: tabular-nums;\n}\n.q-count[data-tone="danger"] { background: var(--q-danger); color: var(--q-gray-0); }\n.q-count[data-tone="warn"] { background: var(--q-warning-subtle); color: var(--q-warning); }\n.q-count[data-tone="brand"] { background: var(--q-brand-subtle); color: var(--q-brand-text); }\n.q-count[hidden] { display: none; }\n\n/* 6. DataTable（无外框，固定右侧操作列 + 响应式列优先级） */\n.q-table-wrap {\n  width: 100%;\n  overflow-x: auto;\n  scrollbar-gutter: stable;\n}\n.q-table {\n  width: 100%;\n  border-collapse: separate;\n  border-spacing: 0;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  font-variant-numeric: tabular-nums;\n  color: var(--q-text-1);\n}\n.q-table th,\n.q-table td {\n  box-sizing: border-box;\n}\n.q-table th {\n  position: sticky;\n  top: 0;\n  z-index: 2;\n  background: var(--q-bg);\n  height: 38px;\n  padding: 0 12px;\n  text-align: left;\n  vertical-align: middle;\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  border-bottom: 1px solid var(--q-line);\n  white-space: nowrap;\n}\n.q-table td {\n  padding: 12px;\n  text-align: left;\n  border-bottom: 1px solid var(--q-line);\n  vertical-align: middle;\n}\n.q-table--compact td { padding: 8px 12px; }\n.q-table tfoot th,\n.q-table tfoot td {\n  padding: 10px 12px;\n  text-align: left;\n  background: var(--q-surface-1);\n  font-weight: 600;\n  color: var(--q-text-1);\n  border-top: 1px solid var(--q-line-strong);\n  border-bottom: 1px solid var(--q-line);\n  vertical-align: middle;\n}\n.q-table--compact tfoot th,\n.q-table--compact tfoot td { padding: 8px 12px; }\n.q-table th > svg,\n.q-table td > svg {\n  vertical-align: middle;\n}\n.q-table input[type="checkbox"],\n.q-table input[type="radio"] {\n  width: 16px;\n  height: 16px;\n  margin: 0;\n  vertical-align: middle;\n  accent-color: var(--q-brand);\n  cursor: pointer;\n}\n.q-row { transition: background var(--q-dur-1) var(--q-ease); }\n.q-row--clickable { cursor: pointer; }\n.q-row:hover td { background: var(--q-surface-1); }\n.q-row[aria-selected="true"] td,\n.q-row[aria-selected="true"] td.q-col-actions { background: var(--q-brand-subtle); }\n\n.q-cell-title {\n  font: 500 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  display: -webkit-box;\n  -webkit-line-clamp: 2;\n  -webkit-box-orient: vertical;\n  overflow: hidden;\n}\n.q-cell-meta {\n  margin-top: 2px;\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  display: flex;\n  align-items: center;\n  gap: 6px;\n  flex-wrap: wrap;\n}\n.q-col-main { min-width: 280px; }\n.q-col-person { min-width: 76px; white-space: nowrap; }\n.q-col-status { min-width: 160px; white-space: nowrap; }\n.q-table th.q-col-num,\n.q-table td.q-col-num,\n.q-col-num {\n  text-align: right;\n  font-variant-numeric: tabular-nums;\n  white-space: nowrap;\n}\n.q-table th.q-col-center,\n.q-table td.q-col-center,\n.q-col-center {\n  text-align: center;\n  white-space: nowrap;\n}\n.q-table th.q-col-check,\n.q-table td.q-col-check,\n.q-col-check {\n  width: 40px;\n  min-width: 40px;\n  max-width: 40px;\n  padding-left: 10px;\n  padding-right: 10px;\n  text-align: center;\n  vertical-align: middle;\n}\n.q-table th.q-col-actions,\n.q-table td.q-col-actions,\n.q-col-actions {\n  position: sticky;\n  right: 0;\n  width: 1%;\n  white-space: nowrap;\n  background: var(--q-bg);\n  text-align: right;\n  vertical-align: middle;\n}\n.q-table th.q-col-actions {\n  z-index: 3;\n}\n.q-card .q-table th,\n.q-card .q-table th.q-col-actions,\n.q-card .q-table td.q-col-actions {\n  background: var(--q-surface-0);\n}\n.q-card .q-row:hover td,\n.q-card .q-row:hover td.q-col-actions {\n  background: var(--q-surface-1);\n}\n.q-panel .q-table th,\n.q-panel .q-table th.q-col-actions,\n.q-panel .q-table td.q-col-actions {\n  background: var(--q-surface-1);\n}\n.q-panel .q-row:hover td,\n.q-panel .q-row:hover td.q-col-actions {\n  background: var(--q-surface-2);\n}\n.q-table td.q-col-actions > div,\n.q-actions {\n  display: inline-flex;\n  align-items: center;\n  justify-content: flex-end;\n  gap: 6px;\n  flex-wrap: nowrap;\n  white-space: nowrap;\n}\n.q-table td.q-col-actions .q-btn {\n  flex-shrink: 0;\n  white-space: nowrap;\n}\n.q-row:hover .q-col-actions { background: var(--q-surface-1); }\n.q-col-actions--hover .q-btn,\n.q-col-actions--hover .q-icon-btn { opacity: 0; transition: opacity var(--q-dur-1) var(--q-ease); }\n.q-row:hover .q-col-actions--hover .q-btn,\n.q-row:hover .q-col-actions--hover .q-icon-btn,\n.q-row:focus-within .q-col-actions--hover .q-btn,\n.q-row:focus-within .q-col-actions--hover .q-icon-btn,\n.q-col-actions[data-always="true"] .q-btn { opacity: 1; }\n@media (hover: none) {\n  .q-col-actions--hover .q-btn,\n  .q-col-actions--hover .q-icon-btn { opacity: 1; }\n}\n@media (max-width: 1100px) {\n  .q-table [data-pri="3"] { display: none; }\n}\n@media (max-width: 900px) {\n  .q-table [data-pri="2"] { display: none; }\n  .q-table th.q-col-actions,\n  .q-table td.q-col-actions,\n  .q-col-actions {\n    position: static;\n    right: auto;\n  }\n}\n\n/* 行内计数筛选器（台账工具栏） */\n.q-count-filters {\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-3);\n  flex-wrap: wrap;\n}\n.q-count-filter {\n  display: inline-flex;\n  align-items: center;\n  gap: 4px;\n  padding: 4px 2px;\n  border: 0;\n  background: transparent;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  cursor: pointer;\n  border-bottom: 2px solid transparent;\n}\n.q-count-filter b { font-weight: 600; color: var(--q-text-1); font-variant-numeric: tabular-nums; }\n.q-count-filter[data-tone="danger"] b { color: var(--q-danger); }\n.q-count-filter[data-tone="warn"] b { color: var(--q-warning); }\n.q-count-filter[aria-pressed="true"] {\n  color: var(--q-brand-text);\n  border-bottom-color: var(--q-brand);\n}\n\n/* 7. Drawer & Modal */\n.q-scrim {\n  position: fixed;\n  top: var(--q-top-banner-h, 0px);\n  right: 0;\n  bottom: 0;\n  left: 0;\n  background: var(--q-scrim);\n  z-index: 1000;\n  animation: q-fade var(--q-dur-2) var(--q-ease);\n}\n.q-scrim--modal {\n  z-index: 1249;\n}\n.q-drawer {\n  position: fixed;\n  top: calc(var(--q-top-banner-h, 0px) + 8px);\n  right: 8px;\n  bottom: 8px;\n  width: var(--q-drawer-m);\n  max-width: calc(100vw - 24px);\n  background: var(--q-glass-bg);\n  backdrop-filter: blur(14px);\n  -webkit-backdrop-filter: blur(14px);\n  border: 1px solid var(--q-border-luminous);\n  color: var(--q-text-1);\n  border-radius: var(--q-radius-lg);\n  box-shadow: var(--q-shadow-drawer);\n  display: flex;\n  flex-direction: column;\n  z-index: 1001;\n  will-change: transform, opacity;\n  animation: q-slide-in var(--q-dur-3) var(--q-ease);\n}\n.q-drawer--s { width: var(--q-drawer-s); }\n.q-drawer--m { width: var(--q-drawer-m); }\n.q-drawer--l { width: var(--q-drawer-l); }\n.q-drawer--xl { width: min(1040px, 76vw); }\n\n.q-drawer__head {\n  position: relative;\n  padding: 20px 24px 16px;\n  background-image: var(--q-glow-ambient);\n  border-bottom: 1px solid var(--q-line);\n}\n.q-drawer__eyebrow {\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  margin-bottom: 4px;\n  display: flex;\n  align-items: center;\n  gap: 6px;\n}\n.q-drawer__title {\n  margin: 0;\n  font: 600 var(--q-fs-title)/24px var(--q-font);\n  color: var(--q-text-1);\n  padding-right: 72px;\n}\n.q-drawer__hold {\n  margin-top: 8px;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  display: flex;\n  align-items: center;\n  gap: 8px;\n  flex-wrap: wrap;\n}\n.q-drawer__hold b { font-weight: 500; color: var(--q-text-1); }\n.q-drawer__tools {\n  position: absolute;\n  top: 16px;\n  right: 16px;\n  display: flex;\n  align-items: center;\n  gap: 4px;\n}\n.q-drawer__body {\n  flex: 1;\n  min-height: 0;\n  overflow-y: auto;\n  overscroll-behavior: contain;\n  padding: 24px;\n}\n.q-drawer__foot {\n  display: flex;\n  align-items: center;\n  justify-content: flex-end;\n  gap: 8px;\n  padding: 12px 24px;\n  border-top: 1px solid var(--q-line);\n  background: var(--q-glass-bg);\n  backdrop-filter: blur(14px);\n  -webkit-backdrop-filter: blur(14px);\n  border-bottom-left-radius: var(--q-radius-lg);\n  border-bottom-right-radius: var(--q-radius-lg);\n}\n\n.q-modal-wrap {\n  position: fixed;\n  top: var(--q-top-banner-h, 0px);\n  right: 0;\n  bottom: 0;\n  left: 0;\n  display: flex;\n  align-items: center;\n  justify-content: center;\n  padding: 16px;\n  z-index: 1250;\n}\n.q-modal {\n  position: relative;\n  width: 400px;\n  max-width: calc(100vw - 32px);\n  max-height: calc(100vh - var(--q-top-banner-h, 0px) - 32px);\n  background: var(--q-glass-bg);\n  backdrop-filter: blur(14px);\n  -webkit-backdrop-filter: blur(14px);\n  border: 1px solid var(--q-border-luminous);\n  color: var(--q-text-1);\n  border-radius: var(--q-radius-lg);\n  box-shadow: var(--q-shadow-modal);\n  display: flex;\n  flex-direction: column;\n  z-index: 1251;\n  will-change: transform, opacity;\n  animation: q-zoom-in var(--q-dur-2) var(--q-ease);\n}\n.q-modal--m { width: 560px; }\n.q-modal--l { width: 720px; }\n.q-modal--xl,\n.q-modal--viewer {\n  width: min(1440px, calc(100vw - 32px));\n  max-width: calc(100vw - 32px);\n  max-height: calc(100vh - var(--q-top-banner-h, 0px) - 32px);\n}\n.q-modal--xl .q-modal__head,\n.q-modal--viewer .q-modal__head {\n  padding: 14px 20px 10px;\n}\n.q-modal--xl .q-modal__body,\n.q-modal--viewer .q-modal__body {\n  padding: 12px 16px;\n  flex: 1 1 auto;\n  display: flex;\n  flex-direction: column;\n}\n.q-modal--xl .q-modal__foot,\n.q-modal--viewer .q-modal__foot {\n  padding: 10px 20px 14px;\n  align-items: center;\n}\n.q-modal__head {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: 12px;\n  padding: 20px 24px 12px;\n  background-image: var(--q-glow-ambient);\n}\n.q-modal__title { margin: 0; font: 600 var(--q-fs-title)/24px var(--q-font); color: var(--q-text-1); }\n.q-modal__body { min-height: 0; padding: 4px 24px 20px; overflow-y: auto; overscroll-behavior: contain; font: 400 var(--q-fs-read)/26px var(--q-font); color: var(--q-text-2); white-space: normal; }\n.q-confirm-body { white-space: pre-wrap; }\n.q-modal__foot { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 24px 20px; }\n\n@keyframes q-fade { from { opacity: 0; } to { opacity: 1; } }\n@keyframes q-slide-in { from { transform: translateX(20px); opacity: 0; } to { transform: none; opacity: 1; } }\n@keyframes q-zoom-in { from { transform: scale(0.97); opacity: 0; } to { transform: none; opacity: 1; } }\n\n/* 8. AttentionStrip / InlineNotice / Toast */\n.q-strip {\n  display: flex;\n  align-items: center;\n  gap: 8px;\n  width: 100%;\n  min-height: 40px;\n  padding: 8px 16px;\n  margin-bottom: var(--q-space-4);\n  border: 0;\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  color: var(--q-text-2);\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  cursor: pointer;\n  text-align: left;\n  transition: background var(--q-dur-1) var(--q-ease);\n}\n.q-strip:hover { background: var(--q-surface-2); }\n.q-strip__go {\n  margin-left: auto;\n  color: var(--q-text-3);\n  display: inline-flex;\n  align-items: center;\n  gap: 2px;\n}\n\n.q-notice {\n  display: flex;\n  align-items: flex-start;\n  gap: 12px;\n  padding: 12px 16px;\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  color: var(--q-text-1);\n  margin-bottom: var(--q-space-4);\n}\n.q-notice > svg,\n.q-notice > .q-notice__icon {\n  flex-shrink: 0;\n}\n.q-notice > .q-notice__icon + div,\n.q-notice > svg + div,\n.q-notice > div:only-child {\n  flex: 1 1 auto;\n  min-width: 0;\n}\n.q-notice > .q-notice__icon + div + div,\n.q-notice > svg + div + div {\n  flex-shrink: 0;\n}\n.q-notice:has(> svg) {\n  display: grid;\n  grid-template-columns: 16px 1fr auto;\n}\n.q-notice:has(> .q-notice__icon) {\n  display: grid;\n  grid-template-columns: 16px 1fr auto;\n}\n.q-notice:not(:has(> .q-notice__icon)) {\n  display: block;\n}\n.q-notice__icon { margin-top: 3px; color: var(--q-text-2); }\n.q-notice[data-tone="danger"] { background: var(--q-danger-subtle); }\n.q-notice[data-tone="danger"] .q-notice__icon,\n.q-notice[data-tone="danger"] .q-notice__title { color: var(--q-danger); }\n.q-notice[data-tone="warn"] { background: var(--q-warning-subtle); }\n.q-notice[data-tone="warn"] .q-notice__icon,\n.q-notice[data-tone="warn"] .q-notice__title { color: var(--q-warning); }\n.q-notice[data-tone="brand"] { background: var(--q-brand-subtle); }\n.q-notice[data-tone="brand"] .q-notice__icon,\n.q-notice[data-tone="brand"] .q-notice__title { color: var(--q-brand-text); }\n.q-notice__title { font: 500 var(--q-fs-body)/22px var(--q-font); color: var(--q-text-1); }\n.q-notice__body { margin-top: 4px; font: 400 var(--q-fs-read)/26px var(--q-font); color: var(--q-text-1); white-space: pre-wrap; }\n\n.q-toast-stack {\n  position: fixed;\n  bottom: 24px;\n  left: 50%;\n  transform: translateX(-50%);\n  display: flex;\n  flex-direction: column;\n  gap: 8px;\n  z-index: 1300;\n  pointer-events: none;\n}\n.q-toast {\n  pointer-events: auto;\n  min-width: 240px;\n  max-width: 480px;\n  padding: 10px 16px;\n  border-radius: var(--q-radius-md);\n  background: var(--q-text-1);\n  color: var(--q-bg);\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  box-shadow: var(--q-shadow-pop);\n  display: flex;\n  align-items: center;\n  gap: 8px;\n}\n.q-toast[data-tone="danger"] { background: var(--q-danger); color: var(--q-gray-0); }\n\n/* 9. MetricStrip（取代七彩顶线 KPI 卡） */\n.q-metrics {\n  display: grid;\n  grid-template-columns: repeat(auto-fit, minmax(136px, 1fr));\n  gap: 12px 0;\n  padding: 4px 0 var(--q-space-5);\n}\n.q-metric {\n  display: flex;\n  flex-direction: column;\n  align-items: flex-start;\n  gap: 4px;\n  padding: 6px 24px;\n  border: 0;\n  border-left: 1px solid var(--q-line);\n  background: transparent;\n  cursor: pointer;\n  text-align: left;\n  font: inherit;\n  border-radius: 0;\n}\n.q-metric--static { cursor: default; }\n.q-metric:first-child { border-left: 0; padding-left: 0; }\n.q-metric__label { font: 400 var(--q-fs-body-sm)/20px var(--q-font); color: var(--q-text-2); }\n.q-metric__value {\n  font: 600 var(--q-fs-display)/36px var(--q-font);\n  color: var(--q-text-1);\n  font-variant-numeric: tabular-nums;\n}\n.q-metric[data-zero="true"] .q-metric__value { color: var(--q-text-3); }\n.q-metric[data-tone="danger"]:not([data-zero="true"]) .q-metric__value { color: var(--q-danger); }\n.q-metric[data-tone="warn"]:not([data-zero="true"]) .q-metric__value { color: var(--q-warning); }\n.q-metric:not(.q-metric--static):hover .q-metric__label { color: var(--q-text-1); }\n.q-metric[aria-pressed="true"] .q-metric__label { color: var(--q-brand-text); font-weight: 500; }\n.q-metric[aria-pressed="true"] .q-metric__value {\n  text-decoration: underline 2px var(--q-brand);\n  text-underline-offset: 6px;\n}\n.q-metric__sub { font: 400 var(--q-fs-caption)/18px var(--q-font); color: var(--q-text-3); }\n\n/* 10. EmptyState & Skeleton */\n.q-empty {\n  display: grid;\n  justify-items: center;\n  gap: 8px;\n  padding: 56px 24px;\n  text-align: center;\n  color: var(--q-text-3);\n}\n.q-empty__title { font: 500 var(--q-fs-body)/22px var(--q-font); color: var(--q-text-1); }\n.q-empty__desc { font: 400 var(--q-fs-body-sm)/20px var(--q-font); color: var(--q-text-2); max-width: 420px; }\n.q-empty__actions { margin-top: 8px; display: flex; gap: 8px; }\n\n.q-skel,\n.q-skeleton {\n  background: var(--q-skeleton, var(--q-shimmer-grad));\n  background-size: 200% 100%;\n  animation: q-shimmer 1.4s linear infinite;\n  border-radius: var(--q-radius-xs);\n}\n@keyframes q-shimmer { to { background-position: -200% 0; } }\n\n/* 11. Timeline（收折流转历史，完整显示意见全文） */\n.q-history { margin-top: var(--q-space-6); }\n.q-history__toggle {\n  display: inline-flex;\n  align-items: center;\n  gap: 6px;\n  padding: 4px 0;\n  border: 0;\n  background: transparent;\n  font: 500 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n  cursor: pointer;\n}\n.q-history__toggle:hover { color: var(--q-text-1); }\n.q-tl { list-style: none; margin: 12px 0 0; padding: 0; }\n.q-tl__item {\n  position: relative;\n  display: grid;\n  grid-template-columns: 96px 1fr;\n  gap: 12px;\n  padding: 0 0 16px 16px;\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-2);\n}\n.q-tl__item::before {\n  content: "";\n  position: absolute;\n  left: 0;\n  top: 7px;\n  width: 6px;\n  height: 6px;\n  border-radius: 999px;\n  background: var(--q-dot-done);\n}\n.q-tl__item::after {\n  content: "";\n  position: absolute;\n  left: 2.5px;\n  top: 17px;\n  bottom: 0;\n  width: 1px;\n  background: var(--q-line);\n}\n.q-tl__item:last-child::after { display: none; }\n.q-tl__item[data-tone="active"]::before { background: var(--q-dot-active); }\n.q-tl__item[data-tone="danger"]::before { background: var(--q-dot-danger); }\n.q-tl__item[data-tone="idle"]::before { background: var(--q-dot-idle); }\n.q-tl__time { color: var(--q-text-3); font-variant-numeric: tabular-nums; font-size: var(--q-fs-caption); }\n.q-tl__main b { font-weight: 500; color: var(--q-text-1); }\n.q-tl__comment {\n  grid-column: 2;\n  margin-top: 4px;\n  font: 400 var(--q-fs-read)/26px var(--q-font);\n  color: var(--q-text-1);\n  white-space: pre-wrap;\n}\n\n/* 12. Avatar / Switch / Dropzone（无虚线） / HelpTip / Diff */\n.q-avatar {\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  width: 32px;\n  height: 32px;\n  border-radius: 999px;\n  font: 600 var(--q-fs-body)/1 var(--q-font);\n  flex-shrink: 0;\n  user-select: none;\n}\n.q-avatar--employee { width: 40px; height: 40px; border-radius: 10px; font-size: var(--q-fs-title-sm); }\n.q-avatar--sm { width: 24px; height: 24px; border-radius: 6px; font-size: var(--q-fs-caption); }\n.q-avatar--employee.q-avatar--sm { width: 24px; height: 24px; border-radius: 6px; font-size: var(--q-fs-caption); }\n.q-avatar[data-slot="0"] { background: var(--q-av-bg-0); color: var(--q-av-fg-0); }\n.q-avatar[data-slot="1"] { background: var(--q-av-bg-1); color: var(--q-av-fg-1); }\n.q-avatar[data-slot="2"] { background: var(--q-av-bg-2); color: var(--q-av-fg-2); }\n.q-avatar[data-slot="3"] { background: var(--q-av-bg-3); color: var(--q-av-fg-3); }\n.q-avatar[data-slot="4"] { background: var(--q-av-bg-4); color: var(--q-av-fg-4); }\n.q-avatar[data-slot="5"] { background: var(--q-av-bg-5); color: var(--q-av-fg-5); }\n\n.q-switch {\n  position: relative;\n  display: inline-flex;\n  align-items: center;\n  width: 28px;\n  height: 16px;\n  padding: 2px;\n  border: 0;\n  border-radius: 999px;\n  background: var(--q-gray-300);\n  cursor: pointer;\n  flex-shrink: 0;\n  transition: background var(--q-dur-1) var(--q-ease);\n}\n.q-switch[aria-checked="true"] { background: var(--q-brand); }\n.q-switch__thumb {\n  width: 12px;\n  height: 12px;\n  border-radius: 999px;\n  background: var(--q-gray-0);\n  transition: transform var(--q-dur-1) var(--q-ease);\n}\n.q-switch[aria-checked="true"] .q-switch__thumb { transform: translateX(12px); }\n.q-switch[disabled] { opacity: 0.45; pointer-events: none; }\n\n.q-check {\n  display: inline-flex;\n  align-items: center;\n  gap: 8px;\n  font: 400 var(--q-fs-body)/22px var(--q-font);\n  color: var(--q-text-1);\n  cursor: pointer;\n}\n.q-check input[type="checkbox"],\n.q-check input[type="radio"] {\n  width: 16px;\n  height: 16px;\n  margin: 0;\n  accent-color: var(--q-brand);\n}\n\n/* 零虚线拖拽上传区 */\n.q-dropzone {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  padding: var(--q-space-4) var(--q-space-5);\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  border: 1px solid transparent;\n  cursor: pointer;\n  transition: background var(--q-dur-1) var(--q-ease), border-color var(--q-dur-1) var(--q-ease);\n}\n.q-dropzone:hover,\n.q-dropzone[data-drag="true"] {\n  background: var(--q-surface-2);\n  border-color: var(--q-brand);\n}\n\n.q-helptip {\n  appearance: none;\n  padding: 0;\n  margin: 0;\n  width: 16px;\n  height: 16px;\n  border: 0;\n  border-radius: var(--q-r-pill);\n  background: transparent;\n  display: inline-flex;\n  align-items: center;\n  justify-content: center;\n  color: var(--q-text-3);\n  cursor: pointer;\n  vertical-align: middle;\n  flex-shrink: 0;\n  transition: color var(--q-dur-1) var(--q-ease), background var(--q-dur-1) var(--q-ease);\n}\n.q-helptip:hover,\n.q-helptip:focus-visible,\n.q-helptip[aria-expanded="true"] {\n  color: var(--q-brand-text);\n  background: var(--q-surface-2);\n  outline: none;\n}\n.q-helptip:focus-visible {\n  box-shadow: var(--q-focus);\n}\n.q-helptip__pop {\n  position: fixed;\n  z-index: 1400;\n  width: max-content;\n  max-width: 300px;\n  padding: 10px 12px;\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  border: 1px solid var(--q-line-strong);\n  color: var(--q-text-1);\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  box-shadow: var(--q-shadow-md);\n  white-space: normal;\n  word-break: break-word;\n  text-align: left;\n}\n\n/* 智能润色 / 智能汇编 前后对比面板 */\n.q-diff {\n  display: grid;\n  grid-template-columns: 1fr 1fr;\n  gap: var(--q-space-4);\n  padding: var(--q-space-4);\n  border-radius: var(--q-radius-md);\n  background: var(--q-surface-1);\n  margin: var(--q-space-3) 0;\n}\n@media (max-width: 760px) {\n  .q-diff { grid-template-columns: 1fr; }\n}\n.q-diff__col { display: flex; flex-direction: column; gap: 6px; min-width: 0; }\n.q-diff__head { font: 500 var(--q-fs-caption)/18px var(--q-font); color: var(--q-text-3); }\n.q-diff__box {\n  padding: 12px;\n  border-radius: var(--q-radius-sm);\n  background: var(--q-bg);\n  font: 400 var(--q-fs-read)/26px var(--q-font);\n  color: var(--q-text-1);\n  white-space: pre-wrap;\n  max-height: 280px;\n  overflow-y: auto;\n}\n.q-diff__box--new { background: var(--q-brand-subtle); }\n\n.q-drawer__body--flush {\n  padding: 0;\n  display: flex;\n  flex-direction: column;\n  overflow: hidden;\n  min-height: 0;\n}\n\n/* 全平台统一文档预览与受控缓冲编辑表面 */\n.q-doc-surface,\n.q-doc-surface__host,\n.q-doc-buffer {\n  flex: 1;\n  display: flex;\n  flex-direction: column;\n  width: 100%;\n  height: 100%;\n  min-height: 480px;\n  background: var(--q-surface-1);\n  position: relative;\n  overflow: hidden;\n}\n\n.q-doc-bar {\n  display: flex;\n  align-items: center;\n  justify-content: space-between;\n  gap: var(--q-space-3);\n  min-height: 40px;\n  padding: 6px var(--q-space-4);\n  background: var(--q-surface-1);\n  border-bottom: 1px solid var(--q-line);\n  flex-shrink: 0;\n}\n\n.q-doc-bar__actions {\n  display: inline-flex;\n  align-items: center;\n  gap: var(--q-space-2);\n  flex-shrink: 0;\n}\n\n.q-doc-stage {\n  flex: 1;\n  min-height: 0;\n  display: flex;\n  flex-direction: column;\n  position: relative;\n  background: var(--q-surface-1);\n}\n\n.q-doc-stage--image {\n  align-items: center;\n  justify-content: center;\n  padding: var(--q-space-5);\n  overflow: auto;\n}\n\n.q-doc-stage--scroll {\n  overflow: auto;\n  background: var(--q-bg);\n}\n\n.q-doc-stage--pages {\n  overflow: auto;\n  background: var(--q-surface-2);\n}\n\n.q-doc-pages {\n  display: flex;\n  flex-direction: column;\n  align-items: center;\n  gap: var(--q-space-5);\n  padding: var(--q-space-5) var(--q-space-4) var(--q-space-8);\n  min-height: 100%;\n}\n\n.q-doc-page-card {\n  margin: 0;\n  display: flex;\n  flex-direction: column;\n  align-items: center;\n  gap: var(--q-space-2);\n  max-width: 100%;\n}\n\n.q-doc-page-img {\n  display: block;\n  width: 100%;\n  height: auto;\n  background: var(--q-gray-0);\n  border: 1px solid var(--q-line);\n  border-radius: var(--q-radius-xs);\n  box-shadow: var(--q-shadow-card);\n}\n\n.q-doc-page-no {\n  font: 400 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-3);\n  font-variant-numeric: tabular-nums;\n}\n\n.q-doc-zoom-meta {\n  font: 500 var(--q-fs-caption)/18px var(--q-font);\n  color: var(--q-text-2);\n  font-variant-numeric: tabular-nums;\n  padding: 0 var(--q-space-1);\n}\n\n.q-doc-frame {\n  flex: 1;\n  width: 100%;\n  height: 100%;\n  border: 0;\n  background: var(--q-bg);\n  transition: opacity var(--q-dur-2) var(--q-ease);\n}\n\n.q-doc-frame--loading {\n  opacity: 0.04;\n}\n\n.q-doc-frame--ready {\n  opacity: 1;\n}\n\n.q-doc-skel {\n  position: absolute;\n  inset: 0;\n  display: flex;\n  align-items: center;\n  justify-content: center;\n  padding: var(--q-space-6);\n  font: 400 var(--q-fs-body-sm)/20px var(--q-font);\n  color: var(--q-text-3);\n  background: var(--q-surface-1);\n  background-image: var(--q-shimmer-grad);\n  background-size: 240% 100%;\n  pointer-events: none;\n  z-index: 1;\n}\n\n.q-doc-image {\n  max-width: 100%;\n  max-height: 100%;\n  object-fit: contain;\n  border-radius: var(--q-radius-sm);\n  box-shadow: var(--q-shadow-card);\n}\n\n.q-doc-text {\n  margin: 0;\n  padding: var(--q-space-5);\n  font: 400 var(--q-fs-body-sm)/22px var(--q-font-mono);\n  color: var(--q-text-1);\n  white-space: pre-wrap;\n  word-break: break-word;\n}\n';

// deploy/instance/ui-kit/src/officeBuffer.js
function extOfPath(nameOrPath) {
  const s = String(nameOrPath || "").trim();
  const base = s.split("/").pop() || s;
  const idx = base.lastIndexOf(".");
  return idx < 0 ? "" : base.slice(idx).toLowerCase();
}
function formatBytes(bytes, { emptyOnZero = false } = {}) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return emptyOnZero ? "" : "0 B";
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}
function resolveJhubSubpath(loc = typeof window !== "undefined" ? window.location : null) {
  if (!loc) return "";
  const m = String(loc.pathname || "").match(/^\/user\/[^/]+/);
  return m ? m[0] : "";
}
function resolveInstanceEndpoint(subPath, loc = typeof window !== "undefined" ? window.location : null) {
  const clean = String(subPath || "").replace(/^\/+/, "");
  const prefix = resolveJhubSubpath(loc);
  return prefix ? `${prefix}/${clean}` : `/${clean}`;
}
function resolveUniverViewerUrl(rawUrl, locale = "zh-CN", loc) {
  if (typeof rawUrl !== "string" || !rawUrl.trim()) return "";
  const prefix = resolveJhubSubpath(loc);
  let url = rawUrl.trim();
  if (prefix && url.startsWith("/univer-viewer")) {
    url = `${prefix}${url}`;
  }
  if (!/[?&]lang=/i.test(url)) {
    url += `${url.includes("?") ? "&" : "?"}lang=${encodeURIComponent(locale)}`;
  }
  return url;
}
function isInspectReadOnlyActive() {
  return Boolean(globalThis.__dshInspectContext && globalThis.__dshInspectContext.active);
}
async function mountOfficeBuffer(container, {
  bytes,
  name = "文稿.docx",
  readOnly = false,
  sheet = "",
  range = "",
  onDirty = () => {
  },
  onSave,
  onError = () => {
  },
  pollIntervalMs = 1500,
  timeoutMs = 3e4,
  fetchImpl = typeof fetch === "function" ? fetch.bind(globalThis) : null
} = {}) {
  if (!container || typeof container.appendChild !== "function") {
    throw new TypeError("文档编辑器需要有效的 HTML 容器节点");
  }
  const normalizedBytes = bytes instanceof Uint8Array ? bytes : bytes instanceof ArrayBuffer ? new Uint8Array(bytes) : null;
  const ext = extOfPath(name) || ".docx";
  const needsPkHeader = ext === ".docx" || ext === ".xlsx" || ext === ".pptx";
  const minLen = ext === ".csv" || ext === ".tsv" ? 1 : 4;
  if (!normalizedBytes || normalizedBytes.length < minLen || needsPkHeader && (normalizedBytes[0] !== 80 || normalizedBytes[1] !== 75)) {
    throw new TypeError("文档编辑器需要有效的 Office 文稿字节流");
  }
  if (typeof fetchImpl !== "function") {
    throw new Error("当前运行环境缺少 fetch 接口");
  }
  const effectiveReadOnly = Boolean(readOnly || isInspectReadOnlyActive());
  const original = normalizedBytes.slice();
  const doc = container.ownerDocument || document;
  const wrapper = doc.createElement("section");
  wrapper.className = "q-doc-buffer audit-word-editor";
  wrapper.setAttribute("data-readonly", effectiveReadOnly ? "true" : "false");
  const skel = doc.createElement("div");
  skel.className = "q-doc-skel";
  skel.setAttribute("aria-hidden", "true");
  skel.textContent = "正在加载在线文稿界面…";
  const iframe = doc.createElement("iframe");
  iframe.className = "q-doc-frame q-doc-frame--loading";
  iframe.title = String(name || "在线文稿");
  iframe.setAttribute("data-univer-iframe", "buffer");
  wrapper.appendChild(skel);
  wrapper.appendChild(iframe);
  container.appendChild(wrapper);
  let disposed = false;
  let bufferId = "";
  let savedHeadRev = 0;
  let currentHeadRev = 0;
  let lastNotifiedDirty = false;
  let savedBytes = original.slice();
  let queue = Promise.resolve();
  let pollTimer = null;
  let bootTimer = null;
  const reportError = (err) => {
    const wrapped = err instanceof Error ? err : new Error(String(err || "在线文稿操作异常"));
    onError(wrapped);
    return wrapped;
  };
  const notifyDirtyIfChanged = () => {
    if (disposed || effectiveReadOnly) return;
    const isDirty = currentHeadRev !== savedHeadRev;
    if (isDirty !== lastNotifiedDirty) {
      lastNotifiedDirty = isDirty;
      onDirty(isDirty);
    }
  };
  const refreshStateOnce = async () => {
    if (disposed || !bufferId) return currentHeadRev;
    const stUrl = resolveInstanceEndpoint(`univer-api/buffer-state?id=${encodeURIComponent(bufferId)}`);
    const resp = await fetchImpl(stUrl, { credentials: "same-origin" });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data || data.ok === false) {
      throw new Error(data && data.message || "读取在线文稿修订状态失败");
    }
    if (typeof data.headRev === "number" && !Number.isNaN(data.headRev)) {
      currentHeadRev = data.headRev;
      notifyDirtyIfChanged();
    }
    return currentHeadRev;
  };
  const destroy = () => {
    if (disposed) return;
    disposed = true;
    if (bootTimer) {
      clearTimeout(bootTimer);
      bootTimer = null;
    }
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    try {
      wrapper.remove();
    } catch {
      if (wrapper.parentNode) wrapper.parentNode.removeChild(wrapper);
    }
    if (bufferId) {
      const closeUrl = resolveInstanceEndpoint(`univer-api/buffer-close?id=${encodeURIComponent(bufferId)}`);
      void fetchImpl(closeUrl, {
        method: "POST",
        credentials: "same-origin",
        keepalive: true
      }).catch(() => {
      });
    }
  };
  try {
    const cleanSheet = String(sheet || "").trim();
    const cleanRange = String(range || "").trim();
    const openQs = new URLSearchParams({
      name: String(name || "文稿.docx"),
      editable: effectiveReadOnly ? "false" : "true"
    });
    if (cleanSheet) openQs.set("sheet", cleanSheet);
    if (cleanRange) openQs.set("range", cleanRange);
    const openUrl = resolveInstanceEndpoint(`univer-api/buffer-open?${openQs.toString()}`);
    const openResp = await fetchImpl(openUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: { "content-type": "application/octet-stream" },
      body: original
    });
    const openData = await openResp.json().catch(() => ({}));
    if (!openResp.ok || !openData || !openData.ok || !openData.bufferId || !openData.viewerUrl) {
      throw new Error(
        openData && openData.message || (openResp.status === 404 ? "当前环境尚未启用离线办公套件（dsh-univer-office），仍可直接导出原文件查看" : "打开在线文稿失败")
      );
    }
    if (disposed) {
      const staleUrl = resolveInstanceEndpoint(
        `univer-api/buffer-close?id=${encodeURIComponent(openData.bufferId)}`
      );
      void fetchImpl(staleUrl, { method: "POST", credentials: "same-origin" }).catch(() => {
      });
      throw new Error("文稿编辑器已关闭");
    }
    bufferId = String(openData.bufferId);
    savedHeadRev = Number(openData.headRev || 0);
    currentHeadRev = savedHeadRev;
    let viewerSrc = resolveUniverViewerUrl(openData.viewerUrl);
    if (cleanSheet && !/[?&]sheet=/i.test(viewerSrc)) {
      viewerSrc += `${viewerSrc.includes("?") ? "&" : "?"}sheet=${encodeURIComponent(cleanSheet)}`;
    }
    if (cleanRange && !/[?&]range=/i.test(viewerSrc)) {
      viewerSrc += `${viewerSrc.includes("?") ? "&" : "?"}range=${encodeURIComponent(cleanRange)}`;
    }
    await new Promise((resolve, reject) => {
      bootTimer = setTimeout(() => {
        reject(new Error("在线文稿界面加载超时"));
      }, timeoutMs);
      const onLoad = () => {
        if (bootTimer) {
          clearTimeout(bootTimer);
          bootTimer = null;
        }
        iframe.removeEventListener("load", onLoad);
        skel.style.display = "none";
        iframe.className = "q-doc-frame q-doc-frame--ready";
        resolve();
      };
      iframe.addEventListener("load", onLoad);
      iframe.src = viewerSrc;
    });
    if (!effectiveReadOnly && pollIntervalMs > 0) {
      pollTimer = setInterval(() => {
        void refreshStateOnce().catch(() => {
        });
      }, pollIntervalMs);
    }
  } catch (err) {
    const wrapped = reportError(err);
    destroy();
    throw wrapped;
  }
  async function capture() {
    if (disposed) throw new Error("文稿编辑器已关闭");
    if (effectiveReadOnly) {
      return { bytes: savedBytes.slice(), headRev: savedHeadRev };
    }
    await refreshStateOnce();
    if (disposed) throw new Error("文稿编辑器已关闭");
    if (currentHeadRev === savedHeadRev) {
      return { bytes: savedBytes.slice(), headRev: savedHeadRev };
    }
    const expUrl = resolveInstanceEndpoint(`univer-api/buffer-export?id=${encodeURIComponent(bufferId)}`);
    const expResp = await fetchImpl(expUrl, {
      method: "POST",
      credentials: "same-origin"
    });
    if (!expResp.ok) {
      const errBody = await expResp.json().catch(() => ({}));
      throw new Error(errBody && errBody.message || "导出在线文稿字节流失败");
    }
    const exported = new Uint8Array(await expResp.arrayBuffer());
    if (disposed) throw new Error("文稿编辑器已关闭");
    if (!exported.length) {
      throw new Error("在线文稿未返回有效文件内容");
    }
    const headerRev = Number(expResp.headers.get("x-univer-head-rev"));
    const resolvedRev = Number.isFinite(headerRev) ? headerRev : currentHeadRev;
    currentHeadRev = resolvedRev;
    return { bytes: exported, headRev: resolvedRev };
  }
  function serialize(task) {
    const next = queue.then(task);
    queue = next.catch(() => {
    });
    return next;
  }
  return {
    get dirty() {
      return !effectiveReadOnly && currentHeadRev !== savedHeadRev;
    },
    flush() {
      return serialize(async () => (await capture()).bytes);
    },
    save() {
      if (effectiveReadOnly) {
        return Promise.reject(new Error("历史或已完成文稿仅供查看，请切换可编辑文稿后保存"));
      }
      if (typeof onSave !== "function") {
        return Promise.reject(new Error("文稿保存接口未配置"));
      }
      return serialize(async () => {
        const captured = await capture();
        await onSave(captured.bytes.slice());
        if (!disposed) {
          savedBytes = captured.bytes.slice();
          savedHeadRev = captured.headRev;
          lastNotifiedDirty = currentHeadRev !== savedHeadRev;
          onDirty(lastNotifiedDirty);
        }
        return captured.bytes;
      });
    },
    destroy
  };
}
async function renderOfficeBufferPages(bytes, {
  name = "原件.pdf",
  signal,
  fetchImpl = typeof fetch === "function" ? fetch.bind(globalThis) : null,
  loc
} = {}) {
  const normalizedBytes = bytes instanceof Uint8Array ? bytes : bytes instanceof ArrayBuffer ? new Uint8Array(bytes) : null;
  if (!normalizedBytes || normalizedBytes.length < 4) {
    throw new TypeError("版式预览需要有效的文档字节流");
  }
  if (typeof fetchImpl !== "function") {
    throw new Error("当前运行环境缺少 fetch 接口");
  }
  const qs = new URLSearchParams({ name: String(name || "原件.pdf") });
  const url = resolveInstanceEndpoint(`univer-api/buffer-pages?${qs.toString()}`, loc);
  const resp = await fetchImpl(url, {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/octet-stream" },
    body: normalizedBytes,
    ...signal ? { signal } : {}
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || !data || data.ok === false || !Array.isArray(data.pages) || !data.cacheKey) {
    throw new Error(data && (data.message || data.error) || "生成原件高清版式页图失败");
  }
  const cacheKey = String(data.cacheKey);
  return {
    cacheKey,
    pageCount: Number(data.pageCount) || data.pages.length,
    pages: data.pages,
    pageImageUrl(pageNo) {
      return resolveInstanceEndpoint(
        `univer-api/buffer-page-image?key=${encodeURIComponent(cacheKey)}&page=${Number(pageNo) || 1}`,
        loc
      );
    }
  };
}
async function openDocumentSidebar(relPath, options = {}) {
  const cleanRel = String(relPath || "").replace(/\\/g, "/").replace(/^\/+/, "").trim();
  if (!cleanRel || typeof window === "undefined") return false;
  if (extOfPath(cleanRel) === ".ofd" && typeof window.__dshPreviewOfdInSidebar === "function") {
    return Boolean(await window.__dshPreviewOfdInSidebar(cleanRel));
  }
  if (typeof window.__dshOpenNativeFilePreview === "function") {
    return Boolean(await window.__dshOpenNativeFilePreview(cleanRel, options));
  }
  return false;
}

// deploy/instance/ui-kit/src/utils.js
function resolveProductName(preferred = "") {
  const direct = String(preferred || "").trim();
  if (direct) return direct;
  if (typeof globalThis !== "undefined") {
    const fromPub = String(globalThis.__dshPublicConfig?.product_name || "").trim();
    if (fromPub) return fromPub;
    const fromWin = String(globalThis.__DSH_PRODUCT_NAME__ || "").trim();
    if (fromWin) return fromWin;
  }
  return DEFAULT_PRODUCT_NAME;
}
var STYLE_EL_ID = "qingheng-ds-styles";
var QINGHENG_STYLE_VERSION = "17";
var hostThemeObserverInstalled = false;
function parseBgLuminance(rawBg) {
  const s = String(rawBg || "").trim();
  if (!s || s === "transparent") return null;
  const m = s.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*[,/]\s*([0-9.]+))?/i);
  if (m) {
    const alpha = m[4] !== void 0 ? Number(m[4]) : 1;
    if (alpha <= 0.15) return null;
    return 0.299 * Number(m[1]) + 0.587 * Number(m[2]) + 0.114 * Number(m[3]);
  }
  const hex = s.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (hex) {
    const h = hex[1];
    const r = h.length === 3 ? parseInt(h[0] + h[0], 16) : parseInt(h.slice(0, 2), 16);
    const g = h.length === 3 ? parseInt(h[1] + h[1], 16) : parseInt(h.slice(2, 4), 16);
    const b = h.length === 3 ? parseInt(h[2] + h[2], 16) : parseInt(h.slice(4, 6), 16);
    return 0.299 * r + 0.587 * g + 0.114 * b;
  }
  return null;
}
function installGlobalThemeSync() {
  if (hostThemeObserverInstalled || typeof document === "undefined") return;
  hostThemeObserverInstalled = true;
  const applyRootTheme = () => {
    const next = detectHostTheme();
    if (document.documentElement.getAttribute("data-q-theme") !== next) {
      document.documentElement.setAttribute("data-q-theme", next);
    }
    if (document.body && document.body.getAttribute("data-q-theme") !== next) {
      document.body.setAttribute("data-q-theme", next);
    }
    const portal = document.getElementById("q-portal-host");
    if (portal && portal.getAttribute("data-theme") !== next) {
      portal.setAttribute("data-theme", next);
    }
  };
  applyRootTheme();
  if (typeof MutationObserver !== "undefined") {
    const obs = new MutationObserver(applyRootTheme);
    obs.observe(document.documentElement, { attributes: true });
    if (document.body) {
      obs.observe(document.body, { attributes: true });
      const appRoot = document.getElementById("root") || document.body.firstElementChild;
      if (appRoot) obs.observe(appRoot, { attributes: true });
    }
  }
  const onUiAction = () => {
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => {
        applyRootTheme();
        setTimeout(applyRootTheme, 60);
      });
    } else {
      setTimeout(applyRootTheme, 30);
    }
  };
  document.addEventListener("click", onUiAction, true);
  const mq = typeof window !== "undefined" && window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  if (mq?.addEventListener) mq.addEventListener("change", applyRootTheme);
}
function ensureQinghengStyles() {
  if (typeof document === "undefined") return;
  let el = document.getElementById(STYLE_EL_ID);
  if (!el) {
    el = document.createElement("style");
    el.id = STYLE_EL_ID;
    el.dataset.qVer = QINGHENG_STYLE_VERSION;
    el.textContent = QINGHENG_CSS;
    document.head.appendChild(el);
  } else if (Number(el.dataset.qVer || 0) < Number(QINGHENG_STYLE_VERSION) || !el.textContent.includes("data-q-theme")) {
    el.dataset.qVer = QINGHENG_STYLE_VERSION;
    el.textContent = QINGHENG_CSS;
  }
  installGlobalThemeSync();
}
function detectHostTheme() {
  if (typeof document === "undefined") return "light";
  const html = document.documentElement;
  const body = document.body;
  const appRoot = document.getElementById("root") || body?.firstElementChild || null;
  const side = document.querySelector("aside, nav");
  for (const el of [html, body, appRoot]) {
    if (!el) continue;
    if (el.hasAttribute?.("data-ds-dark-theme")) return "dark";
    const attr = (el.getAttribute("data-theme") || el.getAttribute("data-ds-theme-source") || el.getAttribute("data-color-scheme") || el.getAttribute("data-color-mode") || "").toLowerCase();
    if (attr.includes("dark")) return "dark";
    if (attr.includes("light")) return "light";
    const cls = typeof el.className === "string" ? el.className : "";
    if (el.classList?.contains("dark") || /(^|[\s_-])dark($|[\s_-])/i.test(cls)) return "dark";
    if (el.classList?.contains("light") || /(^|[\s_-])light($|[\s_-])/i.test(cls)) return "light";
  }
  try {
    for (const el of [body, appRoot, side, html]) {
      if (!el) continue;
      const cs = getComputedStyle(el);
      const scheme = (cs.colorScheme || "").toLowerCase();
      if (scheme.includes("dark") && !scheme.includes("light")) return "dark";
      const aliasLum = parseBgLuminance(cs.getPropertyValue("--dsw-alias-bg-base"));
      if (aliasLum !== null) {
        if (aliasLum < 110) return "dark";
        if (aliasLum > 180) return "light";
      }
      const bgLum = parseBgLuminance(cs.backgroundColor);
      if (bgLum !== null) {
        if (bgLum < 110) return "dark";
        if (bgLum > 180 && el !== side) return "light";
      }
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
    obs.observe(document.documentElement, { attributes: true });
    if (document.body) {
      obs.observe(document.body, { attributes: true });
      const appRoot = document.getElementById("root") || document.body.firstElementChild;
      if (appRoot) obs.observe(appRoot, { attributes: true });
    }
    const onUiAction = () => {
      requestAnimationFrame(() => {
        sync();
        setTimeout(sync, 60);
      });
    };
    document.addEventListener("click", onUiAction, true);
    const mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    if (mq?.addEventListener) mq.addEventListener("change", sync);
    return () => {
      obs.disconnect();
      document.removeEventListener("click", onUiAction, true);
      if (mq?.removeEventListener) mq.removeEventListener("change", sync);
    };
  }, []);
  return theme;
}
function getChartTokens(theme = "light") {
  const dark = theme === "dark";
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
    bg: dark ? "#161B1B" : "#FAFBFB",
    tooltipBg: dark ? "#1A1F1F" : "#FFFFFF",
    series: dark ? ["#4CC3AE", "#6F9BAB", "#C9A868", "#9C88AE", "#9DAA74", "#5C6766"] : ["#006B5B", "#4F7A8A", "#A88A52", "#7D6A8C", "#7F8C5A", "#A9B2B0"]
  };
}
function stripPtcSuffix(presetId) {
  return String(presetId || "standard").replace(/--ptc$/, "") || "standard";
}
var FALLBACK_STANDARD_PRESET = Object.freeze({
  presetId: "standard",
  title: "办公助手",
  avatar: "办",
  avatarChar: "办",
  roleTitle: ""
});
function resolveActivePresetMeta(rawPresetId, activePresets = []) {
  const cleanId = stripPtcSuffix(rawPresetId || "standard").replace(/^preset-/, "").trim() || "standard";
  const list = Array.isArray(activePresets) ? activePresets : Array.isArray(activePresets?.presets || activePresets?.roster) ? activePresets.presets || activePresets.roster : [];
  const matched = list.find((p) => p && stripPtcSuffix(p.presetId) === cleanId);
  if (matched) {
    return {
      ...matched,
      presetId: stripPtcSuffix(matched.presetId),
      title: String(matched.title || "办公助手").trim() || "办公助手"
    };
  }
  const std = list.find((p) => p && stripPtcSuffix(p.presetId) === "standard");
  if (std) {
    return {
      ...std,
      presetId: "standard",
      title: String(std.title || "办公助手").trim() || "办公助手"
    };
  }
  return FALLBACK_STANDARD_PRESET;
}
async function copyToClipboard(text) {
  const value = String(text || "");
  if (!value) return false;
  if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch {
    }
  }
  if (typeof document === "undefined" || !document.body) return false;
  const area = document.createElement("textarea");
  area.value = value;
  area.setAttribute("readonly", "readonly");
  area.style.position = "fixed";
  area.style.top = "-9999px";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.focus({ preventScroll: true });
  area.select();
  area.setSelectionRange(0, value.length);
  let ok = false;
  try {
    ok = Boolean(document.execCommand("copy"));
  } catch {
    ok = false;
  } finally {
    area.remove();
  }
  return ok;
}
var INSPECT_STORAGE_KEYS = [
  "dsh.inspect.active",
  "dsh.inspect.owner",
  "dsh.inspect.inspector",
  "dsh.inspect.target_session"
];
function syncInspectStorageAndDom(normalized) {
  try {
    if (typeof sessionStorage !== "undefined") {
      if (normalized.active) {
        sessionStorage.setItem("dsh.inspect.active", "1");
        if (normalized.targetOwner) sessionStorage.setItem("dsh.inspect.owner", normalized.targetOwner);
        if (normalized.inspector) sessionStorage.setItem("dsh.inspect.inspector", normalized.inspector);
      } else {
        for (const k of INSPECT_STORAGE_KEYS) {
          sessionStorage.removeItem(k);
        }
      }
    }
  } catch {
  }
  if (typeof document !== "undefined" && document.documentElement) {
    if (normalized.active) {
      document.documentElement.setAttribute("data-dsh-inspect-mode", "true");
    } else {
      document.documentElement.removeAttribute("data-dsh-inspect-mode");
    }
  }
}
function expectedUrlUser() {
  if (typeof location === "undefined") return "";
  const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
  return m ? decodeURIComponent(m[1]) : "";
}
function getGlobalWarmState() {
  if (!globalThis.__dshWarmSessionState) {
    globalThis.__dshWarmSessionState = { inflight: null, ready: false, verifiedUser: "" };
  }
  return globalThis.__dshWarmSessionState;
}
function getInspectContext() {
  const expected = expectedUrlUser();
  const cur = globalThis.__dshInspectContext;
  if (cur && typeof cur === "object") {
    if (cur.active && expected && cur.targetOwner && cur.targetOwner !== expected) {
      return { active: false, inspector: "", targetOwner: expected };
    }
    return cur;
  }
  return { active: false, inspector: "", targetOwner: expected };
}
function setInspectContext(next) {
  const prev = getInspectContext();
  const active = Boolean(next?.active);
  const normalized = {
    active,
    inspector: active ? String(next?.inspector || "") : "",
    targetOwner: String(next?.targetOwner || expectedUrlUser() || "")
  };
  globalThis.__dshInspectContext = normalized;
  syncInspectStorageAndDom(normalized);
  if (typeof window !== "undefined" && (prev.active !== normalized.active || prev.inspector !== normalized.inspector || prev.targetOwner !== normalized.targetOwner)) {
    try {
      window.dispatchEvent(new CustomEvent("dsh:inspect-context", { detail: normalized }));
    } catch {
    }
  }
  return normalized;
}
function getSwrStore() {
  if (!globalThis.__dshSwrCache) {
    globalThis.__dshSwrCache = /* @__PURE__ */ new Map();
  }
  return globalThis.__dshSwrCache;
}
function peekSwrCache(key) {
  const entry = getSwrStore().get(String(key || ""));
  return entry && entry.hasValue ? entry.data : void 0;
}
function mutateSwrCache(key, updater) {
  const k = String(key || "");
  const store = getSwrStore();
  const prevEntry = store.get(k);
  const prevVal = prevEntry && prevEntry.hasValue ? prevEntry.data : void 0;
  const nextVal = typeof updater === "function" ? updater(prevVal) : updater;
  store.set(k, {
    data: nextVal,
    hasValue: true,
    ts: Date.now(),
    inflight: prevEntry?.inflight || null
  });
  if (typeof window !== "undefined") {
    try {
      window.dispatchEvent(new CustomEvent("dsh:swr-revalidate", { detail: { key: k, data: nextVal } }));
    } catch {
    }
  }
  return nextVal;
}
function invalidateSwrCache(prefix = "") {
  const store = getSwrStore();
  if (!prefix) {
    store.clear();
    return;
  }
  const p = String(prefix);
  for (const k of Array.from(store.keys())) {
    if (k.startsWith(p)) store.delete(k);
  }
}
function swrFetch(key, fetcher, ttlMs = 3e4, options = {}) {
  const k = String(key || "");
  const store = getSwrStore();
  const entry = store.get(k);
  const now = Date.now();
  const force = Boolean(options?.force);
  const onRevalidate = typeof options?.onRevalidate === "function" ? options.onRevalidate : null;
  const triggerFetch = (silent) => {
    const cur = store.get(k);
    if (cur?.inflight) {
      if (silent && onRevalidate) {
        cur.inflight.then((fresh) => onRevalidate(fresh)).catch(() => {
        });
      }
      return cur.inflight;
    }
    const p = Promise.resolve().then(() => fetcher()).then((fresh) => {
      store.set(k, { data: fresh, hasValue: true, ts: Date.now(), inflight: null });
      if (onRevalidate) {
        try {
          onRevalidate(fresh);
        } catch {
        }
      }
      if (silent && typeof window !== "undefined") {
        try {
          window.dispatchEvent(new CustomEvent("dsh:swr-revalidate", { detail: { key: k, data: fresh } }));
        } catch {
        }
      }
      return fresh;
    }).catch((err) => {
      const latest = store.get(k);
      if (latest) latest.inflight = null;
      if (!silent) throw err;
      return latest?.data;
    });
    store.set(k, {
      data: cur?.data,
      hasValue: Boolean(cur?.hasValue),
      ts: cur?.ts || 0,
      inflight: p
    });
    return p;
  };
  if (!force && entry && entry.hasValue) {
    const age = now - (entry.ts || 0);
    if (age > Math.max(0, Number(ttlMs) || 0) || options?.revalidateOnMount) {
      triggerFetch(true);
    }
    return Promise.resolve(entry.data);
  }
  return triggerFetch(false);
}
function installSessionWarmBridge(serviceBase = "/services/platform") {
  if (typeof window === "undefined" || window.__dshSessionWarmBridge) return;
  window.__dshSessionWarmBridge = true;
  window.addEventListener("message", (ev) => {
    if (ev.origin !== window.location.origin) return;
    const data = ev.data || {};
    if (data.type !== "dsh-warm-session") return;
    Promise.resolve(warmSession(serviceBase, true)).then((ok) => {
      if (ev.source && typeof ev.source.postMessage === "function") {
        ev.source.postMessage({ type: "dsh-warm-session-done", ok: Boolean(ok) }, window.location.origin);
      }
    });
  });
}
function warmSession(_serviceBase = "/services/platform", force = false) {
  const state = getGlobalWarmState();
  if (state.inflight) return state.inflight;
  const expected = expectedUrlUser();
  const inspectCtx = getInspectContext();
  if (!force && state.ready && (!expected || !state.verifiedUser || state.verifiedUser === expected || inspectCtx.active && inspectCtx.targetOwner === expected && state.verifiedUser === inspectCtx.inspector)) {
    return Promise.resolve(true);
  }
  state.inflight = (async () => {
    try {
      const probeWhoami = async () => {
        const probe = await fetch("/services/platform/api/whoami", { credentials: "include" });
        if (!probe.ok) return null;
        return probe.json().catch(() => null);
      };
      if (!force) {
        const me = await probeWhoami();
        if (me && me.username) {
          const isAdmin = Boolean(me.is_admin || Array.isArray(me.roles) && me.roles.includes("platform-admin"));
          if (!expected || me.username === expected) {
            setInspectContext({ active: false, inspector: "", targetOwner: expected || me.username });
            state.ready = true;
            state.verifiedUser = me.username;
            return true;
          }
          if (isAdmin) {
            setInspectContext({ active: true, inspector: me.username, targetOwner: expected });
            state.ready = true;
            state.verifiedUser = me.username;
            return true;
          }
        }
      }
      const nextPath = encodeURIComponent("/services/platform/healthz");
      const r = await fetch(`/services/platform/oauth_login?next=${nextPath}`, {
        credentials: "include",
        redirect: "follow"
      });
      if (!r.ok) {
        state.ready = false;
        return false;
      }
      const meAfter = await probeWhoami();
      if (meAfter && meAfter.username) {
        const isAdmin = Boolean(
          meAfter.is_admin || Array.isArray(meAfter.roles) && meAfter.roles.includes("platform-admin")
        );
        state.verifiedUser = meAfter.username;
        if (expected && meAfter.username !== expected && isAdmin) {
          setInspectContext({ active: true, inspector: meAfter.username, targetOwner: expected });
        } else {
          setInspectContext({ active: false, inspector: "", targetOwner: expected || meAfter.username });
        }
        state.ready = true;
        return true;
      }
      state.ready = false;
      return false;
    } catch {
      state.ready = false;
      return false;
    } finally {
      state.inflight = null;
    }
  })();
  return state.inflight;
}
function sanitizeServerErrorText(raw) {
  const text = String(raw || "").trim();
  if (!text) return "";
  if (/^(?:<!doctype\s+html|<html[\s>]|<head[\s>]|<body[\s>]|<style[\s>]|<script[\s>]|<!--)/i.test(
    text
  ) || /<\/html>/i.test(text)) {
    return "";
  }
  return text.length > 260 ? `${text.slice(0, 260)}…` : text;
}
function mapApiError(status, payload) {
  const rawErr = payload?.error;
  const code = typeof rawErr === "object" && rawErr?.code || payload?.code || "";
  const serverMsg = sanitizeServerErrorText(
    (typeof rawErr === "object" ? rawErr?.message : rawErr) || payload?.detail || payload?.message || ""
  );
  if (status === 401) {
    return { code: code || "unauthorized", message: "登录状态已过期，请重新登录", status };
  }
  if (status === 403) {
    if (code === "forbidden_scope" || String(serverMsg).includes("接入组织范围")) {
      return { code: "forbidden_scope", message: serverMsg || "当前账号不在业务接入组织范围内", status };
    }
    return { code: code || "forbidden", message: serverMsg || "您没有权限执行此操作", status };
  }
  if (status === 404) {
    return { code: code || "not_found", message: serverMsg || "请求的内容不存在或已被删除", status };
  }
  if (status === 409) {
    return { code: code || "conflict", message: serverMsg || "数据已被更新或状态已变化，请刷新后再试", status };
  }
  if (status === 400 || status === 422) {
    return { code: code || "invalid", message: serverMsg || "填写内容未通过校验，请核对后重试", status };
  }
  if (status >= 500) {
    const clean = serverMsg && /[\u4e00-\u9fa5]/.test(String(serverMsg)) ? String(serverMsg) : "服务暂时不可用，请稍后重试";
    return { code: code || "server_error", message: clean, status };
  }
  return { code: code || "network_error", message: serverMsg || "网络请求异常，请稍后重试", status };
}
async function platformFetch(serviceBase, path, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const rejectIfInspectWrite = () => {
    if (globalThis.__dshInspectContext?.active && method !== "GET" && method !== "HEAD") {
      const err = new Error("管理员只读巡检模式下禁止执行写操作，已拦截对平台配置的修改");
      err.status = 403;
      err.code = "inspect_readonly";
      throw err;
    }
  };
  rejectIfInspectWrite();
  const base = serviceBase.replace(/\/+$/, "");
  await warmSession(base);
  rejectIfInspectWrite();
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
  const ct = (res.headers.get("content-type") || "").toLowerCase();
  const data = ct.includes("application/json") ? await res.json().catch(() => ({})) : await res.text().catch(() => "");
  if (!res.ok) {
    const mapped = mapApiError(res.status, typeof data === "object" ? data : { message: data });
    const err = new Error(mapped.message);
    err.status = mapped.status;
    err.code = mapped.code;
    err.payload = data;
    throw err;
  }
  if (typeof data === "string" && (!sanitizeServerErrorText(data) && data.trim().startsWith("<"))) {
    const err = new Error("服务网关返回了非接口页面，请刷新页面后重试");
    err.status = 502;
    err.code = "unexpected_html";
    throw err;
  }
  return data;
}
function setIntentionalRestartSuppressed(active) {
  const on = Boolean(active);
  try {
    globalThis.__DSH_INTENTIONAL_RESTART = on;
  } catch {
  }
  try {
    if (typeof window !== "undefined") {
      window.__DSH_INTENTIONAL_RESTART = on;
      if (typeof window.dispatchEvent === "function" && typeof CustomEvent === "function") {
        window.dispatchEvent(new CustomEvent(on ? "dsh:intentional-restart" : "dsh:intentional-restart-cancel"));
      }
    }
  } catch {
  }
}
async function requestSelfInstanceRestart(serviceBase, { endpoint = "/api/instance/restart", username = "" } = {}) {
  setIntentionalRestartSuppressed(true);
  try {
    const res = await platformFetch(serviceBase, endpoint, {
      method: "POST",
      body: {}
    });
    const uname = String(username || expectedUrlUser() || "").trim();
    const spawnUrl = res && res.spawn_url;
    const targetUrl = spawnUrl || (uname ? `/hub/spawn/${encodeURIComponent(uname)}` : "/hub/home");
    if (typeof window !== "undefined" && window.location) {
      window.location.href = targetUrl;
    } else if (typeof location !== "undefined") {
      location.href = targetUrl;
    }
    return res;
  } catch (err) {
    setIntentionalRestartSuppressed(false);
    throw err;
  }
}
function fmtTime(val, { dateOnly = false } = {}) {
  if (!val) return "—";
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
function greetingNow() {
  const h = Number(
    new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Shanghai", hour: "2-digit", hour12: false }).format(/* @__PURE__ */ new Date())
  );
  if (h >= 5 && h < 12) return "上午好";
  if (h >= 12 && h < 18) return "下午好";
  return "晚上好";
}
function avatarSlot(seed = "") {
  let h = 0;
  const s = String(seed);
  for (let i = 0; i < s.length; i += 1) {
    h = h * 31 + s.charCodeAt(i) >>> 0;
  }
  return h % 6;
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
function instanceApiUrl(apiPath) {
  const clean = String(apiPath || "").replace(/^\/+/, "");
  if (typeof window === "undefined") return `/${clean}`;
  const m = String(window.location.pathname || "").match(/^(\/user\/[^/]+)/);
  const prefix = m ? m[1] : "";
  return `${prefix}/${clean}`;
}
function deriveShortSlotKeys(pkgKey) {
  if (!pkgKey) return [];
  const raw = String(pkgKey).trim();
  if (!raw) return [];
  const withoutSubpath = raw.startsWith("@") ? raw.replace(/^(@[^/]+\/[^/]+)\/.*$/, "$1") : raw.replace(/\/.*$/, "");
  const out = /* @__PURE__ */ new Set();
  for (const seed of [raw, withoutSubpath]) {
    if (!seed) continue;
    const unscoped = seed.replace(/^@[^/]+\//, "");
    const noWeb = unscoped.replace(/^dsh-web-/, "");
    const noDsh = noWeb.replace(/^dsh-/, "");
    for (const cand of [seed, unscoped, noWeb, noDsh]) {
      if (!cand) continue;
      out.add(cand);
      const strippedSuffix = cand.replace(/-(?:desktop|panel|app|workbench)$/i, "");
      if (strippedSuffix && strippedSuffix !== "dsh" && strippedSuffix !== "dsh-web") {
        out.add(strippedSuffix);
      }
    }
  }
  return [...out];
}
function activatePanelById(layout, panelId) {
  if (!layout) return false;
  try {
    if (panelId === null) {
      if (typeof layout.closePanel === "function") {
        layout.closePanel();
        return true;
      }
      if (typeof layout.selectPanel === "function") {
        layout.selectPanel(null);
        return true;
      }
      return false;
    }
    if (typeof layout.selectPanel === "function") {
      layout.selectPanel(panelId);
      return true;
    }
    if (typeof layout.openPanel === "function") {
      layout.openPanel(panelId);
      return true;
    }
    return false;
  } catch {
    return false;
  }
}
var SIDEBAR_PINNED_APPS_KEY = "dsh.sidebar.pinnedApps.v1";
var SIDEBAR_PINS_CHANGED_EVENT = "dsh:sidebar-pins-changed";
function matchesPanelIdPrefix(slotId, prefix) {
  if (!slotId || !prefix) return false;
  return slotId === prefix || slotId.startsWith(`${prefix}/`) || slotId.startsWith(`${prefix}:`) || slotId.startsWith(`${prefix}.`);
}
function readSidebarPanelEntries(slots) {
  if (!slots) return [];
  try {
    if (typeof slots.entriesOfSlot === "function") {
      return Array.from(slots.entriesOfSlot("sidebar.panellist") || []);
    }
    if (typeof slots.entries === "function") {
      return Array.from(slots.entries("sidebar.panellist") || []);
    }
  } catch {
  }
  return [];
}
function isRevokedSidebarPanel(panelId) {
  const pid = String(panelId || "").trim();
  if (!pid || typeof window === "undefined") return false;
  const revoked = window.__dshRevokedPanelIds;
  if (!(revoked instanceof Set) || revoked.size === 0) return false;
  if (revoked.has(pid)) return true;
  const pidAliases = deriveShortSlotKeys(pid);
  for (const rev of revoked) {
    const revStr = String(rev || "").trim();
    if (!revStr) continue;
    if (matchesPanelIdPrefix(pid, revStr) || matchesPanelIdPrefix(revStr, pid)) return true;
    const revAliases = deriveShortSlotKeys(revStr);
    if (revAliases.some((ra) => matchesPanelIdPrefix(pid, ra) || pidAliases.includes(ra)) || pidAliases.some((pa) => matchesPanelIdPrefix(revStr, pa))) {
      return true;
    }
  }
  return false;
}
function navigateToolbox(layout, detail = {}) {
  const safeDetail = detail && typeof detail === "object" ? { ...detail } : {};
  if (typeof window !== "undefined") {
    window.__dshPendingToolboxNav = { detail: safeDetail, ts: Date.now() };
  }
  activatePanelById(layout, "dsh-web-market");
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("dsh:navigate-toolbox", { detail: safeDetail }));
  }
}
function consumePendingToolboxNav(maxAgeMs = 5e3) {
  if (typeof window === "undefined") return null;
  const pending = window.__dshPendingToolboxNav;
  delete window.__dshPendingToolboxNav;
  if (!pending || typeof pending !== "object") return null;
  if (Date.now() - Number(pending.ts || 0) > maxAgeMs) return null;
  return pending.detail && typeof pending.detail === "object" ? pending.detail : null;
}
function resolveBaseSidebarNavRank(panelId) {
  const id = String(panelId || "").trim();
  if (!id) return null;
  if (matchesPanelIdPrefix(id, "dsh-web-library") || matchesPanelIdPrefix(id, "library")) {
    return "1";
  }
  if (matchesPanelIdPrefix(id, "schedules")) {
    return "2";
  }
  if (id === "dsh-web-market") {
    return "3";
  }
  return null;
}
function isOfficeWorkbenchPanelId(panelId) {
  const id = String(panelId || "").trim();
  if (!id) return false;
  return id === "dsh-web-market.meetings" || matchesPanelIdPrefix(id, "dsh-web-market.meetings") || matchesPanelIdPrefix(id, "dsh-ppt") || matchesPanelIdPrefix(id, "ppt-studio");
}
function readPinnedSidebarApps() {
  if (typeof localStorage === "undefined") return [];
  try {
    const raw = localStorage.getItem(SIDEBAR_PINNED_APPS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out = [];
    const seen = /* @__PURE__ */ new Set();
    for (const item of parsed) {
      const clean = String(item || "").trim();
      if (clean && !seen.has(clean)) {
        seen.add(clean);
        out.push(clean);
      }
    }
    return out;
  } catch {
    return [];
  }
}
function isSidebarAppPinned(panelId, pinnedList = readPinnedSidebarApps()) {
  const id = String(panelId || "").trim();
  if (!id || !Array.isArray(pinnedList) || pinnedList.length === 0) return false;
  const targetAliases = /* @__PURE__ */ new Set([id, ...deriveShortSlotKeys(id)]);
  return pinnedList.some((entry) => {
    const clean = String(entry || "").trim();
    if (!clean) return false;
    if (targetAliases.has(clean)) return true;
    return deriveShortSlotKeys(clean).some((k) => targetAliases.has(k));
  });
}
function togglePinnedSidebarApp(panelId) {
  const id = String(panelId || "").trim();
  const current = readPinnedSidebarApps();
  if (!id) return { pinned: current, isPinned: false };
  const already = isSidebarAppPinned(id, current);
  const targetAliases = /* @__PURE__ */ new Set([id, ...deriveShortSlotKeys(id)]);
  let next;
  if (already) {
    next = current.filter((entry) => {
      const clean = String(entry || "").trim();
      if (!clean || targetAliases.has(clean)) return false;
      return !deriveShortSlotKeys(clean).some((k) => targetAliases.has(k));
    });
  } else {
    next = [...current, id];
  }
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(SIDEBAR_PINNED_APPS_KEY, JSON.stringify(next));
    }
  } catch {
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(SIDEBAR_PINS_CHANGED_EVENT, { detail: { pinned: next } }));
  }
  return { pinned: next, isPinned: !already };
}
function findScopedComposerRoot() {
  if (typeof document === "undefined") return null;
  const direct = document.querySelector("[data-composer-seat], [data-composer-card]");
  if (direct) return direct;
  const equipBar = document.querySelector('[data-testid="composer-equipment-bar"]');
  if (equipBar) {
    let p = equipBar.parentElement;
    for (let i = 0; i < 4 && p; i += 1) {
      if (p.querySelector('[contenteditable="true"], textarea')) return p;
      p = p.parentElement;
    }
  }
  return null;
}
function getActiveComposerBridge() {
  if (typeof window === "undefined") return null;
  const bridge = window.__dshComposerInputBridge;
  if (!bridge || !bridge.inputActions || typeof bridge.inputActions !== "object") return null;
  return bridge;
}
function readCurrentComposerDraft(bridge, root) {
  if (bridge && typeof bridge.getDraft === "function") {
    const d = bridge.getDraft();
    if (typeof d === "string") return d;
  }
  if (!root) return "";
  const ce = root.querySelector(
    '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]'
  );
  if (ce) return String(ce.textContent || "");
  const ta = root.querySelector("textarea");
  if (ta) return String(ta.value || "");
  return "";
}
function fillComposerInput(promptText, { onlyIfEmpty = false } = {}) {
  const text = String(promptText ?? "");
  if (!text) return false;
  const bridge = getActiveComposerBridge();
  const root = findScopedComposerRoot();
  if (bridge?.inputActions && typeof bridge.inputActions.setDraft === "function") {
    if (onlyIfEmpty && readCurrentComposerDraft(bridge, root).trim().length > 0) {
      return false;
    }
    bridge.inputActions.setDraft(text);
    const ce2 = root?.querySelector('[contenteditable="true"]');
    if (ce2 && typeof ce2.focus === "function") ce2.focus();
    return true;
  }
  if (!root) return false;
  const ce = root.querySelector(
    '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]'
  );
  if (ce) {
    if (onlyIfEmpty && String(ce.textContent || "").trim().length > 0) return false;
    ce.focus();
    try {
      const sel = window.getSelection && window.getSelection();
      if (sel && document.createRange) {
        const range = document.createRange();
        range.selectNodeContents(ce);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      const ok = typeof document.execCommand === "function" && document.execCommand("insertText", false, text);
      if (!ok) {
        ce.textContent = text;
        ce.dispatchEvent(
          typeof InputEvent === "function" ? new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }) : new Event("input", { bubbles: true })
        );
      }
    } catch {
      ce.textContent = text;
      ce.dispatchEvent(new Event("input", { bubbles: true }));
    }
    return true;
  }
  const ta = root.querySelector("textarea");
  if (!ta) return false;
  if (onlyIfEmpty && String(ta.value || "").trim().length > 0) return false;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")?.set;
  if (setter) setter.call(ta, text);
  else ta.value = text;
  ta.dispatchEvent(new Event("input", { bubbles: true }));
  ta.focus();
  return true;
}
function appendComposerInput(snippetText) {
  const clean = String(snippetText || "").trim();
  if (!clean) return false;
  const bridge = getActiveComposerBridge();
  const root = findScopedComposerRoot();
  if (bridge?.inputActions) {
    const existing2 = readCurrentComposerDraft(bridge, root);
    if (typeof bridge.inputActions.insertText === "function" && typeof bridge.inputActions.captureInsertion === "function") {
      const sep = existing2.trim() && !/[\s\n]$/.test(existing2) ? " " : "";
      if (bridge.inputActions.insertText(`${sep}${clean}`, bridge.inputActions.captureInsertion())) {
        const ce2 = root?.querySelector('[contenteditable="true"]');
        if (ce2 && typeof ce2.focus === "function") ce2.focus();
        return true;
      }
    }
    if (typeof bridge.inputActions.setDraft === "function") {
      const nextVal2 = existing2.trim() ? `${existing2.replace(/\s+$/, "")} ${clean}` : clean;
      bridge.inputActions.setDraft(nextVal2);
      const ce2 = root?.querySelector('[contenteditable="true"]');
      if (ce2 && typeof ce2.focus === "function") ce2.focus();
      return true;
    }
  }
  if (!root) return false;
  const ce = root.querySelector(
    '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]'
  );
  if (ce) {
    const existing2 = String(ce.textContent || "");
    if (!existing2.trim()) {
      return fillComposerInput(clean, { onlyIfEmpty: false });
    }
    const sep = /[\s\n]$/.test(existing2) ? "" : " ";
    const toInsert = `${sep}${clean}`;
    ce.focus();
    try {
      const sel = window.getSelection && window.getSelection();
      if (sel && document.createRange) {
        const range = document.createRange();
        range.selectNodeContents(ce);
        range.collapse(false);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      const ok = typeof document.execCommand === "function" && document.execCommand("insertText", false, toInsert);
      if (ok) return true;
    } catch {
    }
    return fillComposerInput(`${existing2.replace(/\s+$/, "")} ${clean}`, { onlyIfEmpty: false });
  }
  const ta = root.querySelector("textarea");
  if (!ta) return false;
  const existing = String(ta.value || "");
  const nextVal = existing.trim() ? `${existing.replace(/\s+$/, "")} ${clean}` : clean;
  return fillComposerInput(nextVal, { onlyIfEmpty: false });
}
function submitComposerInput(promptText, { onlyIfEmpty = true } = {}) {
  const text = String(promptText ?? "");
  if (!text || typeof document === "undefined" && typeof window === "undefined") return false;
  const isStopOrCancelBtn = (btn) => {
    const lbl = String(
      btn && (btn.getAttribute("aria-label") || btn.getAttribute("title") || btn.textContent) || ""
    ).toLowerCase();
    return lbl.includes("stop") || lbl.includes("停止") || lbl.includes("cancel") || lbl.includes("取消");
  };
  let attempts = 0;
  const maxAttempts = 60;
  let filledOnce = false;
  const tryClickSend = () => {
    attempts += 1;
    try {
      const bridge = getActiveComposerBridge();
      const root = findScopedComposerRoot();
      if (!bridge && !root) {
        if (attempts < maxAttempts) {
          setTimeout(tryClickSend, 120);
        }
        return;
      }
      const phase = typeof bridge?.getPhase === "function" ? bridge.getPhase() : "plain";
      const anyStop = phase === "sending" || phase === "submitting" || phase === "adjudicating" || (root ? Array.from(root.querySelectorAll("button")).some(
        (b) => !b.disabled && isStopOrCancelBtn(b)
      ) : false);
      if (anyStop && attempts < maxAttempts) {
        setTimeout(tryClickSend, 200);
        return;
      }
      if (!filledOnce) {
        const curDraft = readCurrentComposerDraft(bridge, root);
        if (onlyIfEmpty && curDraft.trim().length > 0) {
          return;
        }
        const filled = fillComposerInput(text, { onlyIfEmpty });
        if (!filled) {
          if (attempts < maxAttempts) {
            setTimeout(tryClickSend, 120);
          }
          return;
        }
        filledOnce = true;
      } else {
        fillComposerInput(text, { onlyIfEmpty: true });
      }
      const activeBridge = getActiveComposerBridge();
      if (activeBridge?.inputActions && typeof activeBridge.inputActions.submit === "function") {
        activeBridge.inputActions.submit();
        return;
      }
      const card = root || findScopedComposerRoot();
      if (card) {
        const explicitSend = card.querySelector(
          'button[aria-label="Send message"]:not([disabled]), button[aria-label*="发送"]:not([disabled])'
        );
        if (explicitSend) {
          explicitSend.click();
          return;
        }
        const buttons = Array.from(card.querySelectorAll("button:not([disabled])")).filter(
          (btn) => !btn.closest('[data-testid="composer-equipment-bar"]') && !btn.closest('[data-testid="composer-citation-strip"]') && !btn.closest('[class*="_activity"]') && btn.getAttribute("aria-label") !== "Add files or run commands" && !String(btn.getAttribute("aria-label") || "").includes("语音") && !String(btn.getAttribute("aria-label") || "").toLowerCase().includes("voice") && !String(btn.getAttribute("aria-label") || "").toLowerCase().includes("dictate") && !isStopOrCancelBtn(btn) && !btn.hasAttribute("aria-haspopup") && btn.getAttribute("aria-expanded") === null
        );
        const sendBtn = buttons[buttons.length - 1];
        if (sendBtn) {
          sendBtn.click();
          return;
        }
      }
      if (attempts < maxAttempts) {
        setTimeout(tryClickSend, 180);
        return;
      }
      const ce = card?.querySelector(
        '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]'
      );
      if (ce) {
        ce.focus();
        ce.dispatchEvent(
          new KeyboardEvent("keydown", {
            key: "Enter",
            code: "Enter",
            keyCode: 13,
            which: 13,
            bubbles: true,
            cancelable: true
          })
        );
      }
    } catch {
    }
  };
  setTimeout(tryClickSend, 40);
  return true;
}
function readSgccSsoStatus() {
  if (typeof document === "undefined") return { mounted: false, loggedIn: false, label: "" };
  const btn = document.getElementById("dsh-sgcc-sso-auth-btn") || document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
  if (!btn) return { mounted: false, loggedIn: false, label: "" };
  const txt = String(btn.textContent || "").trim();
  const titleAttr = String(btn.getAttribute("title") || "");
  const loggedIn = Boolean(btn.querySelector('.q-sgcc-dot--on, [data-status="on"]')) || /已登录|已认证/.test(`${txt} ${titleAttr}`);
  return { mounted: true, loggedIn, label: txt };
}
function triggerSgccSsoAuthBtn() {
  if (typeof document === "undefined") return false;
  const btn = document.getElementById("dsh-sgcc-sso-auth-btn") || document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
  if (!btn) return false;
  btn.click();
  return true;
}

// deploy/instance/ui-kit/src/components.jsx
import React2, { createContext, useCallback, useContext, useEffect as useEffect2, useMemo, useRef as useRef2, useState as useState2 } from "react";
import { createPortal } from "react-dom";
import { Fragment, jsx, jsxs } from "react/jsx-runtime";
var ThemeRootContext = createContext({ theme: "light", portalNode: null });
var ConfirmContext = createContext(null);
var ToastContext = createContext(null);
function QinghengRoot({ children, className = "", style, themeOverride, overlay = false }) {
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
  const ctxVal = useMemo(() => ({ theme: activeTheme, portalNode }), [activeTheme, portalNode]);
  const rootCls = `q-root${overlay ? " q-root--overlay" : ""} ${className}`.trim();
  return /* @__PURE__ */ jsx(ThemeRootContext.Provider, { value: ctxVal, children: /* @__PURE__ */ jsx(ToastProvider, { portalNode, children: /* @__PURE__ */ jsx(ConfirmProvider, { children: /* @__PURE__ */ jsx("div", { className: rootCls, "data-theme": activeTheme, style, children }) }) }) });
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
  onClick,
  children,
  ...rest
}) {
  const [autoBusy, setAutoBusy] = useState2(false);
  const mountedRef = useRef2(true);
  useEffect2(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const effectiveBusy = Boolean(busy || autoBusy);
  const handleClick = useCallback(
    (e) => {
      if (effectiveBusy || disabled) {
        e.preventDefault();
        return void 0;
      }
      if (typeof onClick !== "function") return void 0;
      const ret = onClick(e);
      if (ret && typeof ret.then === "function") {
        setAutoBusy(true);
        ret.finally(() => {
          if (mountedRef.current) setAutoBusy(false);
        });
      }
      return ret;
    },
    [effectiveBusy, disabled, onClick]
  );
  return /* @__PURE__ */ jsxs(
    "button",
    {
      type,
      disabled: disabled || effectiveBusy,
      "aria-busy": effectiveBusy ? "true" : void 0,
      className: `q-btn q-btn--${variant} q-btn--${size} ${className}`.trim(),
      onClick: onClick ? handleClick : void 0,
      ...rest,
      children: [
        effectiveBusy ? /* @__PURE__ */ jsx("span", { className: "q-spin", "aria-hidden": "true" }) : icon ? /* @__PURE__ */ jsx(Icon, { name: icon, size: size === "sm" ? 14 : 16 }) : null,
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
function SearchInput({ value, onChange, placeholder = "搜索…", className = "", ...rest }) {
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
    value ? /* @__PURE__ */ jsx("button", { type: "button", className: "q-search-wrap__clear", "aria-label": "清除搜索", onClick: () => onChange(""), children: /* @__PURE__ */ jsx(Icon, { name: "x", size: 14 }) }) : null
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
function HelpTip({ text, children, label = "查看说明", className = "", testId }) {
  const content = children ?? text;
  const [hoverOpen, setHoverOpen] = useState2(false);
  const [pinned, setPinned] = useState2(false);
  const [posStyle, setPosStyle] = useState2(null);
  const btnRef = useRef2(null);
  const popRef = useRef2(null);
  const open = Boolean(hoverOpen || pinned);
  useEffect2(() => {
    if (!open || typeof window === "undefined") return void 0;
    const syncPos = () => {
      const el = btnRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 800;
      const openUp = r.top > 140 && (vh - r.bottom < 160 || r.top >= vh - r.bottom);
      const centerX = r.left + r.width / 2;
      const next = {};
      if (openUp) {
        next.bottom = `${Math.max(8, vh - r.top + 8)}px`;
      } else {
        next.top = `${Math.min(vh - 36, r.bottom + 8)}px`;
      }
      if (centerX < 164) {
        next.left = `${Math.max(12, r.left)}px`;
      } else if (vw - centerX < 164) {
        next.right = `${Math.max(12, vw - r.right)}px`;
      } else {
        next.left = `${centerX}px`;
        next.transform = "translateX(-50%)";
      }
      setPosStyle(next);
    };
    syncPos();
    window.addEventListener("scroll", syncPos, true);
    window.addEventListener("resize", syncPos);
    const onDocDown = (ev) => {
      const t = ev.target;
      if (btnRef.current && btnRef.current.contains(t)) return;
      if (popRef.current && popRef.current.contains(t)) return;
      setPinned(false);
      setHoverOpen(false);
    };
    const onKey = (ev) => {
      if (ev.key === "Escape") {
        setPinned(false);
        setHoverOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocDown);
    document.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", syncPos, true);
      window.removeEventListener("resize", syncPos);
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  if (!content) return null;
  const ariaText = typeof text === "string" && text.trim() ? text.trim() : label;
  return /* @__PURE__ */ jsxs(Fragment, { children: [
    /* @__PURE__ */ jsx(
      "button",
      {
        ref: btnRef,
        type: "button",
        className: `q-helptip ${className}`.trim(),
        "aria-label": ariaText,
        "aria-expanded": open ? "true" : "false",
        "data-testid": testId,
        onMouseEnter: () => setHoverOpen(true),
        onMouseLeave: () => {
          if (!pinned) setHoverOpen(false);
        },
        onFocus: () => setHoverOpen(true),
        onBlur: () => {
          if (!pinned) setHoverOpen(false);
        },
        onClick: (e) => {
          e.preventDefault();
          e.stopPropagation();
          setPinned((prev) => {
            const next = !prev;
            if (!next) setHoverOpen(false);
            return next;
          });
        },
        children: /* @__PURE__ */ jsx(Icon, { name: "helpCircle", size: 14 })
      }
    ),
    open && posStyle ? /* @__PURE__ */ jsx(Portal, { children: /* @__PURE__ */ jsx(
      "div",
      {
        ref: popRef,
        className: "q-helptip__pop",
        role: "tooltip",
        style: posStyle,
        onMouseEnter: () => setHoverOpen(true),
        onMouseLeave: () => {
          if (!pinned) setHoverOpen(false);
        },
        children: content
      }
    ) }) : null
  ] });
}
function useFloatingAnchor(open, wrapRef) {
  const [rect, setRect] = useState2(null);
  useEffect2(() => {
    if (!open || typeof window === "undefined") return void 0;
    const sync = () => {
      const el = wrapRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vh = window.innerHeight || 800;
      const spaceBelow = vh - r.bottom;
      const openUp = spaceBelow < 328 && r.top > spaceBelow;
      setRect({
        top: r.top,
        bottom: r.bottom,
        left: r.left,
        right: r.right,
        width: r.width,
        vh,
        vw: window.innerWidth || 1280,
        openUp
      });
    };
    sync();
    window.addEventListener("scroll", sync, true);
    window.addEventListener("resize", sync);
    return () => {
      window.removeEventListener("scroll", sync, true);
      window.removeEventListener("resize", sync);
    };
  }, [open, wrapRef]);
  return rect;
}
function Combobox({
  value,
  onChange,
  options = [],
  placeholder = "请选择",
  searchable = false,
  searchPlaceholder = "搜索…",
  allowClear = false,
  inline = false,
  multiple = false,
  disabled = false,
  className = "",
  testId
}) {
  const { portalNode } = useContext(ThemeRootContext);
  const [open, setOpen] = useState2(false);
  const [kw, setKw] = useState2("");
  const wrapRef = useRef2(null);
  const popRef = useRef2(null);
  const anchorRect = useFloatingAnchor(open, wrapRef);
  useEffect2(() => {
    if (!open || typeof document === "undefined") return void 0;
    const onDoc = (e) => {
      const inWrap = wrapRef.current && wrapRef.current.contains(e.target);
      const inPop = popRef.current && popRef.current.contains(e.target);
      if (!inWrap && !inPop) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey, true);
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
      return picked.map((o) => o.label).join("、");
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
              " · ",
              triggerText.sub
            ] }) : null
          ] }) : /* @__PURE__ */ jsx("span", { className: "q-combo__placeholder", children: placeholder }) }),
          /* @__PURE__ */ jsx(Icon, { name: "chevronDown", size: 14 })
        ]
      }
    ),
    open && anchorRect && typeof document !== "undefined" ? createPortal(
      /* @__PURE__ */ jsxs(
        "div",
        {
          ref: popRef,
          className: "q-pop",
          role: "listbox",
          style: {
            position: "fixed",
            left: Math.max(8, Math.min(anchorRect.left, anchorRect.vw - Math.max(anchorRect.width, 220) - 8)),
            minWidth: Math.max(anchorRect.width, 220),
            maxWidth: Math.min(420, anchorRect.vw - 16),
            ...anchorRect.openUp ? { bottom: anchorRect.vh - anchorRect.top + 4 } : { top: anchorRect.bottom + 4 }
          },
          children: [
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
            allowClear && !multiple && value !== "" && value != null ? /* @__PURE__ */ jsx("button", { type: "button", className: "q-combo__option", onClick: () => pick(""), children: /* @__PURE__ */ jsx("span", { className: "q-muted", children: "不限 / 清空" }) }) : null,
            grouped.length === 0 ? /* @__PURE__ */ jsx("div", { className: "q-subtle", style: { padding: "12px 8px", textAlign: "center" }, children: "无匹配项" }) : grouped.map(([grp, rows]) => /* @__PURE__ */ jsxs(React2.Fragment, { children: [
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
          ]
        }
      ),
      portalNode || document.body
    ) : null
  ] });
}
function PersonPicker({
  users = [],
  preferDeptName = "",
  value,
  onChange,
  multiple = false,
  allowClear = true,
  placeholder = "选择人员",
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
      return dedup.join(" · ");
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
        group: preferDeptName ? isPref ? `本部门 · ${preferDeptName}` : "本单位其他人员" : void 0,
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
      searchPlaceholder: "搜索姓名或部门…",
      placeholder,
      disabled,
      testId
    }
  );
}
function DropdownMenu({ items = [], trigger, align = "right", label = "更多操作", footer = "", testId }) {
  const { portalNode } = useContext(ThemeRootContext);
  const [open, setOpen] = useState2(false);
  const wrapRef = useRef2(null);
  const popRef = useRef2(null);
  const anchorRect = useFloatingAnchor(open, wrapRef);
  useEffect2(() => {
    if (!open || typeof document === "undefined") return void 0;
    const onDoc = (e) => {
      const inWrap = wrapRef.current && wrapRef.current.contains(e.target);
      const inPop = popRef.current && popRef.current.contains(e.target);
      if (!inWrap && !inPop) setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);
  const visible = items.filter(Boolean);
  if (!visible.length) return null;
  return /* @__PURE__ */ jsxs("div", { ref: wrapRef, style: { position: "relative", display: "inline-flex" }, "data-testid": testId, children: [
    trigger ? /* @__PURE__ */ jsx("span", { style: { display: "inline-flex" }, onClick: (e) => {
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
    open && anchorRect && typeof document !== "undefined" ? createPortal(
      /* @__PURE__ */ jsxs(
        "div",
        {
          ref: popRef,
          className: "q-pop",
          role: "menu",
          style: {
            position: "fixed",
            minWidth: 156,
            ...align === "right" ? { right: Math.max(8, anchorRect.vw - anchorRect.right) } : { left: Math.max(8, anchorRect.left) },
            ...anchorRect.openUp ? { bottom: anchorRect.vh - anchorRect.top + 4 } : { top: anchorRect.bottom + 4 }
          },
          onClick: (e) => e.stopPropagation(),
          children: [
            visible.map(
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
            ),
            footer ? /* @__PURE__ */ jsx("div", { className: "q-menu-footer", children: footer }) : null
          ]
        }
      ),
      portalNode || document.body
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
function Segmented({ items, options, value, onChange, className = "", testId }) {
  const resolvedItems = Array.isArray(items) ? items : Array.isArray(options) ? options : [];
  return /* @__PURE__ */ jsx("div", { className: `q-seg ${className}`.trim(), role: "group", "data-testid": testId, children: resolvedItems.map((it) => {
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
function Tag({ icon, tone, onRemove, children, className = "" }) {
  return /* @__PURE__ */ jsxs("span", { className: `q-tag ${className}`.trim(), "data-tone": tone || void 0, children: [
    icon ? /* @__PURE__ */ jsx(Icon, { name: icon, size: 13 }) : null,
    /* @__PURE__ */ jsx("span", { children }),
    onRemove ? /* @__PURE__ */ jsx("button", { type: "button", className: "q-tag__rm", "aria-label": "移除", onClick: (e) => {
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
  emptyTitle = "暂无数据",
  emptyDesc,
  emptyAction,
  onRowClick,
  selectedKey,
  ariaLabel = "数据列表",
  testId
}) {
  if (error) {
    return /* @__PURE__ */ jsx(
      EmptyState,
      {
        icon: "alert",
        title: "加载失败",
        desc: error,
        action: onRetry ? /* @__PURE__ */ jsx(Button, { size: "sm", onClick: onRetry, children: "重试" }) : null
      }
    );
  }
  if (loading && rows.length === 0) {
    return /* @__PURE__ */ jsx(TableSkeleton, { rows: 6 });
  }
  if (!loading && rows.length === 0) {
    return /* @__PURE__ */ jsx(EmptyState, { icon: "inbox", title: emptyTitle, desc: emptyDesc, action: emptyAction });
  }
  return /* @__PURE__ */ jsx("div", { className: "q-table-wrap", role: "region", "aria-label": ariaLabel, "data-testid": testId, children: /* @__PURE__ */ jsxs("table", { className: `q-table ${compact ? "q-table--compact" : ""}`.trim(), children: [
    /* @__PURE__ */ jsx("thead", { children: /* @__PURE__ */ jsx("tr", { children: columns.map((col) => {
      const alignCls = col.align === "right" ? "q-col-num" : col.align === "center" ? "q-col-center" : "";
      const thCls = col.isActions ? ["q-col-actions", col.className].filter(Boolean).join(" ") : [alignCls, col.className].filter(Boolean).join(" ");
      const colStyle = col.width || col.minWidth || col.maxWidth ? {
        ...col.width ? { width: col.width } : null,
        ...col.minWidth ? { minWidth: col.minWidth } : null,
        ...col.maxWidth ? { maxWidth: col.maxWidth } : null
      } : void 0;
      return /* @__PURE__ */ jsx(
        "th",
        {
          "data-pri": col.priority || void 0,
          className: thCls || void 0,
          style: colStyle,
          children: col.title || ""
        },
        col.key
      );
    }) }) }),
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
            const alignCls = col.align === "right" ? "q-col-num" : col.align === "center" ? "q-col-center" : "";
            const tdCls = col.isActions ? ["q-col-actions", always ? "" : "q-col-actions--hover", col.className].filter(Boolean).join(" ") : [alignCls, col.className].filter(Boolean).join(" ");
            const tdStyle = col.minWidth || col.maxWidth ? {
              ...col.minWidth ? { minWidth: col.minWidth } : null,
              ...col.maxWidth ? { maxWidth: col.maxWidth } : null
            } : void 0;
            const cellContent = col.render ? col.render(row, idx) : row[col.key];
            const isWrappedActions = React2.isValidElement(cellContent) && typeof cellContent.type === "string" && String(cellContent.props?.className || "").includes("q-actions");
            return /* @__PURE__ */ jsx(
              "td",
              {
                "data-pri": col.priority || void 0,
                "data-always": col.isActions && always ? "true" : void 0,
                className: tdCls || void 0,
                style: tdStyle,
                onClick: col.isActions ? (e) => e.stopPropagation() : void 0,
                children: col.isActions && cellContent != null && !isWrappedActions ? /* @__PURE__ */ jsx("div", { className: "q-actions", children: cellContent }) : cellContent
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
  bodyFlush = false,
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
  const drawerRef = useRef2(null);
  const requestClose = useCallback(
    async (fromScrim = false) => {
      if (!onClose) return;
      if (dirty) {
        if (fromScrim) return;
        const ok = confirm ? await confirm({
          title: "放弃未保存的修改？",
          body: "当前表单存在尚未保存的内容，关闭后修改将丢失。",
          confirmText: "放弃修改",
          cancelText: "继续编辑",
          tone: "danger"
        }) : window.confirm("放弃未保存的修改？");
        if (!ok) return;
      }
      onClose();
    },
    [dirty, onClose, confirm]
  );
  useEffect2(() => {
    if (!open || typeof document === "undefined") return void 0;
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (e.defaultPrevented || document.querySelector(".q-pop, .q-modal-wrap, .q-cmdk-scrim")) {
        return;
      }
      const allDrawers = document.querySelectorAll(".q-drawer");
      if (allDrawers.length > 1 && drawerRef.current && allDrawers[allDrawers.length - 1] !== drawerRef.current) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      requestClose(false);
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
        ref: drawerRef,
        className: `q-drawer q-drawer--${size}`,
        role: "dialog",
        "aria-modal": "true",
        "aria-label": typeof title === "string" ? title : "详情面板",
        "data-testid": testId,
        children: [
          /* @__PURE__ */ jsxs("header", { className: "q-drawer__head", children: [
            eyebrow ? /* @__PURE__ */ jsx("div", { className: "q-drawer__eyebrow", children: eyebrow }) : null,
            /* @__PURE__ */ jsx("h2", { className: "q-drawer__title", children: title }),
            holdBar ? /* @__PURE__ */ jsx("div", { className: "q-drawer__hold", children: holdBar }) : null,
            /* @__PURE__ */ jsxs("div", { className: "q-drawer__tools", children: [
              tools,
              /* @__PURE__ */ jsx(IconButton, { icon: "x", label: "关闭", onClick: () => requestClose(false) })
            ] })
          ] }),
          /* @__PURE__ */ jsx("div", { className: `q-drawer__body ${bodyFlush ? "q-drawer__body--flush" : ""}`.trim(), children }),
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
  const modalRef = useRef2(null);
  useEffect2(() => {
    if (!open || !dismissible || typeof document === "undefined") return void 0;
    const onKey = (e) => {
      if (e.key !== "Escape" || !onClose) return;
      if (e.defaultPrevented || document.querySelector(".q-pop")) return;
      const allModals = document.querySelectorAll(".q-modal");
      if (allModals.length > 1 && modalRef.current && allModals[allModals.length - 1] !== modalRef.current) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, dismissible, onClose]);
  if (!open) return null;
  return /* @__PURE__ */ jsxs(Portal, { children: [
    /* @__PURE__ */ jsx("div", { className: "q-scrim q-scrim--modal", onClick: () => dismissible && onClose ? onClose() : void 0 }),
    /* @__PURE__ */ jsx("div", { className: "q-modal-wrap", onClick: () => dismissible && onClose ? onClose() : void 0, children: /* @__PURE__ */ jsxs(
      "div",
      {
        ref: modalRef,
        className: `q-modal ${size === "m" ? "q-modal--m" : size === "l" ? "q-modal--l" : size === "xl" ? "q-modal--xl" : size === "viewer" ? "q-modal--viewer" : ""}`.trim(),
        role: "dialog",
        "aria-modal": "true",
        "data-testid": testId,
        onClick: (e) => e.stopPropagation(),
        children: [
          /* @__PURE__ */ jsxs("div", { className: "q-modal__head", children: [
            /* @__PURE__ */ jsx("h3", { className: "q-modal__title", children: title }),
            dismissible && onClose ? /* @__PURE__ */ jsx(IconButton, { icon: "x", label: "关闭", size: "sm", onClick: onClose }) : null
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
  const confirm = useCallback((opts) => {
    return new Promise((resolve) => {
      setState({
        title: opts.title || "请确认操作",
        body: opts.body || "",
        confirmText: opts.confirmText || "确认",
        cancelText: opts.cancelText || "取消",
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
        children: /* @__PURE__ */ jsx("div", { className: "q-confirm-body", children: state.body })
      }
    ) : null
  ] });
}
function useConfirm() {
  return useContext(ConfirmContext);
}
function ToastProvider({ children, portalNode }) {
  const [items, setItems] = useState2([]);
  const toast = useCallback((message, tone = "default") => {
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
function AttentionStrip({ segments = [], actionText = "查看", onClick, testId }) {
  const valid = segments.filter(Boolean);
  if (!valid.length) return null;
  return /* @__PURE__ */ jsxs("button", { type: "button", className: "q-strip", onClick, "data-testid": testId, children: [
    valid.map((seg, i) => /* @__PURE__ */ jsxs(React2.Fragment, { children: [
      i > 0 ? /* @__PURE__ */ jsx("span", { className: "q-sep", children: "·" }) : null,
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
    const isZero = m.value === 0 || m.value === "0" || m.value == null || m.value === "—";
    const display = m.value == null || Number.isNaN(m.value) ? "—" : m.value;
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
function Timeline({ items = [], title = "流转记录", defaultCount = 3, testId }) {
  const [expanded, setExpanded] = useState2(false);
  if (!items.length) return null;
  const shown = expanded ? items : items.slice(0, defaultCount);
  const hasMore = items.length > defaultCount;
  return /* @__PURE__ */ jsxs("section", { className: "q-history", "data-testid": testId, children: [
    /* @__PURE__ */ jsxs("div", { className: "q-section-head", children: [
      /* @__PURE__ */ jsxs("span", { className: "q-section-title", children: [
        title,
        " · ",
        items.length,
        " 条"
      ] }),
      hasMore ? /* @__PURE__ */ jsxs("button", { type: "button", className: "q-history__toggle", onClick: () => setExpanded((p) => !p), children: [
        /* @__PURE__ */ jsx("span", { children: expanded ? "收起" : `查看全部 ${items.length} 条` }),
        /* @__PURE__ */ jsx(Icon, { name: expanded ? "chevronUp" : "chevronDown", size: 14 })
      ] }) : null
    ] }),
    /* @__PURE__ */ jsx("ol", { className: "q-tl", children: shown.map((it, idx) => /* @__PURE__ */ jsxs("li", { className: "q-tl__item", "data-tone": it.tone || "done", children: [
      /* @__PURE__ */ jsx("time", { className: "q-tl__time", children: it.time ? fmtTime(it.time) : "—" }),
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
  const glyph = char || String(name).trim().slice(0, 1) || "员";
  const slot = avatarSlot(seed || name || glyph);
  const cls = [
    "q-avatar",
    kind === "employee" ? "q-avatar--employee" : "",
    size === "sm" ? "q-avatar--sm" : "",
    className
  ].filter(Boolean).join(" ");
  return /* @__PURE__ */ jsx("span", { className: cls, "data-slot": slot, "aria-hidden": "true", children: glyph });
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
function FileDropzone({ label = "点击或拖拽文件至此处上传", hint, accept, multiple = false, onFiles, disabled = false, testId }) {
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
        }, children: "选择文件" }),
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
function PolishDiffView({ originalText = "", suggestedText = "", title = "智能润色对比预览", onAdopt, onDiscard }) {
  return /* @__PURE__ */ jsxs("div", { children: [
    /* @__PURE__ */ jsxs("div", { className: "q-section-head", children: [
      /* @__PURE__ */ jsx("span", { className: "q-section-title", children: title }),
      /* @__PURE__ */ jsxs("div", { style: { display: "flex", gap: 8 }, children: [
        /* @__PURE__ */ jsx(Button, { size: "sm", variant: "ghost", onClick: onDiscard, children: "放弃" }),
        /* @__PURE__ */ jsx(Button, { size: "sm", variant: "primary", icon: "check", onClick: () => onAdopt(suggestedText), children: "采纳替换" })
      ] })
    ] }),
    /* @__PURE__ */ jsxs("div", { className: "q-diff", children: [
      /* @__PURE__ */ jsxs("div", { className: "q-diff__col", children: [
        /* @__PURE__ */ jsx("div", { className: "q-diff__head", children: "修改前原文" }),
        /* @__PURE__ */ jsx("div", { className: "q-diff__box", children: originalText || "（空）" })
      ] }),
      /* @__PURE__ */ jsxs("div", { className: "q-diff__col", children: [
        /* @__PURE__ */ jsx("div", { className: "q-diff__head", children: "智能生成建议" }),
        /* @__PURE__ */ jsx("div", { className: "q-diff__box q-diff__box--new", children: suggestedText })
      ] })
    ] })
  ] });
}

// deploy/instance/ui-kit/src/document.jsx
import React3, { useCallback as useCallback2, useEffect as useEffect3, useMemo as useMemo2, useRef as useRef3, useState as useState3 } from "react";
import { Fragment as Fragment2, jsx as jsx2, jsxs as jsxs2 } from "react/jsx-runtime";
var UNIVER_EXTS = /* @__PURE__ */ new Set([".docx", ".xlsx", ".csv", ".tsv", ".univer"]);
var PAGE_PREVIEW_EXTS = /* @__PURE__ */ new Set([".ofd", ".pdf", ".pptx", ".doc", ".xls", ".ppt"]);
var LEGACY_OFFICE_EXTS = /* @__PURE__ */ new Set([".doc", ".xls", ".ppt"]);
var IMAGE_EXTS = /* @__PURE__ */ new Set([".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"]);
var HTML_EXTS = /* @__PURE__ */ new Set([".html", ".htm"]);
var TEXT_EXTS = /* @__PURE__ */ new Set([
  ".md",
  ".markdown",
  ".txt",
  ".json",
  ".jsonl",
  ".yaml",
  ".yml",
  ".toml",
  ".ini",
  ".conf",
  ".log",
  ".py",
  ".js",
  ".jsx",
  ".mjs",
  ".cjs",
  ".ts",
  ".tsx",
  ".css",
  ".sql",
  ".sh",
  ".xml"
]);
function DocumentSurface({
  path: rawPath = "",
  bytes = null,
  collabId = "",
  collabBaseUrl = "/services/platform",
  title = "",
  readOnly = false,
  sheet = "",
  range = "",
  initialPage = 1,
  onCollabPresence,
  onDirty,
  onSave,
  onError,
  onConverted,
  editorRef,
  className = "",
  testId = "q-document-surface"
}) {
  useEffect3(() => {
    ensureQinghengStyles();
  }, []);
  const inspectActive = Boolean(getInspectContext()?.active);
  const effectiveReadOnly = Boolean(readOnly || inspectActive);
  const cleanCollabId = String(collabId || "").trim();
  const cleanCollabBase = String(collabBaseUrl || "/services/platform").replace(/\/+$/, "");
  const cleanPath = String(rawPath || "").replace(/\\/g, "/").replace(/^\/+/, "").trim();
  const displayTitle = String(title || cleanPath.split("/").pop() || "在线文稿").trim();
  const ext = useMemo2(
    () => extOfPath(bytes ? displayTitle : cleanPath || displayTitle),
    [bytes, cleanPath, displayTitle]
  );
  const isPagePreviewExt = !cleanCollabId && PAGE_PREVIEW_EXTS.has(ext);
  const isUniverBytes = !cleanCollabId && Boolean(bytes && (!ext || UNIVER_EXTS.has(ext)));
  const bufferHostRef = useRef3(null);
  const pagesContainerRef = useRef3(null);
  const univerHaltedRef = useRef3(false);
  const onCollabPresenceRef = useRef3(onCollabPresence);
  const onDirtyRef = useRef3(onDirty);
  const onSaveRef = useRef3(onSave);
  const onErrorRef = useRef3(onError);
  onCollabPresenceRef.current = onCollabPresence;
  onDirtyRef.current = onDirty;
  onSaveRef.current = onSave;
  onErrorRef.current = onError;
  const pagePreviewSeqRef = useRef3(0);
  const pagePreviewAbortRef = useRef3(null);
  const [bufferErr, setBufferErr] = useState3("");
  const [collabSessionReady, setCollabSessionReady] = useState3(false);
  const [collabReloadKey, setCollabReloadKey] = useState3(0);
  const [collabIframeReady, setCollabIframeReady] = useState3(false);
  const [collabErr, setCollabErr] = useState3("");
  const [collabMeta, setCollabMeta] = useState3({ users: [], rev: 1, locked: false });
  useEffect3(() => {
    if (!cleanCollabId) {
      setCollabSessionReady(false);
      setCollabIframeReady(false);
      setCollabErr("");
      return void 0;
    }
    let cancelled = false;
    setCollabErr("");
    setCollabIframeReady(false);
    Promise.resolve(warmSession(cleanCollabBase)).then(() => {
      if (!cancelled) setCollabSessionReady(true);
    }).catch(() => {
      if (!cancelled) setCollabSessionReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, [cleanCollabId, cleanCollabBase, collabReloadKey]);
  useEffect3(() => {
    if (!cleanCollabId || typeof window === "undefined") return void 0;
    const onMsg = (ev) => {
      const data = ev?.data;
      if (!data || data.source !== "dsh-univer-collab" || data.collabId !== cleanCollabId) return;
      if (data.type === "collab-presence") {
        const users = Array.isArray(data.users) ? data.users : [];
        const rev = Number(data.rev || 1);
        const locked = Boolean(data.locked);
        setCollabMeta({ users, rev, locked });
        if (onCollabPresenceRef.current) onCollabPresenceRef.current(users, { rev, locked });
      } else if (data.type === "collab-dirty") {
        if (onDirtyRef.current) onDirtyRef.current(Boolean(data.dirty));
      } else if (data.type === "collab-error") {
        const msg = String(data.message || "协同文档同步异常");
        setCollabErr(msg);
        if (onErrorRef.current) onErrorRef.current(new Error(msg));
      }
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [cleanCollabId]);
  const [univerState, setUniverState] = useState3(null);
  const [univerErr, setUniverErr] = useState3("");
  const [univerBusy, setUniverBusy] = useState3("");
  const [iframeReady, setIframeReady] = useState3(false);
  const [pageBundle, setPageBundle] = useState3(null);
  const [pageErr, setPageErr] = useState3("");
  const [pageZoom, setPageZoom] = useState3(100);
  const [legacyConvertBusy, setLegacyConvertBusy] = useState3(false);
  const [legacyErr, setLegacyErr] = useState3("");
  const [textContent, setTextContent] = useState3(null);
  const [textErr, setTextErr] = useState3("");
  const [htmlViewMode, setHtmlViewMode] = useState3("preview");
  const [htmlTruncated, setHtmlTruncated] = useState3(false);
  const [blobImgUrl, setBlobImgUrl] = useState3("");
  useEffect3(() => {
    if (!isUniverBytes || !bufferHostRef.current) return void 0;
    let cancelled = false;
    let activeHandle = null;
    setBufferErr("");
    void mountOfficeBuffer(bufferHostRef.current, {
      bytes,
      name: displayTitle,
      readOnly: effectiveReadOnly,
      sheet,
      range,
      onDirty: (dirty) => {
        if (onDirtyRef.current) onDirtyRef.current(dirty);
      },
      onSave: (...args) => {
        if (typeof onSaveRef.current !== "function") {
          return Promise.reject(new Error("文稿保存接口未配置"));
        }
        return onSaveRef.current(...args);
      },
      onError: (e) => {
        if (!cancelled) setBufferErr(e?.message || "文稿加载失败");
        if (onErrorRef.current) onErrorRef.current(e);
      }
    }).then((h) => {
      if (cancelled) {
        h.destroy();
        return;
      }
      activeHandle = h;
      if (editorRef) editorRef.current = h;
    }).catch((e) => {
      if (!cancelled) setBufferErr(e?.message || "文稿加载失败");
    });
    return () => {
      cancelled = true;
      if (editorRef && editorRef.current === activeHandle) editorRef.current = null;
      if (activeHandle) activeHandle.destroy();
    };
  }, [isUniverBytes, bytes, displayTitle, effectiveReadOnly, sheet, range, editorRef]);
  const fetchWorkspaceUniverState = useCallback2(
    async (silent = false) => {
      if (!cleanPath || bytes || !UNIVER_EXTS.has(ext)) return;
      if (silent && univerHaltedRef.current) return;
      if (!silent) {
        univerHaltedRef.current = false;
        setUniverErr("");
        setUniverState(null);
        setIframeReady(false);
      }
      try {
        const qs = new URLSearchParams({
          file: cleanPath,
          sessionId: "__workspace__",
          readonly: effectiveReadOnly ? "1" : "0"
        });
        const resp = await fetch(instanceApiUrl(`univer-api/state?${qs.toString()}`), {
          credentials: "same-origin"
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data || data.ok === false || !data.viewerUrl) {
          if (resp.status >= 400 && resp.status < 500) {
            univerHaltedRef.current = true;
          }
          throw new Error(data && data.message || "读取在线办公文档状态失败");
        }
        univerHaltedRef.current = false;
        setUniverState((prev) => {
          if (prev && prev.viewerUrl === data.viewerUrl && prev.officeBridge?.saveStatus === data.officeBridge?.saveStatus && prev.officeBridge?.savedAt === data.officeBridge?.savedAt) {
            return prev;
          }
          return data;
        });
      } catch (err) {
        if (!silent) setUniverErr(err && err.message || "打开在线办公文档失败");
      }
    },
    [cleanPath, bytes, ext, effectiveReadOnly]
  );
  useEffect3(() => {
    if (bytes || !cleanPath || !UNIVER_EXTS.has(ext)) return void 0;
    void fetchWorkspaceUniverState(false);
    if (effectiveReadOnly) return void 0;
    const IDLE_PAUSE_MS = 5 * 60 * 1e3;
    let lastActiveAt = Date.now();
    let pausedForIdle = false;
    const markActive = () => {
      const wasPaused = pausedForIdle;
      lastActiveAt = Date.now();
      if (wasPaused && (typeof document === "undefined" || !document.hidden)) {
        pausedForIdle = false;
        void fetchWorkspaceUniverState(true);
      }
    };
    const onFocus = () => {
      lastActiveAt = Date.now();
      if (typeof document === "undefined" || !document.hidden) {
        pausedForIdle = false;
        void fetchWorkspaceUniverState(true);
      }
    };
    const onVisibility = () => {
      if (typeof document !== "undefined" && !document.hidden) {
        lastActiveAt = Date.now();
        pausedForIdle = false;
        void fetchWorkspaceUniverState(true);
      }
    };
    const activityEvents = ["pointerdown", "keydown", "wheel", "touchstart"];
    if (typeof window !== "undefined") {
      for (const ev of activityEvents) {
        window.addEventListener(ev, markActive, { passive: true, capture: true });
      }
      window.addEventListener("focus", onFocus);
    }
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", onVisibility);
    }
    const t = setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) {
        pausedForIdle = true;
        return;
      }
      if (Date.now() - lastActiveAt >= IDLE_PAUSE_MS) {
        pausedForIdle = true;
        return;
      }
      void fetchWorkspaceUniverState(true);
    }, 3e3);
    return () => {
      clearInterval(t);
      if (typeof window !== "undefined") {
        for (const ev of activityEvents) {
          window.removeEventListener(ev, markActive, true);
        }
        window.removeEventListener("focus", onFocus);
      }
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", onVisibility);
      }
    };
  }, [bytes, cleanPath, ext, effectiveReadOnly, fetchWorkspaceUniverState]);
  const fetchPagePreview = useCallback2(async () => {
    if (!isPagePreviewExt || !bytes && !cleanPath) {
      return;
    }
    if (pagePreviewAbortRef.current) {
      try {
        pagePreviewAbortRef.current.abort();
      } catch {
      }
      pagePreviewAbortRef.current = null;
    }
    const seq = ++pagePreviewSeqRef.current;
    const ctrl = typeof AbortController === "function" ? new AbortController() : null;
    pagePreviewAbortRef.current = ctrl;
    setPageBundle(null);
    setPageErr("");
    try {
      if (bytes) {
        const bundle = await renderOfficeBufferPages(bytes, { name: displayTitle });
        if (seq !== pagePreviewSeqRef.current || ctrl?.signal?.aborted) return;
        setPageBundle({
          cacheKey: bundle.cacheKey,
          pageCount: bundle.pageCount,
          pages: bundle.pages,
          pageImageUrl: bundle.pageImageUrl
        });
        return;
      }
      const resp = await fetch(
        instanceApiUrl(`api/dsh-web-library/preview-pages?path=${encodeURIComponent(cleanPath)}`),
        { credentials: "same-origin", ...ctrl ? { signal: ctrl.signal } : {} }
      );
      const data = await resp.json().catch(() => ({}));
      if (seq !== pagePreviewSeqRef.current || ctrl?.signal?.aborted) return;
      if (!resp.ok || !data || data.ok === false || !Array.isArray(data.pages) || !data.cacheKey) {
        throw new Error(data && (data.error || data.message) || "生成高清版式预览页面失败");
      }
      const ck = String(data.cacheKey);
      setPageBundle({
        cacheKey: ck,
        pageCount: Number(data.pageCount) || data.pages.length,
        pages: data.pages,
        pageImageUrl: (pageNo) => instanceApiUrl(
          `api/dsh-web-library/preview-page-image?key=${encodeURIComponent(ck)}&page=${pageNo}`
        )
      });
    } catch (err) {
      if (seq !== pagePreviewSeqRef.current || ctrl?.signal?.aborted || err?.name === "AbortError") {
        return;
      }
      setPageErr(err && err.message || "生成高清版式预览页面失败");
    } finally {
      if (pagePreviewAbortRef.current === ctrl) {
        pagePreviewAbortRef.current = null;
      }
    }
  }, [bytes, cleanPath, displayTitle, isPagePreviewExt]);
  useEffect3(() => {
    if (!isPagePreviewExt || !bytes && !cleanPath) {
      return void 0;
    }
    setPageZoom(100);
    void fetchPagePreview();
    return () => {
      pagePreviewSeqRef.current += 1;
      if (pagePreviewAbortRef.current) {
        try {
          pagePreviewAbortRef.current.abort();
        } catch {
        }
        pagePreviewAbortRef.current = null;
      }
    };
  }, [bytes, cleanPath, isPagePreviewExt, fetchPagePreview]);
  useEffect3(() => {
    const targetNo = Number(initialPage) || 1;
    const container = pagesContainerRef.current;
    if (!pageBundle || targetNo <= 1 || !container) return;
    const node = container.querySelector(`[data-page="${targetNo}"]`);
    if (node) {
      const cRect = container.getBoundingClientRect();
      const nRect = node.getBoundingClientRect();
      container.scrollTop += nRect.top - cRect.top - 12;
    }
  }, [pageBundle, initialPage]);
  useEffect3(() => {
    if (!bytes || !IMAGE_EXTS.has(ext) || typeof URL === "undefined" || !URL.createObjectURL) {
      setBlobImgUrl("");
      return void 0;
    }
    const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const url = URL.createObjectURL(new Blob([u8]));
    setBlobImgUrl(url);
    return () => {
      try {
        URL.revokeObjectURL(url);
      } catch {
      }
    };
  }, [bytes, ext]);
  useEffect3(() => {
    const isHtml = HTML_EXTS.has(ext);
    if (!TEXT_EXTS.has(ext) && !isHtml || !bytes && !cleanPath) return void 0;
    let cancelled = false;
    setTextContent(null);
    setTextErr("");
    setHtmlTruncated(false);
    if (isHtml) setHtmlViewMode("preview");
    const maxBytes = isHtml ? 2 * 1024 * 1024 : 512 * 1024;
    const run = async () => {
      try {
        let buf;
        if (bytes) {
          const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
          buf = u8.buffer.slice(u8.byteOffset, u8.byteOffset + u8.byteLength);
        } else {
          const resp = await fetch(
            instanceApiUrl(`api/dsh-web-library/download?path=${encodeURIComponent(cleanPath)}`),
            { credentials: "same-origin" }
          );
          if (!resp.ok) throw new Error(isHtml ? "读取 HTML 网页文件失败" : "读取文本文件内容失败");
          buf = await resp.arrayBuffer();
        }
        const slice = buf.byteLength > maxBytes ? buf.slice(0, maxBytes) : buf;
        const decoded = new TextDecoder("utf-8", { fatal: false }).decode(slice);
        const suffix = buf.byteLength > maxBytes && !isHtml ? `

…（文件较大，仅展示前 ${Math.round(maxBytes / 1024)} KB 内容）` : "";
        if (!cancelled) {
          setHtmlTruncated(isHtml && buf.byteLength > maxBytes);
          setTextContent(decoded + suffix);
        }
      } catch (err) {
        if (!cancelled) setTextErr(err && err.message || "读取文本失败");
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [bytes, cleanPath, ext]);
  if (cleanCollabId) {
    const collabSrc = `${cleanCollabBase}/collab/view/${encodeURIComponent(cleanCollabId)}?readOnly=${effectiveReadOnly ? "1" : "0"}&embedded=1`;
    const isReadOnlyCollab = effectiveReadOnly || collabMeta.locked;
    const collabTone = collabErr ? "danger" : isReadOnlyCollab ? "idle" : "active";
    const onlineCount = collabMeta.users.length;
    const collabStatusText = collabErr ? collabErr : isReadOnlyCollab ? `只读协同视图 · 版本 v${collabMeta.rev}${onlineCount > 0 ? ` · ${onlineCount} 人在线` : ""}` : `多人实时协同中 · 版本 v${collabMeta.rev}${onlineCount > 0 ? ` · ${onlineCount} 人在线` : ""}`;
    return /* @__PURE__ */ jsxs2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, "data-collab-id": cleanCollabId, children: [
      /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar", "data-testid": "q-doc-status-bar", children: [
        /* @__PURE__ */ jsx2(StatusDot, { tone: collabTone, label: collabStatusText }),
        /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar__actions", children: [
          onlineCount > 0 ? /* @__PURE__ */ jsx2(
            "div",
            {
              style: { display: "inline-flex", alignItems: "center", gap: 6, marginRight: 6, flexWrap: "wrap" },
              "data-testid": "q-collab-presence-list",
              children: collabMeta.users.slice(0, 6).map((u, idx) => /* @__PURE__ */ jsxs2(
                "span",
                {
                  style: {
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    fontSize: 12,
                    padding: "1px 7px",
                    borderRadius: 999,
                    background: "var(--q-surface-2)",
                    border: "1px solid var(--q-line)"
                  },
                  children: [
                    /* @__PURE__ */ jsx2(
                      "span",
                      {
                        style: {
                          width: 7,
                          height: 7,
                          borderRadius: "50%",
                          background: u.color || "var(--q-brand)"
                        }
                      }
                    ),
                    u.realName || u.username
                  ]
                },
                `${u.username || idx}-${idx}`
              ))
            }
          ) : null,
          /* @__PURE__ */ jsx2(
            Button,
            {
              size: "sm",
              variant: "ghost",
              onClick: () => setCollabReloadKey((k) => k + 1),
              children: "重新连接"
            }
          )
        ] })
      ] }),
      /* @__PURE__ */ jsx2("div", { className: "q-doc-stage", children: !collabSessionReady ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
        "正在验证协同身份并连接《",
        displayTitle,
        "》…"
      ] }) : /* @__PURE__ */ jsxs2(Fragment2, { children: [
        !collabIframeReady ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
          "正在加载多人实时协同画布《",
          displayTitle,
          "》…"
        ] }) : null,
        /* @__PURE__ */ jsx2(
          "iframe",
          {
            className: `q-doc-frame ${collabIframeReady ? "q-doc-frame--ready" : "q-doc-frame--loading"}`,
            src: collabSrc,
            title: displayTitle,
            "data-univer-iframe": "collab",
            onLoad: () => setCollabIframeReady(true)
          },
          `${collabSrc}::${collabReloadKey}`
        )
      ] }) })
    ] });
  }
  if (isUniverBytes) {
    return /* @__PURE__ */ jsxs2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: [
      bufferErr ? /* @__PURE__ */ jsx2(EmptyState, { icon: "alert", title: "在线文稿未能打开", desc: bufferErr }) : null,
      /* @__PURE__ */ jsx2(
        "div",
        {
          ref: bufferHostRef,
          className: "q-doc-surface__host",
          style: bufferErr ? { display: "none" } : void 0
        }
      )
    ] });
  }
  if (!cleanPath && !bytes) {
    return /* @__PURE__ */ jsx2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: /* @__PURE__ */ jsx2(EmptyState, { icon: "file", title: "未选择预览文档", desc: "请从列表中点击需要查看或编辑的文档。" }) });
  }
  if (UNIVER_EXTS.has(ext)) {
    const bridge = univerState?.officeBridge || null;
    const viewerSrc = univerState?.viewerUrl ? resolveUniverViewerUrl(univerState.viewerUrl) : "";
    const saveStatus = univerBusy === "save" ? "saving" : bridge?.saveStatus || "idle";
    let tone = effectiveReadOnly ? "idle" : "active";
    let statusLabel = effectiveReadOnly ? "只读预览 · 不会改动原文件" : "在线编辑模式 · 修改自动回写至原文件";
    if (!effectiveReadOnly) {
      if (saveStatus === "saving") {
        tone = "warn";
        statusLabel = "正在自动保存至原文件…";
      } else if (saveStatus === "error") {
        tone = "danger";
        statusLabel = `自动保存失败：${bridge?.saveError || "请点击立即保存重试"}`;
      } else if (saveStatus === "saved" && bridge?.savedAt) {
        const dt = new Date(bridge.savedAt);
        const clock = Number.isNaN(dt.getTime()) ? "" : dt.toLocaleTimeString("zh-CN", { hour12: false });
        tone = "active";
        statusLabel = clock ? `已自动保存 · ${clock}` : "已自动保存";
      }
    }
    const handleManualSave = async () => {
      if (univerBusy || effectiveReadOnly) return;
      setUniverBusy("save");
      try {
        const resp = await fetch(instanceApiUrl("univer-api/office-save"), {
          method: "POST",
          credentials: "same-origin",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ file: cleanPath, sessionId: "__workspace__" })
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data && data.viewerUrl) {
          setUniverErr("");
          setUniverState(data);
        } else if (!resp.ok || data?.ok === false) {
          setUniverErr(data?.error || `手动保存失败（HTTP ${resp.status}），请稍后重试`);
        }
      } catch (err) {
        setUniverErr(err?.message || "手动保存请求失败，请检查网络连接");
      } finally {
        setUniverBusy("");
      }
    };
    const handleReload = async () => {
      if (univerBusy) return;
      setUniverBusy("reload");
      setIframeReady(false);
      try {
        const resp = await fetch(instanceApiUrl("univer-api/office-reload"), {
          method: "POST",
          credentials: "same-origin",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({
            file: cleanPath,
            sessionId: "__workspace__",
            readOnly: effectiveReadOnly
          })
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data && data.viewerUrl) {
          setUniverErr("");
          setUniverState(data);
        } else {
          setIframeReady(true);
          setUniverErr(data?.error || `重新加载失败（HTTP ${resp.status}），请稍后重试`);
        }
      } catch (err) {
        setIframeReady(true);
        setUniverErr(err?.message || "重新加载文档失败，请检查网络连接");
      } finally {
        setUniverBusy("");
      }
    };
    return /* @__PURE__ */ jsxs2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: [
      /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar", "data-testid": "q-doc-status-bar", children: [
        /* @__PURE__ */ jsx2(StatusDot, { tone, label: statusLabel }),
        /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar__actions", children: [
          !effectiveReadOnly ? /* @__PURE__ */ jsx2(
            Button,
            {
              size: "sm",
              variant: "secondary",
              disabled: Boolean(univerBusy),
              onClick: handleManualSave,
              children: univerBusy === "save" ? "保存中…" : "立即保存"
            }
          ) : null,
          /* @__PURE__ */ jsx2(
            Button,
            {
              size: "sm",
              variant: "ghost",
              disabled: Boolean(univerBusy),
              onClick: handleReload,
              children: univerBusy === "reload" ? "刷新中…" : "重新加载"
            }
          )
        ] })
      ] }),
      /* @__PURE__ */ jsx2("div", { className: "q-doc-stage", children: univerErr ? /* @__PURE__ */ jsx2(
        EmptyState,
        {
          icon: "alert",
          title: "在线办公组件打开失败",
          desc: univerErr,
          action: /* @__PURE__ */ jsx2(Button, { size: "sm", onClick: () => fetchWorkspaceUniverState(false), children: "重试" })
        }
      ) : !viewerSrc ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
        "正在准备《",
        displayTitle,
        "》版式视图…"
      ] }) : /* @__PURE__ */ jsxs2(Fragment2, { children: [
        !iframeReady ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
          "正在渲染《",
          displayTitle,
          "》…"
        ] }) : null,
        /* @__PURE__ */ jsx2(
          "iframe",
          {
            className: `q-doc-frame ${iframeReady ? "q-doc-frame--ready" : "q-doc-frame--loading"}`,
            src: viewerSrc,
            title: displayTitle,
            "data-univer-iframe": "workspace",
            onLoad: () => setIframeReady(true)
          },
          `${viewerSrc}::${effectiveReadOnly ? "ro" : "rw"}`
        )
      ] }) })
    ] });
  }
  if (isPagePreviewExt) {
    const isLegacy = LEGACY_OFFICE_EXTS.has(ext);
    const targetModernExt = isLegacy ? `${ext}x` : "";
    const statusTone = legacyErr ? "danger" : ext === ".pdf" ? "idle" : "active";
    const statusText = legacyErr ? `转换失败：${legacyErr}` : ext === ".ofd" ? "电子公文 / 数电发票高保真版式预览（保留红头与签章）" : ext === ".pptx" ? "演示文稿逐页高清版式预览" : isLegacy ? "旧版 97-2003 原件只读保真预览（原文件零改动防篡改）" : "PDF 原件高保真版式只读预览";
    const handleConvert = async () => {
      if (!isLegacy || legacyConvertBusy || inspectActive) return;
      setLegacyConvertBusy(true);
      setLegacyErr("");
      try {
        const resp = await fetch(instanceApiUrl("api/dsh-web-library/convert-legacy-office"), {
          method: "POST",
          credentials: "same-origin",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ path: cleanPath })
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok || !data || !data.ok || !data.file?.relPath) {
          throw new Error(data && data.error || "转换新版格式失败");
        }
        if (onConverted) onConverted(data.file);
      } catch (err) {
        setLegacyErr(err && err.message || "转换新版格式失败");
      } finally {
        setLegacyConvertBusy(false);
      }
    };
    return /* @__PURE__ */ jsxs2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: [
      /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar", "data-testid": "q-doc-status-bar", children: [
        /* @__PURE__ */ jsx2(StatusDot, { tone: statusTone, label: statusText }),
        /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar__actions", children: [
          pageBundle ? /* @__PURE__ */ jsxs2(Fragment2, { children: [
            /* @__PURE__ */ jsxs2("span", { className: "q-doc-zoom-meta", children: [
              "共 ",
              pageBundle.pageCount,
              " 页"
            ] }),
            /* @__PURE__ */ jsx2(
              Button,
              {
                size: "sm",
                variant: "ghost",
                disabled: pageZoom <= 60,
                onClick: () => setPageZoom((z) => Math.max(60, z - 20)),
                children: "缩小"
              }
            ),
            /* @__PURE__ */ jsxs2(
              Button,
              {
                size: "sm",
                variant: "ghost",
                onClick: () => setPageZoom(100),
                children: [
                  pageZoom,
                  "%"
                ]
              }
            ),
            /* @__PURE__ */ jsx2(
              Button,
              {
                size: "sm",
                variant: "ghost",
                disabled: pageZoom >= 200,
                onClick: () => setPageZoom((z) => Math.min(200, z + 20)),
                children: "放大"
              }
            )
          ] }) : null,
          isLegacy && !bytes && !inspectActive ? /* @__PURE__ */ jsx2(
            Button,
            {
              size: "sm",
              variant: "primary",
              disabled: legacyConvertBusy,
              onClick: handleConvert,
              children: legacyConvertBusy ? "正在转换…" : `转为可编辑新版（${targetModernExt}）`
            }
          ) : null
        ] })
      ] }),
      /* @__PURE__ */ jsx2("div", { className: "q-doc-stage q-doc-stage--pages", children: pageErr ? /* @__PURE__ */ jsx2(
        EmptyState,
        {
          icon: "alert",
          title: "版式预览渲染失败",
          desc: pageErr,
          action: /* @__PURE__ */ jsx2(Button, { size: "sm", onClick: () => fetchPagePreview(), children: "重试" })
        }
      ) : !pageBundle ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
        "正在生成《",
        displayTitle,
        "》高清版式预览…"
      ] }) : /* @__PURE__ */ jsx2("div", { className: "q-doc-pages", "data-testid": "q-doc-pages", ref: pagesContainerRef, children: pageBundle.pages.map((p) => {
        const pageUrl = typeof pageBundle.pageImageUrl === "function" ? pageBundle.pageImageUrl(p.page) : instanceApiUrl(
          `api/dsh-web-library/preview-page-image?key=${encodeURIComponent(pageBundle.cacheKey)}&page=${p.page}`
        );
        const cardWidthPx = Math.round(780 * (pageZoom / 100));
        const imgWidth = Number(p.width) || 1240;
        const imgHeight = Number(p.height) || 1754;
        return /* @__PURE__ */ jsxs2(
          "figure",
          {
            "data-page": p.page,
            className: "q-doc-page-card",
            style: { width: `min(100%, ${cardWidthPx}px)` },
            children: [
              /* @__PURE__ */ jsx2(
                "img",
                {
                  className: "q-doc-page-img",
                  src: pageUrl,
                  alt: `${displayTitle} 第 ${p.page} 页`,
                  width: imgWidth,
                  height: imgHeight,
                  style: { aspectRatio: `${imgWidth} / ${imgHeight}` },
                  loading: p.page <= 2 ? "eager" : "lazy"
                }
              ),
              /* @__PURE__ */ jsxs2("figcaption", { className: "q-doc-page-no", children: [
                "第 ",
                p.page,
                " / ",
                pageBundle.pageCount,
                " 页"
              ] })
            ]
          },
          p.page
        );
      }) }) })
    ] });
  }
  if (IMAGE_EXTS.has(ext)) {
    const imgSrc = bytes ? blobImgUrl : instanceApiUrl(
      `api/dsh-web-library/download?path=${encodeURIComponent(cleanPath)}&inline=1`
    );
    return /* @__PURE__ */ jsx2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: /* @__PURE__ */ jsx2("div", { className: "q-doc-stage q-doc-stage--image", children: /* @__PURE__ */ jsx2("img", { className: "q-doc-image", src: imgSrc, alt: displayTitle }) }) });
  }
  if (HTML_EXTS.has(ext)) {
    return /* @__PURE__ */ jsxs2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: [
      /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar", "data-testid": "q-doc-status-bar", children: [
        /* @__PURE__ */ jsx2(
          StatusDot,
          {
            tone: "active",
            label: htmlViewMode === "preview" ? "沙箱网页预览 · 隔离运行脚本" : "HTML 源码只读视图"
          }
        ),
        /* @__PURE__ */ jsxs2("div", { className: "q-doc-bar__actions", children: [
          /* @__PURE__ */ jsx2(
            Button,
            {
              size: "sm",
              variant: htmlViewMode === "preview" ? "primary" : "ghost",
              onClick: () => setHtmlViewMode("preview"),
              "data-testid": "q-doc-html-preview-btn",
              children: "网页预览"
            }
          ),
          /* @__PURE__ */ jsx2(
            Button,
            {
              size: "sm",
              variant: htmlViewMode === "source" ? "primary" : "ghost",
              onClick: () => setHtmlViewMode("source"),
              "data-testid": "q-doc-html-source-btn",
              children: "查看源码"
            }
          )
        ] })
      ] }),
      htmlTruncated ? /* @__PURE__ */ jsx2(
        InlineNotice,
        {
          tone: "warn",
          title: "网页体积超过 2 MB，已截断显示前 2 MB 内容，完整查看请点击下载后本地打开。"
        }
      ) : null,
      /* @__PURE__ */ jsx2("div", { className: `q-doc-stage ${htmlViewMode === "source" ? "q-doc-stage--scroll" : ""}`.trim(), children: textErr ? /* @__PURE__ */ jsx2(EmptyState, { icon: "alert", title: "读取 HTML 文件失败", desc: textErr }) : textContent === null ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
        "正在加载网页《",
        displayTitle,
        "》…"
      ] }) : htmlViewMode === "source" ? /* @__PURE__ */ jsx2("pre", { className: "q-doc-text", "data-testid": "q-doc-html-source-pre", children: textContent }) : /* @__PURE__ */ jsx2(
        "iframe",
        {
          className: "q-doc-frame q-doc-frame--ready",
          sandbox: "allow-scripts",
          referrerPolicy: "no-referrer",
          srcDoc: textContent,
          title: displayTitle,
          "data-testid": "q-doc-html-sandbox-iframe",
          style: { background: "var(--q-bg)", colorScheme: "light" }
        }
      ) })
    ] });
  }
  if (TEXT_EXTS.has(ext)) {
    return /* @__PURE__ */ jsxs2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: [
      /* @__PURE__ */ jsx2("div", { className: "q-doc-bar", "data-testid": "q-doc-status-bar", children: /* @__PURE__ */ jsx2(StatusDot, { tone: "idle", label: "纯文本只读预览" }) }),
      /* @__PURE__ */ jsx2("div", { className: "q-doc-stage q-doc-stage--scroll", children: textErr ? /* @__PURE__ */ jsx2(EmptyState, { icon: "alert", title: "读取文本失败", desc: textErr }) : textContent === null ? /* @__PURE__ */ jsxs2("div", { className: "q-doc-skel", children: [
        "正在读取《",
        displayTitle,
        "》…"
      ] }) : /* @__PURE__ */ jsx2("pre", { className: "q-doc-text", children: textContent }) })
    ] });
  }
  return /* @__PURE__ */ jsx2("div", { className: `q-doc-surface ${className}`.trim(), "data-testid": testId, children: /* @__PURE__ */ jsx2(
    EmptyState,
    {
      icon: "file",
      title: `《${displayTitle}》暂不支持在线直接渲染`,
      desc: "您可以点击右上角「下载原件」在本地专用工具中打开，或将其挂载至对话让智能体辅助解析。"
    }
  ) });
}

// deploy/instance/ui-kit/src/kbTokensModal.jsx
import React4, { useCallback as useCallback3, useEffect as useEffect4, useState as useState4 } from "react";
import { jsx as jsx3, jsxs as jsxs3 } from "react/jsx-runtime";
function PersonalKbTokensModal({
  open,
  onClose,
  onChanged,
  platformBase = "/services/platform",
  title = "管理专属 Token（支持绑定多个）",
  noticeTitle = "专属 Token 加密隔离与团队共享说明",
  noticeBody = "当部分部门、个人或业务场景知识库未对全员开放时，可在此绑定知识服务底座专属 Token（支持同时绑定多个）。Token 采用服务端主密钥加密存储；绑定至数字员工并经管理员审批上架后，平台会自动加密托管对应 Token 供获权同事零配置共享。",
  testId = "personal-kb-tokens-modal"
}) {
  const toast = useToast();
  const confirm = useConfirm();
  const [tokens, setTokens] = useState4([]);
  const [loading, setLoading] = useState4(false);
  const [newName, setNewName] = useState4("");
  const [newSecret, setNewSecret] = useState4("");
  const [adding, setAdding] = useState4(false);
  const [testingId, setTestingId] = useState4("");
  const [testBanner, setTestBanner] = useState4(null);
  const loadTokens = useCallback3(async () => {
    setLoading(true);
    try {
      const res = await platformFetch(platformBase, "/api/library/kb/tokens");
      setTokens(Array.isArray(res?.tokens) ? res.tokens : []);
    } catch (err) {
      toast?.(err?.message || "读取专属 Token 失败", "danger");
    } finally {
      setLoading(false);
    }
  }, [platformBase, toast]);
  useEffect4(() => {
    if (!open) return;
    setTestBanner(null);
    void loadTokens();
  }, [open, loadTokens]);
  const notifyChanged = async () => {
    await loadTokens();
    if (typeof onChanged === "function") {
      await onChanged();
    }
  };
  const handleCreate = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    if (!newName.trim() || !newSecret.trim()) {
      toast?.("请同时填写备注名称与知识底座 Bearer Token", "warn");
      return;
    }
    setAdding(true);
    try {
      await platformFetch(platformBase, "/api/library/kb/tokens", {
        method: "POST",
        body: { name: newName.trim(), token: newSecret.trim(), enabled: true }
      });
      setNewName("");
      setNewSecret("");
      toast?.("专属 Token 已加密保存");
      await notifyChanged();
    } catch (err) {
      toast?.(err?.message || "绑定专属 Token 失败", "danger");
    } finally {
      setAdding(false);
    }
  };
  const handleToggle = async (tok) => {
    try {
      await platformFetch(platformBase, `/api/library/kb/tokens/${encodeURIComponent(tok.id)}`, {
        method: "PUT",
        body: { enabled: !tok.enabled }
      });
      await notifyChanged();
    } catch (err) {
      toast?.(err?.message || "切换令牌状态失败", "danger");
    }
  };
  const handleTest = async (payload, labelId) => {
    setTestingId(labelId);
    setTestBanner(null);
    try {
      const res = await platformFetch(platformBase, "/api/library/kb/tokens/test", {
        method: "POST",
        body: payload
      });
      if (res?.ok) {
        const names = (res.spaces || []).slice(0, 4).map((s) => s.name).filter(Boolean).join("、");
        setTestBanner({
          tone: "brand",
          text: `连通成功（${res.latency_ms} ms）：该令牌有权访问 ${res.space_count || 0} 个知识空间${names ? `（${names}）` : ""}。`
        });
      } else {
        setTestBanner({ tone: "danger", text: `连通失败：${res?.error || "请检查令牌是否有效"}` });
      }
    } catch (err) {
      setTestBanner({ tone: "danger", text: `连通失败：${err?.message || "请求异常"}` });
    } finally {
      setTestingId("");
    }
  };
  const handleDelete = async (tok) => {
    const ok = confirm ? await confirm({
      title: `移除专属 Token「${tok.name}」？`,
      body: "移除后该专属 Token 关联的部门或场景知识空间将不再出现在您的知识库列表中。",
      confirmText: "确认移除",
      cancelText: "取消",
      tone: "danger"
    }) : window.confirm(`确认移除专属 Token「${tok.name}」？`);
    if (!ok) return;
    try {
      await platformFetch(platformBase, `/api/library/kb/tokens/${encodeURIComponent(tok.id)}`, {
        method: "DELETE"
      });
      toast?.(`已移除令牌「${tok.name}」`);
      await notifyChanged();
    } catch (err) {
      toast?.(err?.message || "移除令牌失败", "danger");
    }
  };
  return /* @__PURE__ */ jsx3(
    Modal,
    {
      open,
      size: "m",
      title,
      onClose,
      testId,
      footer: /* @__PURE__ */ jsx3(Button, { variant: "secondary", onClick: onClose, children: "完成" }),
      children: /* @__PURE__ */ jsxs3("div", { style: { display: "flex", flexDirection: "column", gap: 14 }, children: [
        /* @__PURE__ */ jsx3(InlineNotice, { tone: "brand", title: noticeTitle, children: noticeBody }),
        /* @__PURE__ */ jsxs3(
          "form",
          {
            onSubmit: handleCreate,
            style: {
              display: "grid",
              gridTemplateColumns: "170px 1fr auto",
              gap: 8,
              alignItems: "end",
              padding: 12,
              borderRadius: "var(--q-r-md)",
              border: "1px solid var(--q-line)",
              background: "var(--q-surface-2)"
            },
            children: [
              /* @__PURE__ */ jsx3(Field, { label: "备注名称", required: true, style: { marginBottom: 0 }, children: /* @__PURE__ */ jsx3(
                Input,
                {
                  size: "sm",
                  value: newName,
                  onChange: (e) => setNewName(e.target.value),
                  placeholder: "如：运检部专库 / 财务场景专库",
                  "data-testid": "personal-kb-token-name"
                }
              ) }),
              /* @__PURE__ */ jsx3(Field, { label: "Bearer Token", required: true, style: { marginBottom: 0 }, children: /* @__PURE__ */ jsx3(
                Input,
                {
                  size: "sm",
                  type: "password",
                  value: newSecret,
                  onChange: (e) => setNewSecret(e.target.value),
                  placeholder: "粘贴知识底座分配的专属 Token",
                  autoComplete: "new-password",
                  "data-testid": "personal-kb-token-secret"
                }
              ) }),
              /* @__PURE__ */ jsxs3("div", { style: { display: "flex", gap: 6 }, children: [
                /* @__PURE__ */ jsx3(
                  Button,
                  {
                    type: "button",
                    size: "sm",
                    variant: "secondary",
                    busy: testingId === "__new__",
                    disabled: !newSecret.trim(),
                    onClick: () => void handleTest({ token: newSecret.trim() }, "__new__"),
                    children: "测试"
                  }
                ),
                /* @__PURE__ */ jsx3(
                  Button,
                  {
                    type: "submit",
                    size: "sm",
                    variant: "primary",
                    busy: adding,
                    "data-testid": "personal-kb-token-add-btn",
                    children: "添加绑定"
                  }
                )
              ] })
            ]
          }
        ),
        testBanner ? /* @__PURE__ */ jsx3(InlineNotice, { tone: testBanner.tone === "danger" ? "danger" : "brand", children: testBanner.text }) : null,
        /* @__PURE__ */ jsxs3("div", { style: { display: "flex", flexDirection: "column", gap: 8 }, children: [
          /* @__PURE__ */ jsx3("div", { style: { fontSize: 12.5, fontWeight: 600, color: "var(--q-text-2)" }, children: `已绑定的专属 Token（${tokens.length}）` }),
          loading ? /* @__PURE__ */ jsx3("div", { className: "q-subtle", style: { padding: 12 }, children: "正在读取专属 Token…" }) : tokens.length === 0 ? /* @__PURE__ */ jsx3(
            "div",
            {
              className: "q-subtle",
              style: {
                padding: "18px 12px",
                textAlign: "center",
                border: "1px solid var(--q-line)",
                borderRadius: "var(--q-r-md)"
              },
              children: "暂未绑定专属 Token"
            }
          ) : tokens.map((tok) => /* @__PURE__ */ jsxs3(
            "div",
            {
              "data-testid": `personal-kb-token-row-${tok.id}`,
              style: {
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 10,
                padding: "10px 12px",
                borderRadius: "var(--q-r-md)",
                border: "1px solid var(--q-line)",
                background: "var(--q-surface-1)"
              },
              children: [
                /* @__PURE__ */ jsxs3("div", { style: { display: "flex", alignItems: "center", gap: 8, minWidth: 0 }, children: [
                  /* @__PURE__ */ jsx3(Icon, { name: "key", size: 15, style: { color: "var(--q-brand)", flexShrink: 0 } }),
                  /* @__PURE__ */ jsx3("span", { style: { fontWeight: 600, fontSize: 13.5 }, children: tok.name }),
                  /* @__PURE__ */ jsx3(Tag, { children: tok.token_preview || "******" }),
                  /* @__PURE__ */ jsx3(Tag, { tone: tok.enabled ? "brand" : void 0, children: tok.enabled ? "已启用" : "已停用" })
                ] }),
                /* @__PURE__ */ jsxs3("div", { style: { display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }, children: [
                  /* @__PURE__ */ jsx3(
                    Button,
                    {
                      size: "sm",
                      variant: "ghost",
                      busy: testingId === tok.id,
                      onClick: () => void handleTest({ token_id: tok.id }, tok.id),
                      children: "测试"
                    }
                  ),
                  /* @__PURE__ */ jsx3(Button, { size: "sm", variant: "secondary", onClick: () => void handleToggle(tok), children: tok.enabled ? "停用" : "启用" }),
                  /* @__PURE__ */ jsx3(Button, { size: "sm", variant: "danger", onClick: () => void handleDelete(tok), children: "移除" })
                ] })
              ]
            },
            tok.id
          ))
        ] })
      ] })
    }
  );
}
export {
  AttentionStrip,
  Avatar,
  BRAND_LOGO_DATA_URI,
  Button,
  Combobox,
  CountBadge,
  DEFAULT_PRODUCT_NAME,
  DataTable,
  DocumentSurface,
  Drawer,
  DropdownMenu,
  EmptyState,
  Field,
  FileDropzone,
  HelpTip,
  Icon,
  IconButton,
  InlineNotice,
  Input,
  MetricStrip,
  Modal,
  PersonPicker,
  PersonalKbTokensModal,
  PolishDiffView,
  QinghengRoot,
  SIDEBAR_PINNED_APPS_KEY,
  SIDEBAR_PINS_CHANGED_EVENT,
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
  activatePanelById,
  appendComposerInput,
  avatarSlot,
  consumePendingToolboxNav,
  copyToClipboard,
  deriveShortSlotKeys,
  detectHostTheme,
  ensureQinghengStyles,
  expectedUrlUser,
  fillComposerInput,
  fmtTime,
  formatBytes,
  getChartTokens,
  getInspectContext,
  greetingNow,
  installSessionWarmBridge,
  instanceApiUrl,
  invalidateSwrCache,
  isOfficeWorkbenchPanelId,
  isRevokedSidebarPanel,
  isSidebarAppPinned,
  matchesPanelIdPrefix,
  mountOfficeBuffer,
  mutateSwrCache,
  navigateToolbox,
  openDocumentSidebar,
  peekSwrCache,
  platformFetch,
  readPinnedSidebarApps,
  readSgccSsoStatus,
  readSidebarPanelEntries,
  renderOfficeBufferPages,
  requestSelfInstanceRestart,
  resolveActivePresetMeta,
  resolveBaseSidebarNavRank,
  resolveProductName,
  resolveUniverViewerUrl,
  sanitizeServerErrorText,
  setInspectContext,
  setIntentionalRestartSuppressed,
  stripPtcSuffix,
  submitComposerInput,
  swrFetch,
  togglePinnedSidebarApp,
  triggerSgccSsoAuthBtn,
  useConfirm,
  useDelayedLoading,
  useDirtyGuard,
  useHostTheme,
  useResizeObserver,
  useToast,
  warmSession
};
