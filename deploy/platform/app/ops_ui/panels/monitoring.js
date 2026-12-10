import {
  BASE,
  api,
  buildPanelSkeletonHtml,
  closeModal,
  confirmModal,
  esc,
  fmtDateTime,
  helpTip,
  openModal,
  syncSubTabHash,
  toast,
} from '../core.js';
import { openNativeTrajectoryInspector } from './audit.js';
import { renderCatalog } from './catalog.js';
import { triggerPlatformBackupExport } from './external.js';
import { renderSecurity } from './security.js';

let activeSection = 'feedback'; // 'feedback' | 'logs' | 'security' | 'mirrors'
let logScope = 'core'; // 'core' | 'service' | 'instance' | 'app'
let logTarget = 'platform';
let logTail = 200;
let feedbackStatusFilter = '';

const DEFAULT_CORE_SERVICES = [
  { id: 'platform', label: '控制面与开放网关 (platform)' },
  { id: 'hub', label: '门户认证与实例调度 (hub)' },
  { id: 'model-gateway', label: '逻辑模型网关 (model-gateway)' },
  { id: 'doc-service', label: '离线公共文档处理 (doc-service)' },
  { id: 'egress-proxy', label: '受控出站代理 (egress-proxy)' },
];

function labelFrom(items, value, fallback) {
  const hit = (items || []).find((it) => it && it.value === value);
  return hit && hit.label ? hit.label : fallback;
}

function feedbackPresetLabel(raw) {
  const clean = String(raw || '').trim().replace(/--ptc$/, '');
  if (!clean) return '';
  if (clean === 'standard') return '通用助手';
  return clean;
}

async function renderFeedbackTickets(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-fb-refresh">刷新工单</button>
    `;
    toolsEl.querySelector('#btn-fb-refresh').onclick = () => void renderFeedbackTickets(view, toolsEl);
  }

  const qs = feedbackStatusFilter ? `?status=${encodeURIComponent(feedbackStatusFilter)}` : '';
  const [fbRes, instRes] = await Promise.all([
    api(`/admin/feedback${qs}`),
    api('/admin/instances'),
  ]);
  if (!view.isConnected) return;

  const tickets = fbRes.ok && Array.isArray(fbRes.data?.tickets) ? fbRes.data.tickets : [];
  const statusItems = fbRes.ok && Array.isArray(fbRes.data?.statuses) ? fbRes.data.statuses : [];
  const categoryItems = fbRes.ok && Array.isArray(fbRes.data?.categories) ? fbRes.data.categories : [];
  const runningUsers = new Set(
    ((instRes.data && instRes.data.instances) || [])
      .filter((it) => it.running)
      .map((it) => it.username),
  );

  const openReplyModal = (tk) => {
    const submitterLabel = tk.real_name ? `${tk.real_name} (${tk.username})` : tk.username;
    openModal({
      title: `处理用户反馈工单 · ${tk.ticket_id}`,
      size: 'm',
      html: `
        <form id="fb-reply-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="ops-card ops-card--subtle" style="padding:12px 14px;display:flex;flex-direction:column;gap:6px;">
            <div style="font-size:13px;font-weight:600;">提单人：${esc(submitterLabel)} · 分类：${esc(tk.category_label || labelFrom(categoryItems, tk.category, tk.category || ''))}</div>
            <div style="font-size:13px;color:var(--q-text-1);white-space:pre-wrap;">${esc(tk.content)}</div>
            ${tk.error_summary ? `<code style="font-size:12px;color:var(--q-danger);white-space:pre-wrap;">${esc(tk.error_summary)}</code>` : ''}
          </div>
          <div class="q-field">
            <label class="q-field__label">工单流转状态</label>
            <select class="q-input" name="status">
              ${statusItems
                .map(
                  (s) =>
                    `<option value="${esc(s.value)}" ${tk.status === s.value ? 'selected' : ''}>${esc(s.label)}</option>`,
                )
                .join('')}
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">管理员回复说明（员工在个人工作台「我的反馈」中实时可见）</label>
            <textarea class="q-textarea" name="admin_reply" rows="4" placeholder="请填写问题原因定位与处理结论…">${esc(tk.admin_reply || '')}</textarea>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="fb-reply-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="fb-reply-save">保存回复与状态</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#fb-reply-cancel').onclick = closeModal;
        el.querySelector('#fb-reply-form').onsubmit = async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const btn = el.querySelector('#fb-reply-save');
          if (btn) btn.disabled = true;
          const r = await api(`/admin/feedback/${encodeURIComponent(tk.ticket_id)}`, {
            method: 'PATCH',
            body: {
              status: String(fd.get('status') || tk.status || 'open'),
              admin_reply: String(fd.get('admin_reply') || '').trim(),
            },
          });
          if (btn) btn.disabled = false;
          if (!r.ok) {
            toast(r.error || '更新反馈工单失败', 'danger');
            return;
          }
          closeModal();
          toast('反馈工单已更新');
          void renderFeedbackTickets(view, toolsEl);
        };
      },
    });
  };

  view.innerHTML = `
    <section class="ops-card" style="display:flex;flex-direction:column;gap:14px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:4px;">
          <span class="q-section-title">问题反馈工单${fbRes.ok ? ` (${tickets.length})` : ''}</span>
          ${helpTip('员工一键附带会话编号提单后，可在此直接打开对应会话的只读原生轨迹排查原因并回复处理结果。')}
        </div>
        <div class="q-seg" role="group">
          <button type="button" class="q-seg__item" aria-pressed="${feedbackStatusFilter === ''}" data-fb-st="">全部</button>
          ${statusItems
            .filter((s) => s.value !== 'closed')
            .map(
              (s) =>
                `<button type="button" class="q-seg__item" aria-pressed="${feedbackStatusFilter === s.value}" data-fb-st="${esc(s.value)}">${esc(s.label)}</button>`,
            )
            .join('')}
        </div>
      </div>

      ${
        !fbRes.ok
          ? `
        <div class="q-notice" data-tone="danger" data-testid="ops-feedback-error">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;width:100%;">
            <span>加载用户反馈工单失败：${esc(fbRes.error || '服务端暂未响应，请稍后重试')}</span>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-fb-retry">重试</button>
          </div>
        </div>
      `
          : `
      <div class="q-table-wrap">
        <table class="q-table" data-testid="ops-feedback-table">
          <thead>
            <tr>
              <th style="width:132px;">提交时间</th>
              <th style="width:136px;">提单员工</th>
              <th style="width:116px;">分类与状态</th>
              <th style="min-width:220px;">问题描述与错误摘要</th>
              <th style="width:180px;">管理员回复</th>
              <th class="q-col-actions">操作</th>
            </tr>
          </thead>
          <tbody>
            ${
              tickets.length
                ? tickets
                    .map((t) => {
                      const tone =
                        t.status === 'resolved' || t.status === 'closed'
                          ? 'ok'
                          : t.status === 'in_progress'
                            ? 'warn'
                            : 'danger';
                      const userTitle = t.real_name ? `${t.real_name} (${t.username})` : t.username;
                      const presetText = feedbackPresetLabel(t.preset_id);
                      return `
                    <tr class="q-row">
                      <td class="q-subtle q-nowrap">${esc(fmtDateTime(t.created_at))}</td>
                      <td style="font-weight:500;">
                        <div>${esc(userTitle)}</div>
                        ${presetText ? `<div class="q-subtle" style="font-size:12px;">${esc(presetText)}</div>` : ''}
                      </td>
                      <td class="q-nowrap">
                        <span class="q-status" data-tone="${tone}">
                          <i class="q-status__dot"></i>
                          <span>${esc(t.status_label || labelFrom(statusItems, t.status, t.status || ''))}</span>
                        </span>
                        <div class="q-subtle" style="font-size:12px;margin-top:2px;">${esc(t.category_label || labelFrom(categoryItems, t.category, t.category || ''))}</div>
                      </td>
                      <td style="min-width:220px;">
                        <div style="white-space:pre-wrap;word-break:break-word;">${esc(t.content)}</div>
                        ${t.error_summary ? `<div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;margin-top:4px;">摘要：${esc(t.error_summary)}</div>` : ''}
                      </td>
                      <td class="q-muted" style="white-space:pre-wrap;word-break:break-word;">${esc(t.admin_reply || '—')}</td>
                      <td class="q-col-actions">
                        <div class="q-actions">
                          ${
                            t.session_id
                              ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-fb-inspect="${esc(t.session_id)}" data-fb-user="${esc(t.username)}">新标签页轨迹巡检</button>`
                              : ''
                          }
                          <button type="button" class="q-btn q-btn--primary q-btn--sm" data-fb-reply="${esc(t.ticket_id)}">回复处理</button>
                        </div>
                      </td>
                    </tr>
                  `;
                    })
                    .join('')
                : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">当前筛选条件下暂无员工反馈工单</td></tr>`
            }
          </tbody>
        </table>
      </div>
      `
      }
    </section>
  `;

  view.querySelector('#btn-fb-retry')?.addEventListener('click', () => {
    void renderFeedbackTickets(view, toolsEl);
  });

  view.querySelectorAll('[data-fb-st]').forEach((b) => {
    b.onclick = () => {
      feedbackStatusFilter = b.getAttribute('data-fb-st') || '';
      void renderFeedbackTickets(view, toolsEl);
    };
  });

  view.querySelectorAll('[data-fb-reply]').forEach((b) => {
    b.onclick = () => {
      const tid = b.getAttribute('data-fb-reply');
      const found = tickets.find((x) => x.ticket_id === tid);
      if (found) openReplyModal(found);
    };
  });

  view.querySelectorAll('[data-fb-inspect]').forEach((b) => {
    b.onclick = () => {
      const sid = b.getAttribute('data-fb-inspect') || '';
      const uname = b.getAttribute('data-fb-user') || '';
      void openNativeTrajectoryInspector(uname, sid, runningUsers.has(uname));
    };
  });
}

async function renderDiagnosticsAndLogs(view, toolsEl) {
  const [healthRes, usersRes, targetsRes, catRes] = await Promise.all([
    api('/admin/health'),
    api('/admin/users'),
    api('/admin/ops/log-targets'),
    api('/admin/catalog?category=app'),
  ]);
  if (!view.isConnected) return;

  const healthList = Array.isArray(healthRes.data?.services) ? healthRes.data.services : [];
  const users = Array.isArray(usersRes.data?.users) ? usersRes.data.users : [];
  const coreServices =
    Array.isArray(targetsRes.data?.core_services) && targetsRes.data.core_services.length
      ? targetsRes.data.core_services
      : DEFAULT_CORE_SERVICES;
  const externalServices = Array.isArray(targetsRes.data?.external_services)
    ? targetsRes.data.external_services
    : [];
  const managedApps =
    Array.isArray(targetsRes.data?.managed_apps) && targetsRes.data.managed_apps.length
      ? targetsRes.data.managed_apps
      : ((catRes.data && catRes.data.items) || [])
          .map((x) => ({
            title: x.title || x.item,
            svc: (x.spec && x.spec.managedService) || '',
          }))
          .filter((x) => x.svc);

  if (logScope === 'instance' && (!logTarget || coreServices.some((c) => c.id === logTarget))) {
    logTarget = (users[0] && users[0].username) || '';
  } else if (logScope === 'service' && (!logTarget || !externalServices.some((s) => s.name === logTarget))) {
    logTarget = (externalServices[0] && externalServices[0].name) || '';
  } else if (logScope === 'app' && (!logTarget || !managedApps.some((a) => a.svc === logTarget))) {
    logTarget = (managedApps[0] && managedApps[0].svc) || '';
  } else if (
    logScope === 'core' &&
    !coreServices.some((c) => c.id === logTarget) &&
    !externalServices.some((s) => `service:${s.name}` === logTarget || s.name === logTarget)
  ) {
    logTarget = 'platform';
  }

  const downloadAdminFile = async (btn, endpointUrl, fallbackName, loadingLabel, successLabel) => {
    if (btn) btn.disabled = true;
    const orig = btn ? btn.textContent : '';
    if (btn) btn.textContent = loadingLabel;
    try {
      const resp = await fetch(endpointUrl, { credentials: 'same-origin' });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.error || `导出失败（HTTP ${resp.status}）`);
      }
      const blob = await resp.blob();
      const disp = resp.headers.get('content-disposition') || '';
      const m = disp.match(/filename="([^"]+)"/);
      const fname = (m && m[1]) || fallbackName;
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      toast(`${successLabel} ${fname} 已开始下载`);
    } catch (err) {
      toast((err && err.message) || `${successLabel}导出失败`, 'danger');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-export-deploy-snapshot">导出部署快照 (.md)</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-export-diag-zip">导出脱敏诊断包 (.zip)</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-diag-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-diag-refresh').onclick = () => renderDiagnosticsAndLogs(view, toolsEl);
    toolsEl.querySelector('#btn-export-deploy-snapshot').onclick = (ev) => {
      void downloadAdminFile(
        ev.currentTarget,
        `${BASE}/api/admin/deployment/snapshot?format=md`,
        'dsh-deployment-snapshot.md',
        '正在导出快照…',
        '脱敏部署快照',
      );
    };
    toolsEl.querySelector('#btn-export-diag-zip').onclick = (ev) => {
      const targetUser = logScope === 'instance' ? logTarget : '';
      const qs = targetUser ? `?username=${encodeURIComponent(targetUser)}` : '';
      void downloadAdminFile(
        ev.currentTarget,
        `${BASE}/api/admin/diagnostics/bundle${qs}`,
        'dsh-diagnostics.zip',
        '正在脱敏打包…',
        '脱敏运维诊断包',
      );
    };
  }

  view.innerHTML = `
    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;">
      <div class="q-section-head" style="margin-bottom:0;">
        <div style="display:flex;align-items:center;gap:6px;">
          <span class="q-section-title">核心链路实时连通状态</span>
          ${helpTip('自动掩码敏感密钥与令牌，全程免登录服务器排查故障。')}
        </div>
      </div>
      <div class="ops-health-grid">
        ${healthList
          .map((h) => {
            const tone = h.ok ? 'ok' : h.optional ? 'idle' : 'danger';
            const st = h.ok ? `${h.ms ?? 0} ms 正常` : h.optional ? '按需可选' : '连接异常';
            return `
              <div class="ops-health-card">
                <span class="ops-health-card__title">${esc(h.title || h.name)}</span>
                <span class="q-status" data-tone="${tone}" style="flex-shrink:0;"><i class="q-status__dot"></i><span>${esc(st)}</span></span>
              </div>
            `;
          })
          .join('')}
      </div>
    </section>

    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;">
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div class="q-seg" role="group" aria-label="日志查看范围" style="align-self:flex-start;">
          <button type="button" class="q-seg__item" aria-pressed="${logScope === 'core'}" data-log-scope="core">核心控制面</button>
          <button type="button" class="q-seg__item" aria-pressed="${logScope === 'service'}" data-log-scope="service">外部场景服务 (${externalServices.length})</button>
          <button type="button" class="q-seg__item" aria-pressed="${logScope === 'instance'}" data-log-scope="instance">个人工作台实例</button>
          <button type="button" class="q-seg__item" aria-pressed="${logScope === 'app'}" data-log-scope="app">全栈业务应用 (${managedApps.length})</button>
        </div>

        <div style="display:flex;align-items:center;gap:8px;flex-wrap:nowrap;min-width:0;overflow-x:auto;" data-testid="diag-log-controls-bar">
          ${
            logScope === 'core'
              ? `
                <select class="q-input q-input--sm" id="diag-target-select" style="flex:1 1 240px;min-width:200px;max-width:380px;">
                  <optgroup label="核心控制面组件">
                    ${coreServices.map((c) => `<option value="${esc(c.id)}" ${c.id === logTarget ? 'selected' : ''}>${esc(c.label)}</option>`).join('')}
                  </optgroup>
                  ${
                    externalServices.length
                      ? `<optgroup label="已接入外部场景服务">
                          ${externalServices
                            .map(
                              (s) =>
                                `<option value="service:${esc(s.name)}" ${logTarget === `service:${s.name}` || logTarget === s.name ? 'selected' : ''}>${esc(s.title)} (${esc(s.name)})</option>`,
                            )
                            .join('')}
                        </optgroup>`
                      : ''
                  }
                </select>
              `
              : logScope === 'service'
                ? `
                <select class="q-input q-input--sm" id="diag-target-select" style="flex:1 1 240px;min-width:200px;max-width:380px;">
                  ${
                    externalServices.length
                      ? externalServices
                          .map(
                            (s) =>
                              `<option value="${esc(s.name)}" ${s.name === logTarget ? 'selected' : ''}>${esc(s.title)} (${esc(s.name)})</option>`,
                          )
                          .join('')
                      : '<option value="">暂无已登记外部场景服务</option>'
                  }
                </select>
              `
                : logScope === 'instance'
                  ? `
                <select class="q-input q-input--sm" id="diag-target-select" style="flex:1 1 240px;min-width:200px;max-width:380px;">
                  ${
                    users.length
                      ? users
                          .map(
                            (u) =>
                              `<option value="${esc(u.username)}" ${u.username === logTarget ? 'selected' : ''}>${esc(u.real_name || u.username)} (${esc(u.username)})</option>`,
                          )
                          .join('')
                      : '<option value="">暂无已登记用户</option>'
                  }
                </select>
              `
                  : `
                <select class="q-input q-input--sm" id="diag-target-select" style="flex:1 1 240px;min-width:200px;max-width:380px;">
                  ${
                    managedApps.length
                      ? managedApps
                          .map(
                            (a) =>
                              `<option value="${esc(a.svc)}" ${a.svc === logTarget ? 'selected' : ''}>${esc(a.title)} (${esc(a.svc)})</option>`,
                          )
                          .join('')
                      : '<option value="">暂无托管后端业务应用</option>'
                  }
                </select>
              `
          }

          <select class="q-input q-input--sm" id="diag-tail-select" style="width:120px;flex-shrink:0;">
            <option value="100" ${logTail === 100 ? 'selected' : ''}>最近 100 行</option>
            <option value="200" ${logTail === 200 ? 'selected' : ''}>最近 200 行</option>
            <option value="500" ${logTail === 500 ? 'selected' : ''}>最近 500 行</option>
          </select>

          <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;margin-left:auto;">
            ${
              logScope === 'instance' && logTarget
                ? `<button type="button" class="q-btn q-btn--danger q-btn--sm q-nowrap" id="btn-reset-user-plugins">一键重置插件环境</button>`
                : ''
            }
            <button type="button" class="q-btn q-btn--secondary q-btn--sm q-nowrap" id="btn-pull-logs">拉取最新日志</button>
          </div>
        </div>
      </div>

      <div id="diag-log-output">
        <div class="q-subtle" style="padding:16px 0;">正在拉取实时脱敏日志…</div>
      </div>
    </section>
  `;

  const loadLogsNow = async () => {
    const out = view.querySelector('#diag-log-output');
    if (!out) return;
    if (!logTarget) {
      out.innerHTML = `<div class="q-subtle" style="padding:16px 0;">当前范围暂无可查询的目标容器</div>`;
      return;
    }
    out.innerHTML = `<div class="q-subtle" style="padding:16px 0;">正在读取 <code>${esc(logTarget)}</code> 最近 ${logTail} 行日志…</div>`;
    const r = await api(
      `/admin/diagnostics/logs?scope=${encodeURIComponent(logScope)}&target=${encodeURIComponent(logTarget)}&tail=${logTail}`,
      { noCache: true },
    );
    if (!view.isConnected) return;
    if (!r.ok) {
      out.innerHTML = `<div class="q-notice" data-tone="warn">${esc(r.error || '目标容器当前休眠或尚未产生日志')}</div>`;
      return;
    }
    const d = r.data || {};
    const mainLogs = String(d.logs || '').trim() || '（暂无标准输出日志）';
    const bootEntries = d.boot_logs && typeof d.boot_logs === 'object' ? Object.entries(d.boot_logs) : [];
    out.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:10px;">
        <pre style="margin:0;padding:14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);font:12px/1.55 var(--q-font-mono);color:var(--q-text-1);max-height:420px;overflow:auto;white-space:pre-wrap;word-break:break-all;">${esc(mainLogs)}</pre>
        ${bootEntries
          .map(
            ([bname, btxt]) => `
              <details style="padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">
                <summary style="cursor:pointer;font-weight:600;font-size:12.5px;color:var(--q-text-2);">启动与插件履约子日志 · ${esc(bname)}</summary>
                <pre style="margin:8px 0 0;font:12px/1.5 var(--q-font-mono);color:var(--q-text-1);max-height:240px;overflow:auto;white-space:pre-wrap;word-break:break-all;">${esc(String(btxt || ''))}</pre>
              </details>
            `,
          )
          .join('')}
      </div>
    `;
  };

  view.querySelectorAll('[data-log-scope]').forEach((btn) => {
    btn.onclick = () => {
      logScope = btn.getAttribute('data-log-scope') || 'core';
      void renderDiagnosticsAndLogs(view, toolsEl);
    };
  });

  view.querySelector('#diag-target-select')?.addEventListener('change', (ev) => {
    logTarget = ev.target.value;
    void loadLogsNow();
  });

  view.querySelector('#diag-tail-select')?.addEventListener('change', (ev) => {
    logTail = Number.parseInt(ev.target.value, 10) || 200;
    void loadLogsNow();
  });

  view.querySelector('#btn-pull-logs')?.addEventListener('click', () => void loadLogsNow());

  view.querySelector('#btn-reset-user-plugins')?.addEventListener('click', async (ev) => {
    if (!logTarget) return;
    const btn = ev.currentTarget;
    const ok = await confirmModal({
      title: `重置「${logTarget}」的工作台插件环境？`,
      body: '将从只读黄金模板重建该成员的插件运行目录并重启实例。成员个人资料库文档与历史对话记录 100% 完整保留、不受影响。',
      confirmText: '确认重置并恢复',
      tone: 'danger',
    });
    if (!ok) return;
    if (btn) btn.disabled = true;
    const r = await api(`/admin/instances/${encodeURIComponent(logTarget)}/reset-plugins`, {
      method: 'POST',
      body: {},
    });
    if (btn) btn.disabled = false;
    if (r.ok) {
      toast(`已为 ${logTarget} 下发黄金插件环境重置指令`);
      void loadLogsNow();
    } else {
      toast(r.error || '重置插件运行环境失败', 'danger');
    }
  });

  await loadLogsNow();
}

export async function renderMonitoring(view, toolsEl, opts = {}) {
  if (opts.section && ['logs', 'feedback', 'security', 'mirrors'].includes(opts.section)) {
    activeSection = opts.section;
  } else if (opts.tab && ['feedback', 'logs', 'security', 'mirrors'].includes(opts.tab)) {
    activeSection = opts.tab;
  }

  const monGuides = {
    feedback: '集中受理员工提交的问题反馈，支持回复处理进展并一键新标签页查看只读原生轨迹。',
    logs: '免登录服务器终端，在线查看平台核心服务、托管应用与个人工作台容器的实时日志及健康诊断。',
    security: '统一管理个人容器出站网络围栏策略（默认放行配黑名单 / 严格白名单零秒热切）并支持实时拨测域名连通性。',
    mirrors: '维护内网离线 Python / Node / 驱动软件源清单，并支持一键导出平台全量逻辑备份归档包。',
  };

  view.innerHTML = `
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
      <div class="q-seg" role="group" aria-label="系统运维分栏" id="ops-monitoring-seg">
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'feedback'}" data-mon-sec="feedback">
          问题反馈
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'logs'}" data-mon-sec="logs">
          诊断与日志
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'security'}" data-mon-sec="security">
          联网与安全
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'mirrors'}" data-mon-sec="mirrors">
          离线源与备份
        </button>
      </div>
      <span id="ops-monitoring-guide">${helpTip(monGuides[activeSection] || '')}</span>
    </div>
    <div id="ops-monitoring-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#ops-monitoring-subview');
  const guideEl = view.querySelector('#ops-monitoring-guide');

  const mountActive = async () => {
    view.querySelectorAll('[data-mon-sec]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-mon-sec') === activeSection ? 'true' : 'false');
    });
    if (guideEl) guideEl.innerHTML = helpTip(monGuides[activeSection] || '');
    if (!subView) return;
    const subPanel = document.createElement('div');
    subPanel.style.display = 'contents';
    subPanel.innerHTML = buildPanelSkeletonHtml();
    const subTools = document.createElement('div');
    subTools.style.display = 'contents';
    subView.replaceChildren(subPanel);
    if (toolsEl) toolsEl.replaceChildren(subTools);

    if (activeSection === 'logs') {
      await renderDiagnosticsAndLogs(subPanel, subTools);
    } else if (activeSection === 'feedback') {
      await renderFeedbackTickets(subPanel, subTools);
    } else if (activeSection === 'security') {
      await renderSecurity(subPanel, subTools);
    } else {
      const mirrorWrap = document.createElement('div');
      mirrorWrap.style.display = 'flex';
      mirrorWrap.style.flexDirection = 'column';
      mirrorWrap.style.gap = '20px';

      const catSlot = document.createElement('div');
      catSlot.style.display = 'contents';
      catSlot.innerHTML = buildPanelSkeletonHtml();

      const backupCard = document.createElement('section');
      backupCard.className = 'ops-card';
      backupCard.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:4px;">
            <span class="q-section-title">平台逻辑数据一键备份</span>
            ${helpTip('导出包含平台 26 张核心逻辑表（用户权限、能力目录、开放服务、接入密钥、反馈工单、日统计与审计流水）及 SHA-256 校验清单的 .tar.gz 归档包。')}
          </div>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="fnd-export-backup-btn">导出逻辑备份包 (.tar.gz)</button>
        </div>
      `;
      mirrorWrap.appendChild(catSlot);
      mirrorWrap.appendChild(backupCard);
      subPanel.replaceChildren(mirrorWrap);

      const exportBtn = backupCard.querySelector('#fnd-export-backup-btn');
      if (exportBtn) {
        exportBtn.onclick = () => void triggerPlatformBackupExport(exportBtn);
      }
      await renderCatalog(catSlot, subTools, {
        ...opts,
        tab: 'mirrors',
        mirrorsOnly: true,
      });
    }
  };

  syncSubTabHash(activeSection === 'feedback' ? 'infra' : `infra/${activeSection}`, { push: false });

  view.querySelectorAll('[data-mon-sec]').forEach((b) => {
    b.onclick = () => {
      activeSection = b.getAttribute('data-mon-sec') || 'feedback';
      syncSubTabHash(activeSection === 'feedback' ? 'infra' : `infra/${activeSection}`, { push: true });
      void mountActive();
    };
  });

  await mountActive();
}
