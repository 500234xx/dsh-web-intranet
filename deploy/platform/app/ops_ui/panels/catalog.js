import {
  api,
  closeDrawer,
  confirmModal,
  esc,
  fmtTime,
  openDrawer,
  toast,
  updatePendingBadge,
} from '../core.js';

let subTab = 'catalog'; // 'catalog' | 'reviews'
let catFilter = '';

function catLabel(cat) {
  if (cat === 'app') return '业务应用';
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '技能';
  if (cat === 'mcp') return '连接器';
  return cat || '能力';
}

function visSummary(item, orgMap) {
  if (item.visibility_mode === 'public') return '全员公开';
  if (item.visibility_mode === 'users') {
    const cnt = (item.usernames || []).length;
    return cnt ? `指定人员 (${cnt} 人)` : '未授权人员';
  }
  const oids = item.org_ids || [];
  if (!oids.length) return '未开放（待指定组织）';
  const names = oids.map((id) => (orgMap.get(id) && orgMap.get(id).bizorg_name) || id);
  return names.length <= 2 ? names.join('、') : `${names.slice(0, 2).join('、')} 等 ${names.length} 个组织`;
}

export async function renderCatalog(view, toolsEl, opts = {}) {
  if (opts.tab) subTab = opts.tab;

  if (toolsEl) {
    toolsEl.innerHTML = `
      <label class="q-btn q-btn--primary q-btn--sm" style="cursor:pointer;">
        <span>上传能力包 (.tgz)</span>
        <input type="file" accept=".tgz,.tar.gz" id="ops-tgz-upload" style="display:none;" />
      </label>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-cat-refresh').onclick = () => renderCatalog(view, toolsEl);
    toolsEl.querySelector('#ops-tgz-upload').onchange = async (ev) => {
      const f = ev.target.files && ev.target.files[0];
      ev.target.value = '';
      if (!f) return;
      const buf = await f.arrayBuffer();
      const r = await api('/admin/catalog', {
        method: 'POST',
        headers: { 'Content-Type': 'application/gzip' },
        body: buf,
      });
      if (r.ok) {
        toast(`已上传 ${r.data.name}@${r.data.version}（默认未公开，请配置授权范围）`);
        void renderCatalog(view, toolsEl);
      } else {
        toast(r.error || '上传能力包失败', 'danger');
      }
    };
  }

  const [catRes, reqRes, uRes] = await Promise.all([
    api('/admin/catalog'),
    api('/admin/publish-requests'),
    api('/admin/users'),
  ]);
  const items = (catRes.data && catRes.data.items) || [];
  const requests = (reqRes.data && reqRes.data.requests) || [];
  const orgs = (uRes.data && uRes.data.orgs) || [];
  const users = (uRes.data && uRes.data.users) || [];
  const orgMap = new Map(orgs.map((o) => [o.bizorg_id, o]));

  const pendingReqs = requests.filter((r) => r.status === 'pending');
  updatePendingBadge(pendingReqs.length);

  const openAclDrawer = (item) => {
    let visMode = item.visibility_mode || 'orgs';
    let selectedOrgs = new Set(item.org_ids || []);
    let selectedUsers = (item.usernames || []).join(', ');
    let defEnabled = Boolean(item.default_enabled);
    let orgKw = '';

    openDrawer({
      eyebrow: catLabel(item.category),
      title: `${item.title} · 授权范围`,
      size: 'm',
      html: `<div id="acl-drawer-inner"></div>`,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="acl-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="acl-save">保存授权</button>
      `,
      onMount: (root) => {
        const inner = root.querySelector('#acl-drawer-inner');
        const renderInner = () => {
          const kw = orgKw.trim().toLowerCase();
          const filteredOrgs = orgs.filter((o) =>
            !kw ? true : `${o.bizorg_name || ''} ${o.path || ''} ${o.bizorg_id}`.toLowerCase().includes(kw),
          );

          inner.innerHTML = `
            <div style="display:flex;flex-direction:column;gap:16px;">
              <div class="q-field">
                <label class="q-field__label">可见范围模式</label>
                <div class="q-seg" role="group">
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'orgs'}" data-vis="orgs">按组织子树</button>
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'public'}" data-vis="public">全员公开</button>
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'users'}" data-vis="users">指定账号</button>
                </div>
              </div>

              ${
                visMode === 'orgs'
                  ? `
                <div class="q-field">
                  <label class="q-field__label">勾选授权组织（自动向下覆盖下属部门与班组 · 已选 ${selectedOrgs.size} 项）</label>
                  <input type="search" class="q-input q-input--sm" id="acl-org-search" value="${esc(orgKw)}" placeholder="搜索单位、部门或班组名称…" />
                  <div class="ops-org-list">
                    ${filteredOrgs
                      .map((o) => {
                        const depth = Math.max(0, (String(o.path || '').split('/').length || 1) - 1);
                        const checked = selectedOrgs.has(o.bizorg_id);
                        return `
                        <label class="ops-org-item" style="padding-left:${12 + depth * 16}px;">
                          <input type="checkbox" data-oid="${esc(o.bizorg_id)}" ${checked ? 'checked' : ''} />
                          <span>${esc(o.bizorg_name)}</span>
                          <span class="q-subtle" style="margin-left:auto;">${esc(o.bizorg_id)}</span>
                        </label>
                      `;
                      })
                      .join('')}
                  </div>
                </div>
              `
                  : visMode === 'users'
                    ? `
                <div class="q-field">
                  <label class="q-field__label">指定登录账号（逗号分隔）</label>
                  <input class="q-input" id="acl-users-inp" value="${esc(selectedUsers)}" placeholder="例如 zhangsan, lisi" />
                  <div class="q-field__hint">可选账号数：${users.length} 人</div>
                </div>
              `
                    : `<div class="q-notice">全员公开后，所有通过统一认证的员工均可在工作台看到该能力。</div>`
              }

              <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:10px;border-top:1px solid var(--q-line);cursor:pointer;">
                <div>
                  <div style="font-size:13.5px;font-weight:500;">授权范围内默认启用</div>
                  <div class="q-subtle">开启后无需员工手动前往工具箱打开开关</div>
                </div>
                <input type="checkbox" id="acl-def-enabled" ${defEnabled ? 'checked' : ''} />
              </label>
            </div>
          `;

          inner.querySelectorAll('[data-vis]').forEach((b) => {
            b.onclick = () => {
              visMode = b.dataset.vis;
              renderInner();
            };
          });

          const orgSearch = inner.querySelector('#acl-org-search');
          if (orgSearch) {
            orgSearch.oninput = (e) => {
              orgKw = e.target.value;
              const pos = orgSearch.selectionStart;
              renderInner();
              const next = inner.querySelector('#acl-org-search');
              if (next) {
                next.focus();
                next.setSelectionRange(pos, pos);
              }
            };
          }

          inner.querySelectorAll('[data-oid]').forEach((cb) => {
            cb.onchange = () => {
              const oid = cb.getAttribute('data-oid');
              if (cb.checked) selectedOrgs.add(oid);
              else selectedOrgs.delete(oid);
            };
          });

          inner.querySelector('#acl-users-inp')?.addEventListener('input', (e) => {
            selectedUsers = e.target.value;
          });

          inner.querySelector('#acl-def-enabled')?.addEventListener('change', (e) => {
            defEnabled = e.target.checked;
          });
        };

        renderInner();

        root.querySelector('#acl-cancel').onclick = closeDrawer;
        root.querySelector('#acl-save').onclick = async () => {
          const unameArr = selectedUsers
            .split(/[,\s，]+/)
            .map((s) => s.trim())
            .filter(Boolean);
          const r = await api(`/admin/catalog/${encodeURIComponent(item.item)}`, {
            method: 'PATCH',
            body: {
              visibility_mode: visMode,
              org_ids: Array.from(selectedOrgs),
              usernames: unameArr,
              default_enabled: defEnabled,
            },
          });
          if (r.ok) {
            closeDrawer();
            toast(`已更新「${item.title}」的授权范围`);
            void renderCatalog(view, toolsEl);
          } else {
            toast(r.error || '保存授权失败', 'danger');
          }
        };
      },
    });
  };

  const paint = () => {
    const filteredItems = items.filter((it) => (!catFilter ? true : it.category === catFilter));

    view.innerHTML = `
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'catalog'}" data-ctab="catalog">
          <span>能力目录与组织授权</span>
          <span class="q-count">${items.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'reviews'}" data-ctab="reviews">
          <span>上架审核队列</span>
          <span class="q-count" data-tone="${pendingReqs.length ? 'warn' : ''}">${pendingReqs.length}</span>
        </button>
      </div>

      ${
        subTab === 'catalog'
          ? `
        <div class="ops-toolbar">
          <div class="q-seg" role="group">
            <button type="button" class="q-seg__item" aria-pressed="${catFilter === ''}" data-cfilter="">全部</button>
            <button type="button" class="q-seg__item" aria-pressed="${catFilter === 'app'}" data-cfilter="app">业务应用</button>
            <button type="button" class="q-seg__item" aria-pressed="${catFilter === 'preset'}" data-cfilter="preset">数字员工</button>
            <button type="button" class="q-seg__item" aria-pressed="${catFilter === 'skill'}" data-cfilter="skill">技能</button>
            <button type="button" class="q-seg__item" aria-pressed="${catFilter === 'mcp'}" data-cfilter="mcp">连接器</button>
          </div>
        </div>

        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>能力名称</th>
                <th style="width:100px;">类型</th>
                <th style="width:90px;">版本</th>
                <th>可见组织范围</th>
                <th style="width:100px;">默认状态</th>
                <th class="q-col-actions" style="width:168px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${filteredItems
                .map(
                  (it) => `
                <tr class="q-row">
                  <td>
                    <div style="font-weight:500;">${esc(it.title)}</div>
                    <div class="q-subtle">${esc(it.item)}</div>
                  </td>
                  <td><span class="q-tag">${esc(catLabel(it.category))}</span></td>
                  <td class="q-subtle">v${esc(it.version)}</td>
                  <td class="q-muted">${esc(visSummary(it, orgMap))}</td>
                  <td>
                    <span class="q-status" data-tone="${it.default_enabled ? 'ok' : 'idle'}">
                      <i class="q-status__dot"></i>
                      <span>${it.default_enabled ? '默认开启' : '按需开启'}</span>
                    </span>
                  </td>
                  <td class="q-col-actions">
                    <div style="display:inline-flex;gap:6px;">
                      <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-acl-item="${esc(it.item)}">授权范围</button>
                      ${
                        it.source !== 'builtin'
                          ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-item="${esc(it.item)}">下架</button>`
                          : ''
                      }
                    </div>
                  </td>
                </tr>
              `,
                )
                .join('')}
            </tbody>
          </table>
        </div>
      `
          : `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>能力名称</th>
                <th style="width:96px;">分类</th>
                <th>申请人 / 部门</th>
                <th>拟共享范围</th>
                <th style="width:120px;">状态</th>
                <th style="width:130px;">提交时间</th>
                <th class="q-col-actions" style="width:160px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                requests.length
                  ? requests
                      .map((r) => {
                        const scopeText =
                          (r.target_org_ids || [])
                            .map((oid) => (orgMap.get(oid) && orgMap.get(oid).bizorg_name) || oid)
                            .join('、') || (r.target_scope === 'company' ? '本单位' : '本部门');
                        return `
                    <tr class="q-row">
                      <td>
                        <div style="font-weight:500;">${esc(r.title)}</div>
                        <div class="q-subtle">${esc(r.note || r.description || '')}</div>
                      </td>
                      <td><span class="q-tag">${esc(catLabel(r.category))}</span></td>
                      <td class="q-nowrap" title="${esc(r.username)}">
                        <span>${esc(r.real_name || r.username)}</span>
                        ${r.dept_path ? `<div class="q-subtle">${esc(r.dept_path)}</div>` : ''}
                      </td>
                      <td class="q-muted">${esc(scopeText)}</td>
                      <td>
                        <span class="q-status" data-tone="${r.status === 'approved' ? 'ok' : r.status === 'rejected' ? 'danger' : 'warn'}">
                          <i class="q-status__dot"></i>
                          <span>${r.status === 'approved' ? '已批准' : r.status === 'rejected' ? '已退回' : '待审核'}</span>
                        </span>
                      </td>
                      <td class="q-subtle q-nowrap">${esc(fmtTime(r.created_at))}</td>
                      <td class="q-col-actions">
                        ${
                          r.status === 'pending'
                            ? `<div style="display:inline-flex;gap:6px;">
                                <button type="button" class="q-btn q-btn--primary q-btn--sm" data-approve-req="${r.id}">批准</button>
                                <button type="button" class="q-btn q-btn--danger q-btn--sm" data-reject-req="${r.id}">退回</button>
                              </div>`
                            : `<span class="q-subtle">${esc(r.reviewer || '')}</span>`
                        }
                      </td>
                    </tr>
                  `;
                      })
                      .join('')
                  : `<tr><td colspan="7" class="q-subtle" style="padding:28px;text-align:center;">暂无上架审核单</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `
      }
    `;

    view.querySelectorAll('[data-ctab]').forEach((b) => {
      b.onclick = () => {
        subTab = b.dataset.ctab;
        paint();
      };
    });

    view.querySelectorAll('[data-cfilter]').forEach((b) => {
      b.onclick = () => {
        catFilter = b.dataset.cfilter;
        paint();
      };
    });

    view.querySelectorAll('[data-acl-item]').forEach((btn) => {
      btn.onclick = () => {
        const key = btn.getAttribute('data-acl-item');
        const found = items.find((x) => x.item === key);
        if (found) openAclDrawer(found);
      };
    });

    view.querySelectorAll('[data-del-item]').forEach((btn) => {
      btn.onclick = async () => {
        const key = btn.getAttribute('data-del-item');
        const ok = await confirmModal({
          title: `下架「${key}」？`,
          body: '下架后该能力将从能力目录及用户可用清单中移除。',
          confirmText: '确认下架',
          tone: 'danger',
        });
        if (!ok) return;
        const r = await api(`/admin/catalog/${encodeURIComponent(key)}`, { method: 'DELETE' });
        if (r.ok) {
          toast(`已下架 ${key}`);
          void renderCatalog(view, toolsEl);
        } else {
          toast(r.error || '下架失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-approve-req]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-approve-req');
        const ok = await confirmModal({
          title: '批准上架该能力？',
          body: '系统将自动打包并按申请人提交的组织范围上架至能力目录。',
          confirmText: '批准上架',
        });
        if (!ok) return;
        const r = await api(`/admin/publish-requests/${id}/approve`, { method: 'POST', body: {} });
        if (r.ok) {
          toast('已批准并上架至能力目录');
          void renderCatalog(view, toolsEl);
        } else {
          toast(r.error || '审批失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-reject-req]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-reject-req');
        const reason = await confirmModal({
          title: '退回上架申请',
          confirmText: '确认退回',
          tone: 'danger',
          inputLabel: '退回原因说明',
          inputPlaceholder: '请说明需补充修改的事项…',
        });
        if (!reason) return;
        const r = await api(`/admin/publish-requests/${id}/reject`, {
          method: 'POST',
          body: { review_note: reason },
        });
        if (r.ok) {
          toast('已退回该申请');
          void renderCatalog(view, toolsEl);
        } else {
          toast(r.error || '操作失败', 'danger');
        }
      };
    });
  };

  paint();
}
