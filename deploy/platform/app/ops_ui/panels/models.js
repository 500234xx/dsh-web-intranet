import {
  BASE,
  api,
  closeDrawer,
  closeModal,
  confirmModal,
  copyText,
  esc,
  fmtDateTime,
  helpTip,
  mountKvEditor,
  mountListEditor,
  openDrawer,
  openJevDebugDrawer,
  openModal,
  switchPanel,
  syncSubTabHash,
  toast,
} from '../core.js';

const REASONING_EFFORT_OPTIONS = [
  { value: '', label: '透传默认（不注入参数）' },
  { value: 'none', label: '关闭思考（none）' },
  { value: 'minimal', label: '极简推理（minimal）' },
  { value: 'low', label: '轻度推理（low）' },
  { value: 'medium', label: '标准推理（medium）' },
  { value: 'high', label: '深度推理（high）' },
  { value: 'xhigh', label: '超深度推理（xhigh）' },
];

const EFFORT_LABELS = {
  '': '透传默认',
  none: '关闭思考 (none)',
  minimal: '极简 (minimal)',
  low: '轻度 (low)',
  medium: '标准 (medium)',
  high: '深度 (high)',
  xhigh: '超深度 (xhigh)',
};

const ROUTING_STRATEGY_LABELS = {
  'prefix-affinity': '会话前缀粘滞（缓存优先）',
  'simple-shuffle': '加权随机分流',
  'priority-failover': '主备故障转移',
  'least-busy': '最少在途优先',
  'latency-based-routing': '低延迟优先',
};

const SCOPE_LABELS = {
  '*': '全部服务',
  agent: '智能体对话 (agent)',
  decision: '快速决策 (decision)',
  doc: '文档与OFD处理 (doc)',
  library: '个人资料库 (library)',
  directory: '能力目录名录 (directory)',
  idp: '人员名录 (idp)',
  llm: '模型网关 (llm)',
  automation: '自动唤醒 (automation)',
  vision: '视觉与OCR (vision)',
  speech: '语音与声纹分离 (speech)',
  image: '图像生成 (image)',
  embedding: '向量重排 (embedding)',
};

const CHECK_SVG =
  '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:3px;"><path d="M20 6 9 17l-5-5"/></svg>';

function scopeLabel(code) {
  return SCOPE_LABELS[code] || code;
}

function openIssuedAutomationKeyModal(item, rawKey) {
  const scopesText = (item.scopes || []).map(scopeLabel).join('、') || '默认范围';
  const subjText = (item.subjects || ['*']).join(', ');
  openModal({
    title: '外部接入密钥已签发',
    size: 'm',
    dismissible: false,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-muted" style="line-height:1.6;">
          调用方 <b>${esc(item.name)}</b>（范围：<b>${esc(scopesText)}</b> · 人员边界：<code>${esc(subjText)}</code>）密钥已生成。服务端仅存单向哈希，<b>明文密钥仅显示一次</b>，请立即复制妥善保存：
        </div>
        <div class="ops-token-box" id="issued-automation-key">${esc(rawKey)}</div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--md" id="btn-copy-auto-key">复制密钥</button>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="btn-ack-auto-key">我已复制保存，关闭窗口</button>
        </div>
      </div>
    `,
    onMount: (el) => {
      el.querySelector('#btn-copy-auto-key').onclick = () => void copyText(rawKey, '接入密钥已复制至剪贴板');
      el.querySelector('#btn-ack-auto-key').onclick = closeModal;
    },
  });
}

function openCurlExamplesModal(openBase, keyItem) {
  const scopes = new Set(Array.isArray(keyItem?.scopes) ? keyItem.scopes : ['*']);
  const prefixHint = keyItem?.prefix ? `${keyItem.prefix}********` : 'ak-<替换为您的密钥>';
  const llmSnippet = `curl -X POST "${openBase}/llm/v1/chat/completions" \\
  -H "Authorization: Bearer ${prefixHint}" \\
  -H "Content-Type: application/json" \\
  -d '{"model":"dsh-fast","messages":[{"role":"user","content":"请用一句话概述今日值班重点"}]}'`;
  const docSnippet = `curl -X POST "${openBase}/doc/convert" \\
  -H "Authorization: Bearer ${prefixHint}" \\
  -F "file=@./红头通知.ofd" -F "target_format=pdf" -o 红头通知.pdf`;
  const decSnippet = `curl -X POST "${openBase}/decision/evaluate" \\
  -H "Authorization: Bearer ${prefixHint}" \\
  -H "Content-Type: application/json" \\
  -d '{"state":{"text":"申请紧急抢修消缺"},"questions":{"urgent":{"type":"noul","instructions":"是否紧急消缺"}}}'`;
  const agentSnippet = `curl -X POST "${openBase}/agent/chat" \\
  -H "Authorization: Bearer ${prefixHint}" \\
  -H "Content-Type: application/json" \\
  -d '{"username":"zhangsan","preset_id":"standard","message":"整理本周工作要点","async":true}'`;

  openModal({
    title: `调用代码示例 · ${keyItem?.name || '开放网关'}`,
    size: 'l',
    html: `
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="q-subtle">已授权范围：${(keyItem?.scopes || ['*']).map((s) => scopeLabel(s)).join('、')} · 速率限制：${keyItem?.rpm_limit ? `${keyItem.rpm_limit} 次/分` : '不限'} · 日配额：${keyItem?.daily_limit ? `${keyItem.daily_limit} 次/日` : '不限'}</div>
        ${
          scopes.has('*') || scopes.has('llm')
            ? `
          <div class="ops-card ops-card--subtle" style="padding:12px;display:flex;flex-direction:column;gap:6px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong>OpenAI 兼容大模型网关 (/llm/v1)</strong>
              <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-copy-snippet="llm">复制</button>
            </div>
            <pre style="margin:0;font-family:var(--q-font-mono);font-size:12px;white-space:pre-wrap;word-break:break-all;">${esc(llmSnippet)}</pre>
          </div>
        `
            : ''
        }
        <div class="ops-card ops-card--subtle" style="padding:12px;display:flex;flex-direction:column;gap:6px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>文档转换服务 (/doc/convert)</strong>
            <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-copy-snippet="doc">复制</button>
          </div>
          <pre style="margin:0;font-family:var(--q-font-mono);font-size:12px;white-space:pre-wrap;word-break:break-all;">${esc(docSnippet)}</pre>
        </div>
        <div class="ops-card ops-card--subtle" style="padding:12px;display:flex;flex-direction:column;gap:6px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>快速决策 (/decision/evaluate)</strong>
            <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-copy-snippet="dec">复制</button>
          </div>
          <pre style="margin:0;font-family:var(--q-font-mono);font-size:12px;white-space:pre-wrap;word-break:break-all;">${esc(decSnippet)}</pre>
        </div>
        <div class="ops-card ops-card--subtle" style="padding:12px;display:flex;flex-direction:column;gap:6px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong>异步智能体对话 (/agent/chat)</strong>
            <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-copy-snippet="agent">复制</button>
          </div>
          <pre style="margin:0;font-family:var(--q-font-mono);font-size:12px;white-space:pre-wrap;word-break:break-all;">${esc(agentSnippet)}</pre>
        </div>
      </div>
    `,
    onMount: (el) => {
      const map = { llm: llmSnippet, doc: docSnippet, dec: decSnippet, agent: agentSnippet };
      el.querySelectorAll('[data-copy-snippet]').forEach((b) => {
        b.onclick = () => void copyText(map[b.getAttribute('data-copy-snippet')] || '', 'cURL 示例已复制');
      });
    },
  });
}

let activeOrchTab = 'tiers'; // 'tiers' | 'playground' | 'keys'

export async function renderModels(view, toolsEl, opts = {}) {
  if (opts.tab && ['tiers', 'playground', 'keys'].includes(opts.tab)) {
    activeOrchTab = opts.tab;
  } else if (opts.tab === 'slots') {
    activeOrchTab = 'tiers';
  }

  const paintTopbarTools = () => {
    if (!toolsEl) return;
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="orch-goto-resources">前往服务与模型</button>
      ${activeOrchTab === 'tiers' ? '<button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-add-tier-def-top">+ 新增模型档位</button>' : ''}
      ${activeOrchTab === 'keys' ? '<button type="button" class="q-btn q-btn--primary q-btn--sm" id="orch-issue-key-btn-top">+ 签发接入密钥</button>' : ''}
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-models-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-models-refresh').onclick = () => void renderModels(view, toolsEl);
    toolsEl.querySelector('#orch-goto-resources').onclick = () => void switchPanel('resources', { pushHistory: true });
    toolsEl.querySelector('#btn-add-tier-def-top')?.addEventListener('click', () => {
      const trigger = view.querySelector('#btn-add-tier-def');
      if (trigger) trigger.click();
    });
    toolsEl.querySelector('#orch-issue-key-btn-top')?.addEventListener('click', () => {
      const trigger = view.querySelector('#orch-issue-key-btn');
      if (trigger) trigger.click();
    });
  };
  paintTopbarTools();

  const [mRes, openRes, keyRes] = await Promise.all([
    api('/admin/model-tiers', { noCache: true }),
    api('/admin/open-services', { noCache: true }),
    api('/admin/automation-keys', { noCache: true }),
  ]);
  if (!view.isConnected) return;

  const md = mRes.data || {};
  const primaryId = md.primary_id || 'dsh-default';
  const defaultChatModel = md.default_model || 'dsh-fast';
  const fastPtcDefault = md.fast_mode_ptc_default !== false;
  const s1Router = md.system_one_router || {};
  const autoThinkingUpgrade = Boolean(s1Router.enabled ?? md.auto_thinking_upgrade);
  const gwRes = md.gateway_resilience || {
    timeout_sec: 180,
    num_retries: 2,
    allowed_fails: 2,
    cooldown_sec: 15,
    ptc_timeout_sec: 300,
    compact_threshold_pct: 82,
    compact_retain_pct: 8,
    compact_summary_tier: '',
    spill_max_inline_tokens: 0,
  };
  const pool = Array.isArray(md.pool) ? md.pool : [];
  const rawTiers = Array.isArray(md.tiers) ? md.tiers.filter((t) => t && t.id) : [];
  const tiers = [...rawTiers].sort(
    (a, b) => (Number(a.sort_order ?? 100) - Number(b.sort_order ?? 100)) || String(a.id).localeCompare(String(b.id)),
  );
  const poolMap = new Map(pool.map((p) => [p.id, p]));
  const explicitRoutes = md.pool_routes || {};
  const effectiveRoutes = md.effective_routes || {};

  const openServices = Array.isArray(openRes.data?.services) ? openRes.data.services : [];
  const decisionSvc = openServices.find((s) => s && s.id === 'decision') || null;
  const decUrls = Array.isArray(decisionSvc?.urls) ? decisionSvc.urls : [];

  let keyItems = Array.isArray(keyRes.data?.items) ? keyRes.data.items : [];
  const openBase = keyRes.data?.open_gateway_base || `${location.origin}${BASE}/api/open/v1`;
  const availableScopes = openServices.map((s) => s.id);

  const decisionTone =
    decisionSvc?.status === 'online'
      ? 'ok'
      : decisionSvc?.status === 'unconfigured' || !decisionSvc || !decUrls.length
        ? 'idle'
        : 'danger';
  const decisionStatusText =
    decisionSvc?.status === 'online'
      ? `在线 · TypeSafe Jev (${decUrls.length} 实例)`
      : !decUrls.length || decisionSvc?.status === 'unconfigured' || !decisionSvc
        ? '未配置 Jev 实例地址'
        : 'Jev 实例不可达';

  const tierTitleById = new Map(tiers.map((t) => [t.id, t.name || t.id]));

  const openTierDefDrawer = (editTier = null) => {
    const isEdit = Boolean(editTier);
    const curNodes = Array.isArray(editTier?.nodes) ? editTier.nodes : [];
    const nodeWeightMap = new Map(
      curNodes.filter((n) => n && n.id).map((n) => [String(n.id), Math.max(1, Number(n.weight ?? 1))]),
    );
    const otherTiers = tiers.filter((t) => !isEdit || t.id !== editTier.id);
    const curEffort = String(editTier?.reasoning_effort ?? '');

    openDrawer({
      eyebrow: '动态逻辑模型档位',
      title: isEdit ? `配置模型档位 · ${editTier.name || editTier.id}` : '新增逻辑模型档位',
      size: 'm',
      html: `
        <form id="tier-def-form" style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:end;">
            <div class="q-field">
              <label class="q-field__label">档位英文标识 ${helpTip('唯一逻辑模型名，如 dsh-fast、dsh-default、dsh-memory。创建后不可更改。')}</label>
              <input class="q-input" name="id" value="${esc(editTier?.id || '')}" placeholder="例如：dsh-code" ${isEdit ? 'disabled' : 'required'} style="font-family:var(--q-font-mono);" />
            </div>
            <div class="q-field">
              <label class="q-field__label">管理台名称</label>
              <input class="q-input" name="name" value="${esc(editTier?.name || '')}" placeholder="例如：代码辅助池" required />
            </div>
          </div>

          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:end;">
            <div class="q-field">
              <label class="q-field__label">工作台短名 ${helpTip('展示在员工工作台对话输入栏模型胶囊中的简短名称，如「极速」「思考」。')}</label>
              <input class="q-input" name="short_name" value="${esc(editTier?.short_name || '')}" placeholder="例如：代码" />
            </div>
            <div class="q-field">
              <label class="q-field__label">排序值</label>
              <input class="q-input" type="number" name="sort_order" value="${esc(editTier?.sort_order ?? (tiers.length + 1) * 10)}" />
            </div>
          </div>

          <div class="q-field">
            <label class="q-field__label">档位用途说明</label>
            <input class="q-input" name="description" value="${esc(editTier?.description || '')}" placeholder="简要说明该档位适用场景" />
          </div>

          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;align-items:end;">
            <div class="q-field">
              <label class="q-field__label">负载策略</label>
              <select class="q-input q-input--sm" name="routing_strategy">
                <option value="prefix-affinity" ${editTier?.routing_strategy === 'prefix-affinity' ? 'selected' : ''}>会话前缀粘滞（缓存优先）</option>
                <option value="simple-shuffle" ${(editTier?.routing_strategy || 'simple-shuffle') === 'simple-shuffle' ? 'selected' : ''}>加权随机分流</option>
                <option value="priority-failover" ${editTier?.routing_strategy === 'priority-failover' ? 'selected' : ''}>主备故障转移</option>
                <option value="least-busy" ${editTier?.routing_strategy === 'least-busy' ? 'selected' : ''}>最少在途优先</option>
                <option value="latency-based-routing" ${editTier?.routing_strategy === 'latency-based-routing' ? 'selected' : ''}>低延迟优先</option>
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">
                推理强度 (reasoning_effort)
                ${helpTip('采用协议级标准思考控制（严禁 Prompt 拼接）：网关按绑定节点的思考控制协议自动下发对应参数，遇上游 400/422 逐字段有序降级并缓存，确保不中断。')}
              </label>
              <select class="q-input q-input--sm" name="reasoning_effort">
                ${REASONING_EFFORT_OPTIONS.map(
                  (op) => `<option value="${esc(op.value)}" ${curEffort === op.value ? 'selected' : ''}>${esc(op.label)}</option>`,
                ).join('')}
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">
                思考预算上限 (Token，选填)
                ${helpTip('可选协议级思考 Token 上限（如 2048、4096），留空或 0 表示不限；仅对开启思考的档位按引擎协议下发 thinking_budget / budget_tokens，不支持该字段的上游自动无损剥离。')}
              </label>
              <input class="q-input q-input--sm" type="number" min="0" max="65536" step="1" name="thinking_budget" value="${esc(editTier?.thinking_budget || '')}" placeholder="不限（留空或 0）" />
            </div>
            <div class="q-field">
              <label class="q-field__label">空池回退档位</label>
              <select class="q-input q-input--sm" name="fallbackTier">
                <option value="">不回退</option>
                ${otherTiers
                  .map((ot) => `<option value="${esc(ot.id)}" ${editTier?.fallbackTier === ot.id ? 'selected' : ''}>${esc(ot.name || ot.id)} (${esc(ot.id)})</option>`)
                  .join('')}
              </select>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;">
              <input type="checkbox" name="enabled" ${editTier?.enabled !== false ? 'checked' : ''} />
              <span>启用该档位</span>
            </label>
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;">
              <input type="checkbox" name="visible_in_chat" ${editTier?.visible_in_chat !== false ? 'checked' : ''} />
              <span>在工作台对话胶囊可见</span>
            </label>
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;">
              <input type="checkbox" name="is_default" ${editTier?.is_default ? 'checked' : ''} />
              <span>设为员工默认对话档</span>
            </label>
            <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;">
              <input type="checkbox" name="ptc_enabled" ${editTier?.ptc_enabled ? 'checked' : ''} />
              <span>默认叠加多工具并发加速</span>
            </label>
          </div>

          <div class="q-field">
            <span class="q-field__label">绑定资源库算力节点与权重 ${helpTip('勾选纳入该档位的模型节点（来源于「服务与模型」），可单独设定 1-100 的分流权重。')}</span>
            <div class="ops-struct-table-wrap">
              <table class="q-table q-table--compact ops-struct-table">
                <thead>
                  <tr>
                    <th style="width:44px;">启用</th>
                    <th>模型名称</th>
                    <th>真实模型编码</th>
                    <th style="width:110px;">权重 (1-100)</th>
                  </tr>
                </thead>
                <tbody>
                  ${
                    pool.length
                      ? pool
                          .map((p) => {
                            const checked = nodeWeightMap.has(p.id);
                            const wVal = nodeWeightMap.get(p.id) ?? Math.max(1, Number(p.weight ?? 10));
                            return `
                              <tr class="q-row">
                                <td><input type="checkbox" data-tier-def-node="${esc(p.id)}" ${checked ? 'checked' : ''} /></td>
                                <td><strong>${esc(p.name)}</strong></td>
                                <td><code style="font-size:11.5px;">${esc(p.upstream)}</code></td>
                                <td><input class="q-input q-input--sm" type="number" min="1" max="100" data-tier-def-weight="${esc(p.id)}" value="${esc(wVal)}" /></td>
                              </tr>
                            `;
                          })
                          .join('')
                      : '<tr><td colspan="4" class="q-subtle" style="padding:12px;text-align:center;">请先在「服务与模型」接入大模型节点</td></tr>'
                  }
                </tbody>
              </table>
            </div>
          </div>

          <div class="q-field">
            <span class="q-field__label">附加请求体参数 (extra_body) ${helpTip('注入固定 JSON 键值对，例如 temperature、top_p 等；具体节点的私有请求参数可在资源库中配置。')}</span>
            <div id="tier-extra-body-editor"></div>
          </div>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="tier-def-cancel">取消</button>
        <button type="submit" form="tier-def-form" class="q-btn q-btn--primary q-btn--md" id="tier-def-save">保存并生效</button>
      `,
      onMount: (root) => {
        root.querySelector('#tier-def-cancel')?.addEventListener('click', closeDrawer);
        const extraBodyEditor = mountKvEditor(root.querySelector('#tier-extra-body-editor'), editTier?.extra_body || {}, {
          keyLabel: '参数键名',
          valLabel: '参数值（支持 JSON 或字符串）',
          addLabel: '添加请求体参数',
          keyPlaceholder: '例如：temperature',
          valPlaceholder: '例如：0.2',
          emptyText: '暂无额外参数',
          preserveMasked: false,
        });

        root.querySelector('#tier-def-form')?.addEventListener('submit', async (ev) => {
          ev.preventDefault();
          const formEl = ev.currentTarget;
          const fd = new FormData(formEl);
          const tid = isEdit ? editTier.id : String(fd.get('id') || '').trim().toLowerCase();
          if (!tid) {
            toast('请填写档位英文标识', 'warn');
            return;
          }
          const nodes = [];
          root.querySelectorAll('[data-tier-def-node]:checked').forEach((cb) => {
            const nid = cb.getAttribute('data-tier-def-node');
            const wInp = root.querySelector(`[data-tier-def-weight="${nid}"]`);
            const w = Math.max(1, Math.min(100, Number.parseInt(String(wInp?.value || '10'), 10) || 10));
            if (nid) nodes.push({ id: nid, weight: w });
          });
          const rawExtra = extraBodyEditor.getObject();
          const parsedExtra = {};
          for (const [ek, evVal] of Object.entries(rawExtra)) {
            const s = String(evVal ?? '').trim();
            if (s === 'true') parsedExtra[ek] = true;
            else if (s === 'false') parsedExtra[ek] = false;
            else if (/^-?\d+(\.\d+)?$/.test(s)) parsedExtra[ek] = Number(s);
            else if ((s.startsWith('{') && s.endsWith('}')) || (s.startsWith('[') && s.endsWith(']'))) {
              try {
                parsedExtra[ek] = JSON.parse(s);
              } catch {
                parsedExtra[ek] = s;
              }
            } else {
              parsedExtra[ek] = evVal;
            }
          }

          const saveBtn = root.querySelector('#tier-def-save');
          if (saveBtn) saveBtn.disabled = true;
          const payload = {
            tier: {
              id: tid,
              name: String(fd.get('name') || tid).trim(),
              short_name: String(fd.get('short_name') || '').trim(),
              description: String(fd.get('description') || '').trim(),
              sort_order: Number.parseInt(String(fd.get('sort_order') || '10'), 10) || 10,
              enabled: Boolean(formEl.querySelector('input[name="enabled"]')?.checked),
              visible_in_chat: Boolean(formEl.querySelector('input[name="visible_in_chat"]')?.checked),
              is_default: Boolean(formEl.querySelector('input[name="is_default"]')?.checked),
              ptc_enabled: Boolean(formEl.querySelector('input[name="ptc_enabled"]')?.checked),
              routing_strategy: String(fd.get('routing_strategy') || 'simple-shuffle'),
              reasoning_effort: String(fd.get('reasoning_effort') ?? '').trim(),
              thinking_budget: Math.max(0, Number.parseInt(String(fd.get('thinking_budget') || '0'), 10) || 0),
              fallbackTier: String(fd.get('fallbackTier') || '').trim(),
              nodes,
              extra_body: parsedExtra,
            },
          };
          const r = await api('/admin/model-tiers/defs', { method: 'POST', body: payload });
          if (saveBtn) saveBtn.disabled = false;
          if (!r.ok) {
            toast(r.error || '保存模型档位失败', 'danger');
            return;
          }
          closeDrawer();
          toast(`已保存模型档位「${payload.tier.name}」并实时生效`);
          void renderModels(view, toolsEl);
        });
      },
    });
  };

  const s1SourceSet = new Set(Array.isArray(s1Router.source_tiers) ? s1Router.source_tiers : ['dsh-fast']);
  const s1TargetTier = String(s1Router.target_tier || 'dsh-default');
  const s1TimeoutMs = Number(s1Router.timeout_ms ?? 250);
  const s1Threshold = Number(s1Router.threshold ?? 0.5);
  const s1RulePrompt = String(s1Router.rule_prompt || '判断请求是否属于复杂推理、长文档综合分析或多表比对，需要转入深度思考档位');

  view.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
      <div class="q-seg" role="tablist" aria-label="路由与编排切换" style="align-self:flex-start;">
        <button type="button" role="tab" aria-selected="${activeOrchTab === 'tiers' ? 'true' : 'false'}" class="q-seg__item" data-orch-tab="tiers">逻辑档位与前置路由</button>
        <button type="button" role="tab" aria-selected="${activeOrchTab === 'playground' ? 'true' : 'false'}" class="q-seg__item" data-orch-tab="playground">在线对话与 A/B 沙箱</button>
        <button type="button" role="tab" aria-selected="${activeOrchTab === 'keys' ? 'true' : 'false'}" class="q-seg__item" data-orch-tab="keys">外部调用密钥 (${keyItems.length})</button>
      </div>
    </div>
    <div id="probe-result-slot"></div>

    <div data-orch-pane="tiers" ${activeOrchTab === 'tiers' ? '' : 'hidden'} style="display:flex;flex-direction:column;gap:20px;">
      <!-- 1. 请求流向拓扑条 + 网关韧性熔断 -->
      <section class="ops-card" style="padding:18px 22px;display:flex;flex-direction:column;gap:14px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:6px;">
            <h3 style="margin:0;font-size:15.5px;font-weight:600;color:var(--q-text-1);">模型路由拓扑与网关熔断韧性</h3>
            ${helpTip('统一呈现调用流向：终端请求 -> 前置意图快判 -> 逻辑模型档位（经 LiteLLM 归一协议、超时重试与熔断摘除） -> 资源库真实节点。')}
          </div>
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-save-gw-resilience">保存韧性策略</button>
        </div>
        <div class="ops-topo-bar">
          <span class="ops-topo-node">工作台 / 业务应用 / <code>ak-*</code></span>
          <span class="ops-topo-arrow">→</span>
          <span class="ops-topo-node ${autoThinkingUpgrade ? 'ops-topo-node--active' : ''}">前置意图分流 (${autoThinkingUpgrade ? '已启用' : '直通'})</span>
          <span class="ops-topo-arrow">→</span>
          <span class="ops-topo-node ops-topo-node--active">逻辑档位 (${tiers.length} 档 · 多节点权重)</span>
          <span class="ops-topo-arrow">→</span>
          <span class="ops-topo-node">LiteLLM 协议归一与熔断</span>
          <span class="ops-topo-arrow">→</span>
          <span class="ops-topo-node">资源库上游节点 (${pool.length})</span>
        </div>
        <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;align-items:end;" id="gw-resilience-grid">
          <div class="q-field">
            <label class="q-field__label">单次请求超时 (秒) ${helpTip('超过阈值主动中断并触发故障重试，默认 180 秒，范围 5–600 秒。')}</label>
            <input class="q-input q-input--sm" type="number" min="5" max="600" id="gw-timeout-inp" value="${esc(gwRes.timeout_sec ?? 180)}" />
          </div>
          <div class="q-field">
            <label class="q-field__label">失败自动重试次数</label>
            <input class="q-input q-input--sm" type="number" min="0" max="5" id="gw-retries-inp" value="${esc(gwRes.num_retries ?? 2)}" />
          </div>
          <div class="q-field">
            <label class="q-field__label">熔断阈值 (连续失败次)</label>
            <input class="q-input q-input--sm" type="number" min="1" max="20" id="gw-fails-inp" value="${esc(gwRes.allowed_fails ?? 2)}" />
          </div>
          <div class="q-field">
            <label class="q-field__label">熔断冷却时间 (秒)</label>
            <input class="q-input q-input--sm" type="number" min="0" max="300" id="gw-cooldown-inp" value="${esc(gwRes.cooldown_sec ?? 15)}" />
          </div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:12px;align-items:end;margin-top:12px;" id="gw-context-ptc-grid">
          <div class="q-field">
            <label class="q-field__label">PTC 单次执行超时 (秒) ${helpTip('代码编排 run_code 单次执行及子工具等待总超时，默认 300 秒（范围 60–600 秒），重启/新拉起实例生效。')}</label>
            <input class="q-input q-input--sm" type="number" min="60" max="600" id="gw-ptc-timeout-inp" value="${esc(gwRes.ptc_timeout_sec ?? 300)}" />
          </div>
          <div class="q-field">
            <label class="q-field__label">自动压缩触发阈值 (%) ${helpTip('上下文占用达到窗口比例时自动触发宏观摘要压缩，默认 82%（范围 50%–92%）；与 Weave 四级分层压缩协同生效。')}</label>
            <input class="q-input q-input--sm" type="number" min="50" max="92" id="gw-compact-threshold-inp" value="${esc(gwRes.compact_threshold_pct ?? 82)}" />
          </div>
          <div class="q-field">
            <label class="q-field__label">压缩保留最近占比 (%) ${helpTip('触发自动宏观压缩后原文保留的最近对话窗口占比，默认 8%（范围 5%–35%，须小于触发阈值）；手动 /compact 固定彻底折叠并归档完整原文。')}</label>
            <input class="q-input q-input--sm" type="number" min="5" max="35" id="gw-compact-retain-inp" value="${esc(gwRes.compact_retain_pct ?? 8)}" />
          </div>
          <div class="q-field">
            <label class="q-field__label">压缩摘要模型档位 ${helpTip('留空默认跟随当前会话模型（关闭思考，复用前缀 KV 缓存，推荐）；也可指定独立逻辑档位（如极速或记忆专用档）承担宏观摘要压缩。')}</label>
            <select class="q-input q-input--sm" id="gw-compact-summary-tier-sel">
              <option value="" ${!gwRes.compact_summary_tier ? 'selected' : ''}>跟随当前会话（推荐，复用 KV 缓存）</option>
              ${tiers
                .filter((t) => t && t.enabled !== false)
                .map(
                  (t) =>
                    `<option value="${esc(t.id)}" ${String(gwRes.compact_summary_tier || '') === t.id ? 'selected' : ''}>${esc(t.name || t.short_name || t.id)} (${esc(t.id)})</option>`,
                )
                .join('')}
              ${
                gwRes.compact_summary_tier && !tiers.some((t) => t && t.enabled !== false && t.id === gwRes.compact_summary_tier)
                  ? `<option value="${esc(gwRes.compact_summary_tier)}" selected>${esc(gwRes.compact_summary_tier)}（已停用/不可用）</option>`
                  : ''
              }
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">大输出溢出上限 (tok) ${helpTip('单次工具输出内联保留上限：填 0 表示按模型窗口 2% 自动推导并限制在 1500–6000（如 128K 为 2560），如需手工覆写可填 500–25000。')}</label>
            <input class="q-input q-input--sm" type="number" min="0" max="25000" id="gw-spill-max-inline-inp" value="${esc(gwRes.spill_max_inline_tokens ?? 0)}" />
          </div>
        </div>
      </section>

      <form id="model-map-form" style="display:flex;flex-direction:column;gap:20px;">
        <!-- 2. 逻辑模型档位 -->
        <section class="ops-section" data-testid="ops-models-step-2">
          <div class="q-section-head">
            <div style="display:flex;align-items:center;gap:6px;">
              <span class="q-section-title">逻辑模型档位 (${tiers.length})</span>
              ${helpTip('每个逻辑档位面向员工工作台与开放网关提供稳定模型名；所有档位节点原生声明支持图文输入，直接选定具备多模态能力的对话模型即可看图识文。点击卡片右上角「配置」可调整绑定节点、权重配比与工具并发加速。')}
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-add-tier-def">+ 新增模型档位</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-probe-primary">拨测默认对话档</button>
            </div>
          </div>

          <div class="ops-tier-grid">
            ${tiers
              .map((t, idx) => {
                const tid = t.id;
                const explicitList = Array.isArray(explicitRoutes[tid]) ? explicitRoutes[tid] : [];
                const effList = Array.isArray(effectiveRoutes[tid]) ? effectiveRoutes[tid] : [];
                const checkedSet = new Set(explicitList.length ? explicitList : tid === primaryId ? effList : []);
                const tEffort = String(t.reasoning_effort ?? '');
                const rStrat = String(t.routing_strategy || 'simple-shuffle');
                const nodeWeightLookup = new Map(
                  (Array.isArray(t.nodes) ? t.nodes : [])
                    .filter((n) => n && n.id)
                    .map((n) => [String(n.id), Math.max(1, Number(n.weight ?? 1))]),
                );
                const boundNodes = pool.filter((p) => checkedSet.has(p.id));
                const totalWeight =
                  boundNodes.reduce((acc, p) => acc + (nodeWeightLookup.get(p.id) ?? Math.max(1, Number(p.weight ?? 1))), 0) || 1;
                const isDefaultTier = Boolean(t.is_default || tid === defaultChatModel);
                const summaryParts = [
                  `${boundNodes.length} 个绑定节点`,
                  ...(Number(t.thinking_budget) > 0 ? [`思考预算 ${t.thinking_budget}`] : []),
                  ...(t.ptc_enabled ? ['工具并发加速'] : []),
                  ...(t.fallbackTier ? [`降级 → ${t.fallbackTier}`] : []),
                ];
                return `
                  <div class="ops-card" style="display:flex;flex-direction:column;gap:10px;height:100%;box-sizing:border-box;" data-tier-card="${esc(tid)}">
                    <div style="display:flex;flex-direction:column;gap:4px;">
                      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
                        <div style="min-width:0;">
                          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                            <span style="font-weight:600;font-size:14.5px;color:var(--q-text-1);">${esc(t.name || tid)}</span>
                            ${isDefaultTier ? '<span class="q-tag" data-tone="brand">默认档</span>' : ''}
                            ${t.enabled === false ? '<span class="q-tag">已停用</span>' : ''}
                            ${t.visible_in_chat === false ? '<span class="q-tag">对话隐藏</span>' : ''}
                            ${t.description ? helpTip(t.description) : ''}
                          </div>
                        </div>
                        <div style="display:flex;gap:4px;align-items:center;flex-shrink:0;">
                          <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-move-tier="${esc(tid)}" data-dir="-1" ${idx === 0 ? 'disabled' : ''} title="前移">↑</button>
                          <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-move-tier="${esc(tid)}" data-dir="1" ${idx === tiers.length - 1 ? 'disabled' : ''} title="后移">↓</button>
                          <button type="button" class="q-btn q-btn--secondary q-btn--xs" data-edit-tier-def="${esc(tid)}">配置</button>
                          <button type="button" class="q-btn q-btn--secondary q-btn--xs" data-probe-tier="${esc(tid)}">拨测</button>
                          ${
                            tiers.length > 1 && !isDefaultTier
                              ? `<button type="button" class="q-btn q-btn--danger q-btn--xs" data-del-tier-def="${esc(tid)}">删除</button>`
                              : ''
                          }
                        </div>
                      </div>
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <code style="font-size:11.5px;color:var(--q-text-3);">${esc(tid)}</code>
                        <span class="q-subtle" style="font-size:11.5px;">${esc(EFFORT_LABELS[tEffort] || tEffort)} · ${esc(ROUTING_STRATEGY_LABELS[rStrat] || rStrat)}</span>
                      </div>
                    </div>
                    <div class="q-subtle" style="font-size:12px;font-weight:500;color:var(--q-brand-text);" data-tier-summary="${esc(tid)}">${esc(summaryParts.join(' · '))}</div>
                    <div class="ops-org-list" style="flex:1;max-height:196px;padding:6px 8px;">
                      ${
                        boundNodes.length
                          ? boundNodes
                              .map((p) => {
                                const w = nodeWeightLookup.get(p.id) ?? Math.max(1, Number(p.weight ?? 1));
                                const pct = Math.round((w / totalWeight) * 100);
                                return `
                                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 4px;font-size:13px;">
                                    <span class="q-nowrap" style="font-weight:500;overflow:hidden;text-overflow:ellipsis;color:var(--q-text-1);">${esc(p.name)}</span>
                                    <span class="q-subtle q-nowrap" style="font-variant-numeric:tabular-nums;" data-node-share="${esc(tid)}:${esc(p.id)}">权重 ${esc(w)} · ${esc(pct)}%</span>
                                  </div>
                                `;
                              })
                              .join('')
                          : '<div class="q-subtle" style="font-size:12.5px;padding:8px 2px;">暂未绑定上游节点，请点击右上角「配置」绑定。</div>'
                      }
                    </div>
                  </div>
                `;
              })
              .join('')}
          </div>
        </section>

        <!-- 3. 前置意图路由（System-One / TypeSafe Jev） -->
        <section class="ops-card ops-card--subtle" data-testid="system-one-jev-card" style="padding:18px 22px;display:flex;flex-direction:column;gap:14px;">
          <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <label style="display:flex;align-items:flex-start;gap:10px;cursor:pointer;flex:1;min-width:260px;">
              <input type="checkbox" name="auto_thinking_upgrade" id="chk-auto-thinking-upgrade" ${autoThinkingUpgrade ? 'checked' : ''} style="margin-top:3px;" />
              <div style="display:flex;flex-direction:column;gap:4px;">
                <div style="font-weight:600;font-size:14.5px;color:var(--q-text-1);display:inline-flex;align-items:center;gap:6px;">
                  System-One 前置决策路由（TypeSafe Jev · /v1/systemone）
                  ${helpTip('基于 Jev 结构化概率评估协议：仅输出 {answers: {needs_deep_reasoning: {type:"noul", noul: 0~1}}} 纯 JSON 概率分布；高于阈值自动升档至目标思考档位，超时无阻塞回退原档。')}
                </div>
                <div class="q-subtle" style="font-size:12.5px;">引用「服务与模型 → HTTP 服务与基础引擎」中的 Jev 决策引擎实例，毫秒级非生成式路由判定</div>
              </div>
            </label>
            <span class="q-status q-nowrap" data-tone="${decisionTone}" data-testid="decision-svc-status">
              <i class="q-status__dot"></i>
              <span>${esc(decisionStatusText)}</span>
            </span>
          </div>

          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);">
            <div style="display:flex;align-items:center;gap:8px;min-width:220px;flex:1;flex-wrap:wrap;">
              <span style="font-size:12.5px;font-weight:600;color:var(--q-text-2);white-space:nowrap;">Jev 引擎地址：</span>
              ${
                decUrls.length
                  ? `<code style="font-size:12px;word-break:break-all;">${esc(decUrls.join('、'))}</code>`
                  : `<span class="q-subtle" style="font-size:12.5px;">尚未登记 /v1/systemone 实例地址，请先前往配置</span>`
              }
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-goto-jev-cfg">配置 Jev 引擎</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-debug-jev">Jev 评估调试</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-probe-decision" data-testid="btn-probe-decision">拨测连通</button>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1.3fr 1fr 110px 110px;gap:10px;align-items:end;padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);">
            <div class="q-field">
              <span class="q-field__label" style="font-size:12px;">触发前置路由的源档位</span>
              <div style="display:flex;gap:10px;flex-wrap:wrap;min-height:32px;align-items:center;">
                ${tiers
                  .filter((t) => t.enabled !== false)
                  .map(
                    (t) => `
                    <label style="display:inline-flex;align-items:center;gap:5px;font-size:12.5px;cursor:pointer;">
                      <input type="checkbox" data-router-src="${esc(t.id)}" ${s1SourceSet.has(t.id) ? 'checked' : ''} />
                      <span>${esc(t.short_name || t.name || t.id)}</span>
                    </label>
                  `,
                  )
                  .join('')}
              </div>
            </div>
            <div class="q-field">
              <label class="q-field__label" style="font-size:12px;">命中后升档目标</label>
              <select class="q-input q-input--sm" id="router-target-tier">
                ${tiers
                  .filter((t) => t.enabled !== false)
                  .map((t) => `<option value="${esc(t.id)}" ${t.id === s1TargetTier ? 'selected' : ''}>${esc(t.name || t.id)} (${esc(t.id)})</option>`)
                  .join('')}
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label" style="font-size:12px;">升档阈值 (0-1)</label>
              <input class="q-input q-input--sm" type="number" step="0.05" min="0" max="1" id="router-threshold-inp" value="${esc(s1Threshold)}" />
            </div>
            <div class="q-field">
              <label class="q-field__label" style="font-size:12px;">超时回退 (ms)</label>
              <input class="q-input q-input--sm" type="number" min="50" max="5000" id="router-timeout-inp" value="${esc(s1TimeoutMs)}" />
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr auto;gap:10px;align-items:center;">
            <input class="q-input q-input--sm" id="router-rule-inp" value="${esc(s1RulePrompt)}" placeholder="输入前置路由分类判定准则…" />
            <div style="display:flex;gap:6px;align-items:center;">
              <input class="q-input q-input--sm" id="router-test-inp" placeholder="输入测试问题验证命中档位…" style="width:240px;" />
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-router-test">单句试路由</button>
            </div>
          </div>
          <div id="router-test-result"></div>

          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--q-line);">
            <span class="q-subtle">保存后前置路由规则与逻辑档位实时生效。</span>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" data-testid="btn-save-model-routes">
              保存前置意图路由
            </button>
          </div>
        </section>
      </form>
    </div>

    <div data-orch-pane="playground" ${activeOrchTab === 'playground' ? '' : 'hidden'}>
      <!-- 4. 在线对话与 A/B 档位对比沙盒 (Playground) -->
      <section class="ops-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:14px;" data-testid="ops-playground-card">
        <div class="q-section-head">
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="q-section-title">在线对话与 A/B 对比沙盒</span>
            ${helpTip('直接用真实业务问题验证逻辑档位的延迟、实际命中模型与思考链输出，支持临时覆写 reasoning_effort 强度并对比两个档位。')}
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <select class="q-input q-input--sm" id="pg-tier-a" style="width:180px;">
              ${tiers.map((t) => `<option value="${esc(t.id)}" ${t.id === defaultChatModel ? 'selected' : ''}>A: ${esc(t.name || t.id)}</option>`).join('')}
            </select>
            <select class="q-input q-input--sm" id="pg-tier-b" style="width:180px;">
              <option value="">单档测试（不对比）</option>
              ${tiers.map((t) => `<option value="${esc(t.id)}">B: ${esc(t.name || t.id)}</option>`).join('')}
            </select>
            <select class="q-input q-input--sm" id="pg-effort" style="width:180px;">
              <option value="__tier__">沿用档位默认推理强度</option>
              ${REASONING_EFFORT_OPTIONS.filter((x) => x.value).map((x) => `<option value="${esc(x.value)}">${esc(x.label)}</option>`).join('')}
            </select>
            <button type="button" class="q-btn q-btn--primary q-btn--sm" id="pg-run-btn">运行测试</button>
          </div>
        </div>
        <textarea class="q-textarea" id="pg-prompt" rows="3" placeholder="输入测试提示词，例如：请用三点总结变电站年度防汛重点并给出核查建议">请用一句话说明当前模型响应正常。</textarea>
        <div id="pg-output-slot"></div>
      </section>
    </div>

    <div data-orch-pane="keys" ${activeOrchTab === 'keys' ? '' : 'hidden'}>
      <!-- 6. 开放能力接入密钥 (ak-*) -->
      <section class="ops-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:14px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="q-section-title">外部调用接入密钥与限流配额</span>
            ${helpTip('工作台内部通过 dsh-open 免密钥直连；第三方业务系统使用 ak-* 分权密钥按授权服务范围、人员边界及分钟/日限流配额受控调用。')}
          </div>
          <button type="button" class="q-btn q-btn--primary q-btn--sm" id="orch-issue-key-btn">+ 签发接入密钥</button>
        </div>
        <div id="orch-keys-wrap"></div>
      </section>
    </div>
  `;

  view.querySelectorAll('[data-orch-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const next = btn.getAttribute('data-orch-tab');
      if (!next || next === activeOrchTab) return;
      activeOrchTab = next;
      view.querySelectorAll('[data-orch-tab]').forEach((b) => {
        const isAct = b.getAttribute('data-orch-tab') === next;
        b.classList.toggle('is-active', isAct);
        b.setAttribute('aria-selected', isAct ? 'true' : 'false');
      });
      view.querySelectorAll('[data-orch-pane]').forEach((pane) => {
        pane.hidden = pane.getAttribute('data-orch-pane') !== next;
      });
      paintTopbarTools();
      syncSubTabHash(activeOrchTab === 'tiers' ? 'orchestration' : `orchestration/${activeOrchTab}`);
    });
  });

  // --- Gateway resilience save ---
  view.querySelector('#btn-save-gw-resilience')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const r = await api('/admin/gateway-resilience', {
      method: 'PUT',
      body: {
        timeout_sec: Number(view.querySelector('#gw-timeout-inp')?.value || 180),
        num_retries: Number(view.querySelector('#gw-retries-inp')?.value || 2),
        allowed_fails: Number(view.querySelector('#gw-fails-inp')?.value || 2),
        cooldown_sec: Number(view.querySelector('#gw-cooldown-inp')?.value || 15),
        ptc_timeout_sec: Number(view.querySelector('#gw-ptc-timeout-inp')?.value || 300),
        compact_threshold_pct: Number(view.querySelector('#gw-compact-threshold-inp')?.value || 82),
        compact_retain_pct: Number(view.querySelector('#gw-compact-retain-inp')?.value || 8),
        compact_summary_tier: String(view.querySelector('#gw-compact-summary-tier-sel')?.value || '').trim(),
        spill_max_inline_tokens: Number(view.querySelector('#gw-spill-max-inline-inp')?.value || 0),
      },
    });
    btn.disabled = false;
    if (!r.ok) {
      toast(r.error || '保存网关韧性策略失败', 'danger');
      return;
    }
    toast('网关超时、重试与熔断策略已保存并同步生效');
  });

  // --- Tier drawer / move / delete ---
  view.querySelector('#btn-add-tier-def')?.addEventListener('click', () => openTierDefDrawer(null));

  view.querySelectorAll('[data-edit-tier-def]').forEach((btn) => {
    btn.onclick = () => {
      const found = tiers.find((x) => x.id === btn.getAttribute('data-edit-tier-def'));
      if (found) openTierDefDrawer(found);
    };
  });

  view.querySelectorAll('[data-move-tier]').forEach((btn) => {
    btn.onclick = async () => {
      const tid = btn.getAttribute('data-move-tier');
      const dir = Number(btn.getAttribute('data-dir') || '0');
      const idx = tiers.findIndex((x) => x.id === tid);
      const swapIdx = idx + dir;
      if (idx < 0 || swapIdx < 0 || swapIdx >= tiers.length) return;
      const reordered = [...tiers];
      const [moved] = reordered.splice(idx, 1);
      reordered.splice(swapIdx, 0, moved);
      const updated = reordered.map((it, i) => ({ ...it, sort_order: (i + 1) * 10 }));
      const r = await api('/admin/model-tiers/defs', { method: 'POST', body: { tiers: updated } });
      if (!r.ok) {
        toast(r.error || '调整档位顺序失败', 'danger');
        return;
      }
      toast('档位显示顺序已更新');
      void renderModels(view, toolsEl);
    };
  });

  view.querySelectorAll('[data-del-tier-def]').forEach((btn) => {
    btn.onclick = async () => {
      const tid = btn.getAttribute('data-del-tier-def');
      const tTitle = tierTitleById.get(tid) || tid;
      const ok = await confirmModal({
        title: `删除逻辑模型档位「${tTitle}」？`,
        body: '删除后该逻辑模型标识将从工作台模型选择器和网关路由中移除（资源库节点不受影响）。',
        confirmText: '确认删除',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/model-tiers/defs/${encodeURIComponent(tid)}`, { method: 'DELETE' });
      if (!r.ok) {
        toast(r.error || '删除模型档位失败', 'danger');
        return;
      }
      toast(`已删除逻辑模型档位「${tTitle}」`);
      void renderModels(view, toolsEl);
    };
  });

  // --- System-One Router (TypeSafe Jev) test & save ---
  const readRouterDraftFromDom = () => {
    const enabled = Boolean(view.querySelector('input[name="auto_thinking_upgrade"]')?.checked);
    const srcTiers = Array.from(view.querySelectorAll('[data-router-src]:checked')).map((cb) => cb.getAttribute('data-router-src'));
    const prevMode = s1Router.provider_mode === 'pool_node' ? 'pool_node' : 'open_service';
    const rawThreshold = String(view.querySelector('#router-threshold-inp')?.value ?? '').trim();
    const parsedThreshold = rawThreshold === '' ? Number.NaN : Number(rawThreshold);
    if (!Number.isFinite(parsedThreshold) || parsedThreshold < 0 || parsedThreshold > 1) {
      toast('升档阈值必须为 0 至 1 之间的有效数值（如 0.5）', 'warn');
      return null;
    }
    const rawTimeout = String(view.querySelector('#router-timeout-inp')?.value ?? '').trim();
    const parsedTimeout = rawTimeout === '' ? 250 : Number(rawTimeout);
    const safeTimeout = Number.isFinite(parsedTimeout) ? Math.max(50, Math.min(5000, parsedTimeout)) : 250;
    return {
      enabled,
      provider_mode: prevMode,
      service_id: String(s1Router.service_id || 'decision'),
      bound_pool_node: prevMode === 'pool_node' ? String(s1Router.bound_pool_node || '') : '',
      source_tiers: srcTiers.length ? srcTiers : [defaultChatModel],
      target_tier: String(view.querySelector('#router-target-tier')?.value || 'dsh-default').trim(),
      threshold: parsedThreshold,
      timeout_ms: safeTimeout,
      rule_prompt: String(view.querySelector('#router-rule-inp')?.value || '').trim(),
    };
  };

  view.querySelector('#btn-goto-jev-cfg')?.addEventListener('click', () => {
    void switchPanel('resources', { tab: 'api', editServiceId: 'decision', pushHistory: true });
  });
  view.querySelector('#btn-debug-jev')?.addEventListener('click', () => {
    openJevDebugDrawer({ service: decisionSvc });
  });

  view.querySelector('#btn-router-test')?.addEventListener('click', async (ev) => {
    const txt = String(view.querySelector('#router-test-inp')?.value || '').trim();
    const outSlot = view.querySelector('#router-test-result');
    if (!txt) {
      toast('请先输入一条测试问题再试跑路由', 'warn');
      return;
    }
    const routerDraft = readRouterDraftFromDom();
    if (!routerDraft) return;
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '判定中…';
    const r = await api('/admin/model-router/test', {
      method: 'POST',
      body: {
        text: txt,
        requested_tier: (routerDraft.source_tiers && routerDraft.source_tiers[0]) || defaultChatModel,
        router: routerDraft,
      },
    });
    btn.disabled = false;
    btn.textContent = '单句试路由';
    if (!outSlot) return;
    const d = r.data || {};
    if (r.ok && d.ok) {
      outSlot.innerHTML = `<div class="q-notice"><div>${d.triggered ? '触发升档' : '保持原档'} → <b>${esc(tierTitleById.get(d.resolved_tier) || d.resolved_tier)}</b>（得分 ${esc(d.score)} / 阈值 ${esc(d.threshold)} · ${esc(d.ms)} ms）· ${esc(d.reason)}</div></div>`;
    } else {
      outSlot.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(d.reason || r.error || '前置路由试跑失败')}</div></div>`;
    }
  });

  view.querySelector('#model-map-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const subBtn = ev.target.querySelector('button[type="submit"]');
    const poolRoutes = {};
    for (const t of tiers) {
      const explicitList = Array.isArray(explicitRoutes[t.id]) ? explicitRoutes[t.id] : [];
      const effList = Array.isArray(effectiveRoutes[t.id]) ? effectiveRoutes[t.id] : [];
      poolRoutes[t.id] = explicitList.length ? explicitList : t.id === primaryId ? effList : [];
    }
    if (!poolRoutes[primaryId] || poolRoutes[primaryId].length === 0) {
      toast(`「${tierTitleById.get(primaryId) || primaryId}」至少需要绑定 1 个模型节点`, 'warn');
      return;
    }
    const routerCfg = readRouterDraftFromDom();
    if (!routerCfg) return;
    if (routerCfg.enabled && routerCfg.provider_mode !== 'pool_node' && !decUrls.length) {
      toast('请先点击「配置 Jev 引擎」填入 /v1/systemone 实例地址', 'warn');
      return;
    }
    if (subBtn) subBtn.disabled = true;

    const fastTierPtc = Boolean((tiers.find((t) => t.id === 'dsh-fast') || {}).ptc_enabled ?? fastPtcDefault);
    const r = await api('/admin/model-tiers', {
      method: 'POST',
      body: {
        pool_routes: poolRoutes,
        primary_pool: poolRoutes[primaryId][0],
        fast_mode_ptc_default: fastTierPtc,
        auto_thinking_upgrade: routerCfg.enabled,
      },
    });
    if (!r.ok) {
      if (subBtn) subBtn.disabled = false;
      toast(r.error || '保存模型档位路由失败', 'danger');
      return;
    }
    const rr = await api('/admin/model-router', { method: 'PUT', body: routerCfg });
    if (subBtn) subBtn.disabled = false;
    if (rr.ok) {
      toast('前置意图路由配置已保存生效');
      void renderModels(view, toolsEl);
    } else {
      toast(rr.error || '保存前置意图路由设置失败', 'danger');
    }
  });

  // --- Tier probe ---
  const runProbeTier = async (tierId, triggerBtn, labelText = tierId) => {
    if (triggerBtn) triggerBtn.disabled = true;
    const slot = view.querySelector('#probe-result-slot');
    slot.innerHTML = `<div class="q-notice"><div>正在拨测 <b>${esc(labelText)}</b> 连通性与首字耗时…</div></div>`;
    const r = await api(`/admin/model-test/${encodeURIComponent(tierId)}`, { noCache: true });
    if (triggerBtn) triggerBtn.disabled = false;
    const d = r.data || {};
    if (r.ok && d.ok) {
      const thinkBadge = d.thinking_detected
        ? `思考链：有（${esc(d.reasoning_chars || 0)} 字）`
        : '思考链：无（已关闭）';
      const sentKeys = d.sent_thinking_params && typeof d.sent_thinking_params === 'object'
        ? Object.entries(d.sent_thinking_params)
            .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
            .join(', ')
        : '';
      slot.innerHTML = `<div class="q-notice" style="color:var(--q-brand-text);"><div>${CHECK_SVG}<b>${esc(labelText)}</b> 拨测通过（耗时 ${esc(d.ms)} ms · 命中模型 ${esc(d.upstream)} · ${thinkBadge}${sentKeys ? ` · 参数 <code>${esc(sentKeys)}</code>` : ''}）：${esc(d.snippet || 'ok')}</div></div>`;
    } else {
      slot.innerHTML = `<div class="q-notice" data-tone="danger"><div><b>${esc(labelText)}</b> 拨测异常：${esc(d.error || r.error || '上游无响应')}</div></div>`;
    }
  };
  view.querySelector('#btn-probe-primary')?.addEventListener('click', (ev) => {
    void runProbeTier(defaultChatModel, ev.currentTarget, tierTitleById.get(defaultChatModel) || defaultChatModel);
  });
  view.querySelectorAll('[data-probe-tier]').forEach((btn) => {
    btn.onclick = () => {
      const tid = btn.getAttribute('data-probe-tier') || primaryId;
      void runProbeTier(tid, btn, tierTitleById.get(tid) || tid);
    };
  });
  view.querySelector('#btn-probe-decision')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    const slot = view.querySelector('#probe-result-slot');
    if (!decUrls.length) {
      toast('请先点击「配置 Jev 引擎」填入 /v1/systemone 实例地址', 'warn');
      return;
    }
    btn.disabled = true;
    slot.innerHTML = '<div class="q-notice">正在拨测 TypeSafe Jev (/v1/systemone) 连通性…</div>';
    const pr = await api('/admin/open-services/probe', {
      method: 'POST',
      body: {
        id: 'decision',
        url: decUrls[0],
        adapter: 'system_one',
        health_path: decisionSvc?.health_path || '/healthz',
        auth_token: decisionSvc?.has_auth_token ? '******' : '',
      },
    });
    btn.disabled = false;
    const pd = pr.data || {};
    slot.innerHTML = pr.ok && pd.ok
      ? `<div class="q-notice"><div>${CHECK_SVG}Jev 决策引擎连通正常（HTTP ${esc(pd.status_code)} · ${esc(pd.ms)} ms）</div></div>`
      : `<div class="q-notice" data-tone="danger"><div>Jev 决策引擎不可达：${esc(pd.diagnosis_zh || pr.error || '连接失败')}</div></div>`;
  });

  // --- Playground A/B Runner ---
  view.querySelector('#pg-run-btn')?.addEventListener('click', async (ev) => {
    const prompt = String(view.querySelector('#pg-prompt')?.value || '').trim();
    const tierA = String(view.querySelector('#pg-tier-a')?.value || '').trim();
    const tierB = String(view.querySelector('#pg-tier-b')?.value || '').trim();
    const effortRaw = String(view.querySelector('#pg-effort')?.value || '__tier__');
    const outSlot = view.querySelector('#pg-output-slot');
    if (!prompt || !tierA) {
      toast('请输入测试提示词并选择目标档位', 'warn');
      return;
    }
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = '请求对比中…';
    if (outSlot) outSlot.innerHTML = '<div class="q-subtle">正在经由模型网关实测响应…</div>';

    const targets = tierB && tierB !== tierA ? [tierA, tierB] : [tierA];
    const results = await Promise.all(
      targets.map((tid) => {
        const body = { prompt, max_tokens: 1024 };
        if (effortRaw !== '__tier__') body.reasoning_effort = effortRaw;
        return api(`/admin/model-tiers/${encodeURIComponent(tid)}/test`, { method: 'POST', body, noCache: true }).then((res) => ({
          tid,
          res,
        }));
      }),
    );
    btn.disabled = false;
    btn.textContent = '运行测试';
    if (!outSlot) return;

    const cardsHtml = results
      .map(({ tid, res }) => {
        const d = res.data || {};
        const title = tierTitleById.get(tid) || tid;
        if (!res.ok || !d.ok) {
          return `
            <div class="ops-playground-box">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong>${esc(title)} (<code>${esc(tid)}</code>)</strong>
                <span class="q-tag" data-tone="danger">失败</span>
              </div>
              <div class="q-notice" data-tone="danger"><div>${esc(d.error || res.error || '上游调用失败')}</div></div>
            </div>
          `;
        }
        const expectThinkingOff = String(d.reasoning_effort || '').toLowerCase() === 'none';
        const thinkTag = d.thinking_detected
          ? `<span class="q-tag" data-tone="${expectThinkingOff ? 'warn' : 'brand'}">思考链 ${esc(d.reasoning_chars || 0)} 字</span>`
          : '<span class="q-tag" data-tone="ok">思考链已关闭</span>';
        const sentParamsStr =
          d.sent_thinking_params && typeof d.sent_thinking_params === 'object' && Object.keys(d.sent_thinking_params).length
            ? Object.entries(d.sent_thinking_params)
                .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
                .join(' · ')
            : '';
        return `
          <div class="ops-playground-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong>${esc(title)} (<code>${esc(tid)}</code>)</strong>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <span class="q-tag" data-tone="brand">${esc(d.ms)} ms</span>
                ${thinkTag}
                <span class="q-subtle" style="font-size:11.5px;"><code>${esc(d.model || d.upstream || '')}</code></span>
              </div>
            </div>
            ${sentParamsStr ? `<div class="q-subtle" style="font-size:11.5px;">下发思考参数：<code>${esc(sentParamsStr)}</code></div>` : ''}
            ${
              d.reasoning_content
                ? `<details class="ops-reason-details"><summary>思考过程 (reasoning_content)</summary><pre>${esc(d.reasoning_content)}</pre></details>`
                : ''
            }
            <div class="ops-playground-reply">${esc(d.reply || d.snippet || '(空回复)')}</div>
          </div>
        `;
      })
      .join('');

    outSlot.innerHTML = results.length === 2 ? `<div class="ops-playground-grid">${cardsHtml}</div>` : cardsHtml;
  });

  // --- Automation Keys (ak-*) ---
  const openKeyModal = (existingKey = null) => {
    const isEdit = Boolean(existingKey);
    const curScopes = new Set(existingKey?.scopes || ['llm', 'doc', 'decision']);
    const rawSubjList = Array.isArray(existingKey?.subjects) && existingKey.subjects.length ? existingKey.subjects : ['*'];
    const isCustomSubj = !(rawSubjList.length === 1 && rawSubjList[0] === '*');
    const scopeChoices = availableScopes.length
      ? availableScopes
      : ['agent', 'decision', 'doc', 'library', 'directory', 'idp', 'automation', 'llm', 'vision', 'speech'];

    openModal({
      title: isEdit ? `调整密钥权限与限流 · ${existingKey.name}` : '签发开放服务分权接入密钥',
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:grid;grid-template-columns:minmax(0,1fr) 140px 140px;gap:10px;align-items:end;">
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">调用方或系统名称</span>
              <input class="q-input" id="ak-name-input" placeholder="例如：业务系统后端 / 张三桌面端" value="${esc(existingKey?.name || '')}" />
            </label>
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">每分钟限流</span>
              <input class="q-input" type="number" min="0" id="ak-rpm-input" value="${esc(existingKey?.rpm_limit ?? 0)}" placeholder="0 表示不限" />
            </label>
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">每日调用配额</span>
              <input class="q-input" type="number" min="0" id="ak-daily-input" value="${esc(existingKey?.daily_limit ?? 0)}" placeholder="0 表示不限" />
            </label>
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">允许代理人员边界 ${helpTip('可选不限人员（代调全平台已准入员工），或按结构化表格逐行指定允许代理的员工账号。')}</span>
            <select class="q-input q-input--sm" id="ak-subject-mode" style="max-width:280px;">
              <option value="all" ${!isCustomSubj ? 'selected' : ''}>不限人员（全部准入成员）</option>
              <option value="custom" ${isCustomSubj ? 'selected' : ''}>仅限指定人员账号</option>
            </select>
            <div id="ak-subjects-editor-wrap" ${!isCustomSubj ? 'hidden' : ''}>
              <div id="ak-subjects-editor"></div>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">允许调用的服务范围（最小权限控制）</span>
              <div style="display:flex;gap:6px;flex-wrap:wrap;" data-testid="ak-scope-presets">
                <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-ak-preset="all">全能力调用</button>
                <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-ak-preset="llm">仅模型与多模态</button>
                <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-ak-preset="doc">仅文档与资料库</button>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;padding:12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);max-height:220px;overflow:auto;">
              ${scopeChoices
                .map(
                  (sc) => `
                  <label style="display:flex;align-items:center;gap:8px;font-size:13px;color:var(--q-text-1);cursor:pointer;">
                    <input type="checkbox" data-ak-scope="${esc(sc)}" ${curScopes.has('*') || curScopes.has(sc) ? 'checked' : ''} />
                    <span>${esc(scopeLabel(sc))}</span>
                  </label>
                `,
                )
                .join('')}
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="ak-cancel-btn">取消</button>
            <button type="button" class="q-btn q-btn--primary q-btn--md" id="ak-submit-btn">${isEdit ? '保存变更' : '立即签发密钥'}</button>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#ak-cancel-btn').onclick = closeModal;
        const subjModeSel = el.querySelector('#ak-subject-mode');
        const subjWrap = el.querySelector('#ak-subjects-editor-wrap');
        const subjEditor = mountListEditor(
          el.querySelector('#ak-subjects-editor'),
          isCustomSubj ? rawSubjList.filter((s) => s && s !== '*') : [],
          {
            colLabel: '允许代理的登录账号',
            addLabel: '添加成员账号',
            placeholder: '如 zhangsan',
            emptyText: '请添加至少 1 个允许代理的员工账号',
          },
        );
        if (subjModeSel && subjWrap) {
          subjModeSel.onchange = () => {
            subjWrap.hidden = subjModeSel.value !== 'custom';
          };
        }
        el.querySelectorAll('[data-ak-preset]').forEach((pBtn) => {
          pBtn.onclick = () => {
            const kind = pBtn.getAttribute('data-ak-preset');
            const llmSet = new Set(['llm', 'decision', 'vision', 'speech', 'image', 'embedding']);
            const docSet = new Set(['doc', 'library', 'idp', 'directory']);
            el.querySelectorAll('[data-ak-scope]').forEach((cb) => {
              const sc = cb.getAttribute('data-ak-scope') || '';
              if (kind === 'all') cb.checked = true;
              else if (kind === 'llm') cb.checked = llmSet.has(sc);
              else if (kind === 'doc') cb.checked = docSet.has(sc);
            });
          };
        });
        el.querySelector('#ak-submit-btn').onclick = async () => {
          const name = (el.querySelector('#ak-name-input')?.value || '').trim();
          const subjMode = subjModeSel ? subjModeSel.value : 'all';
          const customList = subjMode === 'custom' ? subjEditor.getValues().map((s) => s.trim()).filter(Boolean) : [];
          const picked = [...el.querySelectorAll('[data-ak-scope]:checked')].map((cb) => cb.getAttribute('data-ak-scope'));
          const rpmLimit = Math.max(0, Number(el.querySelector('#ak-rpm-input')?.value || 0) || 0);
          const dailyLimit = Math.max(0, Number(el.querySelector('#ak-daily-input')?.value || 0) || 0);
          if (!name) {
            toast('请填写调用方名称', 'warn');
            return;
          }
          if (subjMode === 'custom' && !customList.length) {
            toast('选择仅限指定人员时，请至少添加 1 个成员账号', 'warn');
            return;
          }
          if (!picked.length) {
            toast('请至少勾选 1 项允许调用的服务范围', 'warn');
            return;
          }
          const finalSubjects = subjMode === 'custom' ? Array.from(new Set(customList)) : ['*'];
          const bodyPayload = { name, scopes: picked, subjects: finalSubjects, rpm_limit: rpmLimit, daily_limit: dailyLimit };
          if (isEdit) {
            const r = await api(`/admin/automation-keys/${encodeURIComponent(existingKey.id)}`, { method: 'PUT', body: bodyPayload });
            if (!r.ok) {
              toast(r.error || '更新密钥权限失败', 'danger');
              return;
            }
            closeModal();
            toast(`已更新密钥「${name}」的权限与配额`);
            await refreshKeys();
            return;
          }
          const r = await api('/admin/automation-keys', { method: 'POST', body: bodyPayload });
          if (!r.ok || !r.data?.api_key) {
            toast(r.error || '签发密钥失败', 'danger');
            return;
          }
          closeModal();
          await refreshKeys();
          openIssuedAutomationKeyModal(r.data.item, r.data.api_key);
        };
      },
    });
  };

  const paintKeys = () => {
    const keysWrap = view.querySelector('#orch-keys-wrap');
    if (!keysWrap) return;
    if (!keyItems.length) {
      keysWrap.innerHTML =
        '<div class="q-subtle" style="padding:14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">尚未签发外部接入密钥。点击右上角「+ 签发接入密钥」即可签发受控凭据。</div>';
      return;
    }
    keysWrap.innerHTML = `
      <div class="q-table-wrap">
        <table class="q-table q-table--compact" data-testid="ops-automation-keys-table">
          <thead>
            <tr>
              <th>调用方名称</th>
              <th style="width:130px;">密钥前缀</th>
              <th style="width:120px;">人员边界</th>
              <th>已授权服务范围</th>
              <th style="width:140px;">限流 / 日配额</th>
              <th style="width:110px;">累计调用</th>
              <th style="width:150px;">最近使用</th>
              <th class="q-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            ${keyItems
              .map((k) => {
                const scBadges = (k.scopes || [])
                  .map((s) => `<span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-brand-subtle);color:var(--q-brand-text);">${esc(scopeLabel(s))}</span>`)
                  .join(' ');
                const subjArr = Array.isArray(k.subjects) && k.subjects.length ? k.subjects : ['*'];
                const subjLabel = subjArr.includes('*') ? '全部成员' : subjArr.join(', ');
                const quotaLabel = `${k.rpm_limit ? `${k.rpm_limit}/分` : '不限'} · ${k.daily_limit ? `${k.daily_limit}/日` : '不限'}`;
                const callStat = k.call_count ? `${k.call_count} 次` : '0 次';
                return `
                  <tr class="q-row">
                    <td style="font-weight:600;color:var(--q-text-1);">${esc(k.name)}</td>
                    <td class="q-nowrap"><code style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(k.prefix)}</code></td>
                    <td><code style="font-size:12px;">${esc(subjLabel)}</code></td>
                    <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${scBadges}</div></td>
                    <td class="q-subtle q-nowrap">${esc(quotaLabel)}</td>
                    <td class="q-subtle q-nowrap">${esc(callStat)}</td>
                    <td class="q-subtle q-nowrap">${k.last_used_at ? esc(fmtDateTime(k.last_used_at)) : '尚未使用'}</td>
                    <td class="q-col-actions">
                      <div class="q-actions">
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-curl-key="${esc(k.id)}">cURL</button>
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-key="${esc(k.id)}">权限</button>
                        <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-key="${esc(k.id)}" data-del-name="${esc(k.name)}">吊销</button>
                      </div>
                    </td>
                  </tr>
                `;
              })
              .join('')}
          </tbody>
        </table>
      </div>
    `;

    keysWrap.querySelectorAll('[data-curl-key]').forEach((btn) => {
      btn.onclick = () => {
        const found = keyItems.find((x) => x.id === btn.getAttribute('data-curl-key'));
        if (found) openCurlExamplesModal(openBase, found);
      };
    });
    keysWrap.querySelectorAll('[data-edit-key]').forEach((btn) => {
      btn.onclick = () => {
        const found = keyItems.find((x) => x.id === btn.getAttribute('data-edit-key'));
        if (found) openKeyModal(found);
      };
    });
    keysWrap.querySelectorAll('[data-del-key]').forEach((btn) => {
      btn.onclick = async () => {
        const kid = btn.getAttribute('data-del-key') || '';
        const kname = btn.getAttribute('data-del-name') || kid;
        const ok = await confirmModal({
          title: '吊销接入密钥',
          body: `确认吊销调用方「${kname}」的密钥吗？吊销后外部系统使用该密钥的请求将立即被拒。`,
          confirmText: '确认吊销',
          tone: 'danger',
        });
        if (!ok) return;
        const delRes = await api(`/admin/automation-keys/${encodeURIComponent(kid)}`, { method: 'DELETE' });
        if (!delRes.ok) {
          toast(delRes.error || '吊销失败', 'danger');
          return;
        }
        toast(`已吊销密钥「${kname}」`);
        await refreshKeys();
      };
    });
  };

  const refreshKeys = async () => {
    const res = await api('/admin/automation-keys', { noCache: true });
    if (!view.isConnected) return;
    keyItems = Array.isArray(res.data?.items) ? res.data.items : [];
    paintKeys();
  };

  paintKeys();
  view.querySelector('#orch-issue-key-btn')?.addEventListener('click', () => openKeyModal(null));
}

export const renderOrchestration = renderModels;
