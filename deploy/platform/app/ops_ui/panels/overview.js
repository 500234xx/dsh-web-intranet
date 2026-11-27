import {
  actionLabel,
  api,
  closeDrawer,
  confirmModal,
  esc,
  fmtTime,
  openDrawer,
  switchPanel,
  toast,
  updatePendingBadge,
} from '../core.js';

function openHealthDrawer(health, unhealthy) {
  openDrawer({
    eyebrow: '底层服务健康巡检',
    title: unhealthy.length > 0 ? `${unhealthy.length} 项基础设施待关注` : '平台服务运行正常',
    size: 'm',
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-subtle">以下为平台核心组件与可选扩展服务的实时连通探测状态：</div>
        <div class="q-table-wrap">
          <table class="q-table q-table--compact">
            <thead>
              <tr>
                <th>服务名称</th>
                <th style="width:120px;">状态</th>
                <th style="width:110px;">响应延迟</th>
              </tr>
            </thead>
            <tbody>
              ${(health || [])
                .map((h) => {
                  const label = h.title || h.name || '服务节点';
                  const tone = h.ok ? 'ok' : h.optional ? 'idle' : 'danger';
                  const stText = h.ok ? '运行正常' : h.optional ? '未启用（可选）' : '连接异常';
                  const msText = h.ok && h.ms != null ? `${h.ms} ms` : '—';
                  return `
                  <tr class="q-row">
                    <td style="font-weight:500;">${esc(label)}</td>
                    <td>
                      <span class="q-status" data-tone="${tone}">
                        <i class="q-status__dot"></i>
                        <span>${stText}</span>
                      </span>
                    </td>
                    <td class="q-subtle">${esc(msText)}</td>
                  </tr>
                `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `,
    footerHtml: `<button type="button" class="q-btn q-btn--primary q-btn--md" id="health-drawer-close">关闭</button>`,
    onMount: (root) => {
      root.querySelector('#health-drawer-close').onclick = closeDrawer;
    },
  });
}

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

  if (!view.isConnected) return;
  updatePendingBadge(d.pending_publish_requests || 0);

  const health = Array.isArray(d.health) ? d.health : [];
  const unhealthy = Array.isArray(d.unhealthy) ? d.unhealthy : [];
  const pendingCount = Number(d.pending_publish_requests || 0);
  const idleCount = Array.isArray(d.instances_idle) ? d.instances_idle.length : 0;

  if (toolsEl) {
    const pillTone = unhealthy.length > 0 ? 'warn' : 'ok';
    const pillText = unhealthy.length > 0 ? `${unhealthy.length} 项服务待关注` : '系统服务正常';
    toolsEl.innerHTML = `
      <button type="button" class="ops-health-pill" data-tone="${pillTone}" id="btn-ov-health-pill" title="点击查看底层组件探测详情">
        <i class="q-status__dot"></i>
        <span>${esc(pillText)}</span>
      </button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-recycle">回收闲置实例</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-ov-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-ov-health-pill').onclick = () => openHealthDrawer(health, unhealthy);
    toolsEl.querySelector('#btn-ov-refresh').onclick = () => renderOverview(view, toolsEl);
    toolsEl.querySelector('#btn-ov-recycle').onclick = async () => {
      const ok = await confirmModal({
        title: '回收超时闲置实例？',
        body: '将停止所有已超过空闲回收时限的运行中实例，用户历史会话与资料库文档均完整保留。',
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
        <span class="q-metric__label">资料库沉淀文档</span>
        <span class="q-metric__value">${Number(d.library_docs_total || 0)}</span>
        <span class="q-metric__sub">含公共标准模板与部门协同文档</span>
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
            <button type="button" class="ops-guide-card" data-guide="new-preset">
              <span class="ops-guide-card__title">新建或管理数字员工</span>
              <span class="ops-guide-card__desc">可视化编写或智能生成官方数字员工，免打包即刻发布</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="org-acl">
              <span class="ops-guide-card__title">按部门配置应用权限</span>
              <span class="ops-guide-card__desc">按四级组织树精准指定业务应用与工具的可见范围</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="templates">
              <span class="ops-guide-card__title">维护公司公文与PPT模板</span>
              <span class="ops-guide-card__desc">上传标准公文、汇报课件模板或直接在线协同编辑</span>
            </button>
            <button type="button" class="ops-guide-card" data-guide="egress">
              <span class="ops-guide-card__title">配置联网访问策略</span>
              <span class="ops-guide-card__desc">当前：${esc(egressModeText)}（共有 ${Number(d.egress_rules_count || 0)} 条规则）</span>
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
                          const actorName = userNameMap.get(e.actor) || e.actor || '系统';
                          return `
                      <tr class="q-row">
                        <td class="q-subtle q-nowrap">${esc(fmtTime(e.at))}</td>
                        <td class="q-nowrap">${esc(actorName)}</td>
                        <td><span class="q-tag">${esc(actionLabel(e.action))}</span></td>
                        <td class="q-muted" style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(e.target || '—')}</td>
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
    void switchPanel('catalog', { tab: 'reviews' });
  });
  view.querySelector('#metric-users')?.addEventListener('click', () => void switchPanel('users'));
  view.querySelector('#metric-sessions')?.addEventListener('click', () => void switchPanel('governance', { tab: 'audit' }));
  view.querySelector('#metric-catalog')?.addEventListener('click', () => void switchPanel('catalog'));
  view.querySelector('#metric-library')?.addEventListener('click', () => void switchPanel('knowledge'));

  view.querySelector('#ov-go-presets')?.addEventListener('click', () => void switchPanel('catalog', { tab: 'presets' }));
  view.querySelector('#ov-go-models')?.addEventListener('click', () => void switchPanel('governance', { tab: 'models' }));
  view.querySelector('#ov-go-audit')?.addEventListener('click', () => void switchPanel('governance', { tab: 'audit' }));

  view.querySelectorAll('[data-guide]').forEach((card) => {
    card.addEventListener('click', () => {
      const g = card.getAttribute('data-guide');
      if (g === 'new-preset') void switchPanel('catalog', { tab: 'presets', openNewPreset: true });
      else if (g === 'org-acl') void switchPanel('catalog', { tab: 'apps' });
      else if (g === 'templates') void switchPanel('knowledge', { tab: 'templates' });
      else if (g === 'egress') void switchPanel('governance', { tab: 'security' });
    });
  });
}
