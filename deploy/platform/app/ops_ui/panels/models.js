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
  none: '标准无推理开关 (none)',
  qwen3_vllm: 'Qwen3 / vLLM (enable_thinking)',
  deepseek_glm: 'DeepSeek / GLM (thinking.type)',
  openai_reasoning: 'OpenAI Reasoning (reasoning_effort)',
};

function slugifyPoolId(modelName, existingIds) {
  let base = String(modelName || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 52);
  if (!base || !/^[a-z0-9]/.test(base)) base = 'model';
  if (!existingIds.has(base)) return base;
  for (let i = 2; i < 100; i += 1) {
    const candidate = `${base.slice(0, 56)}-${i}`;
    if (!existingIds.has(candidate)) return candidate;
  }
  return `${base.slice(0, 48)}-${Date.now() % 10000}`;
}

export async function renderModels(view, toolsEl) {
  let currentPrimaryId = 'dsh-default';
  let existingPoolIds = new Set();

  const openPoolNodeModal = (existingNode = null) => {
    const isEdit = Boolean(existingNode);
    const curHeadersText = formatCustomHeadersText(existingNode?.headers);
    const curDialect = String(existingNode?.thinking_dialect || 'none');

    openModal({
      title: isEdit ? `编辑候选推理节点 · ${existingNode.name}` : '登记上游候选推理节点',
      size: 'm',
      html: `
        <form id="pool-node-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-subtle" style="line-height:1.55;">
            统一兼容内网 AI 开放平台与原生大模型服务（vLLM / Ollama / MindIE / OpenAI 兼容端点）：按原样填写接口地址与思考开关方言，同一混合思考模型挂载至「极速模式」时将自动注入关思考参数、挂载至「思考模式」时自动注入开思考参数。
          </div>
          <div class="q-field">
            <label class="q-field__label">上游接口地址（完整 Base URL 或 /chat/completions 地址，留空沿用默认网关上游）</label>
            <input class="q-input" name="endpoint_url" value="${esc(existingNode?.endpoint_url || existingNode?.base_url || '')}" placeholder="例如 http://<上游主机>:<端口>/v1" />
          </div>
          <div style="display:grid;grid-template-columns:1fr 140px;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">Bearer 调用密钥（可选，单向存储不回显）</label>
              <input class="q-input" type="password" name="api_key" autocomplete="new-password" placeholder="${existingNode?.has_api_key ? '已配置密钥，留空保持原值' : '留空表示无 Bearer 或改用下方自定义请求头'}" />
            </div>
            <div class="q-field">
              <label class="q-field__label">负载均衡权重 (1-100)</label>
              <input class="q-input" type="number" name="weight" min="1" max="100" value="${esc(existingNode?.weight ?? 1)}" required />
            </div>
          </div>
          <div class="q-field">
            <label class="q-field__label">思考开关协议方言（thinking_dialect）</label>
            <select class="q-input" name="thinking_dialect">
              <option value="none" ${curDialect === 'none' ? 'selected' : ''}>标准对话模型（不注入额外思考参数）</option>
              <option value="qwen3_vllm" ${curDialect === 'qwen3_vllm' ? 'selected' : ''}>Qwen3 / vLLM（极速关 chat_template_kwargs.enable_thinking）</option>
              <option value="deepseek_glm" ${curDialect === 'deepseek_glm' ? 'selected' : ''}>DeepSeek-V3.1+ / GLM-4.5+（极速注入 thinking.type=disabled）</option>
              <option value="openai_reasoning" ${curDialect === 'openai_reasoning' ? 'selected' : ''}>OpenAI Reasoning 兼容（极速 low / 思考 high）</option>
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">自定义鉴权 HTTP 请求头（可选，每行一条 Key: Value；****** 表示保留原值）</label>
            <textarea class="q-input" name="custom_headers" rows="3" placeholder="例如：&#10;X-App-Key: your-app-key&#10;api-key: your-secret" style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(curHeadersText)}</textarea>
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-discover-models">探测上游模型列表</button>
            <span class="q-subtle" id="discover-hint">填写上方接口地址与鉴权凭据后，可一键拉取可用模型并自动填入</span>
          </div>
          <div id="discover-result-slot"></div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">上游真实模型名</label>
              <input class="q-input" name="upstream" value="${esc(existingNode?.upstream || '')}" placeholder="例如 Qwen3-32B" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">管理台展示名称</label>
              <input class="q-input" name="name" value="${esc(existingNode?.name || '')}" placeholder="例如 千问3-32B（生产节点A）" required />
            </div>
          </div>
          <div class="q-field">
            <label class="q-field__label">池内节点标识（小写字母、数字与连字符）</label>
            <input class="q-input" name="id" value="${esc(existingNode?.id || '')}" placeholder="例如 qwen3-node-a" ${isEdit ? 'disabled' : 'required'} />
          </div>
          ${
            isEdit
              ? ''
              : `
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer;">
              <input type="checkbox" name="set_as_primary" value="1" />
              <span>保存后立即加入思考模式主力池（${esc(currentPrimaryId)}）</span>
            </label>
          `
          }
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="pool-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md">${isEdit ? '保存节点修改' : '保存候选节点'}</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        const form = el.querySelector('#pool-node-form');
        const epInput = form.querySelector('input[name="endpoint_url"]');
        const keyInput = form.querySelector('input[name="api_key"]');
        const hdrInput = form.querySelector('textarea[name="custom_headers"]');
        const upstreamInput = form.querySelector('input[name="upstream"]');
        const nameInput = form.querySelector('input[name="name"]');
        const idInput = form.querySelector('input[name="id"]');
        const discoverBtn = form.querySelector('#btn-discover-models');
        const discoverSlot = form.querySelector('#discover-result-slot');

        let lastAutoName = '';
        let lastAutoId = '';

        const applySelectedModel = (modelId) => {
          const val = String(modelId || '').trim();
          if (!val) return;
          upstreamInput.value = val;
          if (!nameInput.value.trim() || nameInput.value.trim() === lastAutoName) {
            nameInput.value = val;
            lastAutoName = val;
          }
          if (!isEdit && (!idInput.value.trim() || idInput.value.trim() === lastAutoId)) {
            const slug = slugifyPoolId(val, existingPoolIds);
            idInput.value = slug;
            lastAutoId = slug;
          }
        };

        discoverBtn.onclick = async () => {
          const baseUrl = epInput.value.trim();
          const apiKey = keyInput.value.trim();
          const headers = parseCustomHeadersText(hdrInput.value);
          if (!baseUrl) {
            discoverSlot.innerHTML = `<div class="q-notice" data-tone="danger">请先填写上游接口地址</div>`;
            epInput.focus();
            return;
          }
          discoverBtn.disabled = true;
          discoverBtn.textContent = '探测中…';
          discoverSlot.innerHTML = `<div class="q-notice">正在由服务端探测上游可用模型列表…</div>`;
          const r = await api('/admin/model-pool/discover', {
            method: 'POST',
            body: { base_url: baseUrl, api_key: apiKey, headers },
          });
          discoverBtn.disabled = false;
          discoverBtn.textContent = '探测上游模型列表';

          if (!r.ok) {
            discoverSlot.innerHTML = `<div class="q-notice" data-tone="danger">${esc(r.error || '探测失败')}</div>`;
            return;
          }
          const data = r.data || {};
          const list = Array.isArray(data.models) ? data.models : [];
          if (!list.length) {
            discoverSlot.innerHTML = `<div class="q-notice">已连通上游（耗时 ${esc(data.ms)} ms），但接口未返回模型条目，请手动填写模型名。</div>`;
            return;
          }
          discoverSlot.innerHTML = `
            <div class="q-field" style="gap:6px;">
              <label class="q-field__label">已探测到 ${list.length} 个可用模型（耗时 ${esc(data.ms)} ms），选择后自动填入下方</label>
              <select class="q-input" id="discovered-model-select">
                ${list.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join('')}
              </select>
            </div>
          `;
          const sel = discoverSlot.querySelector('#discovered-model-select');
          applySelectedModel(list[0]);
          sel.onchange = () => applySelectedModel(sel.value);
        };

        el.querySelector('#pool-cancel').onclick = closeModal;
        form.onsubmit = async (ev) => {
          ev.preventDefault();
          const submitBtn = form.querySelector('button[type="submit"]');
          if (submitBtn) submitBtn.disabled = true;
          const fd = new FormData(form);
          const poolId = isEdit ? existingNode.id : String(fd.get('id') || '').trim();
          const rawKey = String(fd.get('api_key') || '').trim();
          const payload = {
            id: poolId,
            name: String(fd.get('name') || '').trim(),
            upstream: String(fd.get('upstream') || '').trim(),
            endpoint_url: String(fd.get('endpoint_url') || '').trim(),
            weight: Number.parseInt(String(fd.get('weight') || '1'), 10) || 1,
            thinking_dialect: String(fd.get('thinking_dialect') || 'none').trim(),
            headers: parseCustomHeadersText(String(fd.get('custom_headers') || '')),
          };
          if (rawKey) {
            payload.api_key = rawKey;
          } else if (isEdit && existingNode.has_api_key) {
            payload.api_key = '******';
          }
          const r = await api(isEdit ? `/admin/model-pool/${encodeURIComponent(poolId)}` : '/admin/model-pool', {
            method: isEdit ? 'PUT' : 'POST',
            body: payload,
          });
          if (!r.ok) {
            if (submitBtn) submitBtn.disabled = false;
            toast(r.error || '保存节点失败', 'danger');
            return;
          }
          const setPrimary = !isEdit && fd.get('set_as_primary') === '1';
          if (setPrimary) {
            const sw = await api('/admin/model-tiers', {
              method: 'POST',
              body: {
                mapping: { [currentPrimaryId]: poolId },
                primary_pool: poolId,
              },
            });
            closeModal();
            if (sw.ok) {
              toast(`已登记并设为 ${currentPrimaryId} 主用节点`);
            } else {
              toast(`节点已保存，但绑定逻辑池失败：${sw.error || '请手动勾选绑定'}`, 'danger');
            }
          } else {
            closeModal();
            toast(isEdit ? `已更新节点 ${payload.name}` : `已登记候选节点 ${payload.name}`);
          }
          void renderModels(view, toolsEl);
        };
      },
    });
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-add-pool-model">+ 新增候选节点</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-models-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-models-refresh').onclick = () => renderModels(view, toolsEl);
    toolsEl.querySelector('#btn-add-pool-model').onclick = () => openPoolNodeModal(null);
  }

  const mRes = await api('/admin/model-tiers');
  const md = mRes.data || {};
  const primaryId = md.primary_id || 'dsh-default';
  const defaultChatModel = md.default_model || 'dsh-fast';
  const fastPtcDefault = md.fast_mode_ptc_default !== false;
  const autoThinkingUpgrade = Boolean(md.auto_thinking_upgrade);
  const pool = md.pool || [];
  const tiers = Array.isArray(md.tiers) && md.tiers.length
    ? md.tiers
    : [
        { id: 'dsh-fast', name: '渝电小信 · 极速模式', fallbackTier: 'dsh-default' },
        { id: 'dsh-default', name: '渝电小信 · 思考模式' },
        { id: 'dsh-vl', name: '渝电小信 · 多模态视觉池', fallbackTier: 'dsh-default' },
      ];
  currentPrimaryId = primaryId;
  existingPoolIds = new Set(pool.map((p) => p.id));
  const explicitRoutes = md.pool_routes || {};
  const effectiveRoutes = md.effective_routes || {};
  const mapping = md.mapping || {};
  const curPrimaryPool = mapping[primaryId] || (pool[0] && pool[0].id) || '';
  const curBackupPool = md.backup_pool || '';

  view.innerHTML = `
    <section class="ops-section">
      <div class="q-section-head">
        <div>
          <span class="q-section-title">极速 / 思考双档逻辑模型池与多节点负载均衡</span>
          <span class="q-subtle" style="margin-left:8px;">当前工作台默认档位：<code>${esc(defaultChatModel)}</code></span>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-probe-primary">一键在线拨测 (${esc(defaultChatModel)})</button>
          <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-swap-backup" ${!curBackupPool || curBackupPool === curPrimaryPool ? 'disabled' : ''}>
            一键主备热切换
          </button>
        </div>
      </div>

      <div id="probe-result-slot"></div>

      <form id="model-map-form" style="display:flex;flex-direction:column;gap:14px;">
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;">
          ${tiers
            .map((t) => {
              const tid = t.id;
              const explicitList = Array.isArray(explicitRoutes[tid]) ? explicitRoutes[tid] : [];
              const effList = Array.isArray(effectiveRoutes[tid]) ? effectiveRoutes[tid] : [];
              const checkedSet = new Set(explicitList.length ? explicitList : tid === primaryId ? effList : []);
              const modeHint =
                tid === 'dsh-fast'
                  ? '工作台默认档：对混合推理节点自动注入关闭思考参数，首字秒回'
                  : tid === 'dsh-default'
                    ? '深度推理档：自动开启思维链推理，处理复杂长文审校与跨表规划'
                    : '图像与扫描件多模态理解池';
              const inheritedHint =
                !explicitList.length && t.inherited_from
                  ? `未单独勾选节点，当前自动回退复用 ${t.inherited_from}（按档位注入思考开关）`
                  : `已绑定 ${effList.length} 个负载均衡节点`;
              return `
                <div class="ops-card" style="display:flex;flex-direction:column;gap:10px;">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                    <div>
                      <div style="display:flex;align-items:center;gap:6px;">
                        <span style="font-weight:600;font-size:14.5px;color:var(--q-text-1);">${esc(t.name)}</span>
                        ${tid === defaultChatModel ? '<span class="q-tag">默认档</span>' : ''}
                      </div>
                      <code style="font-size:12px;color:var(--q-text-3);">${esc(tid)}</code>
                    </div>
                    <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-probe-tier="${esc(tid)}">拨测</button>
                  </div>
                  <div class="q-subtle">${esc(modeHint)}</div>
                  <div class="q-subtle" style="font-size:12px;">${esc(inheritedHint)}</div>
                  <div class="ops-org-list" style="max-height:168px;padding:6px 8px;">
                    ${pool
                      .map(
                        (p) => `
                        <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 4px;cursor:pointer;font-size:13px;">
                          <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                            <input type="checkbox" data-tier-node="${esc(tid)}" value="${esc(p.id)}" ${checkedSet.has(p.id) ? 'checked' : ''} />
                            <span class="q-nowrap" style="font-weight:500;">${esc(p.name)}</span>
                          </span>
                          <span class="q-subtle q-nowrap">权重 ${esc(p.weight ?? 1)}</span>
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

        <div class="ops-card ops-card--subtle" style="display:flex;flex-direction:column;gap:12px;">
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;">
            <label style="display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);cursor:pointer;">
              <input type="checkbox" name="fast_mode_ptc_default" ${fastPtcDefault ? 'checked' : ''} style="margin-top:3px;" />
              <div>
                <div style="font-weight:600;font-size:13.5px;color:var(--q-text-1);">极速档默认开启并发工具加速（批量工具编排）</div>
                <div class="q-subtle" style="font-size:12px;">开启后，极速模式在单轮沙箱脚本内串联多步工具调用，显著降低多轮往返时延</div>
              </div>
            </label>
            <label style="display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);cursor:pointer;">
              <input type="checkbox" name="auto_thinking_upgrade" ${autoThinkingUpgrade ? 'checked' : ''} style="margin-top:3px;" />
              <div>
                <div style="font-weight:600;font-size:13.5px;color:var(--q-text-1);">启用 decision System-One 前置自动升档</div>
                <div class="q-subtle" style="font-size:12px;">当开放网关已配置健康 <code>decision</code> 节点时，200ms 超时内评估 <code>need_thinking &gt; 0.85</code> 自动转思考模式（超时或未配 0ms 直走极速档）</div>
              </div>
            </label>
          </div>

          <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--q-line);">
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;flex:1;min-width:260px;">
              <span style="font-weight:600;font-size:14px;">热备灾备节点：</span>
              <select class="q-input" name="backup_pool" style="max-width:340px;">
                <option value="">— 暂不指定热备节点 —</option>
                ${pool
                  .map(
                    (p) => `
                  <option value="${esc(p.id)}" ${p.id === curBackupPool ? 'selected' : ''}>
                    ${esc(p.name)} (${esc(p.upstream)})
                  </option>
                `,
                  )
                  .join('')}
              </select>
              <span class="q-subtle">修改节点权重、思考方言或切换主备后立即在线生效。</span>
            </div>
            <button type="submit" class="q-btn q-btn--primary q-btn--md">保存模型池路由与策略</button>
          </div>
        </div>
      </form>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">候选推理节点池 (${pool.length})</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th>展示名称</th>
              <th>池内标识</th>
              <th>真实上游模型名</th>
              <th>思考开关方言</th>
              <th style="min-width:180px;">接口地址与鉴权头</th>
              <th class="q-col-center" style="width:72px;">权重</th>
              <th style="width:104px;">来源</th>
              <th class="q-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            ${pool
              .map((p) => {
                const hdrKeys = Object.keys(p.headers || {});
                const authBadges = [
                  p.has_api_key ? 'Bearer' : '',
                  ...hdrKeys.map((k) => `Header:${k}`),
                ].filter(Boolean);
                const dialectKey = String(p.thinking_dialect || 'none');
                return `
              <tr class="q-row">
                <td class="q-nowrap" style="font-weight:500;">${esc(p.name)}</td>
                <td class="q-nowrap"><code>${esc(p.id)}</code></td>
                <td style="max-width:220px;word-break:break-all;"><code>${esc(p.upstream)}</code></td>
                <td class="q-nowrap"><span class="q-tag">${esc(DIALECT_LABELS[dialectKey] || dialectKey)}</span></td>
                <td style="min-width:180px;">
                  <div class="q-subtle">${esc(p.endpoint_url || p.base_url || '默认网关上游')}</div>
                  ${authBadges.length ? `<div class="q-subtle" style="font-size:11.5px;">鉴权：${esc(authBadges.join(' · '))}</div>` : ''}
                </td>
                <td class="q-col-center"><span class="q-tag">${esc(p.weight ?? 1)}</span></td>
                <td class="q-nowrap"><span class="q-tag">${p.source === 'env' ? '系统预置' : '管理台添加'}</span></td>
                <td class="q-col-actions">
                  <div class="q-actions">
                    ${
                      p.source !== 'env'
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-pool="${esc(p.id)}">编辑</button>
                           <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-pool="${esc(p.id)}">移除</button>`
                        : `<span class="q-subtle">系统托管</span>`
                    }
                  </div>
                </td>
              </tr>
            `;
              })
              .join('')}
          </tbody>
        </table>
      </div>
    </section>
  `;

  const poolMap = new Map(pool.map((p) => [p.id, p]));
  const primaryDisplay = poolMap.get(curPrimaryPool)?.name || curPrimaryPool;
  const backupDisplay = poolMap.get(curBackupPool)?.name || curBackupPool;

  view.querySelector('#model-map-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const subBtn = ev.target.querySelector('button[type="submit"]');
    const poolRoutes = {};
    for (const t of tiers) {
      const checked = Array.from(view.querySelectorAll(`input[data-tier-node="${t.id}"]:checked`)).map((el) => el.value);
      poolRoutes[t.id] = checked;
    }
    if (!poolRoutes[primaryId] || poolRoutes[primaryId].length === 0) {
      toast(`思考主力池 ${primaryId} 至少需勾选 1 个上游节点`, 'warn');
      return;
    }
    if (subBtn) subBtn.disabled = true;
    const fd = new FormData(ev.target);
    const nextBackup = String(fd.get('backup_pool') || '').trim();
    const r = await api('/admin/model-tiers', {
      method: 'POST',
      body: {
        pool_routes: poolRoutes,
        primary_pool: poolRoutes[primaryId][0],
        backup_pool: nextBackup,
        fast_mode_ptc_default: Boolean(ev.target.querySelector('input[name="fast_mode_ptc_default"]')?.checked),
        auto_thinking_upgrade: Boolean(ev.target.querySelector('input[name="auto_thinking_upgrade"]')?.checked),
      },
    });
    if (subBtn) subBtn.disabled = false;
    if (r.ok) {
      toast('极速/思考两档模型路由与自动升档策略已保存生效');
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '保存模型池配置失败', 'danger');
    }
  });

  view.querySelector('#btn-swap-backup')?.addEventListener('click', async () => {
    const ok = await confirmModal({
      title: '执行一键主备热切换？',
      body: `将立即把思考主力池流量从「${primaryDisplay}」切换至热备节点「${backupDisplay}」，在线员工无感知无缝衔接。`,
      confirmText: '确认热切换',
    });
    if (!ok) return;
    const r = await api('/admin/model-swap', { method: 'POST', body: {} });
    if (r.ok) {
      const nextName = poolMap.get(r.data.primary_pool)?.name || r.data.primary_pool;
      toast(`已完成热切换：当前主用为「${nextName}」`);
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '主备热切换失败', 'danger');
    }
  });

  const runProbeTier = async (tierId, triggerBtn) => {
    if (triggerBtn) triggerBtn.disabled = true;
    const slot = view.querySelector('#probe-result-slot');
    slot.innerHTML = `<div class="q-notice">正在向逻辑模型池 <code>${esc(tierId)}</code> 发送真实对话拨测请求…</div>`;
    const r = await api(`/admin/model-test/${encodeURIComponent(tierId)}`, { noCache: true });
    if (triggerBtn) triggerBtn.disabled = false;
    const d = r.data || {};
    if (r.ok && d.ok) {
      slot.innerHTML = `<div class="q-notice">逻辑池 <code>${esc(tierId)}</code> 在线拨测通过（耗时 ${esc(d.ms)} ms · 命中上游 ${esc(d.upstream)}）：${esc(d.snippet || 'ok')}</div>`;
    } else {
      slot.innerHTML = `<div class="q-notice" data-tone="danger">逻辑池 <code>${esc(tierId)}</code> 在线拨测异常：${esc(d.error || r.error || '上游无响应')}</div>`;
    }
  };

  view.querySelector('#btn-probe-primary')?.addEventListener('click', (ev) => {
    void runProbeTier(defaultChatModel, ev.currentTarget);
  });

  view.querySelectorAll('[data-probe-tier]').forEach((btn) => {
    btn.onclick = () => {
      const tid = btn.getAttribute('data-probe-tier') || primaryId;
      void runProbeTier(tid, btn);
    };
  });

  view.querySelectorAll('[data-edit-pool]').forEach((btn) => {
    btn.onclick = () => {
      const id = btn.getAttribute('data-edit-pool');
      const found = poolMap.get(id);
      if (found) openPoolNodeModal(found);
    };
  });

  view.querySelectorAll('[data-del-pool]').forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.getAttribute('data-del-pool');
      const ok = await confirmModal({
        title: `移除候选节点「${id}」？`,
        confirmText: '确认移除',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/model-pool/${encodeURIComponent(id)}`, { method: 'DELETE' });
      if (r.ok) {
        toast(`已移除候选节点 ${id}`);
        void renderModels(view, toolsEl);
      } else {
        toast(r.error || '移除失败', 'danger');
      }
    };
  });
}
