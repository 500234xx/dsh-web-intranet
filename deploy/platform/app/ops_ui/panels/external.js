import {
  BASE,
  api,
  bindLiveSearchInput,
  closeModal,
  confirmModal,
  copyText,
  esc,
  helpTip,
  mountKvEditor,
  openApiDebuggerDrawer,
  openModal,
  switchPanel,
  syncSubTabHash,
  toast,
} from '../core.js';

const MODEL_PROTOCOL_OPTIONS = [
  { value: 'openai', label: 'OpenAI Chat Completions' },
  { value: 'anthropic', label: 'Anthropic Messages' },
];

const PROTOCOL_LABELS = {
  openai: 'OpenAI Chat',
  anthropic: 'Anthropic Messages',
  deepseek: 'DeepSeek',
  dashscope: '阿里百炼 / 通义',
  volcengine: '火山方舟',
  ollama_chat: 'Ollama Chat',
};

const AUTH_MODE_OPTIONS = [
  { value: 'none', label: '免鉴权' },
  { value: 'bearer', label: 'Bearer Token' },
  { value: 'custom_headers', label: '自定义请求头' },
];

const AUTH_MODE_BADGES = {
  bearer: 'Bearer',
  custom_headers: '自定义请求头',
  query: 'Query 鉴权',
  none: '免鉴权',
};

const CHECK_SVG =
  '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:3px;"><path d="M20 6 9 17l-5-5"/></svg>';

export function slugifyPoolId(modelName, existingIds) {
  let base = String(modelName || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 52);
  if (!base || !/^[a-z0-9]/.test(base)) base = 'model';
  if (!existingIds.has(base)) return base;
  for (let i = 2; i < 200; i += 1) {
    const candidate = `${base.slice(0, 56)}-${i}`;
    if (!existingIds.has(candidate)) return candidate;
  }
  return `${base.slice(0, 48)}-${Date.now() % 10000}`;
}

export async function triggerPlatformBackupExport(btn) {
  if (btn) btn.disabled = true;
  const origText = btn ? btn.textContent : '';
  if (btn) btn.textContent = '正在打包导出…';
  try {
    const resp = await fetch(`${BASE}/api/admin/backup/export`, {
      credentials: 'same-origin',
    });
    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}));
      throw new Error(errData.error || `导出失败（HTTP ${resp.status}）`);
    }
    const blob = await resp.blob();
    const disp = resp.headers.get('content-disposition') || '';
    const m = disp.match(/filename="([^"]+)"/);
    const filename = (m && m[1]) || 'dsh-platform-backup.tar.gz';
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    toast(`逻辑备份包 ${filename} 已生成并开始下载`);
  } catch (err) {
    toast((err && err.message) || '导出逻辑备份失败', 'danger');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

function renderImpactBadges(refs) {
  const arr = Array.isArray(refs) ? refs : [];
  if (!arr.length) {
    return '<span class="q-subtle" style="font-size:12px;">未被编排引用</span>';
  }
  return `<div class="ops-impact-pills">${arr
    .map((r) => {
      const label = esc(r.label || r.name || r.id || '');
      if (r && r.type === 'capability_slot') {
        return `<span role="button" tabindex="0" class="q-tag" data-tone="brand" data-open-slot="${esc(r.id || '')}" style="cursor:pointer;" title="点击查看或切换该平台标准能力槽映射">${label}</span>`;
      }
      return `<span class="q-tag" data-tone="brand">${label}</span>`;
    })
    .join('')}</div>`;
}

function openDependencyBlockedModal(resourceLabel, refs, message = '', { onJump = null } = {}) {
  const list = Array.isArray(refs) ? refs : [];
  const jumpLabel = typeof onJump === 'function' ? '前往调整能力槽映射' : '前往路由与能力编排解绑';
  openModal({
    title: `无法删除「${resourceLabel}」`,
    size: 'm',
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-notice" data-tone="warn">
          <div>${esc(message || `资源「${resourceLabel}」当前正被以下编排规则引用，为防止线上调用中断，需先解绑后再移除。`)}</div>
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;">
          <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">受影响的编排引用关系：</span>
          <div class="ops-impact-pills">${list.map((r) => `<span class="q-tag" data-tone="brand">${esc(r.label || r.name || r.id || '')}</span>`).join('')}</div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--md" id="dep-block-close">我知道了</button>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="dep-block-jump">${esc(jumpLabel)}</button>
        </div>
      </div>
    `,
    onMount: (el) => {
      el.querySelector('#dep-block-close').onclick = closeModal;
      el.querySelector('#dep-block-jump').onclick = () => {
        closeModal();
        if (typeof onJump === 'function') onJump();
        else void switchPanel('orchestration', { pushHistory: true });
      };
    },
  });
}

function mountInstancesTableEditor(
  hostEl,
  initialInstances,
  {
    urlPlaceholder = 'http://10.20.30.12:8000/v1/chat/completions',
    urlLabel = '完整接口地址 (URL)',
    emptyHint = '点击下方按钮添加至少 1 个服务实例地址',
    minRows = 1,
  } = {},
) {
  const normalizeRows = (list) => {
    const mapped = Array.isArray(list)
      ? list
          .filter((ep) => ep && (typeof ep === 'string' || ep.url || ep.endpoint_url))
          .map((ep) => {
            if (typeof ep === 'string') {
              return { url: ep.trim(), weight: 10, api_key: '', has_api_key: false };
            }
            const hasKey = Boolean(ep.has_api_key || ep.api_key);
            const rawKey = String(ep.api_key || '').trim();
            return {
              url: String(ep.url || ep.endpoint_url || '').trim(),
              weight: Math.max(1, Math.min(100, Number(ep.weight ?? 10) || 10)),
              api_key: rawKey && rawKey !== '******' ? rawKey : '',
              has_api_key: hasKey,
            };
          })
      : [];
    while (mapped.length < minRows) {
      mapped.push({ url: '', weight: 10, api_key: '', has_api_key: false });
    }
    return mapped;
  };

  let rows = normalizeRows(initialInstances);

  const syncDom = () => {
    if (!hostEl) return;
    rows = Array.from(hostEl.querySelectorAll('tr[data-inst-row]')).map((tr, idx) => {
      const prev = rows[idx] || {};
      const typedKey = String(tr.querySelector('[data-inst-key]')?.value || '').trim();
      return {
        url: String(tr.querySelector('[data-inst-url]')?.value || '').trim(),
        weight: Math.max(1, Math.min(100, Number(tr.querySelector('[data-inst-w]')?.value || 10) || 10)),
        api_key: typedKey,
        has_api_key: Boolean(prev.has_api_key),
      };
    });
  };

  const paint = () => {
    if (!hostEl) return;
    const bodyHtml = rows.length
      ? rows
          .map(
            (r, idx) => `
          <tr class="q-row" data-inst-row="${idx}">
            <td>
              <input class="q-input q-input--sm" data-inst-url="${idx}" value="${esc(r.url)}" placeholder="${esc(urlPlaceholder)}" style="font-family:var(--q-font-mono);" />
            </td>
            <td style="width:92px;">
              <input class="q-input q-input--sm" type="number" min="1" max="100" data-inst-w="${idx}" value="${esc(r.weight)}" style="text-align:right;" />
            </td>
            <td style="width:190px;">
              <input class="q-input q-input--sm" type="password" autocomplete="new-password" data-inst-key="${idx}" value="${esc(r.api_key)}" placeholder="${r.has_api_key ? '已存独立 Key（留空不变）' : '选填，留空用默认鉴权'}" />
            </td>
            <td class="q-col-actions q-nowrap" style="width:68px;">
              <button type="button" class="q-btn q-btn--danger q-btn--xs" data-inst-del="${idx}" ${rows.length <= minRows ? 'disabled' : ''}>移除</button>
            </td>
          </tr>
        `,
          )
          .join('')
      : `<tr><td colspan="4" class="q-subtle" style="padding:10px;text-align:center;">${esc(emptyHint)}</td></tr>`;

    hostEl.innerHTML = `
      <div class="ops-struct-editor">
        <div class="ops-struct-table-wrap">
          <table class="q-table q-table--compact ops-struct-table">
            <thead>
              <tr>
                <th>${esc(urlLabel)}</th>
                <th class="q-col-num" style="width:92px;">权重</th>
                <th style="width:190px;">独立 API Key（选填）</th>
                <th class="q-col-actions" style="width:68px;">操作</th>
              </tr>
            </thead>
            <tbody>${bodyHtml}</tbody>
          </table>
        </div>
        <div>
          <button type="button" class="q-btn q-btn--secondary q-btn--xs" data-inst-add>+ 添加实例</button>
        </div>
      </div>
    `;
    hostEl.querySelector('[data-inst-add]')?.addEventListener('click', () => {
      syncDom();
      rows.push({ url: '', weight: 10, api_key: '', has_api_key: false });
      paint();
      const inp = hostEl.querySelector(`[data-inst-url="${rows.length - 1}"]`);
      if (inp) inp.focus();
    });
    hostEl.querySelectorAll('[data-inst-del]').forEach((btn) => {
      btn.onclick = () => {
        syncDom();
        if (rows.length <= minRows) return;
        rows.splice(Number(btn.getAttribute('data-inst-del')), 1);
        paint();
      };
    });
  };

  paint();
  return {
    getInstances({ includeMask = true } = {}) {
      syncDom();
      return rows
        .filter((r) => r.url)
        .map((r) => {
          const out = { url: r.url, weight: r.weight };
          if (r.api_key) out.api_key = r.api_key;
          else if (includeMask && r.has_api_key) out.api_key = '******';
          return out;
        });
    },
    setInstances(nextList) {
      rows = normalizeRows(nextList);
      paint();
    },
  };
}

let activeTypeFilter = 'llm'; // 'llm' | 'api'
let activeLlmBindFilter = 'all'; // 'all' | 'bound' | 'unbound'
let activeCatFilter = '';
let searchKw = '';

export async function renderExternal(view, toolsEl, opts = {}) {
  if (opts.tab && ['llm', 'api'].includes(opts.tab)) {
    activeTypeFilter = opts.tab;
  }

  let cachedPool = [];
  let cachedTiers = [];
  let existingPoolIds = new Set();
  let cachedServices = [];
  let cachedCategories = [];
  let cachedBindings = [];

  const renderTopbarTools = () => {
    if (!toolsEl) return;
    toolsEl.innerHTML = `
      <a class="q-btn q-btn--ghost q-btn--sm" href="api-docs" target="_blank" rel="noopener">OpenAPI 手册</a>
      ${activeTypeFilter === 'api' ? '<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-slots-btn">能力槽映射</button><button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-cats-btn">服务分类管理</button>' : ''}
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-refresh-btn">刷新拨测</button>
      ${
        activeTypeFilter === 'llm'
          ? '<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ext-add-pool-btn">+ 接入大模型</button>'
          : '<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ext-add-svc-btn">+ 接入 HTTP 服务</button>'
      }
    `;
    toolsEl.querySelector('#ext-slots-btn')?.addEventListener('click', () => openCapabilityBindingsModal());
    toolsEl.querySelector('#ext-cats-btn')?.addEventListener('click', openCategoriesModal);
    toolsEl.querySelector('#ext-refresh-btn')?.addEventListener('click', () => void loadAll(true));
    toolsEl.querySelector('#ext-add-pool-btn')?.addEventListener('click', () => openPoolNodeModal(null, null));
    toolsEl.querySelector('#ext-add-svc-btn')?.addEventListener('click', () => openServiceConfigModal(null));
  };

  view.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
        <div class="q-seg" role="group" aria-label="服务与模型页签" id="res-seg-tabs">
          <button type="button" class="q-seg__item" aria-pressed="${activeTypeFilter === 'llm'}" data-res-type="llm">
            大模型服务 (<span id="res-count-llm">0</span>)
          </button>
          <button type="button" class="q-seg__item" aria-pressed="${activeTypeFilter === 'api'}" data-res-type="api">
            HTTP 服务与基础引擎 (<span id="res-count-api">0</span>)
          </button>
        </div>
        ${helpTip('在此登记内网大模型实例（直连全量 URL 与独立 Key）以及语音、视觉 OCR、System-One (Jev) 等 HTTP 服务，随后前往「路由与编排」或「能力目录 → 工具连接器」使用。')}
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <div id="res-sub-pills" style="display:inline-flex;gap:6px;flex-wrap:wrap;"></div>
        <input
          type="search"
          class="q-input q-input--sm"
          id="res-search-input"
          value="${esc(searchKw)}"
          placeholder="搜索名称、编码、标识或地址…"
          style="width:240px;"
        />
      </div>
    </div>

    <div id="res-llm-section"></div>
    <div id="res-api-section"></div>
  `;

  const openCategoriesModal = () => {
    const renderCatList = (hostEl) => {
      hostEl.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div class="q-subtle">有序分类决定资源库与接口文档的分组顺序；仍挂载有服务的非空分类受保护禁止删除。</div>
          <div class="q-table-wrap" style="max-height:260px;overflow:auto;">
            <table class="q-table q-table--compact">
              <thead>
                <tr>
                  <th style="width:128px;">分类标识</th>
                  <th>分类显示名称</th>
                  <th class="q-col-num" style="width:96px;">排序权重</th>
                  <th class="q-col-actions">操作</th>
                </tr>
              </thead>
              <tbody>
                ${cachedCategories
                  .map(
                    (c) => `
                  <tr class="q-row">
                    <td class="q-nowrap"><code>${esc(c.category_id)}</code></td>
                    <td><input class="q-input q-input--sm" data-cat-title="${esc(c.category_id)}" value="${esc(c.title)}" /></td>
                    <td class="q-col-num"><input class="q-input q-input--sm" style="text-align:right;" type="number" data-cat-sort="${esc(c.category_id)}" value="${esc(c.sort_order ?? 100)}" /></td>
                    <td class="q-col-actions">
                      <div class="q-actions">
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-save-cat="${esc(c.category_id)}">保存</button>
                        <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-cat="${esc(c.category_id)}">删除</button>
                      </div>
                    </td>
                  </tr>
                `,
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
          <form id="new-open-cat-form" style="display:grid;grid-template-columns:140px 1fr 100px auto;gap:8px;align-items:end;padding-top:8px;border-top:1px solid var(--q-line);">
            <div class="q-field">
              <label class="q-field__label">新分类标识</label>
              <input class="q-input q-input--sm" name="category_id" placeholder="如 grid-ai" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">分类名称</label>
              <input class="q-input q-input--sm" name="title" placeholder="如 电网专业算法" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">排序号</label>
              <input class="q-input q-input--sm" type="number" name="sort_order" value="60" required />
            </div>
            <button type="submit" class="q-btn q-btn--primary q-btn--sm">新增分类</button>
          </form>
        </div>
      `;

      hostEl.querySelectorAll('[data-save-cat]').forEach((btn) => {
        btn.onclick = async () => {
          const cid = btn.getAttribute('data-save-cat');
          const titleVal = hostEl.querySelector(`[data-cat-title="${cid}"]`)?.value || '';
          const sortVal = Number(hostEl.querySelector(`[data-cat-sort="${cid}"]`)?.value || 100);
          const r = await api(`/admin/open-categories/${encodeURIComponent(cid)}`, {
            method: 'PUT',
            body: { title: titleVal.trim(), sort_order: sortVal },
          });
          if (!r.ok) {
            toast(r.error || '更新分类失败', 'danger');
            return;
          }
          toast('服务分类已更新');
          await loadAll(false);
          renderCatList(hostEl);
        };
      });

      hostEl.querySelectorAll('[data-del-cat]').forEach((btn) => {
        btn.onclick = async () => {
          const cid = btn.getAttribute('data-del-cat');
          const r = await api(`/admin/open-categories/${encodeURIComponent(cid)}`, { method: 'DELETE' });
          if (!r.ok) {
            toast(r.error || '删除分类失败（非空分类禁止删除）', 'danger');
            return;
          }
          toast(`已删除分类 ${cid}`);
          await loadAll(false);
          renderCatList(hostEl);
        };
      });

      hostEl.querySelector('#new-open-cat-form').onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.target);
        const r = await api('/admin/open-categories', {
          method: 'POST',
          body: {
            category_id: String(fd.get('category_id') || '').trim(),
            title: String(fd.get('title') || '').trim(),
            sort_order: Number(fd.get('sort_order') || 100),
          },
        });
        if (!r.ok) {
          toast(r.error || '新增分类失败', 'danger');
          return;
        }
        toast('已新增服务分类');
        await loadAll(false);
        renderCatList(hostEl);
      };
    };

    openModal({
      title: '开放服务分类管理',
      size: 'm',
      html: `<div id="open-cats-modal-slot"></div>`,
      onMount: (el) => {
        const slot = el.querySelector('#open-cats-modal-slot');
        if (slot) renderCatList(slot);
      },
    });
  };

  const openCapabilityBindingsModal = (focusSlotId = '') => {
    const poolSvcs = cachedServices.filter((s) => s && s.mode === 'upstream_pool');
    const tiers = cachedTiers.length ? cachedTiers : [{ id: 'dsh-fast', label: '极速模型' }];

    const renderTargetOptions = (binding) => {
      const curTarget =
        binding.target_type === 'model_tier' && binding.supports_model_tier
          ? `tier:${binding.model_tier || 'dsh-fast'}`
          : `svc:${binding.service_id || ''}`;
      const svcMap = new Map(poolSvcs.map((s) => [s.id, s]));
      if (binding.service_id && !svcMap.has(binding.service_id)) {
        svcMap.set(binding.service_id, { id: binding.service_id, title: binding.service_id });
      }
      const svcOpts = Array.from(svcMap.values())
        .map((s) => {
          const val = `svc:${s.id}`;
          return `<option value="${esc(val)}" ${curTarget === val ? 'selected' : ''}>${esc(s.title)} (${esc(s.id)})</option>`;
        })
        .join('');
      const tierOpts = binding.supports_model_tier
        ? `<optgroup label="复用对话大模型档位">${tiers
            .map((t) => {
              const val = `tier:${t.id}`;
              return `<option value="${esc(val)}" ${curTarget === val ? 'selected' : ''}>对话模型档位 · ${esc(t.label || t.id)} (${esc(t.id)})</option>`;
            })
            .join('')}</optgroup>`
        : '';
      return `<optgroup label="HTTP 服务节点池">${svcOpts}</optgroup>${tierOpts}`;
    };

    openModal({
      title: '平台标准能力槽映射',
      size: 'l',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="ops-card ops-card--subtle" style="padding:10px 12px;font-size:12.5px;color:var(--q-text-2);display:flex;align-items:center;gap:6px;">
            <span>工作台语音输入、会议纪要、文档转换与通用 OCR 通过以下 6 个标准能力槽定位后端服务；默认已绑定内置引擎。</span>
            ${helpTip('如接入了第三方 OCR/ASR/文生图 HTTP 服务并希望替换内置引擎，在此将对应能力槽切换至新服务并填好转发路径即可即时生效。')}
          </div>
          <div class="q-table-wrap">
            <table class="q-table q-table--compact" data-testid="ops-cap-bindings-table">
              <thead>
                <tr>
                  <th style="width:240px;">标准能力槽</th>
                  <th style="width:260px;">供给目标（服务或模型档位）</th>
                  <th>上游转发路径 ${helpTip('当供给目标为 HTTP 服务时，网关向该服务拼接的请求路径（如 /v1/ocr）。复用大模型档位时无需填写路径。')}</th>
                </tr>
              </thead>
              <tbody>
                ${cachedBindings
                  .map((b) => {
                    const isFocus = focusSlotId && b.slot_id === focusSlotId;
                    const isTier = b.target_type === 'model_tier' && b.supports_model_tier;
                    return `
                      <tr class="q-row" data-slot-row="${esc(b.slot_id)}" ${isFocus ? 'style="background:var(--q-brand-subtle);"' : ''}>
                        <td>
                          <div style="display:flex;align-items:center;gap:4px;font-weight:600;color:var(--q-text-1);">
                            <span>${esc(b.title)}</span>
                            ${helpTip(b.description || b.slot_id)}
                          </div>
                          <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(b.slot_id)}</div>
                        </td>
                        <td>
                          <select class="q-input q-input--sm" data-slot-target="${esc(b.slot_id)}">
                            ${renderTargetOptions(b)}
                          </select>
                        </td>
                        <td>
                          <input class="q-input q-input--sm" data-slot-path="${esc(b.slot_id)}" value="${esc(b.path || '')}" placeholder="/v1/..." style="font-family:var(--q-font-mono);" ${isTier ? 'disabled' : ''} />
                        </td>
                      </tr>
                    `;
                  })
                  .join('')}
              </tbody>
            </table>
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="slots-reset-btn">恢复默认映射</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="slots-cancel-btn">取消</button>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="slots-save-btn">保存映射</button>
            </div>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#slots-cancel-btn').onclick = closeModal;
        el.querySelectorAll('[data-slot-target]').forEach((sel) => {
          sel.onchange = () => {
            const sid = sel.getAttribute('data-slot-target') || '';
            const pathInp = el.querySelector(`[data-slot-path="${sid}"]`);
            if (pathInp) pathInp.disabled = String(sel.value || '').startsWith('tier:');
          };
        });
        el.querySelector('#slots-reset-btn').onclick = async () => {
          const resetBody = Object.fromEntries(cachedBindings.map((b) => [b.slot_id, {}]));
          const r = await api('/admin/open-capability-bindings', { method: 'PUT', body: { bindings: resetBody } });
          if (!r.ok) {
            toast(r.error || '恢复默认映射失败', 'danger');
            return;
          }
          closeModal();
          toast('已恢复标准能力槽默认映射');
          await loadAll(false);
        };
        el.querySelector('#slots-save-btn').onclick = async () => {
          const bindings = {};
          for (const b of cachedBindings) {
            const selVal = String(el.querySelector(`[data-slot-target="${b.slot_id}"]`)?.value || '');
            const pathVal = String(el.querySelector(`[data-slot-path="${b.slot_id}"]`)?.value || '').trim();
            if (selVal.startsWith('tier:')) {
              bindings[b.slot_id] = {
                target_type: 'model_tier',
                model_tier: selVal.slice(5) || 'dsh-fast',
              };
            } else {
              bindings[b.slot_id] = {
                target_type: 'service',
                service_id: selVal.startsWith('svc:') ? selVal.slice(4) : b.service_id,
                path: pathVal || b.path || '/',
              };
            }
          }
          const r = await api('/admin/open-capability-bindings', { method: 'PUT', body: { bindings } });
          if (!r.ok) {
            toast(r.error || '保存能力槽映射失败', 'danger');
            return;
          }
          closeModal();
          toast('标准能力槽映射已生效');
          await loadAll(false);
        };
      },
    });
  };

  const buildBlockedJumpHandler = (refs) => {
    const arr = Array.isArray(refs) ? refs : [];
    if (arr.length && arr.every((r) => r && r.type === 'capability_slot')) {
      return () => openCapabilityBindingsModal(arr[0]?.id || '');
    }
    return null;
  };

  const openPoolNodeModal = (existingNode = null, cloneFromNode = null) => {
    const isEdit = Boolean(existingNode);
    const seedNode = existingNode || cloneFromNode || null;
    const initUrl = seedNode?.endpoint_url || seedNode?.base_url || '';
    const rawProto = String(seedNode?.protocol || 'openai');
    const curProtocol = rawProto === 'anthropic' ? 'anthropic' : 'openai';
    const rawAuth = String(seedNode?.auth_mode || (seedNode?.has_api_key ? 'bearer' : 'none'));
    const curAuthMode = ['none', 'bearer', 'custom_headers'].includes(rawAuth) ? rawAuth : 'custom_headers';
    const initialInstances =
      Array.isArray(seedNode?.endpoints) && seedNode.endpoints.length
        ? seedNode.endpoints
        : initUrl
          ? [{ url: initUrl, weight: seedNode?.weight ?? 10, has_api_key: Boolean(seedNode?.has_api_key) }]
          : [{ url: '', weight: 10, api_key: '', has_api_key: false }];

    openModal({
      title: isEdit
        ? `编辑模型配置 · ${existingNode.name}`
        : cloneFromNode
          ? `同地址补加模型 · ${initUrl}`
          : '接入大模型服务',
      size: 'l',
      html: `
        <form id="pool-node-form" style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">展示名称 ${helpTip('平台管理台和日志中展示的中文名称，例如「Qwen3-32B 主节点」。')}</label>
              <input class="q-input" name="name" value="${esc(existingNode?.name || '')}" placeholder="例如：Qwen3-32B 推理集群" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">模型请求编码 (model) ${helpTip('发送给上游推理接口 JSON 体中的真实 model 参数（如 Qwen3-32B、claude-sonnet-4-20250514）。')}</label>
              <input class="q-input" name="upstream" value="${esc(existingNode?.upstream || '')}" placeholder="例如：Qwen3-32B" required style="font-family:var(--q-font-mono);" />
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr 140px;gap:12px;align-items:start;">
            <div class="q-field">
              <label class="q-field__label">协议类型 ${helpTip('OpenAI Chat Completions 兼容 vLLM / SGLang / MindIE / Ollama 等绝大多数推理引擎；Anthropic 原生用于 Claude /messages 接口。')}</label>
              <select class="q-input" name="protocol" id="modal-proto-select">
                ${MODEL_PROTOCOL_OPTIONS.map(
                  (op) => `<option value="${esc(op.value)}" ${curProtocol === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">默认鉴权 ${helpTip('所有实例共享的默认鉴权方式；若各负载实例 Key 不同，可在下方实例表每行单独填写覆盖。')}</label>
              <select class="q-input" name="auth_mode" id="modal-auth-mode">
                ${AUTH_MODE_OPTIONS.map(
                  (op) => `<option value="${esc(op.value)}" ${curAuthMode === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">上下文窗口</label>
              <input class="q-input" type="number" name="contextWindow" min="4096" step="1024" value="${esc(existingNode?.contextWindow ?? 128000)}" />
            </div>
          </div>

          <div class="q-field" id="modal-api-key-wrap" ${curAuthMode === 'bearer' ? '' : 'hidden'}>
            <label class="q-field__label">默认 Bearer API Key ${helpTip('仅当默认鉴权为 Bearer Token 且未在实例表填写独立 Key 时使用。')}</label>
            <input
              class="q-input"
              type="password"
              name="api_key"
              autocomplete="new-password"
              placeholder="${seedNode?.has_api_key ? '已安全托管，留空保持不变' : '填写 Bearer 密钥（内网无密钥请改选「免鉴权」）'}"
            />
          </div>

          <div class="q-field" id="modal-headers-wrap" ${curAuthMode === 'custom_headers' ? '' : 'hidden'}>
            <span class="q-field__label">默认自定义请求头 (Headers) ${helpTip('适用于 X-Api-Key、Auth-Token 等非 Bearer 鉴权请求头；敏感值服务端脱敏保存，编辑时留空不变。')}</span>
            <div id="pool-headers-editor"></div>
          </div>

          <div class="q-field">
            <span class="q-field__label">
              负载均衡实例列表 ${helpTip('直接填写完整推理接口地址（如 http://10.x.x.x:8000/v1/chat/completions 或 http://ip:8000/v1），原样直连绝不强加路径，也不探查 /models；可按行配置权重与独立 Key。')}
            </span>
            <div id="model-instances-editor"></div>
          </div>

          <div id="pool-draft-probe-slot"></div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:4px;flex-wrap:wrap;">
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="pool-draft-probe-btn">逐实例连通拨测 (max_tokens=1)</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" id="pool-cancel">取消</button>
              <button type="submit" class="q-btn q-btn--primary q-btn--md" id="pool-submit-btn">
                ${isEdit ? '保存模型配置' : '确认接入模型'}
              </button>
            </div>
          </div>
        </form>
      `,
      onMount: (el) => {
        const form = el.querySelector('#pool-node-form');
        const protoSelect = form.querySelector('#modal-proto-select');
        const authSelect = form.querySelector('#modal-auth-mode');
        const keyWrap = form.querySelector('#modal-api-key-wrap');
        const hdrWrap = form.querySelector('#modal-headers-wrap');
        const keyInput = form.querySelector('input[name="api_key"]');
        const probeSlot = form.querySelector('#pool-draft-probe-slot');

        const poolHeadersEditor = mountKvEditor(form.querySelector('#pool-headers-editor'), seedNode?.headers || {}, {
          keyLabel: 'Header 名称',
          valLabel: 'Header 值',
          addLabel: '添加请求头',
          keyPlaceholder: '如 X-Api-Key',
          valPlaceholder: '请求头值',
          emptyText: '暂无自定义请求头',
        });
        const instEditor = mountInstancesTableEditor(form.querySelector('#model-instances-editor'), initialInstances, {
          urlPlaceholder: 'http://10.x.x.x:8000/v1/chat/completions',
          urlLabel: '完整推理接口地址（全量 URL 原样直连）',
          minRows: 1,
        });

        const syncAuthVisibility = () => {
          const mode = authSelect?.value || 'none';
          if (keyWrap) keyWrap.hidden = mode !== 'bearer';
          if (hdrWrap) hdrWrap.hidden = mode !== 'custom_headers';
        };
        authSelect?.addEventListener('change', syncAuthVisibility);
        syncAuthVisibility();

        form.querySelector('#pool-draft-probe-btn')?.addEventListener('click', async (ev) => {
          const fd = new FormData(form);
          const testUpstream = String(fd.get('upstream') || '').trim();
          const instances = instEditor.getInstances({ includeMask: true });
          if (!instances.length || !testUpstream) {
            toast('请先填写至少 1 个实例接口地址与模型请求编码', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '逐实例拨测中…';
          const rawKey = String(fd.get('api_key') || '').trim();
          const r = await api('/admin/model-pool/probe', {
            method: 'POST',
            body: {
              ...(seedNode?.id ? { model_id: seedNode.id } : {}),
              ...(cloneFromNode?.id ? { clone_from_id: cloneFromNode.id } : {}),
              endpoints: instances,
              endpoint_url: instances[0].url,
              upstream: testUpstream,
              protocol: protoSelect?.value || 'openai',
              auth_mode: authSelect?.value || 'none',
              api_key: rawKey || (seedNode?.has_api_key ? '******' : ''),
              headers: authSelect?.value === 'custom_headers' ? poolHeadersEditor.getObject() : {},
            },
          });
          btn.disabled = false;
          btn.textContent = '逐实例连通拨测 (max_tokens=1)';
          const d = r.data || {};
          if (probeSlot) {
            const perInst = Array.isArray(d.instances) ? d.instances : [];
            if (perInst.length) {
              probeSlot.innerHTML = `
                <div class="ops-card ops-card--subtle" style="padding:10px 12px;display:flex;flex-direction:column;gap:6px;">
                  <div style="font-size:12.5px;font-weight:600;color:var(--q-text-1);">
                    拨测结果：${esc(d.healthy_count ?? 0)} / ${esc(d.total_count ?? perInst.length)} 实例健康
                  </div>
                  ${perInst
                    .map(
                      (x) => `
                    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;">
                      <code style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(x.target_url || x.url)}</code>
                      <span class="q-tag" data-tone="${x.ok ? 'ok' : 'danger'}">${x.ok ? `正常 · ${esc(x.ms)} ms` : esc(x.error || `HTTP ${x.status_code || '失败'}`)}</span>
                    </div>
                  `,
                    )
                    .join('')}
                </div>
              `;
            } else {
              probeSlot.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(d.error || r.error || '拨测失败')}</div></div>`;
            }
          }
        });

        el.querySelector('#pool-cancel').onclick = closeModal;
        form.onsubmit = async (ev) => {
          ev.preventDefault();
          const submitBtn = form.querySelector('#pool-submit-btn');
          const fd = new FormData(form);
          const nameVal = String(fd.get('name') || '').trim();
          const upstreamVal = String(fd.get('upstream') || '').trim();
          const protocol = String(protoSelect?.value || 'openai');
          const authMode = String(authSelect?.value || 'none');
          const rawKey = String(keyInput?.value || '').trim();
          const contextWindow = Math.max(4096, Number.parseInt(String(fd.get('contextWindow') || '128000'), 10) || 128000);
          const headers = authMode === 'custom_headers' ? poolHeadersEditor.getObject() : {};
          const instances = instEditor.getInstances({ includeMask: true });
          if (!instances.length) {
            toast('请至少填写 1 个实例接口地址', 'warn');
            return;
          }
          const avgWeight = instances[0]?.weight || 10;
          if (submitBtn) submitBtn.disabled = true;

          if (isEdit) {
            const payload = {
              id: existingNode.id,
              name: nameVal,
              upstream: upstreamVal,
              protocol,
              auth_mode: authMode,
              endpoint_url: instances[0].url,
              endpoints: instances,
              weight: avgWeight,
              contextWindow,
              headers,
            };
            if (authMode === 'bearer') {
              if (rawKey) payload.api_key = rawKey;
              else if (existingNode.has_api_key) payload.api_key = '******';
            }
            const r = await api(`/admin/model-pool/${encodeURIComponent(existingNode.id)}`, {
              method: 'PUT',
              body: payload,
            });
            if (!r.ok) {
              if (submitBtn) submitBtn.disabled = false;
              toast(r.error || '保存模型配置失败', 'danger');
              return;
            }
            closeModal();
            toast(`已更新模型「${payload.name}」`);
            await loadAll(false);
            return;
          }

          const usedIds = new Set(existingPoolIds);
          const genId = slugifyPoolId(upstreamVal || nameVal, usedIds);
          const cloneFromId = cloneFromNode?.id ? String(cloneFromNode.id) : '';
          const payload = {
            id: genId,
            name: nameVal || upstreamVal,
            upstream: upstreamVal,
            protocol,
            auth_mode: authMode,
            endpoint_url: instances[0].url,
            endpoints: instances,
            weight: avgWeight,
            contextWindow,
            headers,
            ...(cloneFromId ? { clone_from_id: cloneFromId } : {}),
          };
          if (authMode === 'bearer' && rawKey) payload.api_key = rawKey;
          const r = await api('/admin/model-pool', { method: 'POST', body: payload });
          if (!r.ok) {
            if (submitBtn) submitBtn.disabled = false;
            toast(r.error || '接入模型失败', 'danger');
            return;
          }
          closeModal();
          toast(`已接入模型「${payload.name}」`);
          await loadAll(false);
        };
      },
    });
  };

  const openServiceConfigModal = (svc = null) => {
    const isEditBuiltin = Boolean(svc && svc.builtin);
    const isEditCustom = Boolean(svc && !svc.builtin);
    const isVision = svc?.id === 'vision';
    const isDecision = svc?.id === 'decision';
    const titleText = isEditBuiltin
      ? `配置引擎节点 · ${svc.title}`
      : isEditCustom
        ? `编辑 HTTP 服务 · ${svc.title}`
        : '接入 HTTP 服务';
    const curCatId = svc?.category_id || (cachedCategories[0] && cachedCategories[0].category_id) || 'multimodal';
    const rawAuth = String(svc?.auth_mode || (svc?.has_auth_token ? 'bearer' : 'none'));
    const curAuthMode = ['none', 'bearer', 'custom_headers'].includes(rawAuth) ? rawAuth : 'custom_headers';
    const curVisionBinding = cachedBindings.find((b) => b && b.slot_id === 'vision_ocr') || {};
    const curVisionMode = curVisionBinding.target_type === 'model_tier' ? 'model_tier' : 'service';
    const curVisionTier = curVisionBinding.model_tier || 'dsh-fast';

    const initialInstances =
      Array.isArray(svc?.instances) && svc.instances.length
        ? svc.instances
        : Array.isArray(svc?.urls) && svc.urls.length
          ? svc.urls.map((u) => ({ url: u, weight: 10, has_api_key: Boolean(svc?.has_auth_token) }))
          : [{ url: '', weight: 10, api_key: '', has_api_key: false }];

    openModal({
      title: titleText,
      size: 'l',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${
            isEditBuiltin
              ? `<div class="ops-card ops-card--subtle" style="padding:10px 12px;font-size:12.5px;color:var(--q-text-2);">
                   <code>${esc(svc.id)}</code> · ${esc(svc.description || '')}
                 </div>`
              : `
                <div style="display:grid;grid-template-columns:1fr 1fr 160px;gap:12px;">
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span class="q-field__label">服务名称</span>
                    <input class="q-input" id="svc-title-input" placeholder="例如：电子签章验真服务" value="${esc(svc?.title || '')}" />
                  </label>
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span class="q-field__label">服务标识 (id)</span>
                    <input class="q-input" id="svc-id-input" placeholder="例如：seal-verify" value="${esc(svc?.id || '')}" ${isEditCustom ? 'disabled' : ''} style="font-family:var(--q-font-mono);" />
                  </label>
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span class="q-field__label">所属分类</span>
                    <select class="q-input" id="svc-cat-select">
                      ${cachedCategories
                        .map((c) => `<option value="${esc(c.category_id)}" ${c.category_id === curCatId ? 'selected' : ''}>${esc(c.title)}</option>`)
                        .join('')}
                    </select>
                  </label>
                </div>
                <label style="display:flex;flex-direction:column;gap:6px;">
                  <span class="q-field__label">用途说明</span>
                  <input class="q-input" id="svc-desc-input" placeholder="简要说明该 HTTP 服务用途（如需封装为智能体 MCP 工具，保存后可在「能力目录 → 工具连接器」一键导入规范）" value="${esc(svc?.description || '')}" />
                </label>
              `
          }

          ${
            isVision
              ? `
                <div class="ops-card ops-card--subtle" style="padding:12px 14px;display:flex;flex-direction:column;gap:10px;" data-testid="vision-mode-box">
                  <span class="q-field__label">视觉与文档图文解析供给方式 ${helpTip('可直接复用已配置的多模态对话大模型档位看图（免单独部署 OCR 引擎），或切换为独立视觉 OCR 服务实例。')}</span>
                  <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;align-items:center;">
                    <select class="q-input" id="svc-vision-target-type">
                      <option value="model_tier" ${curVisionMode === 'model_tier' ? 'selected' : ''}>复用对话大模型档位看图（推荐）</option>
                      <option value="service" ${curVisionMode === 'service' ? 'selected' : ''}>使用下方独立 OCR 服务实例</option>
                    </select>
                    <select class="q-input" id="svc-vision-tier-sel" ${curVisionMode === 'model_tier' ? '' : 'disabled'}>
                      ${(cachedTiers.length ? cachedTiers : [{ id: 'dsh-fast', label: '极速模型 (dsh-fast)' }])
                        .map((t) => `<option value="${esc(t.id)}" ${t.id === curVisionTier ? 'selected' : ''}>${esc(t.label || t.id)} (${esc(t.id)})</option>`)
                        .join('')}
                    </select>
                  </div>
                </div>
              `
              : ''
          }

          <div class="q-field">
            <span class="q-field__label">
              负载均衡实例列表 ${helpTip(isDecision ? '填写 TypeSafe Jev 服务完整 /v1/systemone 端点地址（如 http://10.x.x.x:8080/v1/systemone），留空则暂停快速决策。' : '支持配置 1 至多台服务地址、权重及每行独立 API Key，网关按权重均衡转发。')}
            </span>
            <div id="svc-instances-editor"></div>
          </div>

          <div style="display:grid;grid-template-columns:180px 1fr 150px;gap:12px;align-items:start;">
            <div class="q-field">
              <span class="q-field__label">默认鉴权</span>
              <select class="q-input" id="svc-auth-mode-sel">
                ${AUTH_MODE_OPTIONS.map(
                  (op) => `<option value="${esc(op.value)}" ${curAuthMode === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
            <div class="q-field" id="svc-token-wrap" ${curAuthMode === 'bearer' ? '' : 'hidden'}>
              <span class="q-field__label">默认 Bearer 令牌</span>
              <input class="q-input" type="password" id="svc-token-input" placeholder="${svc?.has_auth_token ? '已安全托管，留空保持不变' : '填写默认 Bearer 令牌'}" value="" />
            </div>
            <div class="q-field" id="svc-health-wrap" ${isDecision ? 'hidden' : ''}>
              <span class="q-field__label">健康检查路径</span>
              <input class="q-input" id="svc-health-input" value="${esc(svc?.health_path || '/healthz')}" />
            </div>
          </div>

          <div class="q-field" id="svc-headers-wrap" ${curAuthMode === 'custom_headers' ? '' : 'hidden'}>
            <span class="q-field__label">默认自定义请求头 (Headers)</span>
            <div id="svc-headers-editor"></div>
          </div>

          <div id="svc-probe-slot"></div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:4px;flex-wrap:wrap;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-probe-btn">保存前拨测</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-debug-draft-btn">在线调试</button>
              ${
                isEditBuiltin
                  ? `<button type="button" class="q-btn q-btn--ghost q-btn--md" id="svc-reset-env-btn">恢复默认配置</button>`
                  : ''
              }
            </div>
            <div style="display:flex;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-cancel-btn">取消</button>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="svc-save-btn">保存服务配置</button>
            </div>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#svc-cancel-btn').onclick = closeModal;
        const probeSlot = el.querySelector('#svc-probe-slot');
        const authSel = el.querySelector('#svc-auth-mode-sel');
        const tokenWrap = el.querySelector('#svc-token-wrap');
        const hdrWrap = el.querySelector('#svc-headers-wrap');

        const instEditor = mountInstancesTableEditor(el.querySelector('#svc-instances-editor'), initialInstances, {
          urlPlaceholder: isDecision ? 'http://10.x.x.x:8080/v1/systemone' : 'http://10.x.x.x:8090',
          urlLabel: isDecision ? 'Jev /v1/systemone 实例地址' : 'HTTP 服务实例地址',
          minRows: isEditBuiltin ? 0 : 1,
          emptyHint: '未配置地址则该服务置为待配置状态',
        });
        const headersEditor = mountKvEditor(el.querySelector('#svc-headers-editor'), svc?.headers || {}, {
          keyLabel: 'Header 名称',
          valLabel: 'Header 值',
          addLabel: '添加请求头',
          keyPlaceholder: '例如：X-App-Key',
          valPlaceholder: '请求头值',
          emptyText: '暂无自定义请求头',
        });

        const syncSvcAuthUi = () => {
          const mode = authSel?.value || 'none';
          if (tokenWrap) tokenWrap.hidden = mode !== 'bearer';
          if (hdrWrap) hdrWrap.hidden = mode !== 'custom_headers';
        };
        authSel?.addEventListener('change', syncSvcAuthUi);
        syncSvcAuthUi();

        const visionTypeSel = el.querySelector('#svc-vision-target-type');
        const visionTierSel = el.querySelector('#svc-vision-tier-sel');
        if (visionTypeSel && visionTierSel) {
          visionTypeSel.onchange = () => {
            visionTierSel.disabled = visionTypeSel.value !== 'model_tier';
          };
        }

        el.querySelector('#svc-probe-btn').onclick = async (ev) => {
          const instances = instEditor.getInstances({ includeMask: true });
          if (!instances.length) {
            toast('请先填写至少 1 个实例 URL 再拨测', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '拨测中…';
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const mode = authSel?.value || 'none';
          const r = await api('/admin/open-services/probe', {
            method: 'POST',
            body: {
              id: svc?.id || '',
              url: instances[0].url,
              adapter: isDecision ? 'system_one' : svc?.adapter || '',
              health_path: (el.querySelector('#svc-health-input')?.value || '/healthz').trim(),
              auth_mode: mode,
              auth_token: rawTok || (instances[0].api_key ? instances[0].api_key : svc?.has_auth_token ? '******' : ''),
              headers: mode === 'custom_headers' ? headersEditor.getObject() : {},
            },
          });
          btn.disabled = false;
          btn.textContent = '保存前拨测';
          const d = r.data || {};
          if (r.ok && d.ok) {
            probeSlot.innerHTML = `<div class="q-notice"><div>${CHECK_SVG}拨测通过 · HTTP ${esc(d.status_code)} · 耗时 ${esc(d.ms)} ms · ${esc(d.diagnosis_zh || '节点健康')}</div></div>`;
          } else {
            probeSlot.innerHTML = `<div class="q-notice" data-tone="danger"><div>拨测未通过：${esc(d.diagnosis_zh || r.error || '节点不可达')}</div></div>`;
          }
        };

        el.querySelector('#svc-debug-draft-btn')?.addEventListener('click', () => {
          const instances = instEditor.getInstances({ includeMask: false });
          const sid = isEditBuiltin ? svc.id : (el.querySelector('#svc-id-input')?.value || '').trim().toLowerCase();
          const stitle = isEditBuiltin ? svc.title : (el.querySelector('#svc-title-input')?.value || sid || 'HTTP 服务').trim();
          openApiDebuggerDrawer({
            title: `在线调试 · ${stitle}`,
            serviceId: sid,
            service: svc || { id: sid, title: stitle, urls: instances.map((x) => x.url) },
            draftUrl: instances[0]?.url || '',
          });
        });

        el.querySelector('#svc-reset-env-btn')?.addEventListener('click', async () => {
          const r = await api(`/admin/open-services/${encodeURIComponent(svc.id)}`, { method: 'DELETE' });
          if (r.status === 409) {
            closeModal();
            openDependencyBlockedModal(svc.title, r.data?.referenced_by || [], r.error, {
              onJump: buildBlockedJumpHandler(r.data?.referenced_by),
            });
            return;
          }
          if (!r.ok) {
            toast(r.error || '恢复默认失败', 'danger');
            return;
          }
          closeModal();
          toast(`已恢复「${svc.title}」默认配置`);
          await loadAll(false);
        });

        el.querySelector('#svc-save-btn').onclick = async () => {
          const sid = isEditBuiltin ? svc.id : (el.querySelector('#svc-id-input')?.value || '').trim().toLowerCase();
          const instances = instEditor.getInstances({ includeMask: true });
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const mode = authSel?.value || 'none';
          const payload = {
            id: sid,
            instances,
            urls: instances.map((x) => x.url),
            health_path: (el.querySelector('#svc-health-input')?.value || '/healthz').trim(),
            auth_mode: mode,
            headers: mode === 'custom_headers' ? headersEditor.getObject() : {},
            ...(isDecision ? { adapter: 'system_one' } : {}),
          };
          if (!isEditBuiltin) {
            payload.title = (el.querySelector('#svc-title-input')?.value || '').trim();
            payload.description = (el.querySelector('#svc-desc-input')?.value || '').trim();
            payload.category_id = (el.querySelector('#svc-cat-select')?.value || 'multimodal').trim();
          }
          if (mode === 'bearer') {
            if (rawTok) payload.auth_token = rawTok;
            else if (svc?.has_auth_token) payload.auth_token = '******';
          }

          const r = await api('/admin/open-services', { method: 'POST', body: payload });
          if (!r.ok) {
            toast(r.error || '保存服务配置失败', 'danger');
            return;
          }
          if (isVision && visionTypeSel) {
            const vb = visionTypeSel.value === 'service'
              ? { target_type: 'service', service_id: 'vision', path: curVisionBinding.path || '/v1/ocr' }
              : { target_type: 'model_tier', model_tier: visionTierSel?.value || 'dsh-fast' };
            const rb = await api('/admin/open-capability-bindings', {
              method: 'PUT',
              body: { bindings: { vision_ocr: vb } },
            });
            if (!rb.ok) {
              toast(rb.error || '服务已保存，但视觉供给模式更新失败', 'warn');
            }
          }
          closeModal();
          toast('服务配置已生效');
          await loadAll(false);
        };
      },
    });
  };

  const paintResources = () => {
    renderTopbarTools();
    const kw = String(searchKw || '').trim().toLowerCase();
    const matchKw = (fields) => !kw || fields.some((f) => String(f || '').toLowerCase().includes(kw));

    const filteredPool = cachedPool.filter((p) => {
      if (activeLlmBindFilter === 'bound' && (!Array.isArray(p.referenced_by) || !p.referenced_by.length)) return false;
      if (activeLlmBindFilter === 'unbound' && Array.isArray(p.referenced_by) && p.referenced_by.length) return false;
      return matchKw([p.name, p.id, p.upstream, p.endpoint_url, p.base_url, p.protocol]);
    });
    const filteredServices = cachedServices.filter((s) => {
      if (activeCatFilter && s.category_id !== activeCatFilter) return false;
      return matchKw([s.title, s.id, s.category, s.description, ...(s.urls || [])]);
    });
    const mountableServices = filteredServices.filter((s) => s.mode === 'upstream_pool');
    const nativeServices = filteredServices.filter((s) => s.mode !== 'upstream_pool');

    const countLlm = view.querySelector('#res-count-llm');
    const countApi = view.querySelector('#res-count-api');
    if (countLlm) countLlm.textContent = String(cachedPool.length);
    if (countApi) countApi.textContent = String(cachedServices.length);

    view.querySelectorAll('[data-res-type]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-res-type') === activeTypeFilter ? 'true' : 'false');
    });

    const subPillsHost = view.querySelector('#res-sub-pills');
    if (subPillsHost) {
      if (activeTypeFilter === 'llm') {
        subPillsHost.innerHTML = `
          <button type="button" class="ops-filter-pill" aria-pressed="${activeLlmBindFilter === 'all'}" data-llm-bind="all">全部 (${cachedPool.length})</button>
          <button type="button" class="ops-filter-pill" aria-pressed="${activeLlmBindFilter === 'bound'}" data-llm-bind="bound">已编排</button>
          <button type="button" class="ops-filter-pill" aria-pressed="${activeLlmBindFilter === 'unbound'}" data-llm-bind="unbound">未绑定</button>
        `;
        subPillsHost.querySelectorAll('[data-llm-bind]').forEach((b) => {
          b.onclick = () => {
            activeLlmBindFilter = b.getAttribute('data-llm-bind') || 'all';
            paintResources();
          };
        });
      } else if (!cachedCategories.length) {
        subPillsHost.innerHTML = '';
      } else {
        subPillsHost.innerHTML = cachedCategories
          .map(
            (c) =>
              `<button type="button" class="ops-filter-pill" aria-pressed="${activeCatFilter === c.category_id}" data-res-cat="${esc(c.category_id)}">${esc(c.title)}</button>`,
          )
          .join('');
        subPillsHost.querySelectorAll('[data-res-cat]').forEach((b) => {
          b.onclick = () => {
            const cid = b.getAttribute('data-res-cat') || '';
            activeCatFilter = activeCatFilter === cid ? '' : cid;
            paintResources();
          };
        });
      }
    }

    const llmHost = view.querySelector('#res-llm-section');
    const apiHost = view.querySelector('#res-api-section');
    const poolMap = new Map(cachedPool.map((p) => [p.id, p]));

    if (llmHost) {
      llmHost.hidden = activeTypeFilter !== 'llm';
      llmHost.innerHTML = `
        <section class="ops-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:14px;">
          <div class="q-section-head">
            <div style="display:flex;align-items:center;gap:6px;">
              <span class="q-section-title">大模型算力资源 (${filteredPool.length})</span>
              ${helpTip('统一收纳全部大模型与轻量小模型节点（含初始种子与后台新接入模型），均支持在线编辑、多协议与自定义鉴权、单行测速、调试及删除前引用校验。')}
            </div>
          </div>
          <div class="q-table-wrap">
            <table class="q-table q-table--compact" data-testid="ops-model-pool-table">
              <thead>
                <tr>
                  <th>模型展示名称</th>
                  <th>真实模型编码</th>
                  <th>接口地址、多端点与鉴权</th>
                  <th>引用影响</th>
                  <th class="q-col-num" style="width:68px;">权重</th>
                  <th style="width:126px;">连通测速</th>
                  <th class="q-col-actions">操作</th>
                </tr>
              </thead>
              <tbody>
                ${
                  filteredPool.length
                    ? filteredPool
                        .map((p) => {
                          const hdrKeys = Object.keys(p.headers || {});
                          const qryKeys = Object.keys(p.query_params || {});
                          const epText = p.endpoint_url || p.base_url || '';
                          const epCount = Array.isArray(p.endpoints) ? p.endpoints.length : 0;
                          const authBadge = AUTH_MODE_BADGES[p.auth_mode || (p.has_api_key ? 'bearer' : 'none')] || p.auth_mode || 'Bearer';
                          const protoLabel = PROTOCOL_LABELS[p.protocol || 'openai'] || p.protocol || 'OpenAI';
                          const metaParts = [
                            `协议:${protoLabel}`,
                            `鉴权:${authBadge}`,
                            epCount > 1 ? `${epCount}副本` : '',
                            hdrKeys.length ? `${hdrKeys.length}头` : '',
                            qryKeys.length ? `${qryKeys.length}Query` : '',
                          ].filter(Boolean);
                          return `
                            <tr class="q-row">
                              <td class="q-nowrap">
                                <div style="font-weight:600;color:var(--q-text-1);">${esc(p.name)}</div>
                                <div class="q-subtle" style="font-size:11.5px;"><code>${esc(p.id)}</code> · ${p.source === 'env' ? '初始种子' : '已配置'}</div>
                              </td>
                              <td style="min-width:185px;white-space:nowrap;"><code>${esc(p.upstream)}</code></td>
                              <td style="min-width:210px;">
                                <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;" data-node-ep-text="${esc(p.id)}">${esc(epText || '默认网关上游')}</div>
                                <div class="q-subtle" style="font-size:11.5px;">${esc(metaParts.join(' · '))}</div>
                              </td>
                              <td>${renderImpactBadges(p.referenced_by)}</td>
                              <td class="q-col-num"><strong>${esc(p.weight ?? 1)}</strong></td>
                              <td class="q-nowrap">
                                <span class="q-subtle" style="font-size:12px;font-variant-numeric:tabular-nums;" data-node-probe-slot="${esc(p.id)}">点击右侧测速</span>
                              </td>
                              <td class="q-col-actions">
                                <div class="q-actions">
                                  <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-probe-node="${esc(p.id)}">测速</button>
                                  <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-debug-node="${esc(p.id)}">调试</button>
                                  ${
                                    epText
                                      ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-clone-endpoint="${esc(p.id)}">+ 同地址加模型</button>`
                                      : ''
                                  }
                                  <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-edit-pool="${esc(p.id)}">编辑</button>
                                  <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-pool="${esc(p.id)}">删除</button>
                                </div>
                              </td>
                            </tr>
                          `;
                        })
                        .join('')
                    : `<tr><td colspan="7" class="q-subtle" style="text-align:center;padding:22px;">暂无匹配的模型服务节点，可点击右上角「+ 接入大模型」批量添加。</td></tr>`
                }
              </tbody>
            </table>
          </div>
        </section>
      `;

      llmHost.querySelectorAll('[data-probe-node]').forEach((btn) => {
        btn.onclick = async () => {
          const nid = btn.getAttribute('data-probe-node');
          if (!nid) return;
          const rowSlot = llmHost.querySelector(`[data-node-probe-slot="${nid}"]`);
          btn.disabled = true;
          if (rowSlot) {
            rowSlot.textContent = '测速中…';
            rowSlot.style.color = 'var(--q-text-2)';
          }
          const r = await api(`/admin/model-pool/${encodeURIComponent(nid)}/probe`, { method: 'POST', body: {} });
          btn.disabled = false;
          const d = r.data || {};
          if (!rowSlot) return;
          if (r.ok && d.ok) {
            if (d.resolved_base_url) {
              const itemObj = poolMap.get(nid);
              if (itemObj) {
                itemObj.endpoint_url = d.resolved_base_url;
                itemObj.base_url = d.resolved_base_url;
              }
              const epCell = llmHost.querySelector(`[data-node-ep-text="${nid}"]`);
              if (epCell) epCell.textContent = d.resolved_base_url;
            }
            rowSlot.innerHTML = `<span style="color:var(--q-brand-text);font-weight:600;">${CHECK_SVG}${esc(d.ms)} ms</span>`;
          } else {
            const errTxt = String(d.error || r.error || '连接失败');
            rowSlot.innerHTML = `<span style="color:var(--q-danger);font-weight:500;" title="${esc(errTxt)}">${esc(errTxt.slice(0, 26))}</span>`;
          }
        };
      });
      llmHost.querySelectorAll('[data-debug-node]').forEach((btn) => {
        btn.onclick = () => {
          const id = btn.getAttribute('data-debug-node') || '';
          const found = poolMap.get(id);
          openApiDebuggerDrawer({ title: `模型接口调试 · ${(found && found.name) || id}`, modelNodeId: id, node: found, kind: 'model' });
        };
      });
      llmHost.querySelectorAll('[data-clone-endpoint]').forEach((btn) => {
        btn.onclick = () => {
          const found = poolMap.get(btn.getAttribute('data-clone-endpoint'));
          if (found) openPoolNodeModal(null, found);
        };
      });
      llmHost.querySelectorAll('[data-edit-pool]').forEach((btn) => {
        btn.onclick = () => {
          const found = poolMap.get(btn.getAttribute('data-edit-pool'));
          if (found) openPoolNodeModal(found, null);
        };
      });
      llmHost.querySelectorAll('[data-del-pool]').forEach((btn) => {
        btn.onclick = async () => {
          const id = btn.getAttribute('data-del-pool');
          const found = poolMap.get(id);
          if (found && Array.isArray(found.referenced_by) && found.referenced_by.length) {
            openDependencyBlockedModal(found.name || id, found.referenced_by);
            return;
          }
          const ok = await confirmModal({
            title: `删除大模型节点「${found?.name || id}」？`,
            confirmText: '确认删除',
            tone: 'danger',
          });
          if (!ok) return;
          const r = await api(`/admin/model-pool/${encodeURIComponent(id)}`, { method: 'DELETE' });
          if (r.status === 409) {
            openDependencyBlockedModal(found?.name || id, r.data?.referenced_by || [], r.error);
            return;
          }
          if (!r.ok) {
            toast(r.error || '删除失败', 'danger');
            return;
          }
          toast(`已删除模型节点「${found?.name || id}」`);
          await loadAll(false);
        };
      });
    }

    if (apiHost) {
      apiHost.hidden = activeTypeFilter !== 'api';
      const renderSvcRows = (rows) =>
        rows
          .map((s) => {
            const visBind = s.id === 'vision' ? cachedBindings.find((b) => b && b.slot_id === 'vision_ocr') : null;
            const visionUsingTier = Boolean(s.status === 'unconfigured' && visBind && visBind.target_type === 'model_tier');
            const tone = visionUsingTier ? 'ok' : s.status === 'online' ? 'ok' : s.status === 'unconfigured' ? 'idle' : 'danger';
            const stLabel = visionUsingTier
              ? `复用模型 (${visBind.model_tier || 'dsh-fast'})`
              : s.status === 'online'
                ? s.mode === 'native'
                  ? '平台内置就绪'
                  : `在线 (${s.healthy_nodes}/${s.total_nodes})`
                : s.status === 'unconfigured'
                  ? '待配置地址'
                  : `节点离线 (0/${s.total_nodes})`;
            const nodeBadges =
              Array.isArray(s.nodes) && s.nodes.length
                ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${s.nodes
                    .map(
                      (n) =>
                        `<span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-surface-2);color:var(--q-text-2);font-family:var(--q-font-mono);">${esc(n.url)}${n.ok ? ` · ${n.ms}ms` : ` · ${n.diagnosis_zh || '不可达'}`}</span>`,
                    )
                    .join('')}</div>`
                : '';
            const epCount = Array.isArray(s.endpoints) ? s.endpoints.length : 0;
            return `
              <tr class="q-row">
                <td style="width:264px;min-width:252px;">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span style="font-weight:600;color:var(--q-text-1);">${esc(s.title)}</span>
                    ${s.expose_as_plugin ? '<span class="q-tag" data-tone="brand">服务连接器</span>' : ''}
                  </div>
                  <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(s.id)} · ${esc(s.category || '')}${s.adapter ? ` · ${esc(s.adapter)}` : ''}${epCount ? ` · ${epCount} 端点` : ''}</div>
                </td>
                <td class="q-nowrap">
                  <span class="q-status" data-tone="${tone}">
                    <i class="q-status__dot"></i>
                    <span>${esc(stLabel)}</span>
                  </span>
                </td>
                <td>
                  <div class="q-subtle" style="line-height:1.5;">${esc(s.description || '')}</div>
                  ${nodeBadges}
                  <div style="margin-top:6px;">${renderImpactBadges(s.referenced_by)}</div>
                </td>
                <td class="q-nowrap">
                  <div style="display:inline-flex;gap:6px;align-items:center;flex-wrap:nowrap;">
                    <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-url="${esc(s.rest_base_url)}" data-copy-label="${esc(s.title)} HTTP 接口前缀">复制 HTTP 地址</button>
                    ${
                      s.mcp_url
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-url="${esc(s.mcp_url)}" data-copy-label="${esc(s.title)} 连接器地址">复制连接器地址</button>`
                        : ''
                    }
                  </div>
                </td>
                <td class="q-col-actions">
                  <div class="q-actions">
                    ${
                      s.mode === 'upstream_pool'
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-debug-svc="${esc(s.id)}">调试</button>
                           <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-cfg-svc="${esc(s.id)}">配置</button>
                           ${
                             s.id !== 'decision'
                               ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-to-mcp-svc="${esc(s.id)}">转 MCP</button>`
                               : ''
                           }`
                        : `<span class="q-subtle" style="font-size:12px;">内置就绪</span>`
                    }
                    ${
                      !s.builtin
                        ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-svc="${esc(s.id)}" data-del-title="${esc(s.title)}">移除</button>`
                        : ''
                    }
                  </div>
                </td>
              </tr>
            `;
          })
          .join('');

      apiHost.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:18px;">
          <section class="ops-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:14px;">
            <div class="q-section-head">
              <div style="display:flex;align-items:center;gap:6px;">
                <span class="q-section-title">专用算力与业务 API (${mountableServices.length})</span>
                ${helpTip('语音转写、图文 OCR、文生图、快速决策及外部业务 API；内置引擎已默认关联平台标准能力槽，如需替换至自定义 HTTP 服务，可点击右上角「能力槽映射」或行内能力槽标签。')}
              </div>
            </div>
            <div class="q-table-wrap">
              <table class="q-table q-table--compact" data-testid="ops-open-services-table">
                <thead>
                  <tr>
                    <th style="width:264px;min-width:252px;">公共能力服务</th>
                    <th style="width:136px;">运行状态</th>
                    <th style="min-width:220px;">说明、节点与引用影响</th>
                    <th style="width:270px;">统一调用入口</th>
                    <th class="q-col-actions">节点治理</th>
                  </tr>
                </thead>
                <tbody>
                  ${mountableServices.length ? renderSvcRows(mountableServices) : '<tr><td colspan="5" class="q-subtle" style="text-align:center;padding:18px;">暂无匹配的外部 API 服务</td></tr>'}
                </tbody>
              </table>
            </div>
          </section>

          <details class="ops-zero-details">
            <summary>
              <span>平台底座内置开放接口（${nativeServices.length} 项开箱就绪）${helpTip('智能体对话、个人资料库、身份目录与模型路由由平台底座原生提供，详细文档可前往「OpenAPI 手册」查阅。')}</span>
              <span class="q-subtle">展开查看接口前缀 ›</span>
            </summary>
            <div class="q-table-wrap" style="margin-top:12px;">
              <table class="q-table q-table--compact" data-testid="ops-native-services-table">
                <thead>
                  <tr>
                    <th style="width:264px;min-width:252px;">公共能力服务</th>
                    <th style="width:136px;">运行状态</th>
                    <th style="min-width:220px;">能力说明与引用影响</th>
                    <th style="width:270px;">统一调用入口</th>
                    <th class="q-col-actions">节点治理</th>
                  </tr>
                </thead>
                <tbody>
                  ${nativeServices.length ? renderSvcRows(nativeServices) : '<tr><td colspan="5" class="q-subtle" style="text-align:center;padding:18px;">暂无匹配项</td></tr>'}
                </tbody>
              </table>
            </div>
          </details>
        </div>
      `;

      apiHost.querySelectorAll('[data-copy-url]').forEach((btn) => {
        btn.onclick = () => void copyText(btn.getAttribute('data-copy-url') || '', `${btn.getAttribute('data-copy-label') || '地址'}已复制`);
      });
      apiHost.querySelectorAll('[data-debug-svc]').forEach((btn) => {
        btn.onclick = () => {
          const sid = btn.getAttribute('data-debug-svc') || '';
          const found = cachedServices.find((x) => x.id === sid);
          openApiDebuggerDrawer({
            title: sid === 'decision' ? `System-One (Jev) 调试 · ${(found && found.title) || sid}` : `服务接口调试 · ${(found && found.title) || sid}`,
            serviceId: sid,
            service: found || null,
          });
        };
      });
      apiHost.querySelectorAll('[data-to-mcp-svc]').forEach((btn) => {
        btn.onclick = () => {
          const sid = btn.getAttribute('data-to-mcp-svc') || '';
          void switchPanel('catalog', { tab: 'mcp', openApiFromServiceId: sid, pushHistory: true });
        };
      });
      apiHost.querySelectorAll('[data-cfg-svc]').forEach((btn) => {
        btn.onclick = () => {
          const found = cachedServices.find((x) => x.id === btn.getAttribute('data-cfg-svc'));
          if (found) openServiceConfigModal(found);
        };
      });
      apiHost.querySelectorAll('[data-del-svc]').forEach((btn) => {
        btn.onclick = async () => {
          const sid = btn.getAttribute('data-del-svc') || '';
          const stitle = btn.getAttribute('data-del-title') || sid;
          const found = cachedServices.find((x) => x.id === sid);
          if (found && Array.isArray(found.referenced_by) && found.referenced_by.length) {
            openDependencyBlockedModal(stitle, found.referenced_by, '', {
              onJump: buildBlockedJumpHandler(found.referenced_by),
            });
            return;
          }
          const ok = await confirmModal({
            title: `移除外部服务「${stitle}」？`,
            body: `确认移除服务「${stitle}」吗？若已生成服务连接器，将一并清理下架。`,
            confirmText: '确认移除',
            tone: 'danger',
          });
          if (!ok) return;
          const r = await api(`/admin/open-services/${encodeURIComponent(sid)}`, { method: 'DELETE' });
          if (r.status === 409) {
            openDependencyBlockedModal(stitle, r.data?.referenced_by || [], r.error, {
              onJump: buildBlockedJumpHandler(r.data?.referenced_by),
            });
            return;
          }
          if (!r.ok) {
            toast(r.error || '移除失败', 'danger');
            return;
          }
          toast(`已移除服务「${stitle}」`);
          await loadAll(false);
        };
      });
    }

    view.querySelectorAll('[data-open-slot]').forEach((tag) => {
      const trigger = () => openCapabilityBindingsModal(tag.getAttribute('data-open-slot') || '');
      tag.onclick = trigger;
      tag.onkeydown = (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          trigger();
        }
      };
    });
  };

  const loadAll = async (refreshHealth = false) => {
    const svcUrl = refreshHealth ? '/admin/open-services?refresh=1' : '/admin/open-services';
    const [tierRes, svcRes, catRes] = await Promise.all([
      api('/admin/model-tiers', { noCache: true }),
      api(svcUrl, { noCache: true }),
      api('/admin/open-categories', { noCache: true }),
    ]);
    if (!view.isConnected) return;
    cachedPool = Array.isArray(tierRes.data?.pool) ? tierRes.data.pool : [];
    cachedTiers = Array.isArray(tierRes.data?.tiers) ? tierRes.data.tiers : [];
    existingPoolIds = new Set(cachedPool.map((p) => p.id));
    cachedServices = Array.isArray(svcRes.data?.services) ? svcRes.data.services : [];
    cachedBindings = Array.isArray(svcRes.data?.capability_bindings) ? svcRes.data.capability_bindings : [];
    cachedCategories = Array.isArray(catRes.data?.categories) ? catRes.data.categories : [];
    paintResources();
  };

  view.querySelectorAll('[data-res-type]').forEach((btn) => {
    btn.onclick = () => {
      activeTypeFilter = btn.getAttribute('data-res-type') || 'llm';
      activeCatFilter = '';
      syncSubTabHash(activeTypeFilter === 'llm' ? 'resources' : `resources/${activeTypeFilter}`);
      paintResources();
    };
  });
  bindLiveSearchInput(view.querySelector('#res-search-input'), (kw) => {
    searchKw = kw;
    paintResources();
  });

  renderTopbarTools();
  await loadAll(false);
  if (opts.editServiceId) {
    const targetSvc = cachedServices.find((x) => x && x.id === opts.editServiceId);
    if (targetSvc) openServiceConfigModal(targetSvc);
  }
}

export const renderResources = renderExternal;
