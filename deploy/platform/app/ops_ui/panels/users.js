import { api, confirmModal, currentUser, esc, fmtTime, toast } from '../core.js';

let subTab = 'list'; // 'list' | 'quotas'
let searchKw = '';
let statusFilter = 'all'; // 'all' | 'running' | 'admin'
let selectedOrgId = ''; // '' means 全部组织
const collapsedOrgIds = new Set();

function buildOrgTree(orgs, users) {
  const byId = new Map();
  const childrenMap = new Map();
  for (const o of orgs || []) {
    if (!o || !o.bizorg_id) continue;
    byId.set(o.bizorg_id, o);
    const pid = o.parent_bizorg_id && orgs.some((x) => x.bizorg_id === o.parent_bizorg_id) ? o.parent_bizorg_id : '';
    if (!childrenMap.has(pid)) childrenMap.set(pid, []);
    childrenMap.get(pid).push(o);
  }

  const subtreeMap = new Map();
  const collectSubtree = (oid) => {
    if (subtreeMap.has(oid)) return subtreeMap.get(oid);
    const set = new Set([oid]);
    for (const ch of childrenMap.get(oid) || []) {
      for (const subId of collectSubtree(ch.bizorg_id)) set.add(subId);
    }
    subtreeMap.set(oid, set);
    return set;
  };
  for (const oid of byId.keys()) collectSubtree(oid);

  const userMatchesOrg = (u, oid) => {
    if (!oid) return true;
    const subSet = subtreeMap.get(oid) || new Set([oid]);
    const uOrgs = new Set(Array.isArray(u.bizorg_ids) ? u.bizorg_ids : []);
    if (u.bizorg_id) uOrgs.add(u.bizorg_id);
    if (u.company_id) uOrgs.add(u.company_id);
    for (const id of uOrgs) {
      if (subSet.has(id)) return true;
    }
    const node = byId.get(oid);
    if (node && node.bizorg_name) {
      const orgPath = `${u.company_name || ''}/${u.dept || ''}`;
      if (orgPath.includes(node.bizorg_name)) return true;
    }
    return false;
  };

  const countByOrg = new Map();
  for (const oid of byId.keys()) {
    countByOrg.set(oid, users.filter((u) => userMatchesOrg(u, oid)).length);
  }

  return { byId, childrenMap, countByOrg, userMatchesOrg };
}

export async function renderUsers(view, toolsEl, opts = {}) {
  if (opts.tab) subTab = opts.tab;

  if (toolsEl) {
    toolsEl.innerHTML = `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-refresh">刷新</button>`;
    toolsEl.querySelector('#btn-users-refresh').onclick = () => renderUsers(view, toolsEl);
  }

  const [uRes, qRes, instRes] = await Promise.all([
    api('/admin/users'),
    api('/admin/runtime-quotas'),
    api('/admin/instances'),
  ]);
  const users = (uRes.data && uRes.data.users) || [];
  const orgs = (uRes.data && uRes.data.orgs) || [];
  const quotas = (qRes.data && qRes.data.quotas) || {};
  const syncMeta = (uRes.data && uRes.data.idp_sync) || {};
  const instMap = new Map(((instRes.data && instRes.data.instances) || []).map((it) => [it.username, it]));

  const { byId, childrenMap, countByOrg, userMatchesOrg } = buildOrgTree(orgs, users);
  if (selectedOrgId && !byId.has(selectedOrgId)) selectedOrgId = '';

  const renderTreeRows = (parentId = '', depth = 0) => {
    const list = childrenMap.get(parentId) || [];
    return list
      .map((node) => {
        const oid = node.bizorg_id;
        const kids = childrenMap.get(oid) || [];
        const hasKids = kids.length > 0;
        const isCollapsed = collapsedOrgIds.has(oid);
        const isSel = selectedOrgId === oid;
        const cnt = countByOrg.get(oid) ?? 0;
        return `
          <div class="ops-tree-row" data-org-node="${esc(oid)}" data-selected="${isSel ? 'true' : 'false'}" style="padding-left:${8 + depth * 16}px;">
            ${
              hasKids
                ? `<button type="button" class="ops-tree-toggle" data-org-toggle="${esc(oid)}" aria-label="${isCollapsed ? '展开' : '折叠'}">${isCollapsed ? '▸' : '▾'}</button>`
                : `<span class="ops-tree-toggle" aria-hidden="true"></span>`
            }
            <span class="ops-tree-label" title="${esc(node.bizorg_name)}">${esc(node.bizorg_name)}</span>
            <span class="ops-tree-count">${cnt}</span>
          </div>
          ${hasKids && !isCollapsed ? renderTreeRows(oid, depth + 1) : ''}
        `;
      })
      .join('');
  };

  const buildFilteredRowsHtml = () => {
    const kw = searchKw.trim().toLowerCase();
    const filtered = users.filter((u) => {
      if (selectedOrgId && !userMatchesOrg(u, selectedOrgId)) return false;
      if (statusFilter === 'running' && !u.running) return false;
      if (statusFilter === 'admin' && !(u.roles || []).includes('platform-admin')) return false;
      if (statusFilter === 'disabled' && u.enabled !== false) return false;
      if (!kw) return true;
      return `${u.real_name || ''} ${u.username || ''} ${u.company_name || ''} ${u.dept || ''} ${u.position || ''} ${u.duty || ''}`
        .toLowerCase()
        .includes(kw);
    });
    if (!filtered.length) {
      return `<tr><td colspan="5" class="q-subtle" style="padding:28px;text-align:center;">当前组织与筛选条件下无匹配的成员</td></tr>`;
    }
    return filtered
      .map((u) => {
        const isAdm = (u.roles || []).includes('platform-admin');
        const isSelfAdm = isAdm && currentUser.username && u.username === currentUser.username;
        const display = u.real_name || u.username;
        const deptText = [u.company_name, u.dept].filter(Boolean).join(' · ') || '未分配部门';
        const postText = [u.position, u.duty].filter(Boolean).join(' / ');
        const inst = instMap.get(u.username) || {};
        const resHint =
          u.running && inst.mem_mb != null
            ? `${inst.mem_mb} MB${inst.cpu_pct != null ? ` · CPU ${inst.cpu_pct}%` : ''}`
            : '';
        return `
          <tr class="q-row">
            <td class="q-nowrap" title="${esc(`${display} (${u.username})`)}">
              <div style="font-weight:500;">${esc(display)}</div>
              <div class="q-subtle">${esc(u.username)}</div>
            </td>
            <td>
              <div class="q-muted">${esc(deptText)}</div>
              ${postText ? `<div class="q-subtle">${esc(postText)}</div>` : ''}
            </td>
            <td>
              ${isAdm ? '<span class="q-tag">平台管理员</span>' : '<span class="q-subtle">普通成员</span>'}
            </td>
            <td>
              <span class="q-status" data-tone="${!u.enabled ? 'danger' : u.running ? 'ok' : 'idle'}">
                <i class="q-status__dot"></i>
                <span>${!u.enabled ? '账号已停用' : u.running ? '运行中' : '休眠待唤醒'}</span>
              </span>
              ${resHint ? `<div class="q-subtle">${esc(resHint)}</div>` : u.last_activity ? `<div class="q-subtle">${esc(fmtTime(u.last_activity))}</div>` : ''}
            </td>
            <td class="q-col-actions">
              <div style="display:inline-flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
                ${
                  u.running
                    ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-stop-inst="${esc(u.username)}">停止实例</button>`
                    : u.enabled
                      ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-start-inst="${esc(u.username)}">启动实例</button>`
                      : ''
                }
                ${
                  isSelfAdm
                    ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" disabled title="不可取消当前登录账号自身的管理员权限">当前管理员</button>`
                    : `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-toggle-admin="${esc(u.username)}" data-is-admin="${isAdm ? '1' : '0'}">${isAdm ? '取消管理员' : '设为管理员'}</button>`
                }
                ${
                  !isAdm
                    ? u.enabled
                      ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-toggle-user-enabled="${esc(u.username)}" data-next-enabled="0">停用账号</button>`
                      : `<button type="button" class="q-btn q-btn--primary q-btn--sm" data-toggle-user-enabled="${esc(u.username)}" data-next-enabled="1">恢复启用</button>`
                    : ''
                }
              </div>
            </td>
          </tr>
        `;
      })
      .join('');
  };

  const bindRowActions = (scopeEl) => {
    scopeEl.querySelectorAll('[data-toggle-admin]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-toggle-admin');
        const curAdmin = btn.getAttribute('data-is-admin') === '1';
        const ok = await confirmModal({
          title: curAdmin ? `取消「${uname}」的管理员权限？` : `授予「${uname}」平台管理员权限？`,
          body: curAdmin
            ? '取消后该账号将立即无法进入运营管理台。'
            : '授予后该账号可进入运营管理台管理组织、能力、模板与安全策略。',
          confirmText: curAdmin ? '确认取消' : '确认授予',
          tone: curAdmin ? 'danger' : 'primary',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api('/admin/roles', {
          method: curAdmin ? 'DELETE' : 'POST',
          body: { username: uname, role: 'platform-admin' },
        });
        btn.disabled = false;
        if (r.ok) {
          toast('成员角色变更已生效');
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '变更失败', 'danger');
        }
      };
    });

    scopeEl.querySelectorAll('[data-start-inst]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-start-inst');
        btn.disabled = true;
        const r = await api(`/admin/instances/${encodeURIComponent(uname)}/start`, {
          method: 'POST',
          body: {},
        });
        btn.disabled = false;
        if (r.ok) {
          toast(`已向 ${uname} 发送工作台唤醒指令`);
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '启动实例失败', 'danger');
        }
      };
    });

    scopeEl.querySelectorAll('[data-stop-inst]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-stop-inst');
        const ok = await confirmModal({
          title: `停止「${uname}」当前运行的工作台？`,
          body: '正在执行的临时任务将中断，已保存的对话与资料库文档不受影响。',
          confirmText: '停止实例',
          tone: 'danger',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api(`/admin/instances/${encodeURIComponent(uname)}/stop`, {
          method: 'POST',
          body: {},
        });
        btn.disabled = false;
        if (r.ok) {
          toast(`已停止 ${uname} 的工作台实例`);
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '停止实例失败', 'danger');
        }
      };
    });

    scopeEl.querySelectorAll('[data-toggle-user-enabled]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-toggle-user-enabled');
        const nextEnabled = btn.getAttribute('data-next-enabled') === '1';
        const ok = await confirmModal({
          title: nextEnabled ? `恢复启用账号「${uname}」？` : `立即停用账号「${uname}」？`,
          body: nextEnabled
            ? '恢复后该成员可正常通过统一认证登录并启动个人工作台。'
            : '停用后该账号当前在线会话与工作台容器将立即熔断下线，且禁止再次单点登录（历史会话与资料库数据完整保留）。',
          confirmText: nextEnabled ? '确认恢复' : '确认停用',
          tone: nextEnabled ? 'primary' : 'danger',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api(`/admin/users/${encodeURIComponent(uname)}/status`, {
          method: 'POST',
          body: { enabled: nextEnabled },
        });
        btn.disabled = false;
        if (r.ok) {
          toast(nextEnabled ? `已恢复账号 ${uname} 的登录权限` : `已停用账号 ${uname} 并熔断在线会话`);
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '更新账号状态失败', 'danger');
        }
      };
    });
  };

  const paint = () => {
    const selectedOrgName = selectedOrgId ? byId.get(selectedOrgId)?.bizorg_name || '所选组织' : '全部组织';

    view.innerHTML = `
      ${
        !uRes.ok
          ? `<div class="q-notice" data-tone="danger">加载组织与成员名录失败：${esc(uRes.error || '请点击右上角「刷新」重试')}</div>`
          : ''
      }
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'list'}" data-utab="list">
          <span>组织架构与成员</span>
          <span class="q-count">${users.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'quotas'}" data-utab="quotas">
          <span>实例资源与回收配额</span>
        </button>
      </div>

      ${
        subTab === 'list'
          ? `
        <div class="ops-split-layout">
          <aside class="ops-tree-panel" aria-label="四级组织架构树">
            <div class="ops-tree-head">组织架构（四级联动筛选）</div>
            <div class="ops-tree-row" data-org-node="" data-selected="${selectedOrgId === '' ? 'true' : 'false'}" style="padding-left:10px;">
              <span class="ops-tree-toggle" aria-hidden="true"></span>
              <span class="ops-tree-label">全部组织</span>
              <span class="ops-tree-count">${users.length}</span>
            </div>
            ${
              orgs.length
                ? renderTreeRows('', 0)
                : `<div class="q-subtle" style="padding:12px 10px;">暂未同步细分组织节点</div>`
            }
          </aside>

          <div style="display:flex;flex-direction:column;gap:14px;min-width:0;">
            <div class="ops-toolbar">
              <div class="ops-filters">
                <span style="font-weight:600;font-size:14px;margin-right:4px;">${esc(selectedOrgName)}</span>
                <div class="q-seg" role="group">
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'all'}" data-ufilter="all">全部</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'running'}" data-ufilter="running">运行中</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'admin'}" data-ufilter="admin">管理员</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'disabled'}" data-ufilter="disabled">已停用</button>
                </div>
                <input type="search" class="q-input" id="users-search-inp" value="${esc(searchKw)}" placeholder="搜索姓名、账号、部门或岗位…" style="width:240px;" />
              </div>
              <span class="q-subtle">统一认证同步：${esc(syncMeta.last ? fmtTime(syncMeta.last) : '实时就绪')}</span>
            </div>

            <div class="q-table-wrap">
              <table class="q-table">
                <thead>
                  <tr>
                    <th>姓名</th>
                    <th>部门与岗位</th>
                    <th style="width:116px;">角色</th>
                    <th style="width:152px;">工作台状态</th>
                    <th class="q-col-actions" style="width:276px;">操作</th>
                  </tr>
                </thead>
                <tbody id="users-tbody">${buildFilteredRowsHtml()}</tbody>
              </table>
            </div>
          </div>
        </div>
      `
          : `
        <form id="quotas-form" class="ops-card" style="max-width:780px;">
          <div class="q-section-title">单成员工作台资源配额与闲置回收策略（对新启动或重启的工作台立即生效）</div>
          <div class="ops-form-grid">
            <div class="q-field">
              <label class="q-field__label">单工作台 CPU 上限（核）</label>
              <input class="q-input" type="number" step="0.5" min="0.5" max="32" name="instance_cpu_limit" value="${esc(quotas.instance_cpu_limit ?? 2)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">单工作台内存上限</label>
              <input class="q-input" name="instance_mem_limit" value="${esc(quotas.instance_mem_limit ?? '4g')}" placeholder="例如 4g 或 3072m" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">最大并发进程数</label>
              <input class="q-input" type="number" min="64" max="4096" name="instance_pids_limit" value="${esc(quotas.instance_pids_limit ?? 512)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">全平台同时在线上限（0 为不限）</label>
              <input class="q-input" type="number" min="0" max="500" name="max_concurrent_instances" value="${esc(quotas.max_concurrent_instances ?? 0)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">工作台闲置自动回收（分钟，不少于 1 分钟）</label>
              <input class="q-input" type="number" min="1" max="1440" name="idle_timeout_minutes" value="${esc(quotas.idle_timeout_minutes ?? 30)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">网页操作闲置释放（分钟）</label>
              <input class="q-input" type="number" min="0" max="240" name="browser_idle_minutes" value="${esc(quotas.browser_idle_minutes ?? 2)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">工作台唤醒超时（秒）</label>
              <input class="q-input" type="number" min="30" max="600" name="spawn_http_timeout" value="${esc(quotas.spawn_http_timeout ?? 180)}" required />
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;padding-top:8px;">
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="quotas-submit-btn">保存配额策略</button>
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

    view.querySelectorAll('[data-org-toggle]').forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        const oid = btn.getAttribute('data-org-toggle');
        if (collapsedOrgIds.has(oid)) collapsedOrgIds.delete(oid);
        else collapsedOrgIds.add(oid);
        paint();
      };
    });

    view.querySelectorAll('[data-org-node]').forEach((row) => {
      row.onclick = () => {
        selectedOrgId = row.getAttribute('data-org-node') || '';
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
    const tbody = view.querySelector('#users-tbody');
    if (sInp && tbody) {
      sInp.addEventListener('input', (e) => {
        searchKw = e.target.value;
        tbody.innerHTML = buildFilteredRowsHtml();
        bindRowActions(tbody);
      });
    }
    if (tbody) bindRowActions(tbody);

    view.querySelector('#quotas-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const subBtn = view.querySelector('#quotas-submit-btn');
      if (subBtn) subBtn.disabled = true;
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
      if (subBtn) subBtn.disabled = false;
      if (r.ok) {
        toast('实例资源与回收配额已保存');
        void renderUsers(view, toolsEl);
      } else {
        toast(r.error || '保存配额失败', 'danger');
      }
    });
  };

  paint();
}
