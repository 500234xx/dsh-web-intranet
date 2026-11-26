import { renderOverview } from './panels/overview.js';
import { renderUsers } from './panels/users.js';
import { renderCatalog } from './panels/catalog.js';
import { renderSecurity } from './panels/security.js';
import { renderAudit } from './panels/audit.js';
import { renderModels } from './panels/models.js';

export const BASE = location.pathname.startsWith('/services/platform') ? '/services/platform' : '';

export function esc(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function fmtTime(val) {
  if (!val) return '—';
  const raw = String(val).trim();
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
  const hh = parts.hour === '24' ? '00' : parts.hour;
  return parts.year === curYear ? `${parts.month}-${parts.day} ${hh}:${parts.minute}` : `${parts.year}-${parts.month}-${parts.day}`;
}

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  let body = options.body;
  if (body && typeof body === 'object' && !(body instanceof FormData) && !(body instanceof Blob) && !(body instanceof ArrayBuffer)) {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    body = JSON.stringify(body);
  } else if (typeof body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetch(`${BASE}/api${path}`, {
    credentials: 'same-origin',
    ...options,
    headers,
    body,
  });
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json().catch(() => ({})) : {};
  const errMsg =
    (typeof data.error === 'object' ? data.error?.message : data.error) ||
    data.detail ||
    data.message ||
    (res.ok ? '' : `请求失败（HTTP ${res.status}）`);
  return { ok: res.ok, status: res.status, data, error: errMsg };
}

export function toast(message, tone = 'default') {
  const stack = document.getElementById('ops-toast-stack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = 'q-toast';
  el.dataset.tone = tone;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

let activeModalDismissible = true;

export function closeModal() {
  const root = document.getElementById('ops-modal-root');
  if (root) root.replaceChildren();
  activeModalDismissible = true;
}

export function openModal({ title, size = 's', dismissible = true, html = '', onMount }) {
  const root = document.getElementById('ops-modal-root');
  if (!root) return;
  activeModalDismissible = dismissible !== false;
  const sizeCls = size === 'm' ? 'q-modal--m' : size === 'l' ? 'q-modal--l' : '';
  root.innerHTML = `
    <div class="q-scrim" id="ops-modal-scrim"></div>
    <div class="q-modal-wrap" id="ops-modal-wrap">
      <div class="q-modal ${sizeCls}" role="dialog" aria-modal="true">
        <div class="q-modal__head">
          <h3 class="q-modal__title">${esc(title)}</h3>
          ${
            activeModalDismissible
              ? '<button type="button" class="q-icon-btn q-icon-btn--sm" id="ops-modal-x" aria-label="关闭">×</button>'
              : ''
          }
        </div>
        <div class="q-modal__body" id="ops-modal-body">${html}</div>
      </div>
    </div>
  `;
  if (activeModalDismissible) {
    document.getElementById('ops-modal-scrim').onclick = closeModal;
    document.getElementById('ops-modal-wrap').onclick = (e) => {
      if (e.target.id === 'ops-modal-wrap') closeModal();
    };
    const xBtn = document.getElementById('ops-modal-x');
    if (xBtn) xBtn.onclick = closeModal;
  }
  if (onMount) onMount(document.getElementById('ops-modal-body'));
}

export function confirmModal({
  title,
  body = '',
  confirmText = '确认',
  cancelText = '取消',
  tone = 'primary',
  inputLabel = '',
  inputPlaceholder = '',
}) {
  return new Promise((resolve) => {
    const btnCls = tone === 'danger' ? 'q-btn--danger-solid' : 'q-btn--primary';
    openModal({
      title,
      size: 's',
      dismissible: true,
      html: `
        <form id="ops-confirm-form" style="display:flex;flex-direction:column;gap:14px;">
          ${body ? `<div style="line-height:1.6;">${esc(body)}</div>` : ''}
          ${
            inputLabel
              ? `<div class="q-field">
                  <label class="q-field__label">${esc(inputLabel)}</label>
                  <input class="q-input" name="val" placeholder="${esc(inputPlaceholder)}" required autofocus />
                </div>`
              : ''
          }
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-confirm-cancel">${esc(cancelText)}</button>
            <button type="submit" class="q-btn ${btnCls} q-btn--md">${esc(confirmText)}</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#ops-confirm-cancel').onclick = () => {
          closeModal();
          resolve(null);
        };
        el.querySelector('#ops-confirm-form').onsubmit = (e) => {
          e.preventDefault();
          const val = inputLabel ? String(new FormData(e.target).get('val') || '').trim() : true;
          closeModal();
          resolve(val);
        };
      },
    });
  });
}

export function openOneTimeTokenModal(svc) {
  openModal({
    title: '业务服务接入令牌已签发',
    size: 'm',
    dismissible: false,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-muted" style="line-height:1.6;">
          服务 <b>${esc(svc.name)}</b>（<code>${esc(svc.url)}</code>）已完成登记。以下鉴权令牌<b>仅在本次签发时明文显示一次</b>，请立即复制保存：
        </div>
        <div class="ops-token-box" id="issued-svc-token">${esc(svc.token)}</div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--md" id="btn-copy-svc-token">复制令牌</button>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="btn-ack-svc-token">我已复制保存，关闭窗口</button>
        </div>
      </div>
    `,
    onMount: (el) => {
      el.querySelector('#btn-copy-svc-token').onclick = async (ev) => {
        try {
          await navigator.clipboard.writeText(svc.token || '');
          ev.currentTarget.textContent = '已复制';
          toast('服务令牌已复制至剪贴板');
        } catch {
          toast('请手动选中复制上方令牌文本', 'warn');
        }
      };
      el.querySelector('#btn-ack-svc-token').onclick = closeModal;
    },
  });
}

export function closeDrawer() {
  const root = document.getElementById('ops-drawer-root');
  if (root) root.replaceChildren();
}

export function openDrawer({ eyebrow = '', title, size = 'm', html = '', footerHtml = '', onMount }) {
  const root = document.getElementById('ops-drawer-root');
  if (!root) return;
  root.innerHTML = `
    <div class="q-scrim" id="ops-drawer-scrim"></div>
    <aside class="q-drawer q-drawer--${esc(size)}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <header class="q-drawer__head">
        ${eyebrow ? `<div class="q-drawer__eyebrow">${esc(eyebrow)}</div>` : ''}
        <h2 class="q-drawer__title">${esc(title)}</h2>
        <div class="q-drawer__tools">
          <button type="button" class="q-icon-btn q-icon-btn--sm" id="ops-drawer-x" aria-label="关闭">×</button>
        </div>
      </header>
      <div class="q-drawer__body" id="ops-drawer-body">${html}</div>
      ${footerHtml ? `<footer class="q-drawer__foot" id="ops-drawer-foot">${footerHtml}</footer>` : ''}
    </aside>
  `;
  document.getElementById('ops-drawer-scrim').onclick = closeDrawer;
  document.getElementById('ops-drawer-x').onclick = closeDrawer;
  if (onMount) onMount(root);
}

export function updatePendingBadge(count) {
  const badge = document.getElementById('ops-pending-badge');
  if (!badge) return;
  const n = Number(count || 0);
  if (n > 0) {
    badge.textContent = String(n);
    badge.hidden = false;
  } else {
    badge.hidden = true;
  }
}

const PANELS = {
  overview: { title: '运行总览', render: renderOverview },
  users: { title: '账号与实例', render: renderUsers },
  catalog: { title: '能力与授权', render: renderCatalog },
  security: { title: '网络与凭据', render: renderSecurity },
  audit: { title: '行为审计', render: renderAudit },
  models: { title: '模型与网关', render: renderModels },
};

let currentPanel = 'overview';

export async function switchPanel(panelKey, opts = {}) {
  const key = PANELS[panelKey] ? panelKey : 'overview';
  currentPanel = key;

  document.querySelectorAll('.ops-nav__item').forEach((btn) => {
    if (btn.dataset.panel === key) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });

  const titleEl = document.getElementById('ops-page-title');
  if (titleEl) titleEl.textContent = PANELS[key].title;
  const toolsEl = document.getElementById('ops-topbar-tools');
  if (toolsEl) toolsEl.replaceChildren();

  const view = document.getElementById('ops-view');
  if (!view) return;
  await PANELS[key].render(view, toolsEl, opts);
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const replay = document.getElementById('ops-replay-root');
    if (replay && replay.children.length > 0 && !document.getElementById('ops-modal-root')?.children.length) {
      replay.replaceChildren();
      return;
    }
    const modalRoot = document.getElementById('ops-modal-root');
    if (modalRoot && modalRoot.children.length > 0) {
      if (activeModalDismissible) closeModal();
      return;
    }
    const drawerRoot = document.getElementById('ops-drawer-root');
    if (drawerRoot && drawerRoot.children.length > 0) {
      closeDrawer();
    }
  }
});

async function boot() {
  document.getElementById('ops-nav')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.ops-nav__item');
    if (!btn) return;
    const panel = btn.dataset.panel;
    if (panel) {
      history.replaceState(null, '', `#${panel}`);
      void switchPanel(panel);
    }
  });

  const whoRes = await api('/whoami');
  if (whoRes.ok && whoRes.data) {
    const u = whoRes.data;
    const whoEl = document.getElementById('ops-who');
    if (whoEl) whoEl.textContent = `${u.display_name || u.username} · 管理员`;
    const backEl = document.getElementById('ops-back-workbench');
    if (backEl && u.username) backEl.href = `/user/${encodeURIComponent(u.username)}/`;
  }

  const initialHash = (location.hash || '').replace(/^#/, '');
  await switchPanel(PANELS[initialHash] ? initialHash : currentPanel);
}

void boot();
