import { api, confirmModal, esc, fmtTime, helpTip, toast } from '../core.js';

export async function renderSecurity(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-sec-refresh">刷新</button>`;
    toolsEl.querySelector('#btn-sec-refresh').onclick = () => renderSecurity(view, toolsEl);
  }

  const [wlRes, blkRes] = await Promise.all([
    api('/admin/egress-whitelist'),
    api('/admin/audit?action=egress_blocked&limit=20'),
  ]);
  const rules = (wlRes.data && wlRes.data.rules) || [];
  const blockedEvents = (blkRes.data && blkRes.data.events) || [];
  let curMode = (wlRes.data && wlRes.data.mode) || 'open';
  let switchingMode = false;

  const extractHostOnly = (rawTarget) => {
    const s = String(rawTarget || '').trim();
    if (!s) return '';
    try {
      return s.includes('://') ? new URL(s).hostname : s.replace(/:\d+$/, '');
    } catch {
      return s.replace(/:\d+$/, '');
    }
  };

  const renderBlockedRowsHtml = (eventsList) => {
    if (!eventsList || !eventsList.length) {
      return `<tr><td colspan="5" class="q-subtle" style="padding:22px;text-align:center;">近期暂无被拦截的外部网络请求记录</td></tr>`;
    }
    return eventsList
      .map((ev) => {
        const det = ev.detail || {};
        const rawTarget = String(ev.target || '');
        const hostOnly = det.host || extractHostOnly(rawTarget);
        const canQuickAllow =
          Boolean(hostOnly) &&
          !hostOnly.startsWith('127.') &&
          hostOnly !== 'localhost' &&
          hostOnly !== '169.254.169.254';
        return `
          <tr class="q-row">
            <td class="q-subtle q-nowrap">${esc(fmtTime(ev.at))}</td>
            <td class="q-nowrap" style="font-weight:500;">${esc(ev.actor || '受控代理')}</td>
            <td><code>${esc(rawTarget || '—')}</code></td>
            <td class="q-muted">${esc(det.reason || '未在白名单登记或命中安全黑名单')}</td>
            <td class="q-col-actions">
              <div class="q-actions">
                ${
                  canQuickAllow
                    ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-quick-allow="${esc(hostOnly)}">加入白名单</button>`
                    : `<span class="q-subtle">系统禁段</span>`
                }
              </div>
            </td>
          </tr>
        `;
      })
      .join('');
  };

  const quickAddAllowHost = async (host, triggerBtn = null) => {
    if (!host) return;
    if (triggerBtn) triggerBtn.disabled = true;
    const r = await api('/admin/egress-whitelist', {
      method: 'POST',
      body: {
        rule_type: 'allow',
        target: host,
        port: null,
        description: '从受控联网拦截记录一键加入白名单',
      },
    });
    if (triggerBtn) triggerBtn.disabled = false;
    if (r.ok) {
      toast(`已将 ${r.data.rule?.target || host} 加入允许访问白名单并实时生效`);
      void renderSecurity(view, toolsEl);
    } else {
      toast(r.error || '加入白名单失败', 'danger');
    }
  };

  const switchEgressMode = async (nextMode) => {
    if (nextMode === curMode || switchingMode) return;
    switchingMode = true;
    view.querySelectorAll('[data-pick-mode]').forEach((c) => {
      c.disabled = true;
    });
    const r = await api('/admin/egress-mode', { method: 'PUT', body: { mode: nextMode } });
    switchingMode = false;
    if (r.ok) {
      curMode = nextMode;
      toast(
        nextMode === 'open'
          ? '已切换为「默认放行模式」，所有在线工作台立即生效'
          : '已切换为「严格白名单模式」，所有在线工作台立即生效',
      );
      void renderSecurity(view, toolsEl);
    } else {
      view.querySelectorAll('[data-pick-mode]').forEach((c) => {
        c.disabled = false;
      });
      toast(r.error || '切换联网管控模式失败', 'danger');
    }
  };

  view.innerHTML = `
    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title" style="display:inline-flex;align-items:center;gap:6px;">
          全局联网管控模式
          ${helpTip('HTTP / HTTPS 代理出站模式与域名规则约 2 秒内自动热同步至全部在线工作台，无需重启；若需容器直连非 HTTP 协议端口或 CIDR 网段（iptables 层），将在对应用户下次启动工作台时生效。')}
        </span>
      </div>
      <div class="ops-mode-grid">
        <button type="button" class="ops-mode-card" aria-pressed="${curMode === 'open'}" data-pick-mode="open">
          <div class="ops-mode-card__head">
            <span class="ops-mode-card__title">默认放行模式（推荐试用 · 零配置直接访问网页）</span>
            <span class="q-status" data-tone="${curMode === 'open' ? 'ok' : 'idle'}">
              <i class="q-status__dot"></i>
              <span>${curMode === 'open' ? '当前生效' : '点击切换'}</span>
            </span>
          </div>
          <div class="ops-mode-card__desc">
            数字员工与「网页操作」可直接打开百度、行业门户等外部网站检索公开动态，仅自动拦截下方登记的「禁止访问黑名单」及敏感内网管理网段。
          </div>
        </button>

        <button type="button" class="ops-mode-card" aria-pressed="${curMode === 'whitelist'}" data-pick-mode="whitelist">
          <div class="ops-mode-card__head">
            <span class="ops-mode-card__title">严格白名单模式（正式内网 · 默认全拦）</span>
            <span class="q-status" data-tone="${curMode === 'whitelist' ? 'ok' : 'idle'}">
              <i class="q-status__dot"></i>
              <span>${curMode === 'whitelist' ? '当前生效' : '点击切换'}</span>
            </span>
          </div>
          <div class="ops-mode-card__desc">
            默认拦截全部外部连接，仅允许访问下方「白名单」登记的域名或网段（填写根域名如 baidu.com 自动放行 www.baidu.com 等全部子域名及页面静态资源）。
          </div>
        </button>
      </div>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">网址连通性一键测试</span>
      </div>
      <form id="egress-test-form" class="ops-card ops-card--subtle" style="padding:16px;">
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <input
            class="q-input"
            name="url"
            value="https://www.baidu.com"
            placeholder="https://www.baidu.com"
            style="flex:1;min-width:260px;"
            required
          />
          <button type="submit" class="q-btn q-btn--primary q-btn--md" id="btn-egress-test">测试连通性</button>
        </div>
        <div id="sec-probe-res" data-testid="sec-probe-res">
          <div id="egress-test-result" class="q-subtle">输入任意目标网址，一键验证当前联网策略命中结果、HTTP 状态码与访问延迟。</div>
        </div>
      </form>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">联网访问规则表 (${rules.length})</span>
      </div>

      <form id="egress-add-form" class="ops-card ops-card--subtle">
        <div class="ops-form-grid">
          <div class="q-field" style="max-width:190px;">
            <label class="q-field__label">规则类型</label>
            <select class="q-input" name="rule_type">
              <option value="allow" ${curMode === 'whitelist' ? 'selected' : ''}>允许访问 (白名单)</option>
              <option value="deny" ${curMode === 'open' ? 'selected' : ''}>禁止访问 (黑名单)</option>
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">目标域名或网段（根域名自动包含子域）</label>
            <input class="q-input" name="target" placeholder="例如 baidu.com 或 10.88.99.0/24" required />
          </div>
          <div class="q-field" style="max-width:130px;">
            <label class="q-field__label">端口（可选）</label>
            <input class="q-input" type="number" min="1" max="65535" name="port" placeholder="默认全部" />
          </div>
          <div class="q-field">
            <label class="q-field__label">业务用途或管控说明</label>
            <input class="q-input" name="description" placeholder="例如 行业政策检索门户 / 敏感测试网段" required />
          </div>
          <div>
            <button type="submit" class="q-btn q-btn--primary q-btn--md">添加规则</button>
          </div>
        </div>
      </form>

      <div class="q-table-wrap">
        <table class="q-table">
          <thead>
            <tr>
              <th style="width:150px;">策略动作</th>
              <th>目标域名 / 网段</th>
              <th style="width:96px;">端口</th>
              <th>说明</th>
              <th style="width:104px;">状态</th>
              <th style="width:170px;">创建人 / 时间</th>
              <th class="q-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            ${
              rules.length
                ? rules
                    .map((r) => {
                      const isDeny = String(r.rule_type || 'allow').toLowerCase() === 'deny';
                      return `
                  <tr class="q-row">
                    <td class="q-nowrap">
                      <span class="q-status" data-tone="${isDeny ? 'danger' : 'ok'}">
                        <i class="q-status__dot"></i>
                        <span>${isDeny ? '禁止访问 (黑名单)' : '允许访问 (白名单)'}</span>
                      </span>
                    </td>
                    <td><code>${esc(r.target || r.host || '')}</code></td>
                    <td class="q-subtle q-nowrap">${r.port ? esc(r.port) : '全部端口'}</td>
                    <td class="q-muted">${esc(r.description || '—')}</td>
                    <td class="q-nowrap">
                      <span class="q-status" data-tone="${r.enabled ? 'ok' : 'idle'}">
                        <i class="q-status__dot"></i>
                        <span>${r.enabled ? '生效中' : '已停用'}</span>
                      </span>
                    </td>
                    <td class="q-subtle q-nowrap">${esc(r.created_by || 'admin')} · ${esc(fmtTime(r.created_at))}</td>
                    <td class="q-col-actions">
                      <div class="q-actions">
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-toggle-wl="${r.id}" data-next="${r.enabled ? '0' : '1'}">
                          ${r.enabled ? '停用' : '启用'}
                        </button>
                        <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-wl="${r.id}" data-target="${esc(r.target || r.host || '')}">移除</button>
                      </div>
                    </td>
                  </tr>
                `;
                    })
                    .join('')
                : `<tr><td colspan="7" class="q-subtle" style="padding:28px;text-align:center;">暂无自定义访问规则，当前按上方全局管控模式执行</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title" id="egress-blocked-title">最近受控联网拦截记录 (${blockedEvents.length})</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th style="width:136px;">拦截时间</th>
              <th style="width:140px;">触发账号 / 来源</th>
              <th style="width:220px;">受阻目标地址</th>
              <th>拦截原因</th>
              <th class="q-col-actions" style="width:124px;">快捷处置</th>
            </tr>
          </thead>
          <tbody id="egress-blocked-tbody">${renderBlockedRowsHtml(blockedEvents)}</tbody>
        </table>
      </div>
    </section>
  `;

  view.querySelectorAll('[data-pick-mode]').forEach((card) => {
    card.onclick = () => {
      const m = card.getAttribute('data-pick-mode');
      if (m) void switchEgressMode(m);
    };
  });

  const bindQuickAllowButtons = (scopeEl) => {
    scopeEl.querySelectorAll('[data-quick-allow]').forEach((btn) => {
      btn.onclick = () => {
        const host = btn.getAttribute('data-quick-allow') || '';
        void quickAddAllowHost(host, btn);
      };
    });
  };

  view.querySelector('#egress-test-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const url = String(fd.get('url') || '').trim();
    if (!url) return;
    const btn = view.querySelector('#btn-egress-test');
    const outBox = view.querySelector('#egress-test-result');
    btn.disabled = true;
    btn.textContent = '正在测试…';
    outBox.innerHTML = `<span class="q-subtle">正在经受控出站代理探测 ${esc(url)} …</span>`;
    const r = await api('/admin/egress-test', { method: 'POST', body: { url } });
    btn.disabled = false;
    btn.textContent = '测试连通性';
    const d = r.data || {};
    const policyAllowed = d.allowed ?? d.policy_allowed ?? r.ok;
    const statusCode = d.status_code ?? d.http_status ?? null;
    const latency = d.ms ?? d.latency_ms ?? d.duration_ms;
    const reason = d.reason || d.policy_reason || d.matched_rule || d.detail || d.error || r.error || '';
    const reachable = Boolean(r.ok && d.ok !== false && policyAllowed !== false && d.reachable !== false);
    const blockedHost = !policyAllowed ? d.host || extractHostOnly(url) : '';
    const canAllowBlocked =
      Boolean(blockedHost) &&
      !blockedHost.startsWith('127.') &&
      blockedHost !== 'localhost' &&
      blockedHost !== '169.254.169.254';

    outBox.innerHTML = `
      <div class="q-notice" data-tone="${reachable ? '' : 'danger'}" style="margin-top:4px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
            <span class="q-status" data-tone="${policyAllowed ? 'ok' : 'danger'}">
              <i class="q-status__dot"></i>
              <span>${policyAllowed ? '策略允许访问' : '策略已拦截'}</span>
            </span>
            ${statusCode ? `<span class="q-tag">HTTP ${esc(statusCode)}</span>` : ''}
            ${latency != null ? `<span class="q-tag">耗时 ${esc(latency)} ms</span>` : ''}
            ${reason ? `<span class="q-muted">${esc(reason)}</span>` : ''}
          </div>
          ${
            canAllowBlocked
              ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-prefill-allow="${esc(blockedHost)}">加入白名单</button>`
              : ''
          }
        </div>
      </div>
    `;
    outBox.querySelectorAll('[data-prefill-allow]').forEach((prefillBtn) => {
      prefillBtn.onclick = () => {
        const targetHost = prefillBtn.getAttribute('data-prefill-allow') || '';
        const addForm = view.querySelector('#egress-add-form');
        if (!addForm || !targetHost) return;
        const typeSelect = addForm.querySelector('select[name="rule_type"]');
        const targetInput = addForm.querySelector('input[name="target"]');
        const descInput = addForm.querySelector('input[name="description"]');
        if (typeSelect) typeSelect.value = 'allow';
        if (targetInput) targetInput.value = targetHost;
        if (descInput && !descInput.value.trim()) {
          descInput.value = '连通性测试放行域名';
        }
        addForm.scrollIntoView({ behavior: 'smooth', block: 'center' });
        if (targetInput) {
          targetInput.focus();
          targetInput.select();
        }
      };
    });
  });

  view.querySelector('#egress-add-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const portRaw = String(fd.get('port') || '').trim();
    const ruleType = String(fd.get('rule_type') || 'allow');
    const r = await api('/admin/egress-whitelist', {
      method: 'POST',
      body: {
        rule_type: ruleType,
        target: String(fd.get('target') || '').trim(),
        port: portRaw ? Number(portRaw) : null,
        description: String(fd.get('description') || '').trim(),
      },
    });
    if (r.ok) {
      toast(`已添加${ruleType === 'deny' ? '黑名单' : '白名单'}规则：${r.data.rule?.target || ''}`);
      void renderSecurity(view, toolsEl);
    } else {
      toast(r.error || '添加访问规则失败', 'danger');
    }
  });

  view.querySelectorAll('[data-toggle-wl]').forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.getAttribute('data-toggle-wl');
      const enabled = btn.getAttribute('data-next') === '1';
      const r = await api(`/admin/egress-whitelist/${id}`, {
        method: 'PATCH',
        body: { enabled },
      });
      if (r.ok) {
        toast(enabled ? '规则已启用并实时生效' : '规则已停用并实时生效');
        void renderSecurity(view, toolsEl);
      } else {
        toast(r.error || '更新规则失败', 'danger');
      }
    };
  });

  view.querySelectorAll('[data-del-wl]').forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.getAttribute('data-del-wl');
      const target = btn.getAttribute('data-target');
      const ok = await confirmModal({
        title: `移除访问规则「${target}」？`,
        body: '移除后将立即按最新规则表对所有工作台生效。',
        confirmText: '确认移除',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/egress-whitelist/${id}`, { method: 'DELETE' });
      if (r.ok) {
        toast(`已移除规则 ${target}`);
        void renderSecurity(view, toolsEl);
      } else {
        toast(r.error || '移除失败', 'danger');
      }
    };
  });

  const blkTbodyInit = view.querySelector('#egress-blocked-tbody');
  if (blkTbodyInit) bindQuickAllowButtons(blkTbodyInit);
}
