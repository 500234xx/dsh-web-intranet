import {
  BASE,
  actionLabel,
  api,
  auditActorLabel,
  auditTargetLabel,
  confirmModal,
  esc,
  fmtTime,
  switchPanel,
  toast,
  updateGlobalHealth,
  updateOpsAlerts,
  updatePendingBadge,
} from '../core.js';

const CAT_LABELS = {
  app: '业务应用',
  plugin: '工作台插件',
  preset: '数字员工',
  skill: '技能',
  mcp: 'MCP 连接器',
};

let selectedDays = 30;

function renderDailyTrendSvg(dailyTrend) {
  const rows = Array.isArray(dailyTrend) ? dailyTrend : [];
  if (!rows.length) {
    return `<div class="q-subtle" style="padding:20px 0;text-align:center;">选定统计周期内暂无活跃与调用趋势数据</div>`;
  }
  const svgW = 760;
  const svgH = 186;
  const padL = 42;
  const padR = 14;
  const padT = 14;
  const padB = 28;
  const plotW = svgW - padL - padR;
  const plotH = svgH - padT - padB;
  const maxVal = Math.max(
    4,
    ...rows.map((r) => Math.max(Number(r.invocations || 0), Number(r.active_users || 0))),
  );
  const slotW = plotW / rows.length;
  const pairW = Math.min(22, Math.max(3, slotW * 0.72));
  const barW = Math.max(1.4, (pairW - (rows.length > 45 ? 0.6 : 1.6)) / 2);
  const gapW = Math.max(0.4, pairW - barW * 2);
  const labelStride = rows.length <= 10 ? 1 : rows.length <= 35 ? 5 : 15;

  const gridLines = [0, 0.5, 1]
    .map((ratio) => {
      const y = (padT + plotH * (1 - ratio)).toFixed(1);
      const tickVal = Math.round(maxVal * ratio);
      return `
        <line x1="${padL}" y1="${y}" x2="${svgW - padR}" y2="${y}" stroke="var(--q-chart-grid)" stroke-width="1" />
        <text x="${padL - 6}" y="${Number(y) + 4}" text-anchor="end" fill="var(--q-text-3)" font-size="11">${tickVal}</text>
      `;
    })
    .join('');

  const barsAndLabels = rows
    .map((r, idx) => {
      const calls = Number(r.invocations || 0);
      const uv = Number(r.active_users || 0);
      const cx = padL + idx * slotW + slotW / 2;
      const xCalls = cx - pairW / 2;
      const xUv = xCalls + barW + gapW;
      const hCalls = calls > 0 ? Math.max(3, (calls / maxVal) * plotH) : 1;
      const hUv = uv > 0 ? Math.max(3, (uv / maxVal) * plotH) : 1;
      const yCalls = padT + plotH - hCalls;
      const yUv = padT + plotH - hUv;
      const shortDate = String(r.date || '').slice(5);
      const showLabel = idx === 0 || idx === rows.length - 1 || (idx % labelStride === 0 && rows.length - 1 - idx >= Math.ceil(labelStride / 2));
      return `
        <g>
          <title>${esc(r.date)}：能力调用 ${calls} 次 · 活跃员工 ${uv} 人</title>
          <rect x="${xCalls.toFixed(1)}" y="${yCalls.toFixed(1)}" width="${barW.toFixed(1)}" height="${hCalls.toFixed(1)}" rx="1.5" fill="var(--q-chart-1)" />
          <rect x="${xUv.toFixed(1)}" y="${yUv.toFixed(1)}" width="${barW.toFixed(1)}" height="${hUv.toFixed(1)}" rx="1.5" fill="var(--q-chart-2)" />
          ${
            showLabel
              ? `<text x="${cx.toFixed(1)}" y="${svgH - 8}" text-anchor="middle" fill="var(--q-text-3)" font-size="10.5">${esc(shortDate)}</text>`
              : ''
          }
        </g>
      `;
    })
    .join('');

  return `
    <div class="ops-trend-svg-wrap" data-testid="ops-daily-trend-chart">
      <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" height="${svgH}" role="img" aria-label="每日活跃与能力调用趋势图" style="display:block;font-family:var(--q-font-sans);">
        ${gridLines}
        ${barsAndLabels}
      </svg>
    </div>
  `;
}

export async function renderOverview(view, toolsEl, opts = {}) {
  if (opts && [7, 30, 90].includes(Number(opts.days))) {
    selectedDays = Number(opts.days);
  }
  const [ovRes, usageRes, uRes, statsRes] = await Promise.all([
    api('/admin/overview'),
    api('/admin/ai-usage'),
    api('/admin/users'),
    api(`/admin/stats/usage?days=${selectedDays}`),
  ]);
  const d = ovRes.data || {};
  const usage = usageRes.data || {};
  const users = (uRes.data && uRes.data.users) || [];
  const stats = statsRes.data || {};
  const capStats = Array.isArray(stats.by_capability) ? stats.by_capability : [];
  const orgStats = Array.isArray(stats.by_org) ? stats.by_org : [];
  const dailyTrend = Array.isArray(stats.daily_trend) ? stats.daily_trend : [];
  const zeroCaps = Array.isArray(stats.zero_usage_capabilities) ? stats.zero_usage_capabilities : [];
  const gwMetrics = stats.gateway_metrics || {};
  const dedup = stats.global_dedup_totals || {};

  const userNameMap = new Map(users.map((u) => [u.username, u.real_name || u.username]));
  const catalogTitleMap = new Map(Object.entries(d.catalog_titles || {}));

  if (!view.isConnected) return;
  updatePendingBadge(d.pending_publish_requests || 0);
  if (Array.isArray(stats.ops_alerts)) {
    updateOpsAlerts(stats.ops_alerts);
  }

  const health = Array.isArray(d.health) ? d.health : [];
  if (health.length) updateGlobalHealth(health, stats.ops_alerts);
  const pendingCount = Number(d.pending_publish_requests || 0);
  const idleCount = Array.isArray(d.instances_idle) ? d.instances_idle.length : 0;
  const pausedCount = Number(d.instances_paused || 0);

  if (toolsEl) {
    toolsEl.innerHTML = `
      <div class="q-seg" role="group" aria-label="统计周期切换">
        <button type="button" class="q-seg__item" aria-pressed="${selectedDays === 7}" data-ov-days="7">近 7 天</button>
        <button type="button" class="q-seg__item" aria-pressed="${selectedDays === 30}" data-ov-days="30">近 30 天</button>
        <button type="button" class="q-seg__item" aria-pressed="${selectedDays === 90}" data-ov-days="90">近 90 天</button>
      </div>
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-ov-export-xlsx">导出统计报表 (.xlsx)</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-recycle">回收闲置实例</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-refresh">刷新</button>
    `;
    toolsEl.querySelectorAll('[data-ov-days]').forEach((btn) => {
      btn.onclick = () => {
        const nextDays = Number.parseInt(btn.getAttribute('data-ov-days') || '30', 10);
        if ([7, 30, 90].includes(nextDays) && nextDays !== selectedDays) {
          selectedDays = nextDays;
          void renderOverview(view, toolsEl);
        }
      };
    });
    toolsEl.querySelector('#btn-ov-export-xlsx').onclick = () => {
      window.open(`${BASE}/api/admin/stats/export.xlsx?days=${selectedDays}`, '_blank', 'noopener');
    };
    toolsEl.querySelector('#btn-ov-refresh').onclick = () => renderOverview(view, toolsEl);
    toolsEl.querySelector('#btn-ov-recycle').onclick = async () => {
      const ok = await confirmModal({
        title: '回收超时闲置实例？',
        body: '将停止所有已超过空闲回收时限的运行中实例（已开启「常驻保活」的成员实例自动保留），用户历史会话与个人资料库文件均完整保留。',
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

  const topPresets = Array.isArray(d.top_presets) ? d.top_presets : [];
  const maxPresetCount = Math.max(1, ...topPresets.map((p) => Number(p.count || 0)));

  const userTokenRank = Object.entries(usage.by_user || {})
    .filter(([u]) => u && u !== '?')
    .sort((a, b) => Number(b[1] || 0) - Number(a[1] || 0))
    .slice(0, 6);
  const maxUserTok = Math.max(1, ...userTokenRank.map(([, tok]) => Number(tok || 0)));

  const egressModeText = d.egress_mode === 'whitelist' ? '严格白名单模式' : '默认放行模式';

  view.innerHTML = `
    ${
      !ovRes.ok
        ? `<div class="q-notice" data-tone="danger"><div>加载数据看板失败：${esc(ovRes.error || '请点击右上角「刷新」重试')}</div></div>`
        : ''
    }
    ${
      pendingCount > 0
        ? `<button type="button" class="q-strip" id="ov-attention-strip">
            <span class="q-status" data-tone="warn"><i class="q-status__dot"></i><span>有 ${pendingCount} 项员工自建数字员工或技能正在等待上架审核</span></span>
            <span class="q-strip__go">前往审核 ›</span>
          </button>`
        : ''
    }

    <div class="q-metrics">
      <button type="button" class="q-metric" id="metric-users">
        <span class="q-metric__label">活跃成员 / 总人数（去重）</span>
        <span class="q-metric__value">${Number(d.users_active_today || 0)} / ${Number(dedup.total_users ?? d.users_total ?? 0)}</span>
        <span class="q-metric__sub">在线工作台 ${Number(d.instances_running || 0)} 个${pausedCount > 0 ? ` · 已冻结 ${pausedCount} 个` : ''}${idleCount > 0 ? ` · 闲置 ${idleCount} 个` : ''}</span>
      </button>
      <button type="button" class="q-metric" id="metric-sessions">
        <span class="q-metric__label">今日对话会话</span>
        <span class="q-metric__value">${Number(d.sessions_today || 0)}</span>
        <span class="q-metric__sub">近 ${selectedDays} 日累计 ${Number(dedup.session_count || 0)} 会话（已剔除系统巡检）</span>
      </button>
      <button type="button" class="q-metric" data-tone="${pendingCount > 0 ? 'warn' : ''}" id="metric-catalog">
        <span class="q-metric__label">已上架场景与能力</span>
        <span class="q-metric__value">${Number(d.catalog_total || 0)}</span>
        <span class="q-metric__sub">${pendingCount > 0 ? `${pendingCount} 项申请待审批` : '全员公开与按人精准授权就绪'}</span>
      </button>
      <button type="button" class="q-metric" id="metric-library">
        <span class="q-metric__label">个人资料库索引文档</span>
        <span class="q-metric__value">${Number(d.library_docs_total || 0)}</span>
        <span class="q-metric__sub">各成员工作空间已同步全文检索文档总数</span>
      </button>
    </div>

    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;">
      <div class="q-section-head" style="margin-bottom:0;">
        <div>
          <span class="q-section-title">每日活跃与能力调用趋势（近 ${selectedDays} 日）</span>
          <span class="q-subtle" style="margin-left:8px;">按自然日统计真实员工去重活跃数与场景能力调用量（已剔除管理员巡检）</span>
        </div>
        <div class="ops-trend-legend">
          <span><i class="ops-trend-swatch ops-trend-swatch--calls"></i>能力调用次数</span>
          <span><i class="ops-trend-swatch ops-trend-swatch--users"></i>活跃员工数 (UV)</span>
        </div>
      </div>
      ${renderDailyTrendSvg(dailyTrend)}
    </section>

    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;" data-testid="ops-gateway-quality-section">
      <div class="q-section-head" style="margin-bottom:0;">
        <div>
          <span class="q-section-title">模型与工具执行质量（近 ${selectedDays} 日）</span>
          <span class="q-subtle" style="margin-left:8px;">聚合开放能力网关、模型推理与工具执行日志耗时及报错分布</span>
        </div>
      </div>
      <div class="q-metrics">
        <div class="q-metric q-metric--static">
          <span class="q-metric__label">总调用次数</span>
          <span class="q-metric__value">${Number(gwMetrics.total_calls || 0).toLocaleString()}</span>
          <span class="q-metric__sub">开放接口、模型与工具执行总计</span>
        </div>
        <div class="q-metric q-metric--static">
          <span class="q-metric__label">平均响应耗时</span>
          <span class="q-metric__value">${Number(gwMetrics.avg_duration_ms || 0)} ms</span>
          <span class="q-metric__sub">具备耗时采样的真实调用均值</span>
        </div>
        <div class="q-metric q-metric--static" data-tone="${Number(gwMetrics.error_rate_pct || 0) >= 5 ? 'danger' : Number(gwMetrics.error_rate_pct || 0) >= 1 ? 'warn' : ''}">
          <span class="q-metric__label">异常报错率</span>
          <span class="q-metric__value">${Number(gwMetrics.error_rate_pct || 0).toFixed(2)}%</span>
          <span class="q-metric__sub">异常次数 ${Number(gwMetrics.error_calls || 0)} 次</span>
        </div>
        <div class="q-metric q-metric--static" data-tone="${zeroCaps.length > 0 ? 'warn' : ''}">
          <span class="q-metric__label">零调用闲置能力数</span>
          <span class="q-metric__value">${zeroCaps.length}</span>
          <span class="q-metric__sub">近 ${selectedDays} 日无任何调用记录</span>
        </div>
      </div>
      ${
        zeroCaps.length > 0
          ? `<details class="ops-zero-details" data-testid="ops-zero-usage-strip">
              <summary>
                <span>零调用闲置能力提醒：近 ${selectedDays} 日共有 ${zeroCaps.length} 项已上架能力为 0 次调用</span>
                <span class="q-subtle">展开查看明细 ›</span>
              </summary>
              <div class="ops-zero-tags">
                ${zeroCaps
                  .map(
                    (z) =>
                      `<span class="q-tag">${esc(z.title || z.id)} · ${esc(CAT_LABELS[z.category] || z.category)}</span>`,
                  )
                  .join('')}
              </div>
            </details>`
          : `<div class="q-subtle">零调用闲置能力提醒：近 ${selectedDays} 日全部已上架能力均有真实调用记录。</div>`
      }
    </section>

    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;">
      <div class="q-section-head" style="margin-bottom:0;">
        <div>
          <span class="q-section-title">分场景与能力运营明细（近 ${selectedDays} 日）</span>
          <span class="q-subtle" style="margin-left:8px;">含默认开启折算的真实启用人数与去系统调用独立活跃 UV</span>
        </div>
        <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ov-export-xlsx-inline">导出三表合一报表 (.xlsx)</button>
      </div>
      <div class="q-table-wrap" style="max-height:320px;overflow:auto;">
        <table class="q-table q-table--compact" data-testid="ops-stats-capability-table">
          <thead>
            <tr>
              <th>场景与能力名称</th>
              <th style="width:96px;">类型</th>
              <th style="width:96px;">可见范围</th>
              <th style="width:136px;">归口部门</th>
              <th class="q-col-num" style="width:110px;">真实启用人数</th>
              <th class="q-col-num" style="width:110px;">活跃人数 (UV)</th>
              <th class="q-col-num" style="width:100px;">关联会话</th>
              <th class="q-col-num" style="width:100px;">调用次数</th>
            </tr>
          </thead>
          <tbody>
            ${
              capStats.length
                ? capStats
                    .map(
                      (r) => `
                  <tr class="q-row">
                    <td>
                      <div style="display:flex;align-items:center;gap:6px;">
                        <span style="font-weight:500;">${esc(r.title || r.item)}</span>
                      </div>
                      <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:11.5px;">${esc(r.item)}</div>
                    </td>
                    <td class="q-nowrap"><span class="q-tag">${esc(CAT_LABELS[r.category] || r.category)}</span></td>
                    <td class="q-subtle q-nowrap">${r.visibility_mode === 'public' ? '全员公开' : '指定人员'}</td>
                    <td class="q-subtle">${esc(r.owner_dept || '—')}</td>
                    <td class="q-col-num" style="font-weight:500;">${Number(r.installed_users || 0)}</td>
                    <td class="q-col-num">${Number(r.active_users || 0)}</td>
                    <td class="q-col-num q-subtle">${Number(r.session_count || 0)}</td>
                    <td class="q-col-num" style="font-weight:500;">${Number(r.call_count || 0)}</td>
                  </tr>
                `,
                    )
                    .join('')
                : `<tr><td colspan="8" class="q-subtle" style="padding:18px;text-align:center;">暂无已上架场景或能力明细</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </section>

    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;">
      <div class="q-section-head" style="margin-bottom:0;">
        <div>
          <span class="q-section-title">分单位部门成效统计（近 ${selectedDays} 日 · 底部全局总人数按 DISTINCT 账号去重）</span>
        </div>
        <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ov-go-users-acl">用户与权限管理 ›</button>
      </div>
      <div class="q-table-wrap" style="max-height:300px;overflow:auto;">
        <table class="q-table q-table--compact" data-testid="ops-stats-org-table">
          <thead>
            <tr>
              <th>所属单位</th>
              <th>所属部门</th>
              <th class="q-col-num" style="width:104px;">登记人数</th>
              <th class="q-col-num" style="width:104px;">已准入人数</th>
              <th class="q-col-num" style="width:116px;">活跃人数 (UV)</th>
              <th class="q-col-num" style="width:116px;">智能体会话数</th>
              <th class="q-col-num" style="width:116px;">能力调用次数</th>
            </tr>
          </thead>
          <tbody>
            ${
              orgStats.length
                ? orgStats
                    .map(
                      (r) => `
                  <tr class="q-row">
                    <td style="font-weight:500;">${esc(r.unit_name || '未填单位')}</td>
                    <td class="q-muted">${esc(r.dept_name || '未填部门')}</td>
                    <td class="q-col-num">${Number(r.total_users || 0)}</td>
                    <td class="q-col-num">${Number(r.authorized_users || 0)}</td>
                    <td class="q-col-num" style="font-weight:500;">${Number(r.active_users || 0)}</td>
                    <td class="q-col-num">${Number(r.session_count || 0)}</td>
                    <td class="q-col-num">${Number(r.call_count || 0)}</td>
                  </tr>
                `,
                    )
                    .join('')
                : `<tr><td colspan="7" class="q-subtle" style="padding:18px;text-align:center;">暂无单位部门成效数据</td></tr>`
            }
          </tbody>
          <tfoot>
            <tr class="q-row">
              <td colspan="2">全局总计（按唯一账号 DISTINCT 去重）</td>
              <td class="q-col-num">${Number(dedup.total_users || 0)}</td>
              <td class="q-col-num">${Number(dedup.authorized_users || 0)}</td>
              <td class="q-col-num">${Number(dedup.active_users || 0)}</td>
              <td class="q-col-num">${Number(dedup.session_count || 0)}</td>
              <td class="q-col-num">${Number(dedup.call_count || 0)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </section>

    <div class="ops-overview-grid">
      <div class="ops-col-stack">
        <section class="ops-card">
          <div class="q-section-head" style="margin-bottom:0;">
            <span class="q-section-title">热门数字员工使用排行</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ov-go-presets">管理数字员工 ›</button>
          </div>
          ${
            topPresets.length
              ? `<div class="ops-rank-list">
                  ${topPresets
                    .map((p, idx) => {
                      const title = p.title || '通用助手';
                      const char = String(title).trim().slice(0, 1) || '专';
                      const pct = Math.max(8, Math.round((Number(p.count || 0) / maxPresetCount) * 100));
                      return `
                      <div class="ops-rank-row">
                        <span class="ops-rank-num">${idx + 1}</span>
                        <span class="ops-emp-avatar">${esc(char)}</span>
                        <div style="min-width:0;">
                          <div style="font-size:13.5px;font-weight:500;" class="q-nowrap">${esc(title)}</div>
                          <div class="ops-rank-bar-track"><div class="ops-rank-bar-fill" style="width:${pct}%;"></div></div>
                        </div>
                        <div class="q-subtle q-nowrap">${Number(p.sessions || 0)} 会话 · ${Number(p.count || 0)} 次交互</div>
                      </div>
                    `;
                    })
                    .join('')}
                </div>`
              : `<div class="q-subtle" style="padding:18px 0;text-align:center;">今日暂无对话调用记录，员工在首页选择数字员工提问后将自动汇总排行</div>`
          }
        </section>

        <section class="ops-card">
          <div class="q-section-head" style="margin-bottom:0;">
            <span class="q-section-title">成员算力消耗 Top 榜</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ov-go-models">模型网关 ›</button>
          </div>
          ${
            userTokenRank.length
              ? `<div class="ops-rank-list">
                  ${userTokenRank
                    .map(([uname, tok], idx) => {
                      const dname = userNameMap.get(uname) || uname;
                      const pct = Math.max(8, Math.round((Number(tok || 0) / maxUserTok) * 100));
                      return `
                      <div class="ops-rank-row">
                        <span class="ops-rank-num">${idx + 1}</span>
                        <span class="ops-emp-avatar">${esc(String(dname).slice(0, 1))}</span>
                        <div style="min-width:0;">
                          <div style="font-size:13.5px;font-weight:500;" class="q-nowrap">${esc(dname)}</div>
                          <div class="ops-rank-bar-track"><div class="ops-rank-bar-fill" style="width:${pct}%;"></div></div>
                        </div>
                        <div class="q-subtle q-nowrap">${Number(tok || 0).toLocaleString()} Tokens</div>
                      </div>
                    `;
                    })
                    .join('')}
                </div>`
              : `<div class="q-subtle" style="padding:18px 0;text-align:center;">暂无网关算力消耗流水</div>`
          }
        </section>
      </div>

      <div class="ops-col-stack">
        <section class="ops-card">
          <div class="q-section-head" style="margin-bottom:0;">
            <span class="q-section-title">管理员常用操作向导</span>
          </div>
          <div class="ops-guide-grid">
            <button type="button" class="ops-guide-card" data-guide="service-center">
              <span class="ops-guide-card__title">打开服务中心（接口手册）</span>
              <span class="ops-guide-card__desc">查阅 OpenAPI 3.1 智能体对话、System-One 快速决策与公共文档接口</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="org-acl">
              <span class="ops-guide-card__title">能力展陈与精准授权</span>
              <span class="ops-guide-card__desc">上传演示视频/操作手册，按全员公开或指定员工分发业务应用与数字员工</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="keep-alive">
              <span class="ops-guide-card__title">Excel 一表批量导入授权</span>
              <span class="ops-guide-card__desc">下载带能力字典的 Excel 模板，一次完成人员建档、登录准入与能力赋权</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="egress">
              <span class="ops-guide-card__title">反馈工单与原生轨迹巡检</span>
              <span class="ops-guide-card__desc">处理员工反馈工单，当前联网：${esc(egressModeText)}</span>
            </button>
          </div>
        </section>

        <section class="ops-card">
          <div class="q-section-head" style="margin-bottom:0;">
            <span class="q-section-title">最近管理与安全动态</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ov-go-audit">查看全部 ›</button>
          </div>
          <div class="q-table-wrap">
            <table class="q-table q-table--compact">
              <thead>
                <tr>
                  <th style="width:96px;">时间</th>
                  <th style="width:104px;">操作人</th>
                  <th style="width:128px;">事件类型</th>
                  <th>关联对象</th>
                </tr>
              </thead>
              <tbody>
                ${
                  (d.ops_last || []).length
                    ? (d.ops_last || [])
                        .slice(0, 8)
                        .map((e) => {
                          const actorName = auditActorLabel(e.actor, userNameMap);
                          const targetText = auditTargetLabel(e, catalogTitleMap) || '—';
                          return `
                      <tr class="q-row">
                        <td class="q-subtle q-nowrap">${esc(fmtTime(e.at))}</td>
                        <td class="q-nowrap" style="max-width:104px;overflow:hidden;text-overflow:ellipsis;" title="${esc(actorName)}">${esc(actorName)}</td>
                        <td class="q-nowrap"><span class="q-tag">${esc(actionLabel(e.action))}</span></td>
                        <td class="q-muted" style="max-width:168px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(targetText)}">${esc(targetText)}</td>
                      </tr>
                    `;
                        })
                        .join('')
                    : `<tr><td colspan="4" class="q-subtle" style="padding:18px;text-align:center;">暂无最新动态记录</td></tr>`
                }
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  `;

  view.querySelector('#ov-export-xlsx-inline')?.addEventListener('click', () => {
    window.open(`${BASE}/api/admin/stats/export.xlsx?days=${selectedDays}`, '_blank', 'noopener');
  });
  view.querySelector('#ov-go-users-acl')?.addEventListener('click', () => {
    void switchPanel('foundation', { section: 'users' });
  });
  view.querySelector('#ov-attention-strip')?.addEventListener('click', () => {
    void switchPanel('operations', { section: 'catalog', tab: 'reviews' });
  });
  view.querySelector('#metric-users')?.addEventListener('click', () => void switchPanel('foundation', { section: 'users' }));
  view.querySelector('#metric-sessions')?.addEventListener('click', () => void switchPanel('monitoring', { section: 'audit' }));
  view.querySelector('#metric-catalog')?.addEventListener('click', () => void switchPanel('operations', { section: 'catalog' }));
  view.querySelector('#metric-library')?.addEventListener('click', () => void switchPanel('foundation', { section: 'users' }));

  view.querySelector('#ov-go-presets')?.addEventListener('click', () =>
    void switchPanel('operations', { section: 'catalog', tab: 'presets' }),
  );
  view.querySelector('#ov-go-models')?.addEventListener('click', () =>
    void switchPanel('operations', { section: 'models' }),
  );
  view.querySelector('#ov-go-audit')?.addEventListener('click', () =>
    void switchPanel('monitoring', { section: 'audit' }),
  );

  view.querySelectorAll('[data-guide]').forEach((card) => {
    card.addEventListener('click', () => {
      const g = card.getAttribute('data-guide');
      if (g === 'service-center') window.open('api-docs', '_blank', 'noopener');
      else if (g === 'org-acl') void switchPanel('operations', { section: 'catalog', tab: 'apps' });
      else if (g === 'keep-alive') void switchPanel('foundation', { section: 'users', tab: 'list' });
      else if (g === 'egress') void switchPanel('monitoring', { section: 'feedback' });
    });
  });
}
