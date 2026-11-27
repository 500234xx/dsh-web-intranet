// 青衡设计系统运行时工具：样式幂等注入、宿主主题监听、会话预热、错误映射、北京时间与图表色板
import { useCallback, useEffect, useRef, useState } from 'react';
import { QINGHENG_CSS } from './generatedStyles.js';

const STYLE_EL_ID = 'qingheng-ds-styles';
let hostThemeObserverInstalled = false;

function installGlobalThemeSync() {
  if (hostThemeObserverInstalled || typeof document === 'undefined') return;
  hostThemeObserverInstalled = true;
  const applyRootTheme = () => {
    const next = detectHostTheme();
    if (document.documentElement.getAttribute('data-q-theme') !== next) {
      document.documentElement.setAttribute('data-q-theme', next);
    }
    const portal = document.getElementById('q-portal-host');
    if (portal && portal.getAttribute('data-theme') !== next) {
      portal.setAttribute('data-theme', next);
    }
  };
  applyRootTheme();
  if (typeof MutationObserver !== 'undefined') {
    const obs = new MutationObserver(applyRootTheme);
    obs.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['class', 'style', 'data-theme', 'data-color-mode'],
    });
    if (document.body) {
      obs.observe(document.body, {
        attributes: true,
        attributeFilter: ['class', 'style', 'data-theme'],
      });
    }
  }
  const mq = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  if (mq?.addEventListener) mq.addEventListener('change', applyRootTheme);
}

export function ensureQinghengStyles() {
  if (typeof document === 'undefined') return;
  let el = document.getElementById(STYLE_EL_ID);
  if (!el) {
    el = document.createElement('style');
    el.id = STYLE_EL_ID;
    el.textContent = QINGHENG_CSS;
    document.head.appendChild(el);
  }
  installGlobalThemeSync();
}

export function detectHostTheme() {
  if (typeof document === 'undefined') return 'light';
  const html = document.documentElement;
  const body = document.body;
  const attr = html.getAttribute('data-theme') || html.getAttribute('data-color-mode') || body?.getAttribute('data-theme') || '';
  if (attr.toLowerCase().includes('dark')) return 'dark';
  if (attr.toLowerCase().includes('light')) return 'light';
  if (html.classList.contains('dark') || body?.classList.contains('dark')) return 'dark';
  if (html.classList.contains('light') || body?.classList.contains('light')) return 'light';
  try {
    const cs = getComputedStyle(html).colorScheme || getComputedStyle(body || html).colorScheme || '';
    if (cs.includes('dark') && !cs.includes('light')) return 'dark';
    const bg = getComputedStyle(body || html).backgroundColor || '';
    const m = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
    if (m) {
      const lum = 0.299 * Number(m[1]) + 0.587 * Number(m[2]) + 0.114 * Number(m[3]);
      if (lum > 0 && lum < 110) return 'dark';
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
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme', 'data-color-mode'] });
    if (document.body) {
      obs.observe(document.body, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] });
    }
    const mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
    if (mq?.addEventListener) mq.addEventListener('change', sync);
    return () => {
      obs.disconnect();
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
function expectedHostUser() {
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
  const expected = expectedHostUser();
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

export function mapApiError(status, payload) {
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

export function fmtDate(val) {
  return fmtTime(val, { dateOnly: true });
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

export function useAsyncAction(fn) {
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const run = useCallback(
    async (...args) => {
      if (busyRef.current) return undefined;
      busyRef.current = true;
      setBusy(true);
      try {
        return await fn(...args);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [fn],
  );
  return [run, busy];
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
