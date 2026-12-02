// 青衡设计系统运行时工具：样式幂等注入、宿主主题监听、会话预热、错误映射、北京时间与图表色板
import { useEffect, useRef, useState } from 'react';
import { QINGHENG_CSS } from './generatedStyles.js';

const STYLE_EL_ID = 'qingheng-ds-styles';
const QINGHENG_STYLE_VERSION = '2';
let hostThemeObserverInstalled = false;

function parseBgLuminance(rawBg) {
  const s = String(rawBg || '').trim();
  if (!s || s === 'transparent') return null;
  const m = s.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*[,/]\s*([0-9.]+))?/i);
  if (m) {
    const alpha = m[4] !== undefined ? Number(m[4]) : 1;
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
  if (hostThemeObserverInstalled || typeof document === 'undefined') return;
  hostThemeObserverInstalled = true;
  const applyRootTheme = () => {
    const next = detectHostTheme();
    if (document.documentElement.getAttribute('data-q-theme') !== next) {
      document.documentElement.setAttribute('data-q-theme', next);
    }
    if (document.body && document.body.getAttribute('data-q-theme') !== next) {
      document.body.setAttribute('data-q-theme', next);
    }
    const portal = document.getElementById('q-portal-host');
    if (portal && portal.getAttribute('data-theme') !== next) {
      portal.setAttribute('data-theme', next);
    }
  };
  applyRootTheme();
  if (typeof MutationObserver !== 'undefined') {
    const obs = new MutationObserver(applyRootTheme);
    obs.observe(document.documentElement, { attributes: true });
    if (document.body) {
      obs.observe(document.body, { attributes: true });
      const appRoot = document.getElementById('root') || document.body.firstElementChild;
      if (appRoot) obs.observe(appRoot, { attributes: true });
    }
  }
  const onUiAction = () => {
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => {
        applyRootTheme();
        setTimeout(applyRootTheme, 60);
      });
    } else {
      setTimeout(applyRootTheme, 30);
    }
  };
  document.addEventListener('click', onUiAction, true);
  const mq = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  if (mq?.addEventListener) mq.addEventListener('change', applyRootTheme);
}

export function ensureQinghengStyles() {
  if (typeof document === 'undefined') return;
  let el = document.getElementById(STYLE_EL_ID);
  if (!el) {
    el = document.createElement('style');
    el.id = STYLE_EL_ID;
    el.dataset.qVer = QINGHENG_STYLE_VERSION;
    el.textContent = QINGHENG_CSS;
    document.head.appendChild(el);
  } else if (
    Number(el.dataset.qVer || 0) < Number(QINGHENG_STYLE_VERSION) ||
    !el.textContent.includes('data-q-theme')
  ) {
    el.dataset.qVer = QINGHENG_STYLE_VERSION;
    el.textContent = QINGHENG_CSS;
  }
  installGlobalThemeSync();
}

export function detectHostTheme() {
  if (typeof document === 'undefined') return 'light';
  const html = document.documentElement;
  const body = document.body;
  const appRoot = document.getElementById('root') || body?.firstElementChild || null;
  const side = document.querySelector('aside, nav');

  for (const el of [html, body, appRoot]) {
    if (!el) continue;
    if (el.hasAttribute?.('data-ds-dark-theme')) return 'dark';
    const attr = (
      el.getAttribute('data-theme') ||
      el.getAttribute('data-ds-theme-source') ||
      el.getAttribute('data-color-scheme') ||
      el.getAttribute('data-color-mode') ||
      ''
    ).toLowerCase();
    if (attr.includes('dark')) return 'dark';
    if (attr.includes('light')) return 'light';
    const cls = typeof el.className === 'string' ? el.className : '';
    if (el.classList?.contains('dark') || /(^|[\s_-])dark($|[\s_-])/i.test(cls)) return 'dark';
    if (el.classList?.contains('light') || /(^|[\s_-])light($|[\s_-])/i.test(cls)) return 'light';
  }

  try {
    for (const el of [body, appRoot, side, html]) {
      if (!el) continue;
      const cs = getComputedStyle(el);
      const scheme = (cs.colorScheme || '').toLowerCase();
      if (scheme.includes('dark') && !scheme.includes('light')) return 'dark';
      const aliasLum = parseBgLuminance(cs.getPropertyValue('--dsw-alias-bg-base'));
      if (aliasLum !== null) {
        if (aliasLum < 110) return 'dark';
        if (aliasLum > 180) return 'light';
      }
      const bgLum = parseBgLuminance(cs.backgroundColor);
      if (bgLum !== null) {
        if (bgLum < 110) return 'dark';
        if (bgLum > 180 && el !== side) return 'light';
      }
    }
  } catch {
    // ignore
  }
  return 'light';
}

export function useHostTheme() {
  const [theme, setTheme] = useState(() => detectHostTheme());
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    const sync = () => setTheme(detectHostTheme());
    sync();
    const obs = new MutationObserver(sync);
    obs.observe(document.documentElement, { attributes: true });
    if (document.body) {
      obs.observe(document.body, { attributes: true });
      const appRoot = document.getElementById('root') || document.body.firstElementChild;
      if (appRoot) obs.observe(appRoot, { attributes: true });
    }
    const onUiAction = () => {
      requestAnimationFrame(() => {
        sync();
        setTimeout(sync, 60);
      });
    };
    document.addEventListener('click', onUiAction, true);
    const mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
    if (mq?.addEventListener) mq.addEventListener('change', sync);
    return () => {
      obs.disconnect();
      document.removeEventListener('click', onUiAction, true);
      if (mq?.removeEventListener) mq.removeEventListener('change', sync);
    };
  }, []);
  return theme;
}

export function getChartTokens(theme = 'light') {
  const dark = theme === 'dark';
  return {
    dark,
    brand: dark ? '#4CC3AE' : '#006B5B',
    coop: dark ? '#5C7470' : '#9DB0AD',
    danger: dark ? '#FF8A80' : '#C8372D',
    warning: dark ? '#F0B45A' : '#A8650A',
    text1: dark ? '#EAF2F3' : '#141A19',
    text2: dark ? '#9FB2B6' : '#566160',
    text3: dark ? '#728A8F' : '#727D7B',
    grid: dark ? 'rgba(255,255,255,0.07)' : 'rgba(20,26,25,0.06)',
    bg: dark ? '#161B1B' : '#FAFBFB',
    tooltipBg: dark ? '#1A1F1F' : '#FFFFFF',
    series: dark
      ? ['#4CC3AE', '#6F9BAB', '#C9A868', '#9C88AE', '#9DAA74', '#5C6766']
      : ['#006B5B', '#4F7A8A', '#A88A52', '#7D6A8C', '#7F8C5A', '#A9B2B0'],
  };
}

// 跨插件全局共享的同源 OAuth 会话预热状态机（挂在 globalThis，彻底消除多插件并发写 OAUTH_STATE_COOKIE 竞争）
export function expectedUrlUser() {
  if (typeof location === 'undefined') return '';
  const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
  return m ? decodeURIComponent(m[1]) : '';
}

function getGlobalWarmState() {
  if (!globalThis.__dshWarmSessionState) {
    globalThis.__dshWarmSessionState = { inflight: null, ready: false, verifiedUser: '' };
  }
  return globalThis.__dshWarmSessionState;
}

export function warmSession(_serviceBase = '/services/platform', force = false) {
  const state = getGlobalWarmState();
  if (state.inflight) return state.inflight;
  const expected = expectedUrlUser();
  if (!force && state.ready && (!expected || !state.verifiedUser || state.verifiedUser === expected)) {
    return Promise.resolve(true);
  }
  state.inflight = (async () => {
    try {
      if (!force) {
        const probe = await fetch('/services/platform/api/whoami', { credentials: 'include' });
        if (probe.ok) {
          const me = await probe.json().catch(() => null);
          if (me && me.username && (!expected || me.username === expected)) {
            state.ready = true;
            state.verifiedUser = me.username;
            return true;
          }
        }
      }
      const nextPath = encodeURIComponent('/services/platform/healthz');
      const r = await fetch(`/services/platform/oauth_login?next=${nextPath}`, {
        credentials: 'include',
        redirect: 'follow',
      });
      if (!r.ok) {
        state.ready = false;
        return false;
      }
      state.ready = true;
      state.verifiedUser = expected || state.verifiedUser;
      return true;
    } catch {
      state.ready = false;
      return false;
    } finally {
      state.inflight = null;
    }
  })();
  return state.inflight;
}

function mapApiError(status, payload) {
  const rawErr = payload?.error;
  const code = (typeof rawErr === 'object' && rawErr?.code) || payload?.code || '';
  const serverMsg = (typeof rawErr === 'object' ? rawErr?.message : rawErr) || payload?.detail || payload?.message || '';
  if (status === 401) {
    return { code: code || 'unauthorized', message: '登录状态已过期，请重新登录', status };
  }
  if (status === 403) {
    if (code === 'forbidden_scope' || String(serverMsg).includes('接入组织范围')) {
      return { code: 'forbidden_scope', message: serverMsg || '当前账号不在业务接入组织范围内', status };
    }
    return { code: code || 'forbidden', message: serverMsg || '您没有权限执行此操作', status };
  }
  if (status === 404) {
    return { code: code || 'not_found', message: serverMsg || '请求的内容不存在或已被删除', status };
  }
  if (status === 409) {
    return { code: code || 'conflict', message: serverMsg || '数据已被更新或状态已变化，请刷新后再试', status };
  }
  if (status === 400 || status === 422) {
    return { code: code || 'invalid', message: serverMsg || '填写内容未通过校验，请核对后重试', status };
  }
  if (status >= 500) {
    const clean = serverMsg && /[\u4e00-\u9fa5]/.test(String(serverMsg)) ? String(serverMsg) : '服务暂时不可用，请稍后重试';
    return { code: code || 'server_error', message: clean, status };
  }
  return { code: code || 'network_error', message: serverMsg || '网络请求异常，请稍后重试', status };
}

export async function platformFetch(serviceBase, path, options = {}) {
  const base = serviceBase.replace(/\/+$/, '');
  await warmSession(base);
  const headers = new Headers(options.headers || {});
  let body = options.body;
  if (body && typeof body === 'object' && !(body instanceof FormData) && !(body instanceof Blob) && !(body instanceof ArrayBuffer)) {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    body = JSON.stringify(body);
  }
  let res = await fetch(`${base}${path}`, {
    credentials: 'include',
    ...options,
    headers,
    body,
  });
  if (res.status === 401) {
    await warmSession(base, true);
    res = await fetch(`${base}${path}`, {
      credentials: 'include',
      ...options,
      headers,
      body,
    });
  }
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json().catch(() => ({})) : await res.text().catch(() => '');
  if (!res.ok) {
    const mapped = mapApiError(res.status, typeof data === 'object' ? data : { message: data });
    const err = new Error(mapped.message);
    err.status = mapped.status;
    err.code = mapped.code;
    err.payload = data;
    throw err;
  }
  return data;
}

// 统一东八区（Asia/Shanghai）时间格式化：本年显示 MM-DD HH:mm，跨年显示 YYYY-MM-DD
export function fmtTime(val, { dateOnly = false } = {}) {
  if (!val) return '—';
  const raw = String(val).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) {
    const curYear = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric' }).format(new Date());
    return raw.startsWith(`${curYear}-`) && !dateOnly ? raw.slice(5) : raw;
  }
  const norm = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(raw) && !/[Z+-]\d{2}/.test(raw) ? raw.replace(' ', 'T') + '+08:00' : raw;
  const d = new Date(norm);
  if (Number.isNaN(d.getTime())) return raw.slice(0, 16);
  const parts = {};
  for (const p of new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d)) {
    parts[p.type] = p.value;
  }
  const curYear = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric' }).format(new Date());
  if (dateOnly) return `${parts.year}-${parts.month}-${parts.day}`;
  if (parts.year === curYear) {
    return `${parts.month}-${parts.day} ${parts.hour === '24' ? '00' : parts.hour}:${parts.minute}`;
  }
  return `${parts.year}-${parts.month}-${parts.day}`;
}

export function formatBytes(bytes, { emptyOnZero = false } = {}) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return emptyOnZero ? '' : '0 B';
  if (n < 1024) return `${Math.round(n)} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function greetingNow() {
  const h = Number(
    new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Shanghai', hour: '2-digit', hour12: false }).format(new Date()),
  );
  if (h >= 5 && h < 12) return '上午好';
  if (h >= 12 && h < 18) return '下午好';
  return '晚上好';
}

export function avatarSlot(seed = '') {
  let h = 0;
  const s = String(seed);
  for (let i = 0; i < s.length; i += 1) {
    h = (h * 31 + s.charCodeAt(i)) >>> 0;
  }
  return h % 6;
}

export function useDirtyGuard(dirty) {
  useEffect(() => {
    if (!dirty || typeof window === 'undefined') return undefined;
    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);
}

export function useDelayedLoading(loading, delayMs = 300) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!loading) {
      setShow(false);
      return undefined;
    }
    const t = setTimeout(() => setShow(true), delayMs);
    return () => clearTimeout(t);
  }, [loading, delayMs]);
  return show;
}

export function useResizeObserver(ref, onResize) {
  const cbRef = useRef(onResize);
  cbRef.current = onResize;
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver((entries) => {
      if (entries[0] && cbRef.current) cbRef.current(entries[0].contentRect);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
}

export function instanceApiUrl(apiPath) {
  const clean = String(apiPath || '').replace(/^\/+/, '');
  if (typeof window === 'undefined') return `/${clean}`;
  const m = String(window.location.pathname || '').match(/^(\/user\/[^/]+)/);
  const prefix = m ? m[1] : '';
  return `${prefix}/${clean}`;
}

export function fillComposerInput(promptText, { onlyIfEmpty = false } = {}) {
  if (typeof document === 'undefined' || !promptText) return false;
  const ce =
    document.querySelector('[data-composer-seat] [contenteditable="true"]') ||
    document.querySelector('[data-composer-input="true"]') ||
    document.querySelector('[contenteditable="true"][role="textbox"]') ||
    document.querySelector('[contenteditable="true"]');
  if (ce) {
    if (onlyIfEmpty && String(ce.textContent || '').trim().length > 0) return false;
    ce.focus();
    try {
      const sel = window.getSelection && window.getSelection();
      if (sel && document.createRange) {
        const range = document.createRange();
        range.selectNodeContents(ce);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      const ok =
        typeof document.execCommand === 'function' &&
        document.execCommand('insertText', false, promptText);
      if (!ok) {
        ce.textContent = promptText;
        ce.dispatchEvent(
          typeof InputEvent === 'function'
            ? new InputEvent('input', { bubbles: true, inputType: 'insertText', data: promptText })
            : new Event('input', { bubbles: true }),
        );
      }
    } catch {
      ce.textContent = promptText;
      ce.dispatchEvent(new Event('input', { bubbles: true }));
    }
    return true;
  }
  const ta = document.querySelector('textarea');
  if (!ta) return false;
  if (onlyIfEmpty && String(ta.value || '').trim().length > 0) return false;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
  if (setter) setter.call(ta, promptText);
  else ta.value = promptText;
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  ta.focus();
  return true;
}

export function submitComposerInput(promptText, { onlyIfEmpty = true } = {}) {
  const filled = fillComposerInput(promptText, { onlyIfEmpty });
  if (!filled || typeof document === 'undefined') return false;

  const isStopOrCancelBtn = (btn) => {
    const lbl = String(
      (btn && (btn.getAttribute('aria-label') || btn.getAttribute('title') || btn.textContent)) || '',
    ).toLowerCase();
    return lbl.includes('stop') || lbl.includes('停止') || lbl.includes('cancel') || lbl.includes('取消');
  };

  let attempts = 0;
  const maxAttempts = 60; // up to 15s (60 * 250ms) if an agent turn is finishing streaming
  const tryClickSend = () => {
    attempts += 1;
    try {
      const anyStop = Array.from(document.querySelectorAll('button')).some(
        (b) => !b.disabled && isStopOrCancelBtn(b),
      );
      if (anyStop && attempts < maxAttempts) {
        setTimeout(tryClickSend, 250);
        return;
      }

      // Re-ensure text is still present in case turn completion re-rendered composer
      fillComposerInput(promptText, { onlyIfEmpty: true });

      const explicitSend = document.querySelector(
        'button[aria-label="Send message"]:not([disabled]), button[aria-label*="发送"]:not([disabled])',
      );
      if (explicitSend) {
        explicitSend.click();
        return;
      }

      const equipBar = document.querySelector('[data-testid="composer-equipment-bar"]');
      let card =
        document.querySelector('[data-composer-card]') ||
        document.querySelector('[data-composer-seat]');
      if (!card && equipBar) {
        let p = equipBar.parentElement;
        for (let i = 0; i < 4 && p; i += 1) {
          if (p.querySelector('[contenteditable="true"][role="textbox"]')) {
            card = p;
            break;
          }
          p = p.parentElement;
        }
      }
      if (card) {
        const buttons = Array.from(card.querySelectorAll('button:not([disabled])')).filter(
          (btn) =>
            !btn.closest('[data-testid="composer-equipment-bar"]') &&
            !btn.closest('[data-testid="composer-citation-strip"]') &&
            btn.getAttribute('aria-label') !== 'Add files or run commands' &&
            !isStopOrCancelBtn(btn) &&
            !btn.hasAttribute('aria-haspopup') &&
            btn.getAttribute('aria-expanded') === null,
        );
        const sendBtn = buttons[buttons.length - 1];
        if (sendBtn) {
          sendBtn.click();
          return;
        }
      }

      if (attempts < maxAttempts) {
        setTimeout(tryClickSend, 250);
        return;
      }

      const ce =
        document.querySelector('[contenteditable="true"][role="textbox"]') ||
        document.querySelector('[data-composer-input="true"]') ||
        document.querySelector('[contenteditable="true"]');
      if (ce) {
        ce.focus();
        ce.dispatchEvent(
          new KeyboardEvent('keydown', {
            key: 'Enter',
            code: 'Enter',
            keyCode: 13,
            which: 13,
            bubbles: true,
            cancelable: true,
          }),
        );
      }
    } catch {
      // ignore fallback dispatch errors
    }
  };

  setTimeout(tryClickSend, 120);
  return true;
}
