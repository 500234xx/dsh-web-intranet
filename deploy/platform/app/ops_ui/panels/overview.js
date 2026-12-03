import {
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
  updatePendingBadge,
} from '../core.js';

export async function renderOverview(view, toolsEl) {
  const [ovRes, usageRes, uRes] = await Promise.all([
    api('/admin/overview'),
    api('/admin/ai-usage'),
    api('/admin/users'),
  ]);
  const d = ovRes.data || {};
  const usage = usageRes.data || {};
  const users = (uRes.data && uRes.data.users) || [];
  const userNameMap = new Map(users.map((u) => [u.username, u.real_name || u.username]));
  const catalogTitleMap = new Map(Object.entries(d.catalog_titles || {}));

  if (!view.isConnected) return;
  updatePendingBadge(d.pending_publish_requests || 0);

  const health = Array.isArray(d.health) ? d.health : [];
  if (health.length) updateGlobalHealth(health);
  const pendingCount = Number(d.pending_publish_requests || 0);
  const idleCount = Array.isArray(d.instances_idle) ? d.instances_idle.length : 0;

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-recycle">回收闲置实例</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-refresh">刷新</button>
    `;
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
        ? `<div class="q-notice" data-tone="danger">加载运营概览数据失败：${esc(ovRes.error || '请点击右上角「刷新」重试')}</div>`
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
        <span class="q-metric__label">活跃成员 / 总人数</span>
        <span class="q-metric__value">${Number(d.users_active_today || 0)} / ${Number(d.users_total || 0)}</span>
        <span class="q-metric__sub">在线工作台 ${Number(d.instances_running || 0)} 个${idleCount > 0 ? ` · 闲置 ${idleCount} 个` : ''}</span>
      </button>
      <button type="button" class="q-metric" id="metric-sessions">
        <span class="q-metric__label">今日对话会话</span>
        <span class="q-metric__value">${Number(d.sessions_today || 0)}</span>
        <span class="q-metric__sub">东八区自然日已开展协作会话</span>
      </button>
      <button type="button" class="q-metric" data-tone="${pendingCount > 0 ? 'warn' : ''}" id="metric-catalog">
        <span class="q-metric__label">已启用应用与数字员工</span>
        <span class="q-metric__value">${Number(d.catalog_total || 0)}</span>
        <span class="q-metric__sub">${pendingCount > 0 ? `${pendingCount} 项申请待审批` : '全员与部门按需分发就绪'}</span>
      </button>
      <button type="button" class="q-metric" id="metric-library">
        <span class="q-metric__label">个人资料库索引文档</span>
        <span class="q-metric__value">${Number(d.library_docs_total || 0)}</span>
        <span class="q-metric__sub">各成员工作空间已同步全文检索文档总数</span>
      </button>
    </div>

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
              <span class="ops-guide-card__desc">查阅 OpenAPI 3.1 智能体对话、模型池与公共能力接口并在线联调</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="org-acl">
              <span class="ops-guide-card__title">业务应用与能力授权</span>
              <span class="ops-guide-card__desc">按四级组织树分发业务应用与数字员工，或执行 7 项离线兼容性预检</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="keep-alive">
              <span class="ops-guide-card__title">花名册导入与实例配额</span>
              <span class="ops-guide-card__desc">网页上传 Excel/CSV 组织花名册，配置准入范围与常驻保活</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="egress">
              <span class="ops-guide-card__title">免命令行日志与联网策略</span>
              <span class="ops-guide-card__desc">当前：${esc(egressModeText)}（支持一键导出脱敏诊断包与容器日志查看）</span>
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
                  <th style="width:112px;">时间</th>
                  <th style="width:108px;">操作人</th>
                  <th style="width:148px;">事件类型</th>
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
                          return `
                      <tr class="q-row">
                        <td class="q-subtle q-nowrap">${esc(fmtTime(e.at))}</td>
                        <td class="q-nowrap">${esc(actorName)}</td>
                        <td><span class="q-tag">${esc(actionLabel(e.action))}</span></td>
                        <td class="q-muted" style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(auditTargetLabel(e, catalogTitleMap) || '—')}</td>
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
      else if (g === 'egress') void switchPanel('monitoring', { section: 'logs' });
    });
  });
}
