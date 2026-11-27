import {
  api,
  confirmModal,
  esc,
  fmtTime,
  openOneTimeTokenModal,
  switchPanel,
  toast,
  updatePendingBadge,
} from '../core.js';

export async function renderOverview(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-recycle">回收闲置实例</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-ov-refresh').onclick = () => renderOverview(view, toolsEl);
    toolsEl.querySelector('#btn-ov-recycle').onclick = async () => {
      const ok = await confirmModal({
        title: '回收超时闲置实例？',
        body: '将停止所有已超过空闲回收时限的运行中实例，用户会话与资料库数据均完整保留。',
        confirmText: '执行回收',
      });
      if (!ok) return;
      const r = await api('/admin/recycle', { method: 'POST', body: {} });
      if (r.ok) {
        const cnt = Array.isArray(r.data.stopped) ? r.data.stopped.length : 0;
        toast(`已完成闲置扫描，本次回收 ${cnt} 个实例`);
        void renderOverview(view, toolsEl);
      } else {
        toast(r.error || '回收操作失败', 'danger');
      }
    };
  }

  const [ovRes, svcRes] = await Promise.all([api('/admin/overview'), api('/admin/services')]);
  const d = ovRes.data || {};
  const services = (svcRes.data && svcRes.data.services) || [];
  updatePendingBadge(d.pending_publish_requests || 0);

  const unhealthy = Array.isArray(d.unhealthy) ? d.unhealthy : [];
  const pendingCount = Number(d.pending_publish_requests || 0);
  const idleCount = Array.isArray(d.instances_idle) ? d.instances_idle.length : 0;

  view.innerHTML = `
    ${
      unhealthy.length > 0 || pendingCount > 0
        ? `<button type="button" class="q-strip" id="ov-attention-strip">
            ${
              unhealthy.length > 0
                ? `<span class="q-status" data-tone="danger"><i class="q-status__dot"></i><span>异常服务：${esc(unhealthy.join('、'))}</span></span>`
                : ''
            }
            ${unhealthy.length > 0 && pendingCount > 0 ? '<span class="q-sep">·</span>' : ''}
            ${
              pendingCount > 0
                ? `<span class="q-status" data-tone="warn"><i class="q-status__dot"></i><span>${pendingCount} 条工坊能力待审核上架</span></span>`
                : ''
            }
            <span class="q-strip__go">前往处理 ›</span>
          </button>`
        : ''
    }

    <div class="q-metrics">
      <div class="q-metric q-metric--static">
        <span class="q-metric__label">运行中实例</span>
        <span class="q-metric__value">${Number(d.instances_running || 0)}</span>
        <span class="q-metric__sub">${idleCount > 0 ? `含超时闲置 ${idleCount} 个` : `登记账号 ${Number(d.users_total || 0)} 人`}</span>
      </div>
      <div class="q-metric q-metric--static">
        <span class="q-metric__label">今日活跃人数</span>
        <span class="q-metric__value">${Number(d.users_active_today || 0)}</span>
        <span class="q-metric__sub">东八区自然日口径</span>
      </div>
      <div class="q-metric q-metric--static">
        <span class="q-metric__label">今日活跃会话</span>
        <span class="q-metric__value">${Number(d.sessions_today || 0)}</span>
        <span class="q-metric__sub">产生审计动作的会话</span>
      </div>
      <button type="button" class="q-metric" data-tone="${pendingCount > 0 ? 'warn' : ''}" id="metric-pending-reqs">
        <span class="q-metric__label">待审上架申请</span>
        <span class="q-metric__value">${pendingCount}</span>
        <span class="q-metric__sub">目录共 ${Number(d.catalog_total || 0)} 项能力</span>
      </button>
      <button type="button" class="q-metric" id="metric-egress-rules">
        <span class="q-metric__label">出站白名单规则</span>
        <span class="q-metric__value">${Number(d.egress_rules_count || 0)}</span>
        <span class="q-metric__sub">默认拒绝未登记目标</span>
      </button>
    </div>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">核心基础设施健康状态</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th>组件名称</th>
              <th>状态</th>
              <th>探测详情</th>
            </tr>
          </thead>
          <tbody>
            ${(d.health || [])
              .map(
                (h) => `
              <tr class="q-row">
                <td class="q-nowrap" style="font-weight:500;">${esc(h.title ? `${h.title} (${h.name})` : h.name)}</td>
                <td>
                  <span class="q-status" data-tone="${h.ok ? 'ok' : 'danger'}">
                    <i class="q-status__dot"></i>
                    <span>${h.ok ? '正常' : '异常'}</span>
                  </span>
                </td>
                <td class="q-subtle">${esc(h.detail || h.url || '—')}</td>
              </tr>
            `,
              )
              .join('')}
          </tbody>
        </table>
      </div>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">业务应用后端服务接入</span>
      </div>
      <form id="svc-register-form" class="ops-card ops-card--subtle">
        <div class="ops-form-grid">
          <div class="q-field">
            <label class="q-field__label">服务标识</label>
            <input class="q-input" name="name" placeholder="例如 supervision" required />
          </div>
          <div class="q-field">
            <label class="q-field__label">内网服务地址</label>
            <input class="q-input" name="url" placeholder="例如 http://supervision-svc:8100" required />
          </div>
          <div>
            <button type="submit" class="q-btn q-btn--primary q-btn--md">登记并签发令牌</button>
          </div>
        </div>
      </form>

      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th>服务标识</th>
              <th>内网地址</th>
              <th>登记人</th>
              <th class="q-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            ${
              services.length
                ? services
                    .map(
                      (s) => `
                <tr class="q-row">
                  <td class="q-nowrap" style="font-weight:500;">${esc(s.name)}</td>
                  <td><code>${esc(s.url)}</code></td>
                  <td class="q-muted">${esc(s.created_by || 'system')}</td>
                  <td class="q-col-actions">
                    <button type="button" class="q-btn q-btn--danger q-btn--sm" data-revoke-svc="${esc(s.name)}">吊销</button>
                  </td>
                </tr>
              `,
                    )
                    .join('')
                : `<tr><td colspan="4" class="q-subtle" style="padding:20px;text-align:center;">暂无已登记的外部业务服务</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">最近管理与审计动态</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th style="width:140px;">时间</th>
              <th style="width:140px;">操作人</th>
              <th style="width:180px;">动作类型</th>
              <th>目标对象</th>
            </tr>
          </thead>
          <tbody>
            ${(d.ops_last || [])
              .map(
                (e) => `
              <tr class="q-row">
                <td class="q-subtle q-nowrap">${esc(fmtTime(e.at))}</td>
                <td class="q-nowrap">${esc(e.actor)}</td>
                <td><span class="q-tag">${esc(e.action)}</span></td>
                <td class="q-muted">${esc(e.target)}</td>
              </tr>
            `,
              )
              .join('')}
          </tbody>
        </table>
      </div>
    </section>
  `;

  view.querySelector('#ov-attention-strip')?.addEventListener('click', () => {
    if (pendingCount > 0) void switchPanel('catalog', { tab: 'reviews' });
    else view.querySelector('.ops-section')?.scrollIntoView({ behavior: 'smooth' });
  });
  view.querySelector('#metric-pending-reqs')?.addEventListener('click', () => {
    void switchPanel('catalog', { tab: 'reviews' });
  });
  view.querySelector('#metric-egress-rules')?.addEventListener('click', () => {
    void switchPanel('security');
  });

  view.querySelector('#svc-register-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    const r = await api('/admin/services', {
      method: 'POST',
      body: {
        name: String(fd.get('name') || '').trim(),
        url: String(fd.get('url') || '').trim(),
      },
    });
    if (r.ok && r.data.service) {
      openOneTimeTokenModal(r.data.service);
      void renderOverview(view, toolsEl);
    } else {
      toast(r.error || '登记服务失败', 'danger');
    }
  });

  view.querySelectorAll('[data-revoke-svc]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const name = btn.getAttribute('data-revoke-svc');
      const ok = await confirmModal({
        title: `吊销业务服务「${name}」？`,
        body: '吊销后，该服务的接入令牌将立即失效。',
        confirmText: '确认吊销',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/services/${encodeURIComponent(name)}`, { method: 'DELETE' });
      if (r.ok) {
        toast(`已吊销服务 ${name}`);
        void renderOverview(view, toolsEl);
      } else {
        toast(r.error || '吊销失败', 'danger');
      }
    });
  });
}
