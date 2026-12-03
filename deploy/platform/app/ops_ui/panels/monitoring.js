import { BASE, api, confirmModal, esc, toast } from '../core.js';
import { renderAudit } from './audit.js';
import { renderSecurity } from './security.js';

let activeSection = 'logs'; // 'logs' | 'security' | 'audit'
let logScope = 'core'; // 'core' | 'instance' | 'app'
let logTarget = 'platform';
let logTail = 200;

const CORE_SERVICES = [
  { id: 'platform', label: '控制面与开放网关 (platform)' },
  { id: 'hub', label: '门户认证与实例调度 (hub)' },
  { id: 'model-gateway', label: '逻辑模型网关 (model-gateway)' },
  { id: 'doc-service', label: '离线公共文档处理 (doc-service)' },
  { id: 'egress-proxy', label: '受控出站代理 (egress-proxy)' },
];

async function renderDiagnosticsAndLogs(view, toolsEl) {
  const [healthRes, usersRes, catRes] = await Promise.all([
    api('/admin/health'),
    api('/admin/users'),
    api('/admin/catalog?category=app'),
  ]);
  if (!view.isConnected) return;

  const healthList = Array.isArray(healthRes.data?.services) ? healthRes.data.services : [];
  const users = Array.isArray(usersRes.data?.users) ? usersRes.data.users : [];
  const managedApps = ((catRes.data && catRes.data.items) || [])
    .map((x) => ({
      title: x.title || x.item,
      svc: (x.spec && x.spec.managedService) || '',
    }))
    .filter((x) => x.svc);

  if (logScope === 'instance' && (!logTarget || CORE_SERVICES.some((c) => c.id === logTarget))) {
    logTarget = (users[0] && users[0].username) || '';
  } else if (logScope === 'app' && (!logTarget || !managedApps.some((a) => a.svc === logTarget))) {
    logTarget = (managedApps[0] && managedApps[0].svc) || '';
  } else if (logScope === 'core' && !CORE_SERVICES.some((c) => c.id === logTarget)) {
    logTarget = 'platform';
  }

  const downloadBundle = async (btn, username = '') => {
    if (btn) btn.disabled = true;
    const orig = btn ? btn.textContent : '';
    if (btn) btn.textContent = '正在脱敏打包…';
    try {
      const qs = username ? `?username=${encodeURIComponent(username)}` : '';
      const resp = await fetch(`${BASE}/api/admin/diagnostics/bundle${qs}`, {
        credentials: 'same-origin',
      });
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.error || `导出失败（HTTP ${resp.status}）`);
      }
      const blob = await resp.blob();
      const disp = resp.headers.get('content-disposition') || '';
      const m = disp.match(/filename="([^"]+)"/);
      const fname = (m && m[1]) || 'dsh-diagnostics.zip';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      toast(`脱敏运维诊断包 ${fname} 已开始下载`);
    } catch (err) {
      toast((err && err.message) || '导出诊断包失败', 'danger');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-export-diag-zip">导出脱敏诊断包 (.zip)</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-diag-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-diag-refresh').onclick = () => renderDiagnosticsAndLogs(view, toolsEl);
    toolsEl.querySelector('#btn-export-diag-zip').onclick = (ev) => {
      const targetUser = logScope === 'instance' ? logTarget : '';
      void downloadBundle(ev.currentTarget, targetUser);
    };
  }

  view.innerHTML = `
    <section class="ops-card" style="display:flex;flex-direction:column;gap:12px;">
      <div class="q-section-head" style="margin-bottom:0;">
        <span class="q-section-title">核心链路实时连通状态</span>
        <span class="q-subtle">自动掩码敏感密钥与令牌，全程免登录服务器排查故障</span>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;">
        ${healthList
          .map((h) => {
            const tone = h.ok ? 'ok' : h.optional ? 'idle' : 'danger';
            const st = h.ok ? `${h.ms ?? 0} ms 正常` : h.optional ? '按需可选' : '连接异常';
            return `
              <div style="padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;align-items:center;justify-content:space-between;gap:8px;">
                <span style="font-weight:500;font-size:13px;">${esc(h.title || h.name)}</span>
                <span class="q-status" data-tone="${tone}"><i class="q-status__dot"></i><span>${esc(st)}</span></span>
              </div>
            `;
          })
          .join('')}
      </div>
    </section>

    <section class="ops-card" style="display:flex;flex-direction:column;gap:14px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <div class="q-seg" role="group" aria-label="日志查看范围">
            <button type="button" class="q-seg__item" aria-pressed="${logScope === 'core'}" data-log-scope="core">核心控制面</button>
            <button type="button" class="q-seg__item" aria-pressed="${logScope === 'instance'}" data-log-scope="instance">个人工作台实例</button>
            <button type="button" class="q-seg__item" aria-pressed="${logScope === 'app'}" data-log-scope="app">全栈业务应用 (${managedApps.length})</button>
          </div>

          ${
            logScope === 'core'
              ? `
                <select class="q-input q-input--sm" id="diag-target-select" style="min-width:230px;">
                  ${CORE_SERVICES.map((c) => `<option value="${esc(c.id)}" ${c.id === logTarget ? 'selected' : ''}>${esc(c.label)}</option>`).join('')}
                </select>
              `
              : logScope === 'instance'
                ? `
                <select class="q-input q-input--sm" id="diag-target-select" style="min-width:240px;">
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
                <select class="q-input q-input--sm" id="diag-target-select" style="min-width:230px;">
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

          <select class="q-input q-input--sm" id="diag-tail-select" style="width:124px;">
            <option value="100" ${logTail === 100 ? 'selected' : ''}>最近 100 行</option>
            <option value="200" ${logTail === 200 ? 'selected' : ''}>最近 200 行</option>
            <option value="500" ${logTail === 500 ? 'selected' : ''}>最近 500 行</option>
          </select>
        </div>

        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          ${
            logScope === 'instance' && logTarget
              ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" id="btn-reset-user-plugins">一键重置插件环境</button>`
              : ''
          }
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-pull-logs">拉取最新日志</button>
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
    const ok = await confirmModal({
      title: `重置「${logTarget}」的工作台插件环境？`,
      body: '将从只读黄金模板重建该成员的插件运行目录并重启实例。成员个人资料库文档与历史对话记录 100% 完整保留、不受影响。',
      confirmText: '确认重置并恢复',
      tone: 'danger',
    });
    if (!ok) return;
    const btn = ev.currentTarget;
    btn.disabled = true;
    const r = await api(`/admin/instances/${encodeURIComponent(logTarget)}/reset-plugins`, {
      method: 'POST',
      body: {},
    });
    btn.disabled = false;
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
  if (opts.section && ['logs', 'security', 'audit'].includes(opts.section)) {
    activeSection = opts.section;
  } else if (opts.tab && ['security', 'audit'].includes(opts.tab)) {
    activeSection = opts.tab;
  }

  view.innerHTML = `
    <div class="q-seg" role="group" aria-label="运维监控分栏" id="ops-monitoring-seg" style="align-self:flex-start;">
      <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'logs'}" data-mon-sec="logs">
        链路诊断与容器日志
      </button>
      <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'security'}" data-mon-sec="security">
        安全围栏策略
      </button>
      <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'audit'}" data-mon-sec="audit">
        统一运行与审计日志
      </button>
    </div>
    <div id="ops-monitoring-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#ops-monitoring-subview');

  const mountActive = async () => {
    view.querySelectorAll('[data-mon-sec]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-mon-sec') === activeSection ? 'true' : 'false');
    });
    if (!subView) return;
    const subPanel = document.createElement('div');
    subPanel.style.display = 'contents';
    const subTools = document.createElement('div');
    subTools.style.display = 'contents';
    subView.replaceChildren(subPanel);
    if (toolsEl) toolsEl.replaceChildren(subTools);

    if (activeSection === 'logs') {
      await renderDiagnosticsAndLogs(subPanel, subTools);
    } else if (activeSection === 'security') {
      await renderSecurity(subPanel, subTools);
    } else {
      await renderAudit(subPanel, subTools);
    }
  };

  view.querySelectorAll('[data-mon-sec]').forEach((b) => {
    b.onclick = () => {
      activeSection = b.getAttribute('data-mon-sec') || 'logs';
      void mountActive();
    };
  });

  await mountActive();
}
