// 青衡设计系统运行时工具：样式幂等注入、宿主主题监听、会话预热、错误映射、北京时间、剪贴板与预设标识规范化
import { useEffect, useRef, useState } from 'react';
import { DEFAULT_PRODUCT_NAME } from './brand.js';
import { QINGHENG_CSS } from './generatedStyles.js';

export { DEFAULT_PRODUCT_NAME };

export function resolveProductName(preferred = '') {
  const direct = String(preferred || '').trim();
  if (direct) return direct;
  if (typeof globalThis !== 'undefined') {
    const fromPub = String(globalThis.__dshPublicConfig?.product_name || '').trim();
    if (fromPub) return fromPub;
    const fromWin = String(globalThis.__DSH_PRODUCT_NAME__ || '').trim();
    if (fromWin) return fromWin;
  }
  return DEFAULT_PRODUCT_NAME;
}

const STYLE_EL_ID = 'qingheng-ds-styles';
const QINGHENG_STYLE_VERSION = '17';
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

export function stripPtcSuffix(presetId) {
  return String(presetId || 'standard').replace(/--ptc$/, '') || 'standard';
}

const FALLBACK_STANDARD_PRESET = Object.freeze({
  presetId: 'standard',
  title: '办公助手',
  avatar: '办',
  avatarChar: '办',
  roleTitle: '',
});

export function resolveActivePresetMeta(rawPresetId, activePresets = []) {
  const cleanId =
    stripPtcSuffix(rawPresetId || 'standard')
      .replace(/^preset-/, '')
      .trim() || 'standard';
  const list = Array.isArray(activePresets)
    ? activePresets
    : Array.isArray(activePresets?.presets || activePresets?.roster)
      ? activePresets.presets || activePresets.roster
      : [];
  const matched = list.find((p) => p && stripPtcSuffix(p.presetId) === cleanId);
  if (matched) {
    return {
      ...matched,
      presetId: stripPtcSuffix(matched.presetId),
      title: String(matched.title || '办公助手').trim() || '办公助手',
    };
  }
  const std = list.find((p) => p && stripPtcSuffix(p.presetId) === 'standard');
  if (std) {
    return {
      ...std,
      presetId: 'standard',
      title: String(std.title || '办公助手').trim() || '办公助手',
    };
  }
  return FALLBACK_STANDARD_PRESET;
}

export async function copyToClipboard(text) {
  const value = String(text || '');
  if (!value) return false;
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch {
      // fallback to textarea copy for plain HTTP intranet origins
    }
  }
  if (typeof document === 'undefined' || !document.body) return false;
  const area = document.createElement('textarea');
  area.value = value;
  area.setAttribute('readonly', 'readonly');
  area.style.position = 'fixed';
  area.style.top = '-9999px';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.focus({ preventScroll: true });
  area.select();
  area.setSelectionRange(0, value.length);
  let ok = false;
  try {
    ok = Boolean(document.execCommand('copy'));
  } catch {
    ok = false;
  } finally {
    area.remove();
  }
  return ok;
}

const INSPECT_STORAGE_KEYS = [
  'dsh.inspect.active',
  'dsh.inspect.owner',
  'dsh.inspect.inspector',
  'dsh.inspect.target_session',
];

function syncInspectStorageAndDom(normalized) {
  try {
    if (typeof sessionStorage !== 'undefined') {
      if (normalized.active) {
        sessionStorage.setItem('dsh.inspect.active', '1');
        if (normalized.targetOwner) sessionStorage.setItem('dsh.inspect.owner', normalized.targetOwner);
        if (normalized.inspector) sessionStorage.setItem('dsh.inspect.inspector', normalized.inspector);
      } else {
        for (const k of INSPECT_STORAGE_KEYS) {
          sessionStorage.removeItem(k);
        }
      }
    }
  } catch {
    // ignore sessionStorage error
  }
  if (typeof document !== 'undefined' && document.documentElement) {
    if (normalized.active) {
      document.documentElement.setAttribute('data-dsh-inspect-mode', 'true');
    } else {
      document.documentElement.removeAttribute('data-dsh-inspect-mode');
    }
  }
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

export function getInspectContext() {
  const expected = expectedUrlUser();
  const cur = globalThis.__dshInspectContext;
  if (cur && typeof cur === 'object') {
    if (cur.active && expected && cur.targetOwner && cur.targetOwner !== expected) {
      return { active: false, inspector: '', targetOwner: expected };
    }
    return cur;
  }
  return { active: false, inspector: '', targetOwner: expected };
}

export function setInspectContext(next) {
  const prev = getInspectContext();
  const active = Boolean(next?.active);
  const normalized = {
    active,
    inspector: active ? String(next?.inspector || '') : '',
    targetOwner: String(next?.targetOwner || expectedUrlUser() || ''),
  };
  globalThis.__dshInspectContext = normalized;
  syncInspectStorageAndDom(normalized);
  if (
    typeof window !== 'undefined' &&
    (prev.active !== normalized.active ||
      prev.inspector !== normalized.inspector ||
      prev.targetOwner !== normalized.targetOwner)
  ) {
    try {
      window.dispatchEvent(new CustomEvent('dsh:inspect-context', { detail: normalized }));
    } catch {
      // ignore CustomEvent dispatch errors
    }
  }
  return normalized;
}

function getSwrStore() {
  if (!globalThis.__dshSwrCache) {
    globalThis.__dshSwrCache = new Map();
  }
  return globalThis.__dshSwrCache;
}

export function peekSwrCache(key) {
  const entry = getSwrStore().get(String(key || ''));
  return entry && entry.hasValue ? entry.data : undefined;
}

export function mutateSwrCache(key, updater) {
  const k = String(key || '');
  const store = getSwrStore();
  const prevEntry = store.get(k);
  const prevVal = prevEntry && prevEntry.hasValue ? prevEntry.data : undefined;
  const nextVal = typeof updater === 'function' ? updater(prevVal) : updater;
  store.set(k, {
    data: nextVal,
    hasValue: true,
    ts: Date.now(),
    inflight: prevEntry?.inflight || null,
  });
  if (typeof window !== 'undefined') {
    try {
      window.dispatchEvent(new CustomEvent('dsh:swr-revalidate', { detail: { key: k, data: nextVal } }));
    } catch {
      // ignore
    }
  }
  return nextVal;
}

export function invalidateSwrCache(prefix = '') {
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

export function swrFetch(key, fetcher, ttlMs = 30000, options = {}) {
  const k = String(key || '');
  const store = getSwrStore();
  const entry = store.get(k);
  const now = Date.now();
  const force = Boolean(options?.force);
  const onRevalidate = typeof options?.onRevalidate === 'function' ? options.onRevalidate : null;

  const triggerFetch = (silent) => {
    const cur = store.get(k);
    if (cur?.inflight) {
      if (silent && onRevalidate) {
        cur.inflight.then((fresh) => onRevalidate(fresh)).catch(() => {});
      }
      return cur.inflight;
    }
    const p = Promise.resolve()
      .then(() => fetcher())
      .then((fresh) => {
        store.set(k, { data: fresh, hasValue: true, ts: Date.now(), inflight: null });
        if (onRevalidate) {
          try {
            onRevalidate(fresh);
          } catch {
            // ignore callback errors
          }
        }
        if (silent && typeof window !== 'undefined') {
          try {
            window.dispatchEvent(new CustomEvent('dsh:swr-revalidate', { detail: { key: k, data: fresh } }));
          } catch {
            // ignore
          }
        }
        return fresh;
      })
      .catch((err) => {
        const latest = store.get(k);
        if (latest) latest.inflight = null;
        if (!silent) throw err;
        return latest?.data;
      });
    store.set(k, {
      data: cur?.data,
      hasValue: Boolean(cur?.hasValue),
      ts: cur?.ts || 0,
      inflight: p,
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

export function installSessionWarmBridge(serviceBase = '/services/platform') {
  if (typeof window === 'undefined' || window.__dshSessionWarmBridge) return;
  window.__dshSessionWarmBridge = true;
  window.addEventListener('message', (ev) => {
    if (ev.origin !== window.location.origin) return;
    const data = ev.data || {};
    if (data.type !== 'dsh-warm-session') return;
    Promise.resolve(warmSession(serviceBase, true)).then((ok) => {
      if (ev.source && typeof ev.source.postMessage === 'function') {
        ev.source.postMessage({ type: 'dsh-warm-session-done', ok: Boolean(ok) }, window.location.origin);
      }
    });
  });
}

export function warmSession(_serviceBase = '/services/platform', force = false) {
  const state = getGlobalWarmState();
  if (state.inflight) return state.inflight;
  const expected = expectedUrlUser();
  const inspectCtx = getInspectContext();
  if (
    !force &&
    state.ready &&
    (!expected ||
      !state.verifiedUser ||
      state.verifiedUser === expected ||
      (inspectCtx.active && inspectCtx.targetOwner === expected && state.verifiedUser === inspectCtx.inspector))
  ) {
    return Promise.resolve(true);
  }
  state.inflight = (async () => {
    try {
      const probeWhoami = async () => {
        const probe = await fetch('/services/platform/api/whoami', { credentials: 'include' });
        if (!probe.ok) return null;
        return probe.json().catch(() => null);
      };

      if (!force) {
        const me = await probeWhoami();
        if (me && me.username) {
          const isAdmin = Boolean(me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin')));
          if (!expected || me.username === expected) {
            setInspectContext({ active: false, inspector: '', targetOwner: expected || me.username });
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
      const nextPath = encodeURIComponent('/services/platform/healthz');
      const r = await fetch(`/services/platform/oauth_login?next=${nextPath}`, {
        credentials: 'include',
        redirect: 'follow',
      });
      if (!r.ok) {
        state.ready = false;
        return false;
      }
      const meAfter = await probeWhoami();
      if (meAfter && meAfter.username) {
        const isAdmin = Boolean(
          meAfter.is_admin || (Array.isArray(meAfter.roles) && meAfter.roles.includes('platform-admin')),
        );
        state.verifiedUser = meAfter.username;
        if (expected && meAfter.username !== expected && isAdmin) {
          setInspectContext({ active: true, inspector: meAfter.username, targetOwner: expected });
        } else {
          setInspectContext({ active: false, inspector: '', targetOwner: expected || meAfter.username });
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

export function sanitizeServerErrorText(raw) {
  const text = String(raw || '').trim();
  if (!text) return '';
  if (
    /^(?:<!doctype\s+html|<html[\s>]|<head[\s>]|<body[\s>]|<style[\s>]|<script[\s>]|<!--)/i.test(
      text,
    ) ||
    /<\/html>/i.test(text)
  ) {
    return '';
  }
  return text.length > 260 ? `${text.slice(0, 260)}…` : text;
}

function mapApiError(status, payload) {
  const rawErr = payload?.error;
  const code = (typeof rawErr === 'object' && rawErr?.code) || payload?.code || '';
  const serverMsg = sanitizeServerErrorText(
    (typeof rawErr === 'object' ? rawErr?.message : rawErr) ||
      payload?.detail ||
      payload?.message ||
      '',
  );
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
  const method = String(options.method || 'GET').toUpperCase();
  const rejectIfInspectWrite = () => {
    if (globalThis.__dshInspectContext?.active && method !== 'GET' && method !== 'HEAD') {
      const err = new Error('管理员只读巡检模式下禁止执行写操作，已拦截对平台配置的修改');
      err.status = 403;
      err.code = 'inspect_readonly';
      throw err;
    }
  };
  rejectIfInspectWrite();
  const base = serviceBase.replace(/\/+$/, '');
  await warmSession(base);
  rejectIfInspectWrite();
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
  const ct = (res.headers.get('content-type') || '').toLowerCase();
  const data = ct.includes('application/json') ? await res.json().catch(() => ({})) : await res.text().catch(() => '');
  if (!res.ok) {
    const mapped = mapApiError(res.status, typeof data === 'object' ? data : { message: data });
    const err = new Error(mapped.message);
    err.status = mapped.status;
    err.code = mapped.code;
    err.payload = data;
    throw err;
  }
  if (typeof data === 'string' && (!sanitizeServerErrorText(data) && data.trim().startsWith('<'))) {
    const err = new Error('服务网关返回了非接口页面，请刷新页面后重试');
    err.status = 502;
    err.code = 'unexpected_html';
    throw err;
  }
  return data;
}

export function setIntentionalRestartSuppressed(active) {
  const on = Boolean(active);
  try {
    globalThis.__DSH_INTENTIONAL_RESTART = on;
  } catch {
    // ignore
  }
  try {
    if (typeof window !== 'undefined') {
      window.__DSH_INTENTIONAL_RESTART = on;
      if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        window.dispatchEvent(new CustomEvent(on ? 'dsh:intentional-restart' : 'dsh:intentional-restart-cancel'));
      }
    }
  } catch {
    // ignore
  }
}

export async function requestSelfInstanceRestart(
  serviceBase,
  { endpoint = '/api/instance/restart', username = '' } = {},
) {
  setIntentionalRestartSuppressed(true);
  try {
    const res = await platformFetch(serviceBase, endpoint, {
      method: 'POST',
      body: {},
    });
    const uname = String(username || expectedUrlUser() || '').trim();
    const spawnUrl = res && res.spawn_url;
    const targetUrl = spawnUrl || (uname ? `/hub/spawn/${encodeURIComponent(uname)}` : '/hub/home');
    if (typeof window !== 'undefined' && window.location) {
      window.location.href = targetUrl;
    } else if (typeof location !== 'undefined') {
      location.href = targetUrl;
    }
    return res;
  } catch (err) {
    setIntentionalRestartSuppressed(false);
    throw err;
  }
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

export { formatBytes } from './officeBuffer.js';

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

export function deriveShortSlotKeys(pkgKey) {
  if (!pkgKey) return [];
  const raw = String(pkgKey).trim();
  if (!raw) return [];
  const withoutSubpath = raw.startsWith('@')
    ? raw.replace(/^(@[^/]+\/[^/]+)\/.*$/, '$1')
    : raw.replace(/\/.*$/, '');
  const out = new Set();
  for (const seed of [raw, withoutSubpath]) {
    if (!seed) continue;
    const unscoped = seed.replace(/^@[^/]+\//, '');
    const noWeb = unscoped.replace(/^dsh-web-/, '');
    const noDsh = noWeb.replace(/^dsh-/, '');
    for (const cand of [seed, unscoped, noWeb, noDsh]) {
      if (!cand) continue;
      out.add(cand);
      const strippedSuffix = cand.replace(/-(?:desktop|panel|app|workbench)$/i, '');
      if (strippedSuffix && strippedSuffix !== 'dsh' && strippedSuffix !== 'dsh-web') {
        out.add(strippedSuffix);
      }
    }
  }
  return [...out];
}

export function activatePanelById(layout, panelId) {
  if (!layout) return false;
  try {
    if (panelId === null) {
      if (typeof layout.closePanel === 'function') {
        layout.closePanel();
        return true;
      }
      if (typeof layout.selectPanel === 'function') {
        layout.selectPanel(null);
        return true;
      }
      return false;
    }
    if (typeof layout.selectPanel === 'function') {
      layout.selectPanel(panelId);
      return true;
    }
    if (typeof layout.openPanel === 'function') {
      layout.openPanel(panelId);
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

export const SIDEBAR_PINNED_APPS_KEY = 'dsh.sidebar.pinnedApps.v1';
export const SIDEBAR_PINS_CHANGED_EVENT = 'dsh:sidebar-pins-changed';

export function matchesPanelIdPrefix(slotId, prefix) {
  if (!slotId || !prefix) return false;
  return (
    slotId === prefix ||
    slotId.startsWith(`${prefix}/`) ||
    slotId.startsWith(`${prefix}:`) ||
    slotId.startsWith(`${prefix}.`)
  );
}

export function readSidebarPanelEntries(slots) {
  if (!slots) return [];
  try {
    if (typeof slots.entriesOfSlot === 'function') {
      return Array.from(slots.entriesOfSlot('sidebar.panellist') || []);
    }
    if (typeof slots.entries === 'function') {
      return Array.from(slots.entries('sidebar.panellist') || []);
    }
  } catch {
    // ignore slot query error
  }
  return [];
}

export function isRevokedSidebarPanel(panelId) {
  const pid = String(panelId || '').trim();
  if (!pid || typeof window === 'undefined') return false;
  const revoked = window.__dshRevokedPanelIds;
  if (!(revoked instanceof Set) || revoked.size === 0) return false;
  if (revoked.has(pid)) return true;
  const pidAliases = deriveShortSlotKeys(pid);
  for (const rev of revoked) {
    const revStr = String(rev || '').trim();
    if (!revStr) continue;
    if (matchesPanelIdPrefix(pid, revStr) || matchesPanelIdPrefix(revStr, pid)) return true;
    const revAliases = deriveShortSlotKeys(revStr);
    if (
      revAliases.some((ra) => matchesPanelIdPrefix(pid, ra) || pidAliases.includes(ra)) ||
      pidAliases.some((pa) => matchesPanelIdPrefix(revStr, pa))
    ) {
      return true;
    }
  }
  return false;
}

export function navigateToolbox(layout, detail = {}) {
  const safeDetail = detail && typeof detail === 'object' ? { ...detail } : {};
  if (typeof window !== 'undefined') {
    window.__dshPendingToolboxNav = { detail: safeDetail, ts: Date.now() };
  }
  activatePanelById(layout, 'dsh-web-market');
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('dsh:navigate-toolbox', { detail: safeDetail }));
  }
}

export function consumePendingToolboxNav(maxAgeMs = 5000) {
  if (typeof window === 'undefined') return null;
  const pending = window.__dshPendingToolboxNav;
  delete window.__dshPendingToolboxNav;
  if (!pending || typeof pending !== 'object') return null;
  if (Date.now() - Number(pending.ts || 0) > maxAgeMs) return null;
  return pending.detail && typeof pending.detail === 'object' ? pending.detail : null;
}

export function resolveBaseSidebarNavRank(panelId) {
  const id = String(panelId || '').trim();
  if (!id) return null;
  if (matchesPanelIdPrefix(id, 'dsh-web-library') || matchesPanelIdPrefix(id, 'library')) {
    return '1';
  }
  if (matchesPanelIdPrefix(id, 'schedules')) {
    return '2';
  }
  if (id === 'dsh-web-market') {
    return '3';
  }
  return null;
}

export function isOfficeWorkbenchPanelId(panelId) {
  const id = String(panelId || '').trim();
  if (!id) return false;
  return (
    id === 'dsh-web-market.meetings' ||
    matchesPanelIdPrefix(id, 'dsh-web-market.meetings') ||
    matchesPanelIdPrefix(id, 'dsh-ppt') ||
    matchesPanelIdPrefix(id, 'ppt-studio')
  );
}

export function readPinnedSidebarApps() {
  if (typeof localStorage === 'undefined') return [];
  try {
    const raw = localStorage.getItem(SIDEBAR_PINNED_APPS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out = [];
    const seen = new Set();
    for (const item of parsed) {
      const clean = String(item || '').trim();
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

export function isSidebarAppPinned(panelId, pinnedList = readPinnedSidebarApps()) {
  const id = String(panelId || '').trim();
  if (!id || !Array.isArray(pinnedList) || pinnedList.length === 0) return false;
  const targetAliases = new Set([id, ...deriveShortSlotKeys(id)]);
  return pinnedList.some((entry) => {
    const clean = String(entry || '').trim();
    if (!clean) return false;
    if (targetAliases.has(clean)) return true;
    return deriveShortSlotKeys(clean).some((k) => targetAliases.has(k));
  });
}

export function togglePinnedSidebarApp(panelId) {
  const id = String(panelId || '').trim();
  const current = readPinnedSidebarApps();
  if (!id) return { pinned: current, isPinned: false };
  const already = isSidebarAppPinned(id, current);
  const targetAliases = new Set([id, ...deriveShortSlotKeys(id)]);
  let next;
  if (already) {
    next = current.filter((entry) => {
      const clean = String(entry || '').trim();
      if (!clean || targetAliases.has(clean)) return false;
      return !deriveShortSlotKeys(clean).some((k) => targetAliases.has(k));
    });
  } else {
    next = [...current, id];
  }
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(SIDEBAR_PINNED_APPS_KEY, JSON.stringify(next));
    }
  } catch {
    // ignore storage quota errors
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(SIDEBAR_PINS_CHANGED_EVENT, { detail: { pinned: next } }));
  }
  return { pinned: next, isPinned: !already };
}

function findScopedComposerRoot() {
  if (typeof document === 'undefined') return null;
  const direct = document.querySelector('[data-composer-seat], [data-composer-card]');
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
  if (typeof window === 'undefined') return null;
  const bridge = window.__dshComposerInputBridge;
  if (!bridge || !bridge.inputActions || typeof bridge.inputActions !== 'object') return null;
  return bridge;
}

function readCurrentComposerDraft(bridge, root) {
  if (bridge && typeof bridge.getDraft === 'function') {
    const d = bridge.getDraft();
    if (typeof d === 'string') return d;
  }
  if (!root) return '';
  const ce = root.querySelector(
    '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]',
  );
  if (ce) return String(ce.textContent || '');
  const ta = root.querySelector('textarea');
  if (ta) return String(ta.value || '');
  return '';
}

export function fillComposerInput(promptText, { onlyIfEmpty = false } = {}) {
  const text = String(promptText ?? '');
  if (!text) return false;

  const bridge = getActiveComposerBridge();
  const root = findScopedComposerRoot();
  if (bridge?.inputActions && typeof bridge.inputActions.setDraft === 'function') {
    if (onlyIfEmpty && readCurrentComposerDraft(bridge, root).trim().length > 0) {
      return false;
    }
    bridge.inputActions.setDraft(text);
    const ce = root?.querySelector('[contenteditable="true"]');
    if (ce && typeof ce.focus === 'function') ce.focus();
    return true;
  }

  if (!root) return false;
  const ce = root.querySelector(
    '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]',
  );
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
        document.execCommand('insertText', false, text);
      if (!ok) {
        ce.textContent = text;
        ce.dispatchEvent(
          typeof InputEvent === 'function'
            ? new InputEvent('input', { bubbles: true, inputType: 'insertText', data: text })
            : new Event('input', { bubbles: true }),
        );
      }
    } catch {
      ce.textContent = text;
      ce.dispatchEvent(new Event('input', { bubbles: true }));
    }
    return true;
  }
  const ta = root.querySelector('textarea');
  if (!ta) return false;
  if (onlyIfEmpty && String(ta.value || '').trim().length > 0) return false;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
  if (setter) setter.call(ta, text);
  else ta.value = text;
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  ta.focus();
  return true;
}

export function appendComposerInput(snippetText) {
  const clean = String(snippetText || '').trim();
  if (!clean) return false;

  const bridge = getActiveComposerBridge();
  const root = findScopedComposerRoot();
  if (bridge?.inputActions) {
    const existing = readCurrentComposerDraft(bridge, root);
    if (
      typeof bridge.inputActions.insertText === 'function' &&
      typeof bridge.inputActions.captureInsertion === 'function'
    ) {
      const sep = existing.trim() && !/[\s\n]$/.test(existing) ? ' ' : '';
      if (bridge.inputActions.insertText(`${sep}${clean}`, bridge.inputActions.captureInsertion())) {
        const ce = root?.querySelector('[contenteditable="true"]');
        if (ce && typeof ce.focus === 'function') ce.focus();
        return true;
      }
    }
    if (typeof bridge.inputActions.setDraft === 'function') {
      const nextVal = existing.trim() ? `${existing.replace(/\s+$/, '')} ${clean}` : clean;
      bridge.inputActions.setDraft(nextVal);
      const ce = root?.querySelector('[contenteditable="true"]');
      if (ce && typeof ce.focus === 'function') ce.focus();
      return true;
    }
  }

  if (!root) return false;
  const ce = root.querySelector(
    '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]',
  );
  if (ce) {
    const existing = String(ce.textContent || '');
    if (!existing.trim()) {
      return fillComposerInput(clean, { onlyIfEmpty: false });
    }
    const sep = /[\s\n]$/.test(existing) ? '' : ' ';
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
      const ok =
        typeof document.execCommand === 'function' &&
        document.execCommand('insertText', false, toInsert);
      if (ok) return true;
    } catch {
      // Fall back to full text replacement below
    }
    return fillComposerInput(`${existing.replace(/\s+$/, '')} ${clean}`, { onlyIfEmpty: false });
  }
  const ta = root.querySelector('textarea');
  if (!ta) return false;
  const existing = String(ta.value || '');
  const nextVal = existing.trim() ? `${existing.replace(/\s+$/, '')} ${clean}` : clean;
  return fillComposerInput(nextVal, { onlyIfEmpty: false });
}

export function submitComposerInput(promptText, { onlyIfEmpty = true } = {}) {
  const text = String(promptText ?? '');
  if (!text || (typeof document === 'undefined' && typeof window === 'undefined')) return false;

  const isStopOrCancelBtn = (btn) => {
    const lbl = String(
      (btn && (btn.getAttribute('aria-label') || btn.getAttribute('title') || btn.textContent)) || '',
    ).toLowerCase();
    return lbl.includes('stop') || lbl.includes('停止') || lbl.includes('cancel') || lbl.includes('取消');
  };

  let attempts = 0;
  const maxAttempts = 60; // up to ~12s (60 frames/ticks) for newly created session mount or turn completion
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

      const phase = typeof bridge?.getPhase === 'function' ? bridge.getPhase() : 'plain';
      const anyStop =
        phase === 'sending' ||
        phase === 'submitting' ||
        phase === 'adjudicating' ||
        (root
          ? Array.from(root.querySelectorAll('button')).some(
              (b) => !b.disabled && isStopOrCancelBtn(b),
            )
          : false);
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
        // Re-ensure text is still present in case turn completion re-rendered composer
        fillComposerInput(text, { onlyIfEmpty: true });
      }

      const activeBridge = getActiveComposerBridge();
      if (activeBridge?.inputActions && typeof activeBridge.inputActions.submit === 'function') {
        activeBridge.inputActions.submit();
        return;
      }

      const card = root || findScopedComposerRoot();
      if (card) {
        const explicitSend = card.querySelector(
          'button[aria-label="Send message"]:not([disabled]), button[aria-label*="发送"]:not([disabled])',
        );
        if (explicitSend) {
          explicitSend.click();
          return;
        }
        const buttons = Array.from(card.querySelectorAll('button:not([disabled])')).filter(
          (btn) =>
            !btn.closest('[data-testid="composer-equipment-bar"]') &&
            !btn.closest('[data-testid="composer-citation-strip"]') &&
            !btn.closest('[class*="_activity"]') &&
            btn.getAttribute('aria-label') !== 'Add files or run commands' &&
            !String(btn.getAttribute('aria-label') || '').includes('语音') &&
            !String(btn.getAttribute('aria-label') || '').toLowerCase().includes('voice') &&
            !String(btn.getAttribute('aria-label') || '').toLowerCase().includes('dictate') &&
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
        setTimeout(tryClickSend, 180);
        return;
      }

      const ce = card?.querySelector(
        '[contenteditable="true"][role="textbox"], [data-composer-input="true"], [contenteditable="true"]',
      );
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

  setTimeout(tryClickSend, 40);
  return true;
}

/**
 * 读取当前页面中由 dsh-sgcc-sso-auth 挂载的隐藏认证入口状态（唯一同源实现，供对话底栏与设置页复用）。
 */
export function readSgccSsoStatus() {
  if (typeof document === 'undefined') return { mounted: false, loggedIn: false, label: '' };
  const btn =
    document.getElementById('dsh-sgcc-sso-auth-btn') ||
    document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
  if (!btn) return { mounted: false, loggedIn: false, label: '' };
  const txt = String(btn.textContent || '').trim();
  const titleAttr = String(btn.getAttribute('title') || '');
  const loggedIn =
    Boolean(btn.querySelector('.q-sgcc-dot--on, [data-status="on"]')) ||
    /已登录|已认证/.test(`${txt} ${titleAttr}`);
  return { mounted: true, loggedIn, label: txt };
}

/**
 * 触发内网统一认证/邮箱登录弹窗（若未挂载返回 false）。
 */
export function triggerSgccSsoAuthBtn() {
  if (typeof document === 'undefined') return false;
  const btn =
    document.getElementById('dsh-sgcc-sso-auth-btn') ||
    document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
  if (!btn) return false;
  btn.click();
  return true;
}
