import {
  api,
  closeModal,
  confirmModal,
  esc,
  formatCustomHeadersText,
  openModal,
  parseCustomHeadersText,
  toast,
} from '../core.js';

const DIALECT_LABELS = {
  none: '标准对话',
  qwen3_vllm: 'Qwen3 / vLLM',
  deepseek_glm: 'DeepSeek / GLM / Seed',
  openai_reasoning: 'OpenAI Reasoning',
};

const PROVIDER_PRESETS = [
  {
    key: 'vllm',
    label: 'vLLM / SGLang',
    placeholder: 'http://<内网推理节点IP>:8000/v1',
    keyHint: '内网推理框架默认免密钥，可留空',
  },
  {
    key: 'mindie',
    label: '昇腾 MindIE',
    placeholder: 'http://<昇腾节点IP>:1025/v1',
    keyHint: '昇腾推理服务兼容 /v1 接口，免密钥可留空',
  },
  {
    key: 'ollama',
    label: 'Ollama',
    placeholder: 'http://<推理节点IP>:11434/v1',
    keyHint: 'Ollama 服务建议保留末尾 /v1，密钥可留空',
  },
  {
    key: 'ark',
    label: '火山方舟',
    placeholder: 'https://ark.cn-beijing.volces.com/api/v3',
    keyHint: '填写火山方舟 API Key，支持拉取或填写接入点编码',
  },
  {
    key: 'bailian',
    label: '阿里云百炼',
    placeholder: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    keyHint: '填写百炼 API Key，点击下方按钮拉取可用模型',
  },
  {
    key: 'openai',
    label: '通用 OpenAI 兼容',
    placeholder: 'http://<网关或服务地址>:<端口>/v1',
    keyHint: '兼容 One-API / New-API / LiteLLM 等任意标准端点',
  },
];

const TIER_DISPLAY_META = {
  'dsh-fast': {
    title: '1. 极速对话池（默认档）',
    desc: '员工日常提问默认命中，对混合推理模型自动注入关闭思考参数，首字秒级响应。',
  },
  'dsh-default': {
    title: '2. 深度思考池',
    desc: '自动开启多步思维链推理，处理复杂方案设计、制度比对与跨表综合研判。',
  },
  'dsh-vl': {
    title: '3. 视觉理解池',
    desc: '处理截图、扫描件与图表识读请求；未单独勾选时自动复用深度思考池节点。',
  },
};

const CHECK_SVG =
  '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:3px;"><path d="M20 6 9 17l-5-5"/></svg>';

export function inferThinkingDialect(modelName) {
  const s = String(modelName || '').trim().toLowerCase();
  if (!s) return 'none';
  if (s.includes('qwen3')) return 'qwen3_vllm';
  if (
    s.includes('deepseek-v3') ||
    s.includes('deepseek-r1') ||
    s.includes('glm-4.5') ||
    s.includes('glm-z1') ||
    s.includes('seed')
  ) {
    return 'deepseek_glm';
  }
  if (/(?:^|[-_/])(o1|o3|o4|gpt-5)(?:$|[-_/.0-9])/.test(s)) {
    return 'openai_reasoning';
  }
  return 'none';
}

export function normalizeModelApiBase(rawUrl) {
  let clean = String(rawUrl || '').trim().replace(/\/+$/, '');
  for (const suffix of ['/chat/completions', '/models']) {
    if (clean.endsWith(suffix)) {
      clean = clean.slice(0, -suffix.length).replace(/\/+$/, '');
    }
  }
  return clean;
}

function previewCompletionsEndpoint(rawUrl) {
  const s = normalizeModelApiBase(rawUrl);
  if (!s) return '将沿用平台默认模型网关上游地址';
  return `${s}/chat/completions`;
}

function slugifyPoolId(modelName, existingIds) {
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

export async function renderModels(view, toolsEl) {
  let existingPoolIds = new Set();
  let currentPool = [];

  const openPoolNodeModal = (existingNode = null, cloneFromNode = null) => {
    const isEdit = Boolean(existingNode);
    const seedNode = existingNode || cloneFromNode || null;
    const initUrl = seedNode?.endpoint_url || seedNode?.base_url || '';
    const curHeadersText = formatCustomHeadersText(seedNode?.headers);
    const curDialect = isEdit ? String(existingNode?.thinking_dialect || 'none') : 'auto';
    let activePreset = PROVIDER_PRESETS[0];

    openModal({
      title: isEdit
        ? `编辑已接入模型 · ${existingNode.name}`
        : cloneFromNode
          ? `同地址批量补加模型 · ${initUrl}`
          : '接入模型服务（支持一键拉取多选批量接入）',
      size: 'm',
      html: `
        <form id="pool-node-form" style="display:flex;flex-direction:column;gap:14px;">
          ${
            isEdit
              ? ''
              : `
            <div style="display:flex;flex-direction:column;gap:6px;">
              <span class="q-field__label">1. 选择服务商或推理框架预设（自动切换地址格式与鉴权提示）</span>
              <div style="display:flex;gap:6px;flex-wrap:wrap;" id="provider-preset-bar" data-testid="provider-preset-bar">
                ${PROVIDER_PRESETS.map(
                  (pr, idx) => `
                  <button
                    type="button"
                    class="ops-filter-pill"
                    aria-pressed="${idx === 0 ? 'true' : 'false'}"
                    data-provider-preset="${esc(pr.key)}"
                  >${esc(pr.label)}</button>
                `,
                ).join('')}
              </div>
            </div>
          `
          }

          <div style="display:grid;grid-template-columns:1.35fr 1fr;gap:12px;align-items:start;">
            <div class="q-field">
              <label class="q-field__label">${isEdit ? '接口地址 (Base URL)' : '2. 接口地址 (Base URL)'}</label>
              <input
                class="q-input"
                name="endpoint_url"
                id="modal-ep-input"
                data-base-input="m-base"
                value="${esc(initUrl)}"
                placeholder="${esc(activePreset.placeholder)}"
              />
              <span class="q-subtle" id="modal-ep-preview" style="font-size:11.5px;font-family:var(--q-font-mono);word-break:break-all;">
                预览请求端点：${esc(previewCompletionsEndpoint(initUrl))}
              </span>
            </div>
            <div class="q-field">
              <label class="q-field__label">API Key（内网免密推理可留空）</label>
              <input
                class="q-input"
                type="password"
                name="api_key"
                autocomplete="new-password"
                placeholder="${seedNode?.has_api_key ? '已配置密钥，留空沿用原密钥' : activePreset.keyHint}"
              />
              <span class="q-subtle" id="modal-key-hint" style="font-size:11.5px;">${esc(activePreset.keyHint)}</span>
            </div>
          </div>

          ${
            isEdit
              ? `
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
              <div class="q-field">
                <label class="q-field__label">上游真实模型名</label>
                <input class="q-input" name="upstream" value="${esc(existingNode.upstream || '')}" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">管理台展示名称</label>
                <input class="q-input" name="name" value="${esc(existingNode.name || '')}" required />
              </div>
            </div>
          `
              : `
            <div class="ops-card ops-card--subtle" style="padding:12px 14px;display:flex;flex-direction:column;gap:10px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">3. 获取并勾选要接入的模型（支持一次勾选多个批量添加）</span>
                <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-discover-models" data-testid="btn-discover-models">
                  连接并获取模型列表
                </button>
              </div>
              <div id="discover-result-slot">
                <div class="q-subtle" style="font-size:12px;">点击右侧「连接并获取模型列表」自动拉取多选列表；若上游未开放列表接口，可直接在下方手动输入。</div>
              </div>
              <div class="q-field" style="gap:4px;">
                <label class="q-field__label" style="font-size:12px;color:var(--q-text-2);">手动补充模型名（可选，多个模型名用英文逗号或换行分隔）</label>
                <textarea
                  class="q-input"
                  name="manual_models"
                  id="manual-models-input"
                  rows="2"
                  placeholder="例如：Qwen3-32B, DeepSeek-V3.1 或每行填写一个模型名"
                  style="font-family:var(--q-font-mono);font-size:12.5px;"
                ></textarea>
              </div>
            </div>
          `
          }

          <details class="ops-adv-fold" ${curHeadersText ? 'open' : ''} style="border:1px solid var(--q-line);border-radius:var(--q-r-md);padding:8px 12px;background:var(--q-surface-0);">
            <summary style="cursor:pointer;font-size:12.5px;font-weight:600;color:var(--q-text-2);user-select:none;">
              高级选项（负载均衡权重 / 自定义请求头 / 思考协议微调）
            </summary>
            <div style="display:flex;flex-direction:column;gap:12px;padding-top:10px;">
              <div style="display:grid;grid-template-columns:160px 1fr;gap:12px;">
                <div class="q-field">
                  <label class="q-field__label">负载均衡权重 (1-100)</label>
                  <input class="q-input q-input--sm" type="number" name="weight" min="1" max="100" value="${esc(existingNode?.weight ?? 10)}" required />
                </div>
                <div class="q-field">
                  <label class="q-field__label">思考参数协议微调</label>
                  <select class="q-input q-input--sm" name="thinking_dialect">
                    ${
                      isEdit
                        ? ''
                        : `<option value="auto" ${curDialect === 'auto' ? 'selected' : ''}>按模型名自动识别（推荐：自动适配 Qwen3 / DeepSeek / Seed / o3）</option>`
                    }
                    <option value="none" ${curDialect === 'none' ? 'selected' : ''}>标准无推理开关 (none)</option>
                    <option value="qwen3_vllm" ${curDialect === 'qwen3_vllm' ? 'selected' : ''}>Qwen3 / vLLM (enable_thinking)</option>
                    <option value="deepseek_glm" ${curDialect === 'deepseek_glm' ? 'selected' : ''}>DeepSeek / GLM / Seed (thinking.type)</option>
                    <option value="openai_reasoning" ${curDialect === 'openai_reasoning' ? 'selected' : ''}>OpenAI Reasoning (reasoning_effort)</option>
                  </select>
                </div>
              </div>
              <div class="q-field">
                <label class="q-field__label">自定义鉴权 HTTP 请求头（可选，每行一条 Key: Value；****** 表示保留原值）</label>
                <textarea class="q-input" name="custom_headers" rows="2" placeholder="例如：&#10;X-App-Key: your-app-key" style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(curHeadersText)}</textarea>
              </div>
            </div>
          </details>

          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="pool-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="pool-submit-btn">
              ${isEdit ? '保存修改' : '批量接入所选模型'}
            </button>
          </div>
        </form>
      `,
      onMount: (el) => {
        const form = el.querySelector('#pool-node-form');
        const epInput = form.querySelector('#modal-ep-input');
        const epPreview = form.querySelector('#modal-ep-preview');
        const keyInput = form.querySelector('input[name="api_key"]');
        const keyHint = form.querySelector('#modal-key-hint');
        const hdrInput = form.querySelector('textarea[name="custom_headers"]');
        const discoverBtn = form.querySelector('#btn-discover-models');
        const discoverSlot = form.querySelector('#discover-result-slot');

        let discoveredModels = [];
        const checkedModels = new Set();

        const syncEpPreview = () => {
          if (epPreview) {
            epPreview.textContent = `预览请求端点：${previewCompletionsEndpoint(epInput.value)}`;
          }
        };
        epInput?.addEventListener('input', syncEpPreview);

        el.querySelectorAll('[data-provider-preset]').forEach((btn) => {
          btn.onclick = () => {
            const pKey = btn.getAttribute('data-provider-preset');
            const found = PROVIDER_PRESETS.find((x) => x.key === pKey) || PROVIDER_PRESETS[0];
            activePreset = found;
            el.querySelectorAll('[data-provider-preset]').forEach((b) => {
              b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
            });
            if (epInput) epInput.placeholder = found.placeholder;
            if (keyInput && !seedNode?.has_api_key) keyInput.placeholder = found.keyHint;
            if (keyHint) keyHint.textContent = found.keyHint;
          };
        });

        const renderDiscoveredChecklist = (filterKw = '') => {
          if (!discoverSlot) return;
          const kw = String(filterKw || '').trim().toLowerCase();
          const curEpNorm = String(epInput?.value || '').trim().replace(/\/+$/, '');
          const alreadyUpstreams = new Set(
            currentPool
              .filter((p) => String(p.endpoint_url || p.base_url || '').replace(/\/+$/, '') === curEpNorm)
              .map((p) => p.upstream),
          );
          const filtered = discoveredModels.filter((m) => !kw || m.toLowerCase().includes(kw));

          discoverSlot.innerHTML = `
            <div style="display:flex;flex-direction:column;gap:8px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <input
                  type="search"
                  class="q-input q-input--sm"
                  id="disc-model-search"
                  placeholder="搜索已拉取的 ${discoveredModels.length} 个模型…"
                  value="${esc(filterKw)}"
                  style="flex:1;min-width:160px;"
                />
                <div style="display:flex;align-items:center;gap:6px;">
                  <span class="q-subtle" id="disc-selected-count" style="font-weight:600;color:var(--q-brand-text);">已勾选 ${checkedModels.size} 个</span>
                  <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="disc-select-all">全选</button>
                  <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="disc-clear-all">清空</button>
                </div>
              </div>
              <div class="ops-org-list" style="max-height:192px;padding:6px 8px;background:var(--q-surface-0);" data-testid="discovered-models-checklist">
                ${
                  filtered.length
                    ? filtered
                        .map((m) => {
                          const exists = alreadyUpstreams.has(m);
                          const dialectAuto = inferThinkingDialect(m);
                          return `
                          <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 4px;cursor:${exists ? 'default' : 'pointer'};font-size:12.5px;opacity:${exists ? '0.65' : '1'};">
                            <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                              <input
                                type="checkbox"
                                data-disc-model="${esc(m)}"
                                ${checkedModels.has(m) ? 'checked' : ''}
                                ${exists ? 'disabled' : ''}
                              />
                              <code style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(m)}</code>
                            </span>
                            <span style="display:inline-flex;align-items:center;gap:4px;flex-shrink:0;">
                              ${dialectAuto !== 'none' ? `<span class="q-tag">${esc(DIALECT_LABELS[dialectAuto])}</span>` : ''}
                              ${exists ? '<span class="q-tag">已接入</span>' : ''}
                            </span>
                          </label>
                        `;
                        })
                        .join('')
                    : `<div class="q-subtle" style="padding:10px;text-align:center;">无匹配的模型名称</div>`
                }
              </div>
            </div>
          `;

          const searchInp = discoverSlot.querySelector('#disc-model-search');
          searchInp?.addEventListener('input', (ev) => {
            const pos = ev.target.selectionStart || 0;
            renderDiscoveredChecklist(ev.target.value);
            const nextInp = discoverSlot.querySelector('#disc-model-search');
            if (nextInp) {
              nextInp.focus();
              try {
                nextInp.setSelectionRange(pos, pos);
              } catch {
                // ignore
              }
            }
          });

          const countEl = discoverSlot.querySelector('#disc-selected-count');
          discoverSlot.querySelectorAll('[data-disc-model]').forEach((cb) => {
            cb.onchange = () => {
              const m = cb.getAttribute('data-disc-model');
              if (!m) return;
              if (cb.checked) checkedModels.add(m);
              else checkedModels.delete(m);
              if (countEl) countEl.textContent = `已勾选 ${checkedModels.size} 个`;
            };
          });

          discoverSlot.querySelector('#disc-select-all')?.addEventListener('click', () => {
            filtered.forEach((m) => {
              if (!alreadyUpstreams.has(m)) checkedModels.add(m);
            });
            renderDiscoveredChecklist(searchInp?.value || '');
          });

          discoverSlot.querySelector('#disc-clear-all')?.addEventListener('click', () => {
            checkedModels.clear();
            renderDiscoveredChecklist(searchInp?.value || '');
          });
        };

        if (discoverBtn) {
          discoverBtn.onclick = async () => {
            const baseUrl = epInput.value.trim();
            const rawKey = keyInput.value.trim();
            const apiKey = rawKey || (seedNode?.has_api_key ? '******' : '');
            const headers = parseCustomHeadersText(hdrInput.value);
            if (!baseUrl) {
              discoverSlot.innerHTML = `<div class="q-notice" data-tone="danger">请先填写上方接口地址 (Base URL)</div>`;
              epInput.focus();
              return;
            }
            discoverBtn.disabled = true;
            discoverBtn.textContent = '正在连接获取…';
            discoverSlot.innerHTML = `<div class="q-notice">正在连接上游服务获取可用模型列表…</div>`;
            const r = await api('/admin/model-pool/discover', {
              method: 'POST',
              body: {
                base_url: baseUrl,
                api_key: apiKey,
                headers,
                ...(seedNode?.id ? { model_id: seedNode.id } : {}),
                ...(cloneFromNode?.id ? { clone_from_id: cloneFromNode.id } : {}),
              },
            });
            discoverBtn.disabled = false;
            discoverBtn.textContent = '连接并获取模型列表';

            if (!r.ok) {
              discoverSlot.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(r.error || '获取模型列表失败，可在下方手动输入模型名')}</div></div>`;
              return;
            }
            const data = r.data || {};
            const resolvedBase = String(data.resolved_base_url || data.normalized_base_url || '').trim();
            if (resolvedBase && epInput) {
              epInput.value = resolvedBase;
              syncEpPreview();
            }
            const list = Array.isArray(data.models) ? data.models : [];
            if (!list.length) {
              discoverSlot.innerHTML = `<div class="q-notice"><div>已连通上游（耗时 ${esc(data.ms)} ms），但未返回模型列表，请在下方手动输入模型名。</div></div>`;
              return;
            }
            discoveredModels = list;
            checkedModels.clear();
            const curEpNorm = normalizeModelApiBase(epInput?.value || baseUrl);
            const alreadyUpstreams = new Set(
              currentPool
                .filter((p) => normalizeModelApiBase(p.endpoint_url || p.base_url || '') === curEpNorm)
                .map((p) => p.upstream),
            );
            const firstNew = list.find((m) => !alreadyUpstreams.has(m));
            if (list.length === 1 && firstNew) {
              checkedModels.add(firstNew);
            }
            renderDiscoveredChecklist('');
          };
        }

        el.querySelector('#pool-cancel').onclick = closeModal;
        form.onsubmit = async (ev) => {
          ev.preventDefault();
          const submitBtn = form.querySelector('#pool-submit-btn');
          const fd = new FormData(form);
          const endpointUrl = normalizeModelApiBase(fd.get('endpoint_url') || '');
          const rawKey = String(fd.get('api_key') || '').trim();
          const weight = Math.max(1, Math.min(100, Number.parseInt(String(fd.get('weight') || '10'), 10) || 10));
          const dialectSel = String(fd.get('thinking_dialect') || 'auto').trim();
          const headers = parseCustomHeadersText(String(fd.get('custom_headers') || ''));

          if (isEdit) {
            if (submitBtn) submitBtn.disabled = true;
            const payload = {
              id: existingNode.id,
              name: String(fd.get('name') || '').trim(),
              upstream: String(fd.get('upstream') || '').trim(),
              endpoint_url: endpointUrl,
              weight,
              thinking_dialect: dialectSel === 'auto' ? inferThinkingDialect(fd.get('upstream')) : dialectSel,
              headers,
            };
            if (rawKey) payload.api_key = rawKey;
            else if (existingNode.has_api_key) payload.api_key = '******';

            const r = await api(`/admin/model-pool/${encodeURIComponent(existingNode.id)}`, {
              method: 'PUT',
              body: payload,
            });
            if (!r.ok) {
              if (submitBtn) submitBtn.disabled = false;
              toast(r.error || '保存模型修改失败', 'danger');
              return;
            }
            closeModal();
            toast(`已更新模型「${payload.name}」`);
            void renderModels(view, toolsEl);
            return;
          }

          const manualRaw = String(fd.get('manual_models') || '');
          const manualList = manualRaw
            .split(/[,，\r\n]+/)
            .map((s) => s.trim())
            .filter(Boolean);
          const wantedUpstreams = Array.from(new Set([...checkedModels, ...manualList]));
          if (!wantedUpstreams.length) {
            toast('请至少勾选 1 个模型或在手动输入框填写模型名', 'warn');
            return;
          }

          if (submitBtn) submitBtn.disabled = true;
          const usedIds = new Set(existingPoolIds);
          const cloneFromId = cloneFromNode?.id ? String(cloneFromNode.id) : '';
          const batchItems = wantedUpstreams.map((upName) => {
            const genId = slugifyPoolId(upName, usedIds);
            usedIds.add(genId);
            const item = {
              id: genId,
              name: upName,
              upstream: upName,
              endpoint_url: endpointUrl,
              weight,
              thinking_dialect: dialectSel === 'auto' ? inferThinkingDialect(upName) : dialectSel,
              headers,
              ...(cloneFromId ? { clone_from_id: cloneFromId } : {}),
            };
            if (rawKey) item.api_key = rawKey;
            return item;
          });

          if (batchItems.length === 1) {
            const singleRes = await api('/admin/model-pool', {
              method: 'POST',
              body: batchItems[0],
            });
            if (!singleRes.ok) {
              if (submitBtn) submitBtn.disabled = false;
              toast(singleRes.error || '接入模型失败', 'danger');
              return;
            }
            closeModal();
            toast(`已成功接入模型「${batchItems[0].name}」`);
            void renderModels(view, toolsEl);
            return;
          }

          const batchRes = await api('/admin/model-pool', {
            method: 'POST',
            body: {
              ...(cloneFromId ? { clone_from_id: cloneFromId } : {}),
              models: batchItems,
            },
          });
          if (batchRes.ok) {
            closeModal();
            toast(`已批量接入 ${batchItems.length} 个模型`);
            void renderModels(view, toolsEl);
            return;
          }

          // 兼容单条写入路径：逐项提交确保零丢失
          let okCount = 0;
          let lastErr = batchRes.error || '';
          for (const item of batchItems) {
            const sr = await api('/admin/model-pool', { method: 'POST', body: item });
            if (sr.ok) okCount += 1;
            else lastErr = sr.error || lastErr;
          }
          if (submitBtn) submitBtn.disabled = false;
          if (okCount > 0) {
            closeModal();
            toast(
              okCount === batchItems.length
                ? `已批量接入 ${okCount} 个模型`
                : `已接入 ${okCount}/${batchItems.length} 个模型（部分提示：${lastErr}）`,
            );
            void renderModels(view, toolsEl);
          } else {
            toast(lastErr || '批量接入模型失败', 'danger');
          }
        };
      },
    });
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-add-pool-model">+ 接入模型服务</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-models-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-models-refresh').onclick = () => renderModels(view, toolsEl);
    toolsEl.querySelector('#btn-add-pool-model').onclick = () => openPoolNodeModal(null, null);
  }

  const [mRes, openRes] = await Promise.all([
    api('/admin/model-tiers'),
    api('/admin/open-services'),
  ]);
  if (!view.isConnected) return;

  const md = mRes.data || {};
  const primaryId = md.primary_id || 'dsh-default';
  const defaultChatModel = md.default_model || 'dsh-fast';
  const fastPtcDefault = md.fast_mode_ptc_default !== false;
  const autoThinkingUpgrade = Boolean(md.auto_thinking_upgrade);
  const pool = md.pool || [];
  currentPool = pool;
  const builtinTiers = [
    { id: 'dsh-fast', name: '极速对话池', fallbackTier: 'dsh-default' },
    { id: 'dsh-default', name: '深度思考池' },
    { id: 'dsh-vl', name: '视觉理解池', fallbackTier: 'dsh-default' },
  ];
  const rawTiers = Array.isArray(md.tiers) ? md.tiers.filter((t) => t && t.id) : [];
  const seenTierIds = new Set(rawTiers.map((t) => t.id));
  const tiers = [
    ...rawTiers,
    ...builtinTiers.filter((bt) => !seenTierIds.has(bt.id)),
  ];
  existingPoolIds = new Set(pool.map((p) => p.id));
  const explicitRoutes = md.pool_routes || {};
  const effectiveRoutes = md.effective_routes || {};

  const openServices = Array.isArray(openRes.data?.services) ? openRes.data.services : [];
  const decisionSvc = openServices.find((s) => s && s.id === 'decision') || null;
  const decUrls = Array.isArray(decisionSvc?.urls) ? decisionSvc.urls : [];
  const decUpstreamModel = String(decisionSvc?.upstream_model || '').trim();

  // 自动反推当前已绑定的池内决策模型节点
  const matchedDecisionPoolNode = (() => {
    const boundNode = String(decisionSvc?.bound_pool_node || md.decision_pool_node || '').trim();
    if (boundNode && existingPoolIds.has(boundNode)) return boundNode;
    if (!decUrls.length) return '';
    const firstUrl = String(decUrls[0] || '').replace(/\/+$/, '');
    const byUrlAndModel = pool.find(
      (p) =>
        String(p.endpoint_url || p.base_url || '').replace(/\/+$/, '') === firstUrl &&
        p.upstream === decUpstreamModel,
    );
    if (byUrlAndModel) return byUrlAndModel.id;
    const byModelId = pool.find((p) => p.id === decUpstreamModel || p.upstream === decUpstreamModel);
    return byModelId ? byModelId.id : '';
  })();

  const hasExternalDecision = Boolean(!matchedDecisionPoolNode && decUrls.length > 0);
  const decisionTone =
    decisionSvc?.status === 'online'
      ? 'ok'
      : decisionSvc?.status === 'unconfigured' || !decisionSvc
        ? 'idle'
        : 'danger';
  const decisionStatusText =
    decisionSvc?.status === 'online'
      ? matchedDecisionPoolNode
        ? `在线（已绑定 ${matchedDecisionPoolNode}）`
        : '在线（独立决策服务）'
      : decisionSvc?.status === 'unconfigured' || !decisionSvc
        ? '未绑定决策小模型'
        : '决策节点不可达';

  view.innerHTML = `
    <div id="probe-result-slot"></div>

    <form id="model-map-form" style="display:flex;flex-direction:column;gap:20px;">
      <!-- 上半部分：系统模型路由设置（三大对话池实时分流占比 + 同页智能升档与并发加速） -->
      <section class="ops-section" data-testid="ops-models-step-2">
        <div class="q-section-head">
          <div style="display:flex;flex-direction:column;gap:3px;">
            <span class="q-section-title">系统模型设置（极速 / 思考 / 视觉三大对话池负载均衡）</span>
            <span class="q-subtle">在每张卡片内勾选 1 个或多个模型即按权重自动分流负载均衡；任一节点超时异常时，网关自动将流量无感切换至池内其余健康节点。</span>
          </div>
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-probe-primary">拨测默认对话池</button>
        </div>

        <div class="ops-tier-grid">
          ${tiers
            .map((t) => {
              const tid = t.id;
              const meta = TIER_DISPLAY_META[tid] || { title: t.name || tid, desc: '' };
              const explicitList = Array.isArray(explicitRoutes[tid]) ? explicitRoutes[tid] : [];
              const effList = Array.isArray(effectiveRoutes[tid]) ? effectiveRoutes[tid] : [];
              const checkedSet = new Set(explicitList.length ? explicitList : tid === primaryId ? effList : []);
              return `
                <div class="ops-card" style="display:flex;flex-direction:column;gap:10px;height:100%;box-sizing:border-box;" data-tier-card="${esc(tid)}">
                  <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
                    <div style="min-width:0;">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <span style="font-weight:600;font-size:14.5px;color:var(--q-text-1);">${esc(meta.title)}</span>
                        ${tid === defaultChatModel ? '<span class="q-tag" data-tone="brand">默认档</span>' : ''}
                      </div>
                      <code style="font-size:11.5px;color:var(--q-text-3);">${esc(tid)}</code>
                    </div>
                    <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-probe-tier="${esc(tid)}">在线拨测</button>
                  </div>
                  <div class="q-subtle" style="min-height:36px;">${esc(meta.desc)}</div>
                  <div class="q-subtle" style="font-size:12px;font-weight:500;color:var(--q-brand-text);" data-tier-summary="${esc(tid)}"></div>
                  <div class="ops-org-list" style="flex:1;max-height:196px;padding:6px 8px;">
                    ${pool
                      .map(
                        (p) => `
                        <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 4px;cursor:pointer;font-size:13px;">
                          <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                            <input
                              type="checkbox"
                              data-tier-node="${esc(tid)}"
                              data-node-weight="${esc(p.weight ?? 1)}"
                              value="${esc(p.id)}"
                              ${checkedSet.has(p.id) ? 'checked' : ''}
                            />
                            <span class="q-nowrap" style="font-weight:500;overflow:hidden;text-overflow:ellipsis;">${esc(p.name)}</span>
                          </span>
                          <span
                            class="q-subtle q-nowrap"
                            style="font-variant-numeric:tabular-nums;"
                            data-node-share="${esc(tid)}:${esc(p.id)}"
                          >${esc(p.weight ?? 1)}</span>
                        </label>
                      `,
                      )
                      .join('')}
                  </div>
                </div>
              `;
            })
            .join('')}
        </div>

        <!-- 同页智能升档判断小模型与多步工具并发加速 -->
        <div class="ops-card ops-card--subtle" data-testid="ops-models-step-3" style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;">
            <label style="display:flex;align-items:flex-start;gap:10px;padding:14px 16px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);cursor:pointer;">
              <input type="checkbox" name="fast_mode_ptc_default" ${fastPtcDefault ? 'checked' : ''} style="margin-top:3px;" />
              <div style="display:flex;flex-direction:column;gap:4px;">
                <div style="font-weight:600;font-size:14px;color:var(--q-text-1);">多步工具并发执行加速</div>
                <div class="q-subtle" style="font-size:12.5px;line-height:1.55;">
                  单轮自动合并连续工具调用，大幅缩短查资料、多表比对与生成文档的等待时间。
                </div>
              </div>
            </label>

            <div style="display:flex;flex-direction:column;gap:10px;padding:14px 16px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);">
              <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
                <label style="display:flex;align-items:flex-start;gap:10px;cursor:pointer;flex:1;">
                  <input type="checkbox" name="auto_thinking_upgrade" id="chk-auto-thinking-upgrade" ${autoThinkingUpgrade ? 'checked' : ''} style="margin-top:3px;" />
                  <div style="display:flex;flex-direction:column;gap:4px;">
                    <div style="font-weight:600;font-size:14px;color:var(--q-text-1);">复杂问题自动升档至「深度思考池」</div>
                    <div class="q-subtle" style="font-size:12.5px;line-height:1.55;">
                      员工在默认极速档提问时，由轻量小模型在 200ms 内预判难度；遇复杂分析自动转入深度思考池，超时零阻塞直走极速池。
                    </div>
                  </div>
                </label>
                <span class="q-status q-nowrap" data-tone="${decisionTone}" data-testid="decision-svc-status">
                  <i class="q-status__dot"></i>
                  <span>${esc(decisionStatusText)}</span>
                </span>
              </div>

              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding-top:8px;border-top:1px solid var(--q-line);">
                <span style="font-size:12.5px;font-weight:600;color:var(--q-text-2);white-space:nowrap;">智能升档判断小模型：</span>
                <select
                  class="q-input q-input--sm"
                  name="decision_pool_node"
                  id="decision-pool-node-sel"
                  data-testid="decision-pool-node-select"
                  style="flex:1;min-width:200px;"
                >
                  ${
                    hasExternalDecision
                      ? `<option value="__keep_external__" selected>保持当前独立决策服务 (${esc(decUrls[0])})</option>`
                      : ''
                  }
                  <option value="" ${!matchedDecisionPoolNode && !hasExternalDecision ? 'selected' : ''}>— 选择已接入的轻量小模型 —</option>
                  ${pool
                    .map(
                      (p) => `
                    <option value="${esc(p.id)}" ${p.id === matchedDecisionPoolNode ? 'selected' : ''}>
                      ${esc(p.name)} (${esc(p.upstream)})
                    </option>
                  `,
                    )
                    .join('')}
                </select>
                <button
                  type="button"
                  class="q-btn q-btn--secondary q-btn--sm"
                  id="btn-probe-decision"
                  data-testid="btn-probe-decision"
                >
                  测速决策模型
                </button>
              </div>
            </div>
          </div>

          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--q-line);">
            <span class="q-subtle">保存后三大对话池权重分流与智能升档配置立即在线生效。</span>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" data-testid="btn-save-model-routes">
              保存系统模型路由设置
            </button>
          </div>
        </div>
      </section>
    </form>

    <!-- 下半部分：已接入模型列表（单行一键测速 + 同地址快速补加模型） -->
    <section class="ops-section" data-testid="ops-models-step-1">
      <div class="q-section-head">
        <div style="display:flex;flex-direction:column;gap:3px;">
          <span class="q-section-title">已接入模型列表 (${pool.length})</span>
          <span class="q-subtle">支持不绑对话池直接单行点击「测速」验证连通与响应耗时；点击「+ 同地址加模型」可复用同一接口地址快速多选补加模型。</span>
        </div>
        <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-step1-add-node">+ 接入模型服务</button>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact" data-testid="ops-model-pool-table">
          <thead>
            <tr>
              <th>模型展示名称</th>
              <th>真实模型编码</th>
              <th>接口地址与鉴权</th>
              <th>思考协议</th>
              <th class="q-col-num" style="width:72px;">权重</th>
              <th style="width:140px;">连通测速</th>
              <th class="q-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            ${
              pool.length
                ? pool
                    .map((p) => {
                      const hdrKeys = Object.keys(p.headers || {});
                      const authBadges = [
                        p.has_api_key ? 'API Key' : '',
                        ...hdrKeys.map((k) => `Header:${k}`),
                      ].filter(Boolean);
                      const dialectKey = String(p.thinking_dialect || 'none');
                      const epText = p.endpoint_url || p.base_url || '';
                      return `
                    <tr class="q-row">
                      <td class="q-nowrap">
                        <div style="font-weight:600;color:var(--q-text-1);">${esc(p.name)}</div>
                        <div class="q-subtle" style="font-size:11.5px;"><code>${esc(p.id)}</code> · ${p.source === 'env' ? '预置' : '管理台接入'}</div>
                      </td>
                      <td style="max-width:210px;word-break:break-all;"><code>${esc(p.upstream)}</code></td>
                      <td style="min-width:190px;">
                        <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;" data-node-ep-text="${esc(p.id)}">${esc(epText || '默认网关上游')}</div>
                        ${authBadges.length ? `<div class="q-subtle" style="font-size:11.5px;">鉴权：${esc(authBadges.join(' · '))}</div>` : ''}
                      </td>
                      <td class="q-nowrap"><span class="q-tag">${esc(DIALECT_LABELS[dialectKey] || dialectKey)}</span></td>
                      <td class="q-col-num"><strong>${esc(p.weight ?? 1)}</strong></td>
                      <td class="q-nowrap">
                        <span class="q-subtle" style="font-size:12px;font-variant-numeric:tabular-nums;" data-node-probe-slot="${esc(p.id)}">点击右侧测速</span>
                      </td>
                      <td class="q-col-actions">
                        <div class="q-actions">
                          <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-probe-node="${esc(p.id)}">测速</button>
                          ${
                            epText
                              ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-clone-endpoint="${esc(p.id)}">+ 同地址加模型</button>`
                              : ''
                          }
                          ${
                            p.source !== 'env'
                              ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-edit-pool="${esc(p.id)}">编辑</button>
                                 <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-pool="${esc(p.id)}">删除</button>`
                              : ''
                          }
                        </div>
                      </td>
                    </tr>
                  `;
                    })
                    .join('')
                : `<tr><td colspan="7" class="q-subtle" style="text-align:center;padding:24px;">暂无已接入模型，请点击右上角「+ 接入模型服务」一键获取并多选添加。</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </section>
  `;

  const poolMap = new Map(pool.map((p) => [p.id, p]));

  // 实时计算并展示每张对话池卡片内勾选节点的流量分流百分比（如 70% / 30%）
  const refreshTierShares = (tid) => {
    const boxes = Array.from(view.querySelectorAll(`input[data-tier-node="${tid}"]`));
    const checkedBoxes = boxes.filter((cb) => cb.checked);
    const totalWeight = checkedBoxes.reduce(
      (acc, cb) => acc + Math.max(1, Number(cb.getAttribute('data-node-weight') || 1)),
      0,
    );

    boxes.forEach((cb) => {
      const nid = cb.value;
      const w = Math.max(1, Number(cb.getAttribute('data-node-weight') || 1));
      const shareEl = view.querySelector(`[data-node-share="${tid}:${nid}"]`);
      if (!shareEl) return;
      if (cb.checked && totalWeight > 0) {
        const pct = Math.round((w / totalWeight) * 100);
        shareEl.textContent = `权重 ${w} · ${pct}%`;
        shareEl.style.color = 'var(--q-brand-text)';
        shareEl.style.fontWeight = '600';
      } else {
        shareEl.textContent = `权重 ${w}`;
        shareEl.style.color = '';
        shareEl.style.fontWeight = '';
      }
    });

    const summaryEl = view.querySelector(`[data-tier-summary="${tid}"]`);
    if (summaryEl) {
      if (checkedBoxes.length > 0) {
        summaryEl.textContent =
          checkedBoxes.length > 1
            ? `已启用 ${checkedBoxes.length} 个模型按权重分流（自动故障转移）`
            : `已绑定 1 个模型直连响应`;
      } else if (tid !== primaryId) {
        summaryEl.textContent = '未单独勾选，自动复用「深度思考池」模型';
      } else {
        summaryEl.textContent = '请至少勾选 1 个模型';
      }
    }
  };

  for (const t of tiers) {
    refreshTierShares(t.id);
    view.querySelectorAll(`input[data-tier-node="${t.id}"]`).forEach((cb) => {
      cb.addEventListener('change', () => refreshTierShares(t.id));
    });
  }

  view.querySelector('#btn-step1-add-node')?.addEventListener('click', () => openPoolNodeModal(null, null));

  view.querySelector('#model-map-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const subBtn = ev.target.querySelector('button[type="submit"]');
    const poolRoutes = {};
    for (const t of tiers) {
      const checked = Array.from(view.querySelectorAll(`input[data-tier-node="${t.id}"]:checked`)).map((el) => el.value);
      poolRoutes[t.id] = checked;
    }
    if (!poolRoutes[primaryId] || poolRoutes[primaryId].length === 0) {
      toast('「深度思考池」至少需要勾选 1 个已接入模型', 'warn');
      return;
    }
    const autoUpgradeChecked = Boolean(ev.target.querySelector('input[name="auto_thinking_upgrade"]')?.checked);
    const selectedDecisionNode = String(ev.target.querySelector('#decision-pool-node-sel')?.value || '').trim();
    if (autoUpgradeChecked && !selectedDecisionNode) {
      toast('开启「复杂问题自动升档」时，请在同卡片下拉框选择智能升档判断小模型', 'warn');
      return;
    }

    if (subBtn) subBtn.disabled = true;

    // 同步绑定或清空开放网关 decision 快速决策服务节点（由服务端直接复制节点鉴权凭据或网关路由）
    if (selectedDecisionNode && selectedDecisionNode !== '__keep_external__') {
      const picked = poolMap.get(selectedDecisionNode);
      if (picked) {
        const nodeEp = String(picked.endpoint_url || picked.base_url || '').trim();
        const decRes = await api('/admin/open-services', {
          method: 'POST',
          body: {
            id: 'decision',
            bind_pool_node: picked.id,
            ...(nodeEp ? { urls: [nodeEp] } : {}),
            adapter: 'openai_structured',
            upstream_model: nodeEp ? picked.upstream : picked.id,
            health_path: '/models',
          },
        });
        if (!decRes.ok) {
          if (subBtn) subBtn.disabled = false;
          toast(decRes.error || '绑定智能升档决策小模型失败', 'danger');
          return;
        }
      }
    } else if (!selectedDecisionNode && matchedDecisionPoolNode) {
      const decClear = await api('/admin/open-services', {
        method: 'POST',
        body: {
          id: 'decision',
          bind_pool_node: '',
          urls: [],
          adapter: 'system_one',
          upstream_model: '',
          health_path: '/healthz',
        },
      });
      if (!decClear.ok) {
        if (subBtn) subBtn.disabled = false;
        toast(decClear.error || '解绑智能升档决策小模型失败', 'danger');
        return;
      }
    }

    const r = await api('/admin/model-tiers', {
      method: 'POST',
      body: {
        pool_routes: poolRoutes,
        primary_pool: poolRoutes[primaryId][0],
        fast_mode_ptc_default: Boolean(ev.target.querySelector('input[name="fast_mode_ptc_default"]')?.checked),
        auto_thinking_upgrade: autoUpgradeChecked,
      },
    });
    if (subBtn) subBtn.disabled = false;
    if (r.ok) {
      toast('系统模型路由与智能升档配置已保存生效');
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '保存系统模型设置失败', 'danger');
    }
  });

  const runProbeTier = async (tierId, triggerBtn, labelText = tierId) => {
    if (triggerBtn) triggerBtn.disabled = true;
    const slot = view.querySelector('#probe-result-slot');
    slot.innerHTML = `<div class="q-notice"><div>正在拨测 <b>${esc(labelText)}</b> 连通性与首字耗时…</div></div>`;
    const r = await api(`/admin/model-test/${encodeURIComponent(tierId)}`, { noCache: true });
    if (triggerBtn) triggerBtn.disabled = false;
    const d = r.data || {};
    if (r.ok && d.ok) {
      slot.innerHTML = `<div class="q-notice" style="color:var(--q-brand-text);"><div>${CHECK_SVG}<b>${esc(labelText)}</b> 拨测通过（耗时 ${esc(d.ms)} ms · 命中模型 ${esc(d.upstream)}）：${esc(d.snippet || 'ok')}</div></div>`;
    } else {
      slot.innerHTML = `<div class="q-notice" data-tone="danger"><div><b>${esc(labelText)}</b> 拨测异常：${esc(d.error || r.error || '上游无响应')}</div></div>`;
    }
  };

  view.querySelector('#btn-probe-primary')?.addEventListener('click', (ev) => {
    const meta = TIER_DISPLAY_META[defaultChatModel];
    void runProbeTier(defaultChatModel, ev.currentTarget, (meta && meta.title) || defaultChatModel);
  });

  view.querySelectorAll('[data-probe-tier]').forEach((btn) => {
    btn.onclick = () => {
      const tid = btn.getAttribute('data-probe-tier') || primaryId;
      const meta = TIER_DISPLAY_META[tid];
      void runProbeTier(tid, btn, (meta && meta.title) || tid);
    };
  });

  view.querySelector('#btn-probe-decision')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    const selVal = String(view.querySelector('#decision-pool-node-sel')?.value || '').trim();
    const slot = view.querySelector('#probe-result-slot');
    if (!selVal) {
      toast('请先在下拉框中选择一个轻量小模型', 'warn');
      return;
    }
    if (selVal === '__keep_external__' && decUrls[0]) {
      btn.disabled = true;
      slot.innerHTML = `<div class="q-notice">正在拨测独立决策服务连通性…</div>`;
      const pr = await api('/admin/open-services/probe', {
        method: 'POST',
        body: {
          id: 'decision',
          url: decUrls[0],
          adapter: decisionSvc?.adapter || 'system_one',
          health_path: decisionSvc?.health_path || '/healthz',
          auth_token: decisionSvc?.has_auth_token ? '******' : '',
        },
      });
      btn.disabled = false;
      const pd = pr.data || {};
      if (pr.ok && pd.ok) {
        slot.innerHTML = `<div class="q-notice" style="color:var(--q-brand-text);"><div>${CHECK_SVG}独立决策服务连通正常（HTTP ${esc(pd.status_code)} · ${esc(pd.ms)} ms）</div></div>`;
      } else {
        slot.innerHTML = `<div class="q-notice" data-tone="danger"><div>独立决策服务不可达：${esc(pd.diagnosis_zh || pr.error || '连接失败')}</div></div>`;
      }
      return;
    }
    const nodeName = poolMap.get(selVal)?.name || selVal;
    await runProbeTier(selVal, btn, `智能升档小模型（${nodeName}）`);
  });

  // 单行直接测速（无需先绑定对话池即可原地显示耗时或报错原因）
  view.querySelectorAll('[data-probe-node]').forEach((btn) => {
    btn.onclick = async () => {
      const nid = btn.getAttribute('data-probe-node');
      if (!nid) return;
      const rowSlot = view.querySelector(`[data-node-probe-slot="${nid}"]`);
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
          const epCell = view.querySelector(`[data-node-ep-text="${nid}"]`);
          if (epCell) epCell.textContent = d.resolved_base_url;
        }
        rowSlot.innerHTML = `<span style="color:var(--q-brand-text);font-weight:600;">${CHECK_SVG}${esc(d.ms)} ms</span>`;
      } else {
        const errTxt = String(d.error || r.error || '连接失败');
        rowSlot.innerHTML = `<span style="color:var(--q-danger);font-weight:500;" title="${esc(errTxt)}">${esc(errTxt.slice(0, 26))}</span>`;
      }
    };
  });

  view.querySelectorAll('[data-clone-endpoint]').forEach((btn) => {
    btn.onclick = () => {
      const id = btn.getAttribute('data-clone-endpoint');
      const found = poolMap.get(id);
      if (found) openPoolNodeModal(null, found);
    };
  });

  view.querySelectorAll('[data-edit-pool]').forEach((btn) => {
    btn.onclick = () => {
      const id = btn.getAttribute('data-edit-pool');
      const found = poolMap.get(id);
      if (found) openPoolNodeModal(found, null);
    };
  });

  view.querySelectorAll('[data-del-pool]').forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.getAttribute('data-del-pool');
      const found = poolMap.get(id);
      const ok = await confirmModal({
        title: `删除已接入模型「${found?.name || id}」？`,
        confirmText: '确认删除',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/model-pool/${encodeURIComponent(id)}`, { method: 'DELETE' });
      if (r.ok) {
        toast(`已删除模型 ${found?.name || id}`);
        void renderModels(view, toolsEl);
      } else {
        toast(r.error || '删除失败', 'danger');
      }
    };
  });
}
