import { api, confirmModal, esc, fmtTime, toast } from '../core.js';

let subTab = 'list'; // 'list' | 'quotas'
let searchKw = '';
let statusFilter = 'all'; // 'all' | 'running' | 'admin'

export async function renderUsers(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-refresh">刷新</button>`;
    toolsEl.querySelector('#btn-users-refresh').onclick = () => renderUsers(view, toolsEl);
  }

  const [uRes, qRes] = await Promise.all([api('/admin/users'), api('/admin/runtime-quotas')]);
  const users = (uRes.data && uRes.data.users) || [];
  const quotas = (qRes.data && qRes.data.quotas) || {};
  const syncMeta = (uRes.data && uRes.data.idp_sync) || {};

  const paint = () => {
    const kw = searchKw.trim().toLowerCase();
    const filtered = users.filter((u) => {
      if (statusFilter === 'running' && !u.running) return false;
      if (statusFilter === 'admin' && !(u.roles || []).includes('platform-admin')) return false;
      if (!kw) return true;
      return `${u.real_name || ''} ${u.username || ''} ${u.company_name || ''} ${u.dept || ''}`
        .toLowerCase()
        .includes(kw);
    });

    view.innerHTML = `
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'list'}" data-utab="list">
          <span>账号与实例台账</span>
          <span class="q-count">${users.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'quotas'}" data-utab="quotas">
          <span>容器运行配额</span>
        </button>
      </div>

      ${
        subTab === 'list'
          ? `
        <div class="ops-toolbar">
          <div class="ops-filters">
            <div class="q-seg" role="group">
              <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'all'}" data-ufilter="all">全部</button>
              <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'running'}" data-ufilter="running">运行中</button>
              <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'admin'}" data-ufilter="admin">管理员</button>
            </div>
            <input type="search" class="q-input" id="users-search-inp" value="${esc(searchKw)}" placeholder="搜索姓名、账号或所属部门…" style="width:260px;" />
          </div>
          <span class="q-subtle">统一认证名录同步：${esc(syncMeta.last ? fmtTime(syncMeta.last) : '实时同步')}</span>
        </div>

        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>姓名</th>
                <th>所属单位 / 部门</th>
                <th style="width:130px;">平台角色</th>
                <th style="width:120px;">实例状态</th>
                <th style="width:136px;">最近活跃</th>
                <th class="q-col-actions" style="width:190px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                filtered.length
                  ? filtered
                      .map((u) => {
                        const isAdm = (u.roles || []).includes('platform-admin');
                        const display = u.real_name || u.username;
                        const orgLine = [u.company_name, u.dept].filter(Boolean).join(' · ') || '—';
                        return `
                    <tr class="q-row">
                      <td class="q-nowrap" title="${esc(`${display} (${u.username})`)}">
                        <span style="font-weight:500;">${esc(display)}</span>
                        <span class="q-subtle" style="margin-left:6px;">${esc(u.username)}</span>
                      </td>
                      <td class="q-muted">${esc(orgLine)}</td>
                      <td>
                        ${isAdm ? '<span class="q-tag">平台管理员</span>' : '<span class="q-subtle">普通成员</span>'}
                      </td>
                      <td>
                        <span class="q-status" data-tone="${!u.enabled ? 'danger' : u.running ? 'ok' : 'idle'}">
                          <i class="q-status__dot"></i>
                          <span>${!u.enabled ? '已停用' : u.running ? '运行中' : '休眠'}</span>
                        </span>
                      </td>
                      <td class="q-subtle q-nowrap">${esc(fmtTime(u.last_activity))}</td>
                      <td class="q-col-actions">
                        <div style="display:inline-flex;gap:6px;">
                          <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-toggle-admin="${esc(u.username)}" data-is-admin="${isAdm ? '1' : '0'}">
                            ${isAdm ? '撤除管理员' : '设为管理员'}
                          </button>
                          ${
                            u.running
                              ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-stop-inst="${esc(u.username)}">停止实例</button>`
                              : ''
                          }
                        </div>
                      </td>
                    </tr>
                  `;
                      })
                      .join('')
                  : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">无匹配的账号记录</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `
          : `
        <form id="quotas-form" class="ops-card" style="max-width:760px;">
          <div class="q-section-title">单用户容器与回收策略（对新唤醒或重启实例生效）</div>
          <div class="ops-form-grid">
            <div class="q-field">
              <label class="q-field__label">单实例 CPU 上限（核）</label>
              <input class="q-input" type="number" step="0.5" min="0.5" max="32" name="instance_cpu_limit" value="${esc(quotas.instance_cpu_limit ?? 2)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">单实例内存上限</label>
              <input class="q-input" name="instance_mem_limit" value="${esc(quotas.instance_mem_limit ?? '4g')}" placeholder="例如 4g 或 3072m" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">最大进程数（PIDs）</label>
              <input class="q-input" type="number" min="64" max="4096" name="instance_pids_limit" value="${esc(quotas.instance_pids_limit ?? 512)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">全平台并发实例上限（0 为不限）</label>
              <input class="q-input" type="number" min="0" max="500" name="max_concurrent_instances" value="${esc(quotas.max_concurrent_instances ?? 0)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">实例空闲回收时长（分钟，≥ 1 分钟）</label>
              <input class="q-input" type="number" min="1" max="1440" name="idle_timeout_minutes" value="${esc(quotas.idle_timeout_minutes ?? 30)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">网页操作空闲回收（分钟）</label>
              <input class="q-input" type="number" min="0" max="240" name="browser_idle_minutes" value="${esc(quotas.browser_idle_minutes ?? 2)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">实例启动超时（秒）</label>
              <input class="q-input" type="number" min="30" max="600" name="spawn_http_timeout" value="${esc(quotas.spawn_http_timeout ?? 180)}" required />
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;padding-top:8px;">
            <button type="submit" class="q-btn q-btn--primary q-btn--md">保存配额策略</button>
          </div>
        </form>
      `
      }
    `;

    view.querySelectorAll('[data-utab]').forEach((b) => {
      b.onclick = () => {
        subTab = b.dataset.utab;
        paint();
      };
    });

    view.querySelectorAll('[data-ufilter]').forEach((b) => {
      b.onclick = () => {
        statusFilter = b.dataset.ufilter;
        paint();
      };
    });

    const sInp = view.querySelector('#users-search-inp');
    if (sInp) {
      sInp.oninput = (e) => {
        searchKw = e.target.value;
        const pos = sInp.selectionStart;
        paint();
        const nextInp = view.querySelector('#users-search-inp');
        if (nextInp) {
          nextInp.focus();
          nextInp.setSelectionRange(pos, pos);
        }
      };
    }

    view.querySelectorAll('[data-toggle-admin]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-toggle-admin');
        const curAdmin = btn.getAttribute('data-is-admin') === '1';
        const ok = await confirmModal({
          title: curAdmin ? `撤除「${uname}」的管理员权限？` : `授予「${uname}」平台管理员权限？`,
          body: curAdmin
            ? '撤除后该账号将立即无法访问运营管理台与管理接口。'
            : '授予后该账号可访问运营管理台并管理目录、白名单与审计流水。',
          confirmText: curAdmin ? '确认撤除' : '确认授予',
          tone: curAdmin ? 'danger' : 'primary',
        });
        if (!ok) return;
        const r = await api('/admin/roles', {
          method: curAdmin ? 'DELETE' : 'POST',
          body: { username: uname, role: 'platform-admin' },
        });
        if (r.ok) {
          toast('角色变更已生效');
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '变更失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-stop-inst]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-stop-inst');
        const ok = await confirmModal({
          title: `停止「${uname}」当前运行的实例？`,
          body: '正在执行的临时命令将中断，用户下次访问时会自动重新唤醒实例。',
          confirmText: '停止实例',
          tone: 'danger',
        });
        if (!ok) return;
        const r = await api(`/admin/instances/${encodeURIComponent(uname)}/stop`, {
          method: 'POST',
          body: {},
        });
        if (r.ok) {
          toast(`已停止 ${uname} 的实例`);
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '停止实例失败', 'danger');
        }
      };
    });

    view.querySelector('#quotas-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      const idleMin = Number(fd.get('idle_timeout_minutes'));
      const payload = {
        instance_cpu_limit: Number(fd.get('instance_cpu_limit')),
        instance_mem_limit: String(fd.get('instance_mem_limit') || '').trim(),
        instance_pids_limit: Number(fd.get('instance_pids_limit')),
        max_concurrent_instances: Number(fd.get('max_concurrent_instances')),
        idle_timeout_minutes: idleMin,
        idle_timeout_seconds: idleMin * 60,
        browser_idle_minutes: Number(fd.get('browser_idle_minutes')),
        spawn_http_timeout: Number(fd.get('spawn_http_timeout')),
      };
      const r = await api('/admin/runtime-quotas', { method: 'POST', body: payload });
      if (r.ok) {
        toast('容器运行配额已保存');
        void renderUsers(view, toolsEl);
      } else {
        toast(r.error || '保存配额失败', 'danger');
      }
    });
  };

  paint();
}
