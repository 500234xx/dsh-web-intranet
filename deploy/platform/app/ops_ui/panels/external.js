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
import { renderCollabKbSection } from './collab_kb.js';

const MODEL_PROTOCOL_OPTIONS = [
  { value: 'openai', label: 'OpenAI Chat Completions' },
  { value: 'anthropic', label: 'Anthropic Messages' },
  { value: 'deepseek', label: 'DeepSeek' },
  { value: 'dashscope', label: '阿里百炼 / 通义' },
  { value: 'volcengine', label: '火山方舟' },
  { value: 'ollama_chat', label: 'Ollama Chat' },
];

const PROTOCOL_LABELS = {
  openai: 'OpenAI Chat',
  anthropic: 'Anthropic Messages',
  deepseek: 'DeepSeek',
  dashscope: '阿里百炼 / 通义',
  volcengine: '火山方舟',
  ollama_chat: 'Ollama Chat',
};

const THINKING_PROTOCOL_OPTIONS = [
  { value: 'auto', label: '自动适配（推荐）' },
  { value: 'openai_effort', label: 'OpenAI reasoning_effort' },
  { value: 'qwen_chat_template', label: 'Qwen / vLLM (chat_template_kwargs)' },
  { value: 'qwen_enable_thinking', label: '通义 / MindIE (enable_thinking)' },
  { value: 'ark_thinking', label: '火山方舟 / GLM / DeepSeek (thinking.type)' },
  { value: 'none', label: '不注入思考参数（透传模型默认）' },
];

const THINKING_PROTOCOL_LABELS = {
  auto: '自动适配',
  openai_effort: 'reasoning_effort',
  qwen_chat_template: 'chat_template_kwargs',
  qwen_enable_thinking: 'enable_thinking',
  ark_thinking: 'thinking.type',
  none: '透传默认',
};

const AUTH_MODE_OPTIONS = [
  { value: 'none', label: '免鉴权' },
  { value: 'bearer', label: 'Bearer Token' },
  { value: 'custom_headers', label: '自定义请求头' },
  { value: 'query', label: 'Query 参数鉴权' },
];

const AUTH_MODE_BADGES = {
  bearer: 'Bearer',
  custom_headers: '自定义请求头',
  query: 'Query 鉴权',
  none: '免鉴权',
};

const SERVICE_TEMPLATE_LABELS = {
  asr: '语音识别 (ASR)',
  diarize: '说话人分离 (Diarize)',
  tts: '语音合成 (TTS)',
  speech: '语音识别 (ASR)',
  vision: '视觉 OCR',
  image: '文生图',
  image_edit: '图生图',
  embedding: '向量化 (Embedding)',
  rerank: '语义重排 (Rerank)',
  decision: '快速决策 (Decision)',
};

const REMOVABLE_PRESET_IDS = new Set(['speech', 'vision', 'image', 'image_edit', 'embedding', 'rerank', 'decision']);

const CAP_SLOT_BY_SERVICE = {
  vision: 'vision_ocr',
  image: 'image_gen',
  image_edit: 'image_edit',
};

const DEFAULT_IMAGE_PARAMS = {
  width: 1024,
  height: 1024,
  num_inference_steps: 28,
  guidance_scale: 4.0,
};

function isChatProtocolAdapter(val) {
  const v = String(val || '').trim().toLowerCase();
  return v === 'openai_chat' || v === 'openai_chat_vision' || v === 'openai_chat_image' || v === 'openai_vision';
}

function buildAdapterOptions(sid, curAdapter) {
  const cur = String(curAdapter || '').trim().toLowerCase();
  if (sid === 'vision') {
    const restVal = cur === 'rest_ocr' ? 'rest_ocr' : 'rest';
    const chatVal = cur === 'openai_chat' ? 'openai_chat' : 'openai_chat_vision';
    return [
      { value: restVal, label: '标准 REST OCR (/v1/ocr)' },
      { value: chatVal, label: 'OpenAI Chat 图文协议 (如 PaddleOCR-VL)' },
    ];
  }
  if (sid === 'image' || sid === 'image_edit') {
    const stdVal = cur === 'rest' ? 'rest' : 'openai_images';
    const chatVal = cur === 'openai_chat' ? 'openai_chat' : 'openai_chat_image';
    return [
      { value: stdVal, label: sid === 'image_edit' ? 'OpenAI Images Edits (/v1/images/edits)' : 'OpenAI Images (/v1/images/generations)' },
      { value: chatVal, label: 'OpenAI Chat 图像协议 (如 qwen-image)' },
    ];
  }
  return [];
}

function templateChipLabel(tpl) {
  if (!tpl) return '';
  return tpl.short_title || tpl.label || SERVICE_TEMPLATE_LABELS[tpl.id] || tpl.title || tpl.id;
}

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
    .map((r) => `<span class="q-tag" data-tone="brand">${esc(r.label || r.name || r.id || '')}</span>`)
    .join('')}</div>`;
}

function openDependencyBlockedModal(resourceLabel, refs, message = '') {
  const list = Array.isArray(refs) ? refs : [];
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
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="dep-block-jump">前往路由与能力编排解绑</button>
        </div>
      </div>
    `,
    onMount: (el) => {
      el.querySelector('#dep-block-close').onclick = closeModal;
      el.querySelector('#dep-block-jump').onclick = () => {
        closeModal();
        void switchPanel('orchestration', { pushHistory: true });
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
  if (opts.tab && ['llm', 'api', 'collab_kb'].includes(opts.tab)) {
    activeTypeFilter = opts.tab;
  }

  let cachedPool = [];
  let cachedTiers = [];
  let existingPoolIds = new Set();
  let cachedServices = [];
  let cachedCategories = [];
  let cachedBindings = [];
  let cachedPresetTemplates = [];

  const renderTopbarTools = () => {
    if (!toolsEl) return;
    toolsEl.innerHTML = `
      <a class="q-btn q-btn--ghost q-btn--sm" href="api-docs" target="_blank" rel="noopener">OpenAPI 手册</a>
      ${activeTypeFilter === 'api' ? '<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-cats-btn">服务分类管理</button>' : ''}
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-refresh-btn">刷新拨测</button>
      ${
        activeTypeFilter === 'llm'
          ? '<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ext-add-pool-btn">+ 接入大模型</button>'
          : activeTypeFilter === 'api'
            ? '<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ext-add-svc-btn">+ 接入 HTTP 服务</button>'
            : ''
      }
    `;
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
          <button type="button" class="q-seg__item" aria-pressed="${activeTypeFilter === 'collab_kb'}" data-res-type="collab_kb">
            知识底座与协同
          </button>
        </div>
        ${helpTip('在此登记内网大模型实例（直连全量 URL 与独立 Key）、语音/视觉 OCR/System-One (Jev) 等 HTTP 基础引擎，以及「知识底座与协同」中的公司知识服务底座与多令牌共享托管池。')}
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
    <div id="res-collab-kb-section"></div>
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

  const openPoolNodeModal = (existingNode = null, cloneFromNode = null) => {
    const isEdit = Boolean(existingNode);
    const seedNode = existingNode || cloneFromNode || null;
    const initUrl = seedNode?.endpoint_url || seedNode?.base_url || '';
    const isEnvGatewayNode = Boolean(isEdit && (existingNode?.source === 'env' || !initUrl));
    const rawProto = String(seedNode?.protocol || 'openai').trim().toLowerCase() || 'openai';
    const curProtocol = rawProto;
    const protoOptions = MODEL_PROTOCOL_OPTIONS.some((op) => op.value === curProtocol)
      ? MODEL_PROTOCOL_OPTIONS
      : [...MODEL_PROTOCOL_OPTIONS, { value: curProtocol, label: PROTOCOL_LABELS[curProtocol] || curProtocol }];
    const curThinkingProto = String(seedNode?.thinking_protocol || 'auto').trim().toLowerCase() || 'auto';
    const thinkingProtoOptions = THINKING_PROTOCOL_OPTIONS.some((op) => op.value === curThinkingProto)
      ? THINKING_PROTOCOL_OPTIONS
      : [...THINKING_PROTOCOL_OPTIONS, { value: curThinkingProto, label: THINKING_PROTOCOL_LABELS[curThinkingProto] || curThinkingProto }];
    const rawAuth = String(seedNode?.auth_mode || (seedNode?.has_api_key ? 'bearer' : 'none')).trim().toLowerCase() || 'none';
    const curAuthMode = rawAuth;
    const authOptions = AUTH_MODE_OPTIONS.some((op) => op.value === curAuthMode)
      ? AUTH_MODE_OPTIONS
      : [...AUTH_MODE_OPTIONS, { value: curAuthMode, label: AUTH_MODE_BADGES[curAuthMode] || curAuthMode }];
    const initialInstances =
      Array.isArray(seedNode?.endpoints) && seedNode.endpoints.length
        ? seedNode.endpoints
        : initUrl
          ? [{ url: initUrl, weight: seedNode?.weight ?? 10, has_api_key: false }]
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
          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:end;">
            <div class="q-field">
              <label class="q-field__label">展示名称 ${helpTip('平台管理台和日志中展示的中文名称，例如「Qwen3-32B 主节点」。')}</label>
              <input class="q-input" name="name" value="${esc(existingNode?.name || '')}" placeholder="例如：Qwen3-32B 推理集群" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">模型请求编码 (model) ${helpTip('发送给上游推理接口 JSON 体中的真实 model 参数（如 Qwen3-32B、claude-sonnet-4-20250514）。')}</label>
              <input class="q-input" name="upstream" value="${esc(existingNode?.upstream || '')}" placeholder="例如：Qwen3-32B" required style="font-family:var(--q-font-mono);" />
            </div>
          </div>

          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:end;">
            <div class="q-field">
              <label class="q-field__label">协议类型 ${helpTip('OpenAI Chat Completions 兼容 vLLM / SGLang / MindIE / Ollama 等绝大多数推理引擎；Anthropic 原生用于 Claude /messages 接口。')}</label>
              <select class="q-input" name="protocol" id="modal-proto-select">
                ${protoOptions.map(
                  (op) => `<option value="${esc(op.value)}" ${curProtocol === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">思考控制协议 ${helpTip('声明上游推理引擎开关思考链的原生协议参数：自动适配会根据模型族发送并缓存被拒字段；明确知道内网引擎方言时可直接锁定（如 vLLM 选 chat_template_kwargs、MindIE/通义选 enable_thinking、方舟/GLM 选 thinking.type）。')}</label>
              <select class="q-input" name="thinking_protocol" id="modal-thinking-proto">
                ${thinkingProtoOptions.map(
                  (op) => `<option value="${esc(op.value)}" ${curThinkingProto === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:minmax(0,1fr) 180px;gap:12px;align-items:end;">
            <div class="q-field">
              <label class="q-field__label">默认鉴权 ${helpTip('所有实例共享的默认鉴权方式；若各负载实例 Key 不同，可在下方实例表每行单独填写覆盖。')}</label>
              <select class="q-input" name="auth_mode" id="modal-auth-mode">
                ${authOptions.map(
                  (op) => `<option value="${esc(op.value)}" ${curAuthMode === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">上下文窗口 ${helpTip('唯一需要填写的窗口参数：单次最大输出（默认按 12.5% 自动推导，可经 DSH_MODEL_MAX_OUTPUT_RATIO 动态调）、平台网关超限裁剪上限与对话自动压缩阈值（默认 72%）均按此窗口自动适配，无需重复配置 max_tokens。')}</label>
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

          <div class="q-field" id="modal-headers-wrap">
            <span class="q-field__label">自定义请求头 (Headers，选填) ${helpTip('适用于 X-Api-Key、Auth-Token、租户标识等自定义请求头，可与 Bearer 鉴权同时使用；敏感值服务端脱敏保存，编辑时留空不变。')}</span>
            <div id="pool-headers-editor"></div>
          </div>

          <div class="q-field">
            <span class="q-field__label">
              负载均衡实例列表 ${helpTip('直接填写完整推理接口地址（如 http://10.x.x.x:8000/v1/chat/completions 或 http://ip:8000/v1），原样直连绝不强加路径，也不探查 /models；可按行配置权重与独立 Key。')}
            </span>
            <div id="model-instances-editor"></div>
          </div>

          <div id="pool-protocol-profile-slot"></div>
          <div id="pool-draft-probe-slot"></div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:4px;flex-wrap:wrap;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="pool-draft-probe-btn">逐实例连通拨测</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="pool-auto-probe-protocol-btn" data-testid="pool-auto-probe-protocol-btn">自动探测协议</button>
            </div>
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
        const thinkingProtoSelect = form.querySelector('#modal-thinking-proto');
        const authSelect = form.querySelector('#modal-auth-mode');
        const keyWrap = form.querySelector('#modal-api-key-wrap');
        const hdrWrap = form.querySelector('#modal-headers-wrap');
        const keyInput = form.querySelector('input[name="api_key"]');
        const probeSlot = form.querySelector('#pool-draft-probe-slot');
        const profileSlot = form.querySelector('#pool-protocol-profile-slot');
        let currentProtocolProfile =
          existingNode?.protocol_profile && typeof existingNode.protocol_profile === 'object' && Object.keys(existingNode.protocol_profile).length
            ? { ...existingNode.protocol_profile }
            : null;
        let lastProtocolTraces = [];

        const renderProtocolProfileCard = () => {
          if (!profileSlot) return;
          if (!currentProtocolProfile || !Object.keys(currentProtocolProfile).length) {
            profileSlot.innerHTML = '';
            return;
          }
          const prof = currentProtocolProfile;
          const tmap = prof.thinking_map && typeof prof.thinking_map === 'object' ? prof.thinking_map : {};
          const formatPatch = (obj) => {
            if (!obj || typeof obj !== 'object' || !Object.keys(obj).length) return '默认透传';
            return Object.entries(obj)
              .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
              .join(', ');
          };
          const tags = [
            prof.system_fingerprint ? `<span class="q-tag">${esc(prof.system_fingerprint)}</span>` : '',
            prof.reasoning_default_on
              ? '<span class="q-tag" data-tone="brand">默认思考模型</span>'
              : '<span class="q-tag">默认非思考模型</span>',
            prof.reasoning_response_field && prof.reasoning_response_field !== 'none'
              ? `<span class="q-tag">响应字段: ${esc(prof.reasoning_response_field)}</span>`
              : '',
            prof.supports_stream_usage === true
              ? '<span class="q-tag" data-tone="ok">流式用量: 支持</span>'
              : prof.supports_stream_usage === false
                ? '<span class="q-tag" data-tone="warn">流式用量: 不支持</span>'
                : '',
            Number(prof.min_thinking_max_tokens) > 0
              ? `<span class="q-tag">思考保底: ${esc(prof.min_thinking_max_tokens)} tok</span>`
              : '',
            Array.isArray(prof.rejected_efforts) && prof.rejected_efforts.length
              ? `<span class="q-tag" data-tone="warn">已避开枚举: ${esc(prof.rejected_efforts.join('/'))}</span>`
              : '',
          ].filter(Boolean);
          const intentRows = [
            ['off', '极速 / 关思考'],
            ['low', '轻思考'],
            ['medium', '标准思考'],
            ['high', '深度思考'],
          ]
            .filter(([k]) => Object.prototype.hasOwnProperty.call(tmap, k))
            .map(
              ([k, lbl]) => `
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;">
                  <span class="q-subtle">${esc(lbl)}</span>
                  <code>${esc(formatPatch(tmap[k]))}</code>
                </div>
              `,
            )
            .join('');
          const traceHtml = lastProtocolTraces.length
            ? `
              <details style="margin-top:4px;">
                <summary class="q-subtle" style="cursor:pointer;font-size:11.5px;">查看实证探针轨迹（${lastProtocolTraces.length} 组）</summary>
                <div style="margin-top:6px;display:flex;flex-direction:column;gap:4px;">
                  ${lastProtocolTraces
                    .map(
                      (tr) => `
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:11.5px;">
                          <span>${esc(tr.label || tr.step)}</span>
                          <span class="q-subtle">HTTP ${esc(tr.status)} · ${esc(tr.ms)}ms${tr.effective ? ' · 生效' : ''}${tr.reasoning_tokens ? ` · 思考${esc(tr.reasoning_tokens)}tok` : ''}${tr.error ? ` · ${esc(String(tr.error).slice(0, 60))}` : ''}</span>
                        </div>
                      `,
                    )
                    .join('')}
                </div>
              </details>
            `
            : '';
          profileSlot.innerHTML = `
            <div class="ops-card ops-card--subtle" data-testid="pool-protocol-profile-card" style="padding:10px 12px;display:flex;flex-direction:column;gap:8px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                <div style="display:flex;align-items:center;gap:6px;">
                  <span style="font-size:12.5px;font-weight:600;color:var(--q-text-1);">已学习协议画像</span>
                  ${helpTip('由「自动探测协议」实测上游请求与响应行为生成，网关发往该节点时自动按此画像翻译思考开关、规避非法枚举并统一归一 reasoning_content 与 422/500 错体。')}
                </div>
                <button type="button" class="q-btn q-btn--ghost q-btn--xs" id="pool-clear-profile-btn">清除画像</button>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">${tags.join('')}</div>
              ${intentRows ? `<div style="display:flex;flex-direction:column;gap:4px;padding-top:4px;border-top:1px solid var(--q-line);">${intentRows}</div>` : ''}
              ${traceHtml}
            </div>
          `;
          profileSlot.querySelector('#pool-clear-profile-btn')?.addEventListener('click', () => {
            currentProtocolProfile = null;
            lastProtocolTraces = [];
            renderProtocolProfileCard();
            toast('已清除协议画像（保存后生效）');
          });
        };
        renderProtocolProfileCard();

        const poolHeadersEditor = mountKvEditor(form.querySelector('#pool-headers-editor'), seedNode?.headers || {}, {
          keyLabel: 'Header 名称',
          valLabel: 'Header 值',
          addLabel: '添加请求头',
          keyPlaceholder: '如 X-Api-Key',
          valPlaceholder: '请求头值',
          emptyText: '暂无自定义请求头',
        });
        const instEditor = mountInstancesTableEditor(form.querySelector('#model-instances-editor'), initialInstances, {
          urlPlaceholder: isEnvGatewayNode
            ? '留空沿用环境默认上游网关（可选填完整 URL 覆盖）'
            : 'http://10.x.x.x:8000/v1/chat/completions',
          urlLabel: '完整推理接口地址（全量 URL 原样直连）',
          minRows: 1,
        });

        const syncAuthVisibility = () => {
          const mode = authSelect?.value || 'none';
          if (keyWrap) keyWrap.hidden = mode !== 'bearer';
          if (hdrWrap) hdrWrap.hidden = false;
        };
        authSelect?.addEventListener('change', syncAuthVisibility);
        syncAuthVisibility();

        form.querySelector('#pool-draft-probe-btn')?.addEventListener('click', async (ev) => {
          const fd = new FormData(form);
          const testUpstream = String(fd.get('upstream') || '').trim();
          const probeAuthMode = String(authSelect?.value || 'none');
          const instances = instEditor.getInstances({ includeMask: probeAuthMode === 'bearer' });
          if ((!instances.length && !isEnvGatewayNode) || !testUpstream) {
            toast(
              isEnvGatewayNode ? '请先填写模型请求编码' : '请先填写至少 1 个实例接口地址与模型请求编码',
              'warn',
            );
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '逐实例拨测中…';
          const rawKey = String(fd.get('api_key') || '').trim();
          const effectiveProbeKey =
            probeAuthMode === 'bearer' ? rawKey || (seedNode?.has_api_key ? '******' : '') : '';
          const r = await api('/admin/model-pool/probe', {
            method: 'POST',
            body: {
              ...(seedNode?.id ? { model_id: seedNode.id } : {}),
              ...(cloneFromNode?.id && probeAuthMode === 'bearer' ? { clone_from_id: cloneFromNode.id } : {}),
              endpoints: instances,
              endpoint_url: instances[0]?.url || '',
              upstream: testUpstream,
              protocol: protoSelect?.value || 'openai',
              thinking_protocol: thinkingProtoSelect?.value || 'auto',
              protocol_profile: currentProtocolProfile || {},
              auth_mode: probeAuthMode,
              api_key: effectiveProbeKey,
              headers: poolHeadersEditor.getObject(),
              ...(seedNode?.query_params && Object.keys(seedNode.query_params).length
                ? { query_params: seedNode.query_params }
                : {}),
            },
          });
          btn.disabled = false;
          btn.textContent = '逐实例连通拨测';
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

        form.querySelector('#pool-auto-probe-protocol-btn')?.addEventListener('click', async (ev) => {
          const fd = new FormData(form);
          const testUpstream = String(fd.get('upstream') || '').trim();
          const probeAuthMode = String(authSelect?.value || 'none');
          const instances = instEditor.getInstances({ includeMask: probeAuthMode === 'bearer' });
          if ((!instances.length && !isEnvGatewayNode) || !testUpstream) {
            toast(
              isEnvGatewayNode ? '请先填写模型请求编码' : '请先填写至少 1 个实例接口地址与模型请求编码',
              'warn',
            );
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '协议探测中…';
          const rawKey = String(fd.get('api_key') || '').trim();
          const effectiveProbeKey =
            probeAuthMode === 'bearer' ? rawKey || (seedNode?.has_api_key ? '******' : '') : '';
          const r = await api('/admin/model-pool/probe-protocol', {
            method: 'POST',
            body: {
              ...(seedNode?.id ? { model_id: seedNode.id } : {}),
              ...(cloneFromNode?.id && probeAuthMode === 'bearer' ? { clone_from_id: cloneFromNode.id } : {}),
              endpoints: instances,
              endpoint_url: instances[0]?.url || '',
              upstream: testUpstream,
              protocol: protoSelect?.value || 'openai',
              auth_mode: probeAuthMode,
              api_key: effectiveProbeKey,
              headers: poolHeadersEditor.getObject(),
              ...(seedNode?.query_params && Object.keys(seedNode.query_params).length
                ? { query_params: seedNode.query_params }
                : {}),
              save: false,
            },
          });
          btn.disabled = false;
          btn.textContent = '自动探测协议';
          const d = r.data || {};
          if (!r.ok || !d.ok || !d.protocol_profile) {
            toast(d.error || r.error || '协议自动探测失败', 'danger');
            if (probeSlot) {
              probeSlot.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(d.error || r.error || '协议自动探测失败')}</div></div>`;
            }
            return;
          }
          currentProtocolProfile = d.protocol_profile;
          lastProtocolTraces = Array.isArray(d.traces) ? d.traces : [];
          if (thinkingProtoSelect && thinkingProtoSelect.value !== 'auto') {
            thinkingProtoSelect.value = 'auto';
          }
          if (probeSlot) probeSlot.innerHTML = '';
          renderProtocolProfileCard();
          toast(`协议探测完成（${d.ms || 0} ms），点击保存即可生效`);
        });

        el.querySelector('#pool-cancel').onclick = closeModal;
        form.onsubmit = async (ev) => {
          ev.preventDefault();
          const submitBtn = form.querySelector('#pool-submit-btn');
          const fd = new FormData(form);
          const nameVal = String(fd.get('name') || '').trim();
          const upstreamVal = String(fd.get('upstream') || '').trim();
          const protocol = String(protoSelect?.value || 'openai');
          const thinkingProtocol = String(thinkingProtoSelect?.value || 'auto');
          const authMode = String(authSelect?.value || 'none');
          const rawKey = String(keyInput?.value || '').trim();
          const contextWindow = Math.max(4096, Number.parseInt(String(fd.get('contextWindow') || '128000'), 10) || 128000);
          const headers = poolHeadersEditor.getObject();
          const instances = instEditor.getInstances({ includeMask: authMode === 'bearer' });
          if (!instances.length && !isEnvGatewayNode) {
            toast('请至少填写 1 个实例接口地址', 'warn');
            return;
          }
          const avgWeight = instances[0]?.weight || existingNode?.weight || 10;
          if (submitBtn) submitBtn.disabled = true;

          if (isEdit) {
            const payload = {
              id: existingNode.id,
              name: nameVal,
              upstream: upstreamVal,
              protocol,
              thinking_protocol: thinkingProtocol,
              protocol_profile: currentProtocolProfile || {},
              auth_mode: authMode,
              endpoint_url: instances[0]?.url || '',
              endpoints: instances,
              weight: avgWeight,
              contextWindow,
              headers,
              ...(existingNode.query_params && Object.keys(existingNode.query_params).length
                ? { query_params: existingNode.query_params }
                : {}),
              ...(existingNode.default_body && Object.keys(existingNode.default_body).length
                ? { default_body: existingNode.default_body }
                : {}),
            };
            if (authMode === 'bearer') {
              if (rawKey) payload.api_key = rawKey;
              else if (existingNode.has_api_key) payload.api_key = '******';
            } else {
              payload.api_key = '';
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
            thinking_protocol: thinkingProtocol,
            protocol_profile: currentProtocolProfile || {},
            auth_mode: authMode,
            endpoint_url: instances[0].url,
            endpoints: instances,
            weight: avgWeight,
            contextWindow,
            headers,
            ...(cloneFromNode?.query_params && Object.keys(cloneFromNode.query_params).length
              ? { query_params: cloneFromNode.query_params }
              : {}),
            ...(cloneFromId && authMode === 'bearer' ? { clone_from_id: cloneFromId } : {}),
          };
          if (authMode === 'bearer' && rawKey) payload.api_key = rawKey;
          else if (authMode !== 'bearer') payload.api_key = '';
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
    const isCreate = !svc;
    const isEditBuiltin = Boolean(svc && svc.builtin);
    const isSvcRemovable = svc
      ? svc.removable !== undefined
        ? Boolean(svc.removable)
        : !svc.builtin
      : false;
    const initSid = String(svc?.id || '').trim().toLowerCase();
    const titleText = svc
      ? isEditBuiltin
        ? `配置引擎节点 · ${svc.title}`
        : `编辑 HTTP 服务 · ${svc.title}`
      : '接入 HTTP 服务';

    const installedSvcIds = new Set(cachedServices.map((x) => x && x.id).filter(Boolean));
    const availTemplates = isCreate
      ? cachedPresetTemplates.filter((t) => t && t.id && !t.installed && !installedSvcIds.has(t.id))
      : [];
    const templateById = new Map(availTemplates.map((t) => [String(t.id).toLowerCase(), t]));

    const curCatId = svc?.category_id || (cachedCategories[0] && cachedCategories[0].category_id) || 'multimodal';
    const catOptions = cachedCategories.some((c) => c.category_id === curCatId)
      ? cachedCategories
      : [...cachedCategories, { category_id: curCatId, title: svc?.category || curCatId }];
    const rawAuth = String(svc?.auth_mode || (svc?.has_auth_token ? 'bearer' : 'none')).trim().toLowerCase() || 'none';
    const curAuthMode = rawAuth;
    const svcAuthOptions = AUTH_MODE_OPTIONS.some((op) => op.value === curAuthMode)
      ? AUTH_MODE_OPTIONS
      : [...AUTH_MODE_OPTIONS, { value: curAuthMode, label: AUTH_MODE_BADGES[curAuthMode] || curAuthMode }];

    const getSlotBinding = (sid) => {
      const slotKey = CAP_SLOT_BY_SERVICE[sid];
      return (slotKey ? cachedBindings.find((b) => b && b.slot_id === slotKey) : null) || {};
    };

    const pickDefaultReuseTarget = (sid) => {
      const b = getSlotBinding(sid);
      if (b.target_type === 'model_node' && b.model_node_id) {
        return `model_node:${b.model_node_id}`;
      }
      if (b.target_type === 'model_tier' && b.model_tier) {
        return `model_tier:${b.model_tier}`;
      }
      if (cachedPool.length) {
        const hintRe =
          sid === 'image' || sid === 'image_edit'
            ? /image|flux|sdxl|kolors|cogview|wanx|edit/i
            : /ocr|vl\b|vision/i;
        const matched = cachedPool.find((n) => hintRe.test(`${n.id || ''} ${n.name || ''} ${n.upstream || ''}`));
        if (matched) return `model_node:${matched.id}`;
        return `model_node:${cachedPool[0].id}`;
      }
      const firstTier = (cachedTiers[0] && cachedTiers[0].id) || 'dsh-fast';
      return `model_tier:${firstTier}`;
    };

    const buildReuseTargetOptionsHtml = (selectedValue) => {
      const sel = String(selectedValue || '');
      const hasSelInPool =
        sel.startsWith('model_node:') && cachedPool.some((n) => `model_node:${n.id}` === sel);
      const poolOpts = [];
      if (sel.startsWith('model_node:') && !hasSelInPool) {
        const missingId = sel.slice('model_node:'.length);
        poolOpts.push(`<option value="${esc(sel)}" selected>${esc(missingId)}（已绑定节点）</option>`);
      }
      cachedPool.forEach((node) => {
        const val = `model_node:${node.id}`;
        const modelCode = node.upstream || node.model || node.id;
        const label = `${node.name || node.id} (${modelCode})`;
        poolOpts.push(`<option value="${esc(val)}" ${sel === val ? 'selected' : ''}>${esc(label)}</option>`);
      });

      const tiers = cachedTiers.length ? cachedTiers : [{ id: 'dsh-fast', name: '极速模式' }];
      const hasSelInTiers =
        sel.startsWith('model_tier:') && tiers.some((t) => `model_tier:${t.id}` === sel);
      const tierOpts = [];
      if (sel.startsWith('model_tier:') && !hasSelInTiers) {
        const missingTid = sel.slice('model_tier:'.length);
        tierOpts.push(`<option value="${esc(sel)}" selected>${esc(missingTid)} (${esc(missingTid)})</option>`);
      }
      tiers.forEach((t) => {
        const val = `model_tier:${t.id}`;
        const label = `${t.name || t.short_name || t.label || t.id} (${t.id})`;
        tierOpts.push(`<option value="${esc(val)}" ${sel === val ? 'selected' : ''}>${esc(label)}</option>`);
      });

      const poolGroupLabel = poolOpts.length
        ? '模型接口池节点（推荐：PaddleOCR-VL / qwen-image 等专用模型）'
        : '模型接口池节点（请先在「大模型服务」接入）';
      return `
        <optgroup label="${esc(poolGroupLabel)}">${poolOpts.join('')}</optgroup>
        <optgroup label="逻辑对话档位">${tierOpts.join('')}</optgroup>
      `;
    };

    const initVisionBinding = getSlotBinding('vision');
    const initImageBinding = getSlotBinding(initSid === 'image_edit' ? 'image_edit' : 'image');
    const initSlotBinding = getSlotBinding(initSid);
    const isReusableCapSid = (s) => s === 'vision' || s === 'image' || s === 'image_edit';
    const initSupplyMode =
      isReusableCapSid(initSid) &&
      (initSlotBinding.target_type === 'model_node' || initSlotBinding.target_type === 'model_tier')
        ? 'reuse_model'
        : 'service';
    const initReuseTarget = pickDefaultReuseTarget(initSid || 'vision');
    const initImgBody =
      (initSupplyMode === 'reuse_model'
        ? initImageBinding.default_body
        : (svc?.id === 'image' || svc?.id === 'image_edit') &&
            svc?.default_body &&
            Object.keys(svc.default_body).length
          ? svc.default_body
          : initImageBinding.default_body) || {};
    const initImgWidth = initImgBody.width ?? DEFAULT_IMAGE_PARAMS.width;
    const initImgHeight = initImgBody.height ?? DEFAULT_IMAGE_PARAMS.height;
    const initImgSteps = initImgBody.num_inference_steps ?? DEFAULT_IMAGE_PARAMS.num_inference_steps;
    const initImgGuidance = initImgBody.guidance_scale ?? DEFAULT_IMAGE_PARAMS.guidance_scale;
    const initVisionPrompt = initVisionBinding.customized ? initVisionBinding.prompt || '' : '';

    const initialInstances =
      Array.isArray(svc?.instances) && svc.instances.length
        ? svc.instances
        : Array.isArray(svc?.urls) && svc.urls.length
          ? svc.urls.map((u) => ({ url: u, weight: 10, has_api_key: false }))
          : [{ url: '', weight: 10, api_key: '', has_api_key: false }];

    openModal({
      title: titleText,
      size: 'l',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${
            availTemplates.length
              ? `
                <div class="ops-card ops-card--subtle" style="padding:10px 12px;display:flex;flex-direction:column;gap:8px;" data-testid="svc-preset-templates-bar">
                  <span class="q-field__label">快捷能力模板 ${helpTip('点击已移除的内置能力一键预填标识与协议，也可直接留空自定义服务。')}</span>
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    ${availTemplates
                      .map(
                        (t) =>
                          `<button type="button" class="ops-filter-pill" aria-pressed="false" data-svc-template="${esc(t.id)}">${esc(templateChipLabel(t))}</button>`,
                      )
                      .join('')}
                  </div>
                </div>
              `
              : ''
          }

          <div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 160px;gap:12px;align-items:end;">
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span class="q-field__label">服务名称</span>
              <input class="q-input" id="svc-title-input" placeholder="例如：电子签章验真服务" value="${esc(svc?.title || '')}" />
            </label>
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span class="q-field__label">服务标识 (id)</span>
              <input class="q-input" id="svc-id-input" placeholder="例如：seal-verify" value="${esc(svc?.id || '')}" ${isCreate ? '' : 'disabled'} style="font-family:var(--q-font-mono);" />
            </label>
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span class="q-field__label">所属分类</span>
              <select class="q-input" id="svc-cat-select">
                ${catOptions
                  .map((c) => `<option value="${esc(c.category_id)}" ${c.category_id === curCatId ? 'selected' : ''}>${esc(c.title)}</option>`)
                  .join('')}
              </select>
            </label>
          </div>
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span class="q-field__label">简要说明</span>
            <input class="q-input" id="svc-desc-input" placeholder="简要说明该服务用途" value="${esc(svc?.description || '')}" />
          </label>

          <div class="ops-card ops-card--subtle" style="padding:12px 14px;display:flex;flex-direction:column;gap:10px;" id="svc-cap-mode-box" data-testid="vision-mode-box" ${initSid === 'vision' || initSid === 'image' ? '' : 'hidden'}>
            <div style="display:flex;align-items:center;gap:6px;">
              <span class="q-field__label" id="svc-cap-mode-title">
                ${initSid === 'image' ? '文生图/图生图供给方式' : '视觉 OCR 供给方式'}
                ${helpTip('推荐直接复用模型接口池节点（如 PaddleOCR-VL、qwen-image）或逻辑档位，免重复配置地址与请求头；也可切为独立 HTTP 服务池。')}
              </span>
            </div>
            <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;align-items:end;">
              <div class="q-field">
                <span class="q-field__label">供给模式</span>
                <select class="q-input" id="svc-supply-mode-sel">
                  <option value="reuse_model" ${initSupplyMode === 'reuse_model' ? 'selected' : ''}>复用模型池节点 / 逻辑档位（推荐）</option>
                  <option value="service" ${initSupplyMode === 'service' ? 'selected' : ''}>独立 HTTP 服务池</option>
                </select>
              </div>
              <div class="q-field" id="svc-reuse-target-wrap" ${initSupplyMode === 'reuse_model' ? '' : 'hidden'}>
                <span class="q-field__label">目标模型节点或档位</span>
                <select class="q-input" id="svc-reuse-target-sel">
                  ${buildReuseTargetOptionsHtml(initReuseTarget)}
                </select>
              </div>
              <div class="q-field" id="svc-adapter-wrap" ${initSupplyMode === 'service' ? '' : 'hidden'}>
                <span class="q-field__label">上游协议适配器</span>
                <select class="q-input" id="svc-adapter-sel"></select>
              </div>
            </div>

            <div class="q-field" id="svc-upstream-model-wrap" hidden>
              <span class="q-field__label">上游模型标识 (model，选填) ${helpTip('使用 OpenAI Chat 协议时传递给上游的 model 参数（如 PaddleOCR-VL、qwen-image）。')}</span>
              <input class="q-input" id="svc-upstream-model-input" value="${esc(svc?.upstream_model || '')}" placeholder="例如：PaddleOCR-VL" style="font-family:var(--q-font-mono);" />
            </div>

            <div class="q-field" id="svc-vision-prompt-wrap" hidden>
              <span class="q-field__label">默认 OCR 识别提示词（选填） ${helpTip('留空使用平台内置精确识别提示词；可按票据或公文版式自定义。')}</span>
              <input class="q-input" id="svc-vision-prompt-input" value="${esc(initVisionPrompt)}" placeholder="留空使用默认精确识别提示词" />
            </div>

            <div class="q-field" id="svc-image-params-wrap" hidden>
              <span class="q-field__label">默认生图参数 ${helpTip('调用 qwen-image 等生图/图生图模型时自动注入的默认参数（调用方传参可覆盖）。')}</span>
              <div style="display:grid;grid-template-columns:repeat(4, minmax(0, 1fr));gap:10px;">
                <label style="display:flex;flex-direction:column;gap:4px;">
                  <span class="q-subtle" style="font-size:12px;">宽度 (width)</span>
                  <input class="q-input q-input--sm" type="number" min="64" max="4096" step="64" id="svc-img-width" value="${esc(initImgWidth)}" />
                </label>
                <label style="display:flex;flex-direction:column;gap:4px;">
                  <span class="q-subtle" style="font-size:12px;">高度 (height)</span>
                  <input class="q-input q-input--sm" type="number" min="64" max="4096" step="64" id="svc-img-height" value="${esc(initImgHeight)}" />
                </label>
                <label style="display:flex;flex-direction:column;gap:4px;">
                  <span class="q-subtle" style="font-size:12px;">步数 (steps)</span>
                  <input class="q-input q-input--sm" type="number" min="1" max="150" step="1" id="svc-img-steps" value="${esc(initImgSteps)}" />
                </label>
                <label style="display:flex;flex-direction:column;gap:4px;">
                  <span class="q-subtle" style="font-size:12px;">引导系数 (guidance)</span>
                  <input class="q-input q-input--sm" type="number" min="0.5" max="30" step="0.5" id="svc-img-guidance" value="${esc(initImgGuidance)}" />
                </label>
              </div>
            </div>
          </div>

          <div id="svc-http-pool-section" style="display:flex;flex-direction:column;gap:14px;" ${(initSid === 'vision' || initSid === 'image') && initSupplyMode === 'reuse_model' ? 'hidden' : ''}>
            <div class="q-field">
              <span class="q-field__label">
                负载均衡实例列表 ${helpTip(initSid === 'decision' ? '填写 TypeSafe Jev 完整 /v1/systemone 地址，留空则暂停快速决策。' : '支持多台服务地址、权重及每行独立 API Key，网关按权重均衡转发。')}
              </span>
              <div id="svc-instances-editor"></div>
            </div>

            <div style="display:grid;grid-template-columns:180px 1fr 150px;gap:12px;align-items:start;">
              <div class="q-field">
                <span class="q-field__label">默认鉴权</span>
                <select class="q-input" id="svc-auth-mode-sel">
                  ${svcAuthOptions.map(
                    (op) => `<option value="${esc(op.value)}" ${curAuthMode === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                  ).join('')}
                </select>
              </div>
              <div class="q-field" id="svc-token-wrap" ${curAuthMode === 'bearer' ? '' : 'hidden'}>
                <span class="q-field__label">默认 Bearer 令牌</span>
                <input class="q-input" type="password" id="svc-token-input" placeholder="${svc?.has_auth_token ? '已安全托管，留空保持不变' : '填写默认 Bearer 令牌'}" value="" />
              </div>
              <div class="q-field" id="svc-health-wrap" ${initSid === 'decision' ? 'hidden' : ''}>
                <span class="q-field__label">健康检查路径</span>
                <input class="q-input" id="svc-health-input" value="${esc(svc?.health_path || '/healthz')}" />
              </div>
            </div>

            <div class="q-field" id="svc-headers-wrap">
              <span class="q-field__label">自定义请求头 (Headers，选填) ${helpTip('可与 Bearer 鉴权同时使用；敏感值服务端脱敏保存，编辑时留空不变。')}</span>
              <div id="svc-headers-editor"></div>
            </div>
          </div>

          <div id="svc-probe-slot"></div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:4px;flex-wrap:wrap;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-probe-btn">保存前拨测</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-debug-draft-btn">在线调试</button>
              ${
                isEditBuiltin && !isSvcRemovable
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
        const idInput = el.querySelector('#svc-id-input');
        const titleInput = el.querySelector('#svc-title-input');
        const descInput = el.querySelector('#svc-desc-input');
        const catSelect = el.querySelector('#svc-cat-select');
        const healthInput = el.querySelector('#svc-health-input');
        const healthWrap = el.querySelector('#svc-health-wrap');
        const authSel = el.querySelector('#svc-auth-mode-sel');
        const tokenWrap = el.querySelector('#svc-token-wrap');
        const hdrWrap = el.querySelector('#svc-headers-wrap');
        const capModeBox = el.querySelector('#svc-cap-mode-box');
        const capModeTitle = el.querySelector('#svc-cap-mode-title');
        const supplyModeSel = el.querySelector('#svc-supply-mode-sel');
        const reuseTargetWrap = el.querySelector('#svc-reuse-target-wrap');
        const reuseTargetSel = el.querySelector('#svc-reuse-target-sel');
        const adapterWrap = el.querySelector('#svc-adapter-wrap');
        const adapterSel = el.querySelector('#svc-adapter-sel');
        const upstreamModelWrap = el.querySelector('#svc-upstream-model-wrap');
        const upstreamModelInput = el.querySelector('#svc-upstream-model-input');
        const visionPromptWrap = el.querySelector('#svc-vision-prompt-wrap');
        const imageParamsWrap = el.querySelector('#svc-image-params-wrap');
        const httpPoolSection = el.querySelector('#svc-http-pool-section');
        const probeBtn = el.querySelector('#svc-probe-btn');

        let activeTemplateAdapter = String(svc?.adapter || '').trim().toLowerCase();
        let lastAdapterKind = '';

        const getEffectiveSid = () =>
          isCreate ? String(idInput?.value || '').trim().toLowerCase() : initSid;

        const instEditor = mountInstancesTableEditor(el.querySelector('#svc-instances-editor'), initialInstances, {
          urlPlaceholder: initSid === 'decision' ? 'http://10.x.x.x:8080/v1/systemone' : 'http://10.x.x.x:8020/v1/audio/transcriptions',
          urlLabel: initSid === 'decision' ? 'Jev /v1/systemone 完整接口地址' : '完整 HTTP 接口地址（原样直发，不做路径拼接）',
          minRows: 0,
          emptyHint: '支持直接填全量完整接口 URL（如 http://ip:port/api/xxx），网关原样转发不拼接子路径',
        });
        const headersEditor = mountKvEditor(el.querySelector('#svc-headers-editor'), svc?.headers || {}, {
          keyLabel: 'Header 名称',
          valLabel: 'Header 值',
          addLabel: '添加请求头',
          keyPlaceholder: '例如：TSAK-Authorization',
          valPlaceholder: '请求头值',
          emptyText: '暂无自定义请求头',
        });

        const readImageDefaultBody = () => {
          const out = {};
          const w = Number.parseInt(el.querySelector('#svc-img-width')?.value || '', 10);
          const h = Number.parseInt(el.querySelector('#svc-img-height')?.value || '', 10);
          const steps = Number.parseInt(el.querySelector('#svc-img-steps')?.value || '', 10);
          const guidance = Number.parseFloat(el.querySelector('#svc-img-guidance')?.value || '');
          if (Number.isFinite(w) && w > 0) out.width = w;
          if (Number.isFinite(h) && h > 0) out.height = h;
          if (Number.isFinite(steps) && steps > 0) out.num_inference_steps = steps;
          if (Number.isFinite(guidance) && guidance > 0) out.guidance_scale = guidance;
          return out;
        };

        const populateAdapterSelect = (sid, preferredAdapter = '') => {
          if (!adapterSel) return;
          const opts = buildAdapterOptions(sid, preferredAdapter);
          if (!opts.length) {
            adapterSel.innerHTML = '';
            lastAdapterKind = '';
            return;
          }
          const wantChat = isChatProtocolAdapter(preferredAdapter);
          const selectedVal = wantChat ? opts[1].value : opts[0].value;
          adapterSel.innerHTML = opts
            .map((op) => `<option value="${esc(op.value)}" ${op.value === selectedVal ? 'selected' : ''}>${esc(op.label)}</option>`)
            .join('');
          lastAdapterKind = sid;
        };

        const syncSvcAuthUi = () => {
          const mode = authSel?.value || 'none';
          if (tokenWrap) tokenWrap.hidden = mode !== 'bearer';
          if (hdrWrap) hdrWrap.hidden = false;
        };

        const syncCapabilityModeUi = ({ resetReuseSelection = false } = {}) => {
          const sid = getEffectiveSid();
          const hasCapReuse = sid === 'vision' || sid === 'image' || sid === 'image_edit';
          if (capModeBox) capModeBox.hidden = !hasCapReuse;
          if (healthWrap) healthWrap.hidden = sid === 'decision';

          if (!hasCapReuse) {
            if (httpPoolSection) httpPoolSection.hidden = false;
            if (probeBtn) probeBtn.hidden = false;
            if (visionPromptWrap) visionPromptWrap.hidden = true;
            if (imageParamsWrap) imageParamsWrap.hidden = true;
            if (upstreamModelWrap) upstreamModelWrap.hidden = true;
            return;
          }

          if (capModeTitle) {
            capModeTitle.innerHTML = `${
              sid === 'image_edit' ? '图生图供给方式' : sid === 'image' ? '文生图供给方式' : '视觉 OCR 供给方式'
            } ${helpTip('推荐直接复用模型接口池节点（如 PaddleOCR-VL、qwen-image）或逻辑档位，免重复配置地址与请求头；也可切为独立 HTTP 服务池。')}`;
          }
          if (lastAdapterKind !== sid) {
            populateAdapterSelect(sid, activeTemplateAdapter || svc?.adapter || '');
          }
          if (resetReuseSelection && reuseTargetSel) {
            reuseTargetSel.innerHTML = buildReuseTargetOptionsHtml(pickDefaultReuseTarget(sid));
          }

          const isReuse = supplyModeSel?.value === 'reuse_model';
          const curAdapter = String(adapterSel?.value || '').trim().toLowerCase();
          const isChatAdp = !isReuse && isChatProtocolAdapter(curAdapter);
          const isImageKind = sid === 'image' || sid === 'image_edit';

          if (reuseTargetWrap) reuseTargetWrap.hidden = !isReuse;
          if (adapterWrap) adapterWrap.hidden = isReuse;
          if (httpPoolSection) httpPoolSection.hidden = isReuse;
          if (probeBtn) probeBtn.hidden = isReuse;
          if (upstreamModelWrap) upstreamModelWrap.hidden = !isChatAdp;
          if (upstreamModelInput) {
            upstreamModelInput.placeholder = isImageKind ? '例如：qwen-image' : '例如：PaddleOCR-VL';
          }
          if (visionPromptWrap) visionPromptWrap.hidden = !(sid === 'vision' && (isReuse || isChatAdp));
          if (imageParamsWrap) imageParamsWrap.hidden = !(isImageKind && (isReuse || isChatAdp));
        };

        authSel?.addEventListener('change', syncSvcAuthUi);
        supplyModeSel?.addEventListener('change', () => syncCapabilityModeUi());
        adapterSel?.addEventListener('change', () => syncCapabilityModeUi());

        if (isCreate && idInput) {
          idInput.addEventListener('input', () => {
            const curId = getEffectiveSid();
            el.querySelectorAll('[data-svc-template]').forEach((chip) => {
              chip.setAttribute('aria-pressed', chip.getAttribute('data-svc-template') === curId ? 'true' : 'false');
            });
            syncCapabilityModeUi({ resetReuseSelection: curId === 'vision' || curId === 'image' || curId === 'image_edit' });
          });
        }

        let selectedTemplateSlotId = '';
        el.querySelectorAll('[data-svc-template]').forEach((chip) => {
          chip.onclick = () => {
            const tid = String(chip.getAttribute('data-svc-template') || '').trim().toLowerCase();
            const tpl = templateById.get(tid);
            if (!tpl) return;
            const wasActive = chip.getAttribute('aria-pressed') === 'true';
            el.querySelectorAll('[data-svc-template]').forEach((b) => b.setAttribute('aria-pressed', 'false'));
            if (wasActive) {
              if (idInput) idInput.value = '';
              if (titleInput) titleInput.value = '';
              if (descInput) descInput.value = '';
              activeTemplateAdapter = '';
              selectedTemplateSlotId = '';
              syncCapabilityModeUi();
              return;
            }
            chip.setAttribute('aria-pressed', 'true');
            selectedTemplateSlotId = String(tpl.slot_id || '').trim();
            if (idInput) idInput.value = tpl.id;
            if (titleInput) titleInput.value = tpl.title || templateChipLabel(tpl);
            if (descInput) descInput.value = tpl.description || '';
            if (catSelect && tpl.category_id) {
              const hasOpt = Array.from(catSelect.options).some((o) => o.value === tpl.category_id);
              if (hasOpt) catSelect.value = tpl.category_id;
            }
            if (healthInput) healthInput.value = tpl.health_path || '/healthz';
            activeTemplateAdapter = String(tpl.adapter || tpl.default_adapter || (tid === 'decision' ? 'system_one' : '')).trim().toLowerCase();
            if ((tid === 'vision' || tid === 'image' || tid === 'image_edit') && supplyModeSel) {
              const existingBind = getSlotBinding(tid);
              const preferReuse =
                existingBind.target_type === 'model_node' ||
                existingBind.target_type === 'model_tier' ||
                cachedPool.length > 0;
              supplyModeSel.value = preferReuse ? 'reuse_model' : 'service';
            }
            lastAdapterKind = '';
            syncCapabilityModeUi({ resetReuseSelection: true });
          };
        });

        syncSvcAuthUi();
        syncCapabilityModeUi();

        el.querySelector('#svc-probe-btn').onclick = async (ev) => {
          const sid = getEffectiveSid();
          const mode = String(authSel?.value || 'none');
          const instances = instEditor.getInstances({ includeMask: mode === 'bearer' });
          if (!instances.length) {
            toast('请先填写至少 1 个实例 URL 再拨测', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '拨测中…';
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const effectiveProbeTok =
            mode === 'bearer'
              ? rawTok || (instances[0].api_key ? instances[0].api_key : svc?.has_auth_token ? '******' : '')
              : '';
          const probeAdapter =
            sid === 'vision' || sid === 'image' || sid === 'image_edit'
              ? String(adapterSel?.value || '').trim()
              : sid === 'decision'
                ? svc?.adapter || activeTemplateAdapter || 'system_one'
                : svc?.adapter || activeTemplateAdapter || '';
          const probeUpstreamModel =
            (sid === 'vision' || sid === 'image' || sid === 'image_edit') && isChatProtocolAdapter(probeAdapter)
              ? (upstreamModelInput?.value || '').trim()
              : '';
          const r = await api('/admin/open-services/probe', {
            method: 'POST',
            body: {
              id: sid,
              url: instances[0].url,
              adapter: probeAdapter,
              ...(probeUpstreamModel ? { upstream_model: probeUpstreamModel } : {}),
              health_path: (healthInput?.value || '/healthz').trim(),
              auth_mode: mode,
              auth_token: effectiveProbeTok,
              headers: headersEditor.getObject(),
              ...(svc?.query_params && Object.keys(svc.query_params).length
                ? { query_params: svc.query_params }
                : {}),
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
          const sid = getEffectiveSid();
          const stitle = (titleInput?.value || svc?.title || sid || 'HTTP 服务').trim();
          const slotKey = CAP_SLOT_BY_SERVICE[sid] || '';
          const isReuse = Boolean(slotKey && supplyModeSel?.value === 'reuse_model');
          if (isReuse) {
            const targetVal = String(reuseTargetSel?.value || '');
            if (targetVal.startsWith('model_node:')) {
              const nid = targetVal.slice('model_node:'.length);
              const nodeObj = cachedPool.find((n) => n && n.id === nid) || null;
              closeModal();
              openApiDebuggerDrawer({
                title: `模型接口调试 · ${(nodeObj && nodeObj.name) || nid}`,
                modelNodeId: nid,
                node: nodeObj,
                kind: 'model',
              });
              return;
            }
          }
          const instances = instEditor.getInstances({ includeMask: false });
          closeModal();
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
            openDependencyBlockedModal(svc.title, r.data?.referenced_by || [], r.error);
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

        el.querySelector('#svc-save-btn').onclick = async (ev) => {
          const saveBtn = ev.currentTarget || el.querySelector('#svc-save-btn');
          if (saveBtn && saveBtn.disabled) return;
          const sid = getEffectiveSid();
          const stitle = (titleInput?.value || '').trim();
          const sdesc = (descInput?.value || '').trim();
          const scat = (catSelect?.value || curCatId || 'multimodal').trim();
          if (!stitle) {
            toast('请填写服务名称', 'warn');
            return;
          }
          if (isCreate && !sid) {
            toast('请填写服务标识 (id)', 'warn');
            return;
          }

          const slotKey = CAP_SLOT_BY_SERVICE[sid] || '';
          const isReuseMode = Boolean(slotKey && supplyModeSel?.value === 'reuse_model');
          const mode = String(authSel?.value || 'none');
          const instances = instEditor.getInstances({ includeMask: mode === 'bearer' });
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const buildBaseServicePayload = () => {
            const base = {
              id: sid,
              title: stitle,
              description: sdesc,
              category_id: scat,
              instances,
              urls: instances.map((x) => x.url),
              health_path: (healthInput?.value || svc?.health_path || '/healthz').trim(),
              auth_mode: mode,
              headers: headersEditor.getObject(),
              ...(svc?.query_params && Object.keys(svc.query_params).length
                ? { query_params: svc.query_params }
                : {}),
            };
            if (mode === 'bearer') {
              if (rawTok) base.auth_token = rawTok;
              else if (svc?.has_auth_token) base.auth_token = '******';
            } else {
              base.auth_token = '';
            }
            return base;
          };

          if (isReuseMode) {
            const targetVal = String(reuseTargetSel?.value || '').trim();
            if (!targetVal) {
              toast('请先选择要复用的模型节点或逻辑档位', 'warn');
              return;
            }
            let bindingCfg;
            if (targetVal.startsWith('model_node:')) {
              const nid = targetVal.slice('model_node:'.length).trim();
              if (!nid) {
                toast('请选择有效的模型节点', 'warn');
                return;
              }
              bindingCfg = { target_type: 'model_node', model_node_id: nid };
            } else {
              const tid = targetVal.startsWith('model_tier:') ? targetVal.slice('model_tier:'.length).trim() : targetVal;
              bindingCfg = { target_type: 'model_tier', model_tier: tid || 'dsh-fast' };
            }
            if (sid === 'vision') {
              bindingCfg.prompt = (el.querySelector('#svc-vision-prompt-input')?.value || '').trim();
            } else if (sid === 'image' || sid === 'image_edit') {
              bindingCfg.default_body = readImageDefaultBody();
            }

            if (saveBtn) saveBtn.disabled = true;
            try {
              const metaModified =
                isCreate ||
                stitle !== (svc?.title || '') ||
                sdesc !== (svc?.description || '') ||
                scat !== (svc?.category_id || '');
              if (metaModified) {
                const rs = await api('/admin/open-services', { method: 'POST', body: buildBaseServicePayload() });
                if (!rs.ok) {
                  toast(rs.error || '保存服务信息失败', 'danger');
                  return;
                }
              }
              const rb = await api('/admin/open-capability-bindings', {
                method: 'PUT',
                body: { bindings: { [slotKey]: bindingCfg } },
              });
              if (!rb.ok) {
                toast(rb.error || '保存模型复用配置失败', 'danger');
                return;
              }
              closeModal();
              toast('服务配置已生效');
              await loadAll(false);
            } finally {
              if (saveBtn) saveBtn.disabled = false;
            }
            return;
          }

          const isPresetSid = Boolean(isEditBuiltin || REMOVABLE_PRESET_IDS.has(sid));
          if (!isPresetSid && !instances.length) {
            toast('请至少填写 1 个服务实例地址', 'warn');
            return;
          }

          const isImageKind = sid === 'image' || sid === 'image_edit';
          const selectedAdapter =
            sid === 'vision' || isImageKind
              ? String(adapterSel?.value || '').trim()
              : sid === 'decision'
                ? String(svc?.adapter || activeTemplateAdapter || 'system_one').trim()
                : String(svc?.adapter || activeTemplateAdapter || '').trim();
          const isChatAdp = (sid === 'vision' || isImageKind) && isChatProtocolAdapter(selectedAdapter);
          const upstreamModelVal = isChatAdp ? (upstreamModelInput?.value || '').trim() : '';

          const payload = {
            ...buildBaseServicePayload(),
            ...(selectedAdapter ? { adapter: selectedAdapter } : {}),
          };
          if (sid === 'vision' || isImageKind) {
            payload.upstream_model = upstreamModelVal;
          }
          if (isImageKind) {
            payload.default_body = isChatAdp ? readImageDefaultBody() : {};
          }

          if (saveBtn) saveBtn.disabled = true;
          try {
            const r = await api('/admin/open-services', { method: 'POST', body: payload });
            if (!r.ok) {
              toast(r.error || '保存服务配置失败', 'danger');
              return;
            }
            const autoSlotKey = slotKey || (isCreate ? selectedTemplateSlotId : '');
            if (autoSlotKey) {
              const curBind = cachedBindings.find((b) => b && b.slot_id === autoSlotKey) || {};
              const alreadyBoundActive =
                !slotKey &&
                (curBind.target_type === 'model_node' ||
                  curBind.target_type === 'model_tier' ||
                  (curBind.service_id && cachedServices.some((x) => x && x.id === curBind.service_id)));
              if (!alreadyBoundActive) {
                const sb = {
                  target_type: 'service',
                  service_id: sid,
                  path: '',
                };
                if (sid === 'vision') {
                  sb.prompt = (el.querySelector('#svc-vision-prompt-input')?.value || '').trim();
                } else if (isImageKind && isChatAdp) {
                  sb.default_body = readImageDefaultBody();
                }
                const rb = await api('/admin/open-capability-bindings', {
                  method: 'PUT',
                  body: { bindings: { [autoSlotKey]: sb } },
                });
                if (!rb.ok) {
                  toast(rb.error || '服务已保存，但能力映射更新失败', 'warn');
                }
              }
            }
            closeModal();
            toast('服务配置已生效');
            await loadAll(false);
          } finally {
            if (saveBtn) saveBtn.disabled = false;
          }
        };
      },
    });
  };

  const openWorkbenchRoutingModal = () => {
    const mountableList = cachedServices.filter((s) => s && s.mode === 'upstream_pool');
    const poolMapLocal = new Map(cachedPool.map((p) => [p.id, p]));
    const svcMapLocal = new Map(mountableList.map((s) => [s.id, s]));
    const slotOrder = [
      { id: 'speech_asr', label: '对话语音输入（ASR）', caller: '对话框右下角麦克风', allowModel: false, defaultPath: '/v1/audio/transcriptions' },
      { id: 'speech_diarize', label: '会议说话人分离（Diarize）', caller: '「会议纪要」工作台与 dsh-open diarize', allowModel: false, defaultPath: '/v1/audio/transcriptions' },
      { id: 'speech_tts', label: '语音合成播报（TTS）', caller: '语音输出 / dsh-open tts', allowModel: false, defaultPath: '/v1/audio/speech' },
      { id: 'vision_ocr', label: '视觉与票据 OCR', caller: '票据识别 / 场景 OCR', allowModel: true, defaultPath: '/v1/ocr' },
      { id: 'image_gen', label: '文生图（Text-to-Image）', caller: '文生图 / dsh-open image', allowModel: true, defaultPath: '/v1/images/generations' },
      { id: 'image_edit', label: '图生图 / 改图（Image-to-Image）', caller: '图生图 / dsh-open image --input', allowModel: true, defaultPath: '/v1/images/edits' },
      { id: 'embedding', label: '文本向量化（Embedding）', caller: '向量检索 / dsh-open embed', allowModel: false, defaultPath: '/v1/embeddings' },
      { id: 'rerank', label: '语义重排（Rerank）', caller: '检索重排 / dsh-open rerank', allowModel: false, defaultPath: '/v1/rerank' },
      { id: 'doc_engine', label: '公共文档版式转换引擎', caller: 'OFD / Office 预览与转换', allowModel: false, defaultPath: '/v1/convert' },
    ];
    const bindMap = new Map(cachedBindings.map((b) => [b.slot_id, b]));

    const buildSlotSelectHtml = (item) => {
      const cur = bindMap.get(item.id) || {};
      const ttype = String(cur.target_type || 'service').trim().toLowerCase();
      let curVal = '';
      if (item.allowModel && ttype === 'model_node' && cur.model_node_id) {
        curVal = `model_node:${cur.model_node_id}`;
      } else if (item.allowModel && ttype === 'model_tier' && cur.model_tier) {
        curVal = `model_tier:${cur.model_tier}`;
      } else if (cur.service_id && svcMapLocal.has(cur.service_id)) {
        curVal = `service:${cur.service_id}`;
      }
      const groups = [];
      if (item.allowModel) {
        if (cachedPool.length) {
          groups.push(
            `<optgroup label="模型接口池节点（推荐）">${cachedPool
              .map((n) => {
                const v = `model_node:${n.id}`;
                return `<option value="${esc(v)}" ${v === curVal ? 'selected' : ''}>${esc(n.name || n.id)} (${esc(n.upstream || n.id)})</option>`;
              })
              .join('')}</optgroup>`,
          );
        }
        if (cachedTiers.length) {
          groups.push(
            `<optgroup label="逻辑对话档位">${cachedTiers
              .map((t) => {
                const v = `model_tier:${t.id}`;
                return `<option value="${esc(v)}" ${v === curVal ? 'selected' : ''}>${esc(t.name || t.id)} (${esc(t.id)})</option>`;
              })
              .join('')}</optgroup>`,
          );
        }
      }
      if (mountableList.length) {
        groups.push(
          `<optgroup label="已接入 HTTP 服务">${mountableList
            .map((s) => {
              const v = `service:${s.id}`;
              const epHint = Array.isArray(s.urls) && s.urls.length ? ` · ${s.urls[0]}` : ' · 待配地址';
              return `<option value="${esc(v)}" ${v === curVal ? 'selected' : ''}>${esc(s.title)} (${esc(s.id)})${esc(epHint.slice(0, 44))}</option>`;
            })
            .join('')}</optgroup>`,
        );
      }
      return `<select class="q-input" data-wb-slot="${esc(item.id)}" style="min-width:280px;">
        <option value="" ${!curVal ? 'selected' : ''}>暂不绑定（未启用）</option>
        ${groups.join('')}
      </select>`;
    };

    const describeTarget = (val) => {
      if (!val) return '<span class="q-subtle">未绑定（调用时提示未配置）</span>';
      if (val.startsWith('model_node:')) {
        const n = poolMapLocal.get(val.slice('model_node:'.length));
        return `<span class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc((n && (n.endpoint_url || n.base_url || n.upstream)) || val)}</span>`;
      }
      if (val.startsWith('model_tier:')) {
        return `<span class="q-subtle">经逻辑档位 ${esc(val.slice('model_tier:'.length))} 路由</span>`;
      }
      if (val.startsWith('service:')) {
        const s = svcMapLocal.get(val.slice('service:'.length));
        const u = s && Array.isArray(s.urls) && s.urls.length ? s.urls[0] : '';
        return u
          ? `<span class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(u)}</span>`
          : '<span class="q-subtle">该服务尚未填地址</span>';
      }
      return '';
    };

    openModal({
      title: '工作台内置能力映射',
      size: 'l',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-subtle" style="font-size:13px;line-height:1.5;">
            平台内置语音输入、会议录音分离、语音合成、视觉 OCR、文生图等模块均可按需独立指向任意已接入的 HTTP 服务或模型节点；多个功能也可指向同一个服务复用。服务里填写全量完整 URL 时，网关按原地址直发、不拼接子路径。
          </div>
          <div class="q-table-wrap">
            <table class="q-table q-table--compact" data-testid="workbench-routing-table">
              <thead>
                <tr>
                  <th style="width:230px;">工作台内置功能</th>
                  <th style="width:300px;">指向服务 / 模型节点</th>
                  <th>生效地址</th>
                </tr>
              </thead>
              <tbody>
                ${slotOrder
                  .map(
                    (item) => `
                  <tr class="q-row">
                    <td>
                      <div style="font-weight:600;color:var(--q-text-1);">${esc(item.label)}</div>
                      <div class="q-subtle" style="font-size:11.5px;">${esc(item.caller)}</div>
                    </td>
                    <td>${buildSlotSelectHtml(item)}</td>
                    <td data-wb-preview="${esc(item.id)}"></td>
                  </tr>
                `,
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="wb-routing-cancel">取消</button>
            <button type="button" class="q-btn q-btn--primary q-btn--md" id="wb-routing-save">保存映射</button>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#wb-routing-cancel').onclick = closeModal;
        const refreshPreviews = () => {
          slotOrder.forEach((item) => {
            const sel = el.querySelector(`[data-wb-slot="${item.id}"]`);
            const pv = el.querySelector(`[data-wb-preview="${item.id}"]`);
            if (sel && pv) pv.innerHTML = describeTarget(sel.value);
          });
        };
        el.querySelectorAll('[data-wb-slot]').forEach((sel) => {
          sel.addEventListener('change', refreshPreviews);
        });
        refreshPreviews();

        el.querySelector('#wb-routing-save').onclick = async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          const updates = {};
          slotOrder.forEach((item) => {
            const sel = el.querySelector(`[data-wb-slot="${item.id}"]`);
            const val = String(sel?.value || '').trim();
            const prev = bindMap.get(item.id) || {};
            if (!val) {
              updates[item.id] = { target_type: 'service', service_id: '', path: '' };
            } else if (val.startsWith('model_node:')) {
              updates[item.id] = {
                target_type: 'model_node',
                model_node_id: val.slice('model_node:'.length),
                ...(prev.prompt ? { prompt: prev.prompt } : {}),
                ...(prev.default_body ? { default_body: prev.default_body } : {}),
              };
            } else if (val.startsWith('model_tier:')) {
              updates[item.id] = {
                target_type: 'model_tier',
                model_tier: val.slice('model_tier:'.length),
                ...(prev.prompt ? { prompt: prev.prompt } : {}),
                ...(prev.default_body ? { default_body: prev.default_body } : {}),
              };
            } else if (val.startsWith('service:')) {
              const targetSid = val.slice('service:'.length);
              const svcObj = svcMapLocal.get(targetSid);
              const firstUrl = String((svcObj && svcObj.urls && svcObj.urls[0]) || '').trim();
              let hasFullPath = false;
              try {
                const parsedPath = new URL(firstUrl).pathname.replace(/\/+$/, '');
                hasFullPath = Boolean(parsedPath && parsedPath !== '/v1');
              } catch {
                hasFullPath = false;
              }
              updates[item.id] = {
                target_type: 'service',
                service_id: targetSid,
                path: hasFullPath ? '' : item.defaultPath,
                ...(prev.prompt ? { prompt: prev.prompt } : {}),
                ...(prev.default_body ? { default_body: prev.default_body } : {}),
              };
            }
          });
          try {
            const r = await api('/admin/open-capability-bindings', {
              method: 'PUT',
              body: { bindings: updates },
            });
            if (!r.ok) {
              toast(r.error || '保存映射失败', 'danger');
              return;
            }
            closeModal();
            toast('工作台内置能力映射已生效');
            await loadAll(false);
          } finally {
            btn.disabled = false;
          }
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
      } else if (activeTypeFilter === 'collab_kb' || !cachedCategories.length) {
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

    const searchInputEl = view.querySelector('#res-search-input');
    if (searchInputEl) {
      searchInputEl.hidden = activeTypeFilter === 'collab_kb';
    }

    const llmHost = view.querySelector('#res-llm-section');
    const apiHost = view.querySelector('#res-api-section');
    const collabKbHost = view.querySelector('#res-collab-kb-section');
    const poolMap = new Map(cachedPool.map((p) => [p.id, p]));

    if (collabKbHost) {
      collabKbHost.hidden = activeTypeFilter !== 'collab_kb';
      if (activeTypeFilter === 'collab_kb') {
        void renderCollabKbSection(collabKbHost, { tiers: cachedTiers });
      }
    }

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
                          const tpVal = String(p.thinking_protocol || 'auto');
                          const profObj = p.protocol_profile && typeof p.protocol_profile === 'object' ? p.protocol_profile : null;
                          const hasProfile = Boolean(profObj && (profObj.probed_at || (profObj.thinking_map && Object.keys(profObj.thinking_map).length)));
                          const driftHint = p.fingerprint_drift && p.fingerprint_drift.observed
                            ? `引擎已变更(${p.fingerprint_drift.observed.slice(0, 18)})`
                            : '';
                          const metaParts = [
                            `协议:${protoLabel}`,
                            hasProfile ? '协议已探测' : (tpVal && tpVal !== 'auto' ? `思考:${THINKING_PROTOCOL_LABELS[tpVal] || tpVal}` : ''),
                            driftHint,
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
            const slotKey = CAP_SLOT_BY_SERVICE[s.id] || '';
            const slotBind = slotKey ? cachedBindings.find((b) => b && b.slot_id === slotKey) : null;
            const bindTargetType = String(slotBind?.target_type || '').trim().toLowerCase();
            const isModelNodeReuse = Boolean(slotKey && bindTargetType === 'model_node' && slotBind?.model_node_id);
            const isModelTierReuse = Boolean(slotKey && bindTargetType === 'model_tier');
            const boundNodeObj = isModelNodeReuse ? poolMap.get(slotBind.model_node_id) : null;
            const boundNodeName = boundNodeObj?.name || slotBind?.model_node_id || '';
            const boundTierId = slotBind?.model_tier || 'dsh-fast';

            const tone =
              isModelNodeReuse || isModelTierReuse
                ? 'ok'
                : s.status === 'online'
                  ? 'ok'
                  : s.status === 'unconfigured'
                    ? 'idle'
                    : 'danger';
            const stLabel = isModelNodeReuse
              ? `复用模型节点 (${boundNodeName})`
              : isModelTierReuse
                ? `复用档位 (${boundTierId})`
                : s.status === 'online'
                  ? s.mode === 'native'
                    ? '平台内置就绪'
                    : `在线 (${s.healthy_nodes}/${s.total_nodes})`
                  : s.status === 'unconfigured'
                    ? '待配置地址'
                    : `节点离线 (0/${s.total_nodes})`;
            const reuseBadges = isModelNodeReuse
              ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;"><span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-surface-2);color:var(--q-text-2);font-family:var(--q-font-mono);">${esc(
                  boundNodeObj
                    ? `${boundNodeObj.upstream || boundNodeObj.id}${boundNodeObj.endpoint_url ? ` · ${boundNodeObj.endpoint_url}` : ''}`
                    : slotBind.model_node_id,
                )}</span></div>`
              : '';
            const nodeBadges =
              isModelNodeReuse
                ? reuseBadges
                : isModelTierReuse
                  ? ''
                  : Array.isArray(s.nodes) && s.nodes.length
                    ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${s.nodes
                        .map(
                          (n) =>
                            `<span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-surface-2);color:var(--q-text-2);font-family:var(--q-font-mono);">${esc(n.url)}${n.ok ? ` · ${n.ms}ms` : ` · ${n.diagnosis_zh || '不可达'}`}</span>`,
                        )
                        .join('')}</div>`
                    : '';
            const epCount = Array.isArray(s.endpoints) ? s.endpoints.length : 0;
            const activeRefs = Array.isArray(s.referenced_by)
              ? s.referenced_by.filter((r) => r && r.kind !== 'capability_slot' && r.type !== 'capability_slot')
              : [];
            const refHtml = activeRefs.length ? `<div style="margin-top:6px;">${renderImpactBadges(activeRefs)}</div>` : '';
            const linkedCaps = Array.isArray(s.linked_capabilities) ? s.linked_capabilities : [];
            const catShortLabel = (c) => (c === 'app' ? '应用' : c === 'preset' ? '员工' : c === 'skill' ? '技能' : c === 'mcp' ? 'MCP' : '插件');
            const boundSlotTags = cachedBindings
              .filter((b) => b && String(b.target_type || 'service') === 'service' && b.service_id === s.id)
              .map((b) => {
                const shortSlotNames = {
                  speech_asr: '工作台：语音输入 (ASR)',
                  speech_diarize: '工作台：会议声纹分离',
                  speech_tts: '工作台：语音合成 (TTS)',
                  vision_ocr: '工作台：视觉 OCR',
                  image_gen: '工作台：文生图',
                  image_edit: '工作台：图生图',
                  embedding: '工作台：文本向量化',
                  rerank: '工作台：语义重排',
                  doc_engine: '工作台：文档预览与转换',
                };
                return shortSlotNames[b.slot_id] || '';
              })
              .filter(Boolean);
            const nativeHint = boundSlotTags.map((lbl) => `<span class="q-tag">${esc(lbl)}</span>`).join('');
            const linkedHtml =
              linkedCaps.length || nativeHint
                ? `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:6px;">
                    <span class="q-subtle" style="font-size:12px;">支撑能力：</span>
                    ${nativeHint}
                    ${linkedCaps
                      .map(
                        (cap) =>
                          `<button type="button" class="q-tag" data-tone="brand" style="cursor:pointer;border:1px solid var(--q-line);" data-jump-cat-item="${esc(cap.item)}" title="点击跳转到能力目录「${esc(cap.title)}」">${esc(catShortLabel(cap.category))}：${esc(cap.title)} ↗</button>`,
                      )
                      .join('')}
                  </div>`
                : '';
            const isRemovable =
              s.mode === 'upstream_pool' && (s.removable !== undefined ? Boolean(s.removable) : !s.builtin);
            return `
              <tr class="q-row">
                <td style="width:264px;min-width:252px;">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span style="font-weight:600;color:var(--q-text-1);">${esc(s.title)}</span>
                    ${s.expose_as_plugin ? '<span class="q-tag" data-tone="brand">MCP 连接器</span>' : ''}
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
                  ${linkedHtml}
                  ${refHtml}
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
                      isRemovable
                        ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-svc="${esc(s.id)}" data-del-title="${esc(s.title)}">移除</button>`
                        : ''
                    }
                  </div>
                </td>
              </tr>
            `;
          })
          .join('');

      const installedSvcIdSet = new Set(cachedServices.map((s) => s && s.id).filter(Boolean));
      const boundCapCount = cachedBindings.filter((b) => {
        if (!b) return false;
        const tt = String(b.target_type || 'service').trim().toLowerCase();
        if (tt === 'model_node') return Boolean(b.model_node_id && poolMap.has(b.model_node_id));
        if (tt === 'model_tier') return Boolean(b.model_tier);
        return Boolean(b.service_id && installedSvcIdSet.has(b.service_id));
      }).length;
      const totalCapCount = cachedBindings.length || 9;

      apiHost.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:18px;">
          <section class="ops-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:14px;">
            <div class="q-section-head">
              <div style="display:flex;align-items:center;gap:6px;">
                <span class="q-section-title">专用算力与业务 API (${mountableServices.length})</span>
                ${helpTip('一个独立接口一条记录（全量完整 URL 原样直发、不拼接路径），默认不塞未配置的多合一空壳卡；点右侧「工作台能力映射」可将 9 项原子能力分别指向独立服务或模型池节点。')}
              </div>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-workbench-routing" data-testid="btn-workbench-routing">工作台能力映射 (${boundCapCount}/${totalCapCount})</button>
            </div>
            <div class="q-table-wrap">
              <table class="q-table q-table--compact" data-testid="ops-open-services-table">
                <thead>
                  <tr>
                    <th style="width:264px;min-width:252px;">公共能力服务</th>
                    <th style="width:136px;">运行状态</th>
                    <th style="min-width:220px;">服务说明与实例节点</th>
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
                    <th style="min-width:220px;">能力说明</th>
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

      apiHost.querySelector('#btn-workbench-routing')?.addEventListener('click', () => {
        openWorkbenchRoutingModal();
      });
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
      apiHost.querySelectorAll('[data-jump-cat-item]').forEach((btn) => {
        btn.onclick = () => {
          const item = btn.getAttribute('data-jump-cat-item') || '';
          if (item) void switchPanel('catalog', { focusItem: item, pushHistory: true });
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
          const activeRefs = Array.isArray(found?.referenced_by)
            ? found.referenced_by.filter((r) => r && r.kind !== 'capability_slot' && r.type !== 'capability_slot')
            : [];
          if (activeRefs.length) {
            openDependencyBlockedModal(stitle, activeRefs);
            return;
          }
          const isPreset = Boolean(found?.builtin || REMOVABLE_PRESET_IDS.has(sid));
          const ok = await confirmModal({
            title: `移除服务「${stitle}」？`,
            body: isPreset
              ? `移除后将从列表隐藏，需要时可在「+ 接入 HTTP 服务」快捷模板中随时重新接入；若已生成 MCP 连接器，将一并清理下架。`
              : `确认移除服务「${stitle}」吗？若已生成 MCP 连接器，将一并清理下架。`,
            confirmText: '确认移除',
            tone: 'danger',
          });
          if (!ok) return;
          const r = await api(`/admin/open-services/${encodeURIComponent(sid)}`, { method: 'DELETE' });
          if (r.status === 409) {
            openDependencyBlockedModal(stitle, r.data?.referenced_by || [], r.error);
            return;
          }
          if (!r.ok) {
            toast(r.error || '移除失败', 'danger');
            return;
          }
          toast(
            isPreset
              ? `已移除服务「${stitle}」，需要时可在「+ 接入 HTTP 服务」快捷模板中随时重新接入`
              : `已移除服务「${stitle}」`,
          );
          await loadAll(false);
        };
      });
    }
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
    existingPoolIds = new Set([...cachedPool.map((p) => p.id), ...cachedTiers.map((t) => t.id)].filter(Boolean));
    cachedServices = Array.isArray(svcRes.data?.services) ? svcRes.data.services : [];
    cachedBindings = Array.isArray(svcRes.data?.capability_bindings) ? svcRes.data.capability_bindings : [];
    cachedPresetTemplates = Array.isArray(svcRes.data?.preset_templates) ? svcRes.data.preset_templates : [];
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
