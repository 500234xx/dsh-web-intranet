import {
  BASE,
  api,
  closeModal,
  confirmModal,
  currentUser,
  esc,
  flattenOrgTree,
  fmtTime,
  formatUserDept,
  formatUserPost,
  openModal,
  toast,
} from '../core.js';

let subTab = 'list'; // 'list' | 'access' | 'quotas'
let searchKw = '';
let statusFilter = 'all'; // 'all' | 'authorized' | 'unauthorized' | 'running' | 'admin' | 'disabled'
let selectedOrgId = ''; // '' means 全部组织
const collapsedOrgIds = new Set();

function buildOrgTree(orgs, users) {
  const { byId, childrenMap, subtreeMap } = flattenOrgTree(orgs);

  const userDirectOrgs = (u) => {
    const s = new Set(Array.isArray(u.bizorg_ids) ? u.bizorg_ids.filter(Boolean) : []);
    if (u.bizorg_id) s.add(u.bizorg_id);
    if (s.size === 0 && u.company_id) s.add(u.company_id);
    return s;
  };

  // 严格按 bizorg_id 子树集合匹配并按 username 去重计数（绝不做组织名称字符串模糊匹配）
  const userMatchesOrg = (u, oid) => {
    if (!oid) return true;
    const subSet = subtreeMap.get(oid);
    if (!subSet) return false;
    for (const id of userDirectOrgs(u)) {
      if (subSet.has(id)) return true;
    }
    return false;
  };

  const countByOrg = new Map();
  for (const oid of byId.keys()) {
    const uniqUsers = new Set();
    for (const u of users) {
      if (u && u.username && userMatchesOrg(u, oid)) {
        uniqUsers.add(u.username);
      }
    }
    countByOrg.set(oid, uniqUsers.size);
  }

  return { byId, childrenMap, subtreeMap, countByOrg, userMatchesOrg, userDirectOrgs };
}

export async function renderUsers(view, toolsEl, opts = {}) {
  if (opts.tab) subTab = opts.tab;

  const openPortalSyncModal = () => {
    openModal({
      title: '同步内网门户通讯录（信通组织与人员）',
      size: 'm',
      html: `
        <form id="portal-sync-form" style="display:flex;flex-direction:column;gap:12px;">
          <div class="q-notice">
            仅只读拉取当前账号权限可见的组织树（默认同步信通分公司各级部门与班组，自动跳过项目厂商，绝不采集手机号等敏感列）。
            凭据仅在本次请求内存瞬时使用、用后即焚；其他单位手动维护的组织与人员不会被清空。
          </div>
          <div style="display:flex;gap:14px;font-size:13px;">
            <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
              <input type="radio" name="auth_mode" value="cas" checked />
              <span>ISC 域账号口令直连</span>
            </label>
            <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
              <input type="radio" name="auth_mode" value="cookie" />
              <span>门户 Cookie（JSESSIONID）</span>
            </label>
          </div>
          <div id="portal-sync-cas-fields" style="display:flex;flex-direction:column;gap:10px;">
            <div class="q-field">
              <label class="q-field__label">ISC 域账号</label>
              <input class="q-input" name="username" placeholder="请输入可登录门户的 ISC 域账号" autocomplete="username" />
            </div>
            <div class="q-field">
              <label class="q-field__label">ISC 口令（仅内存瞬时换取门户会话，不落盘）</label>
              <input class="q-input" type="password" name="password" placeholder="请输入 ISC 登录口令" autocomplete="current-password" />
            </div>
          </div>
          <div id="portal-sync-cookie-fields" style="display:none;flex-direction:column;gap:10px;">
            <div class="q-field">
              <label class="q-field__label">门户 JSESSIONID 或完整 Cookie 头</label>
              <input class="q-input" type="password" name="portal_cookie" placeholder="JSESSIONID=..." autocomplete="off" />
            </div>
          </div>
          <div style="display:flex;gap:16px;flex-wrap:wrap;font-size:13px;">
            <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
              <input type="checkbox" name="fetch_users" checked />
              <span>同时同步部门下人员名录</span>
            </label>
            <label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">
              <input type="checkbox" name="include_vendors" />
              <span>包含「项目厂商」子树</span>
            </label>
          </div>
          <div id="portal-sync-result"></div>
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="portal-sync-cancel">取消</button>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="portal-sync-preview">先预览（不落库）</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--sm" id="portal-sync-submit">确认同步入库</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        const form = el.querySelector('#portal-sync-form');
        const casBox = el.querySelector('#portal-sync-cas-fields');
        const cookieBox = el.querySelector('#portal-sync-cookie-fields');
        const resSlot = el.querySelector('#portal-sync-result');
        const btnPreview = el.querySelector('#portal-sync-preview');
        const btnSubmit = el.querySelector('#portal-sync-submit');

        form.querySelectorAll('input[name="auth_mode"]').forEach((rad) => {
          rad.onchange = () => {
            const isCookie = form.querySelector('input[name="auth_mode"]:checked')?.value === 'cookie';
            casBox.style.display = isCookie ? 'none' : 'flex';
            cookieBox.style.display = isCookie ? 'flex' : 'none';
          };
        });
        el.querySelector('#portal-sync-cancel').onclick = closeModal;

        const runSync = async (dryRun) => {
          const mode = form.querySelector('input[name="auth_mode"]:checked')?.value || 'cas';
          const payload = {
            dry_run: dryRun,
            fetch_users: Boolean(form.querySelector('input[name="fetch_users"]')?.checked),
            include_vendors: Boolean(form.querySelector('input[name="include_vendors"]')?.checked),
          };
          if (mode === 'cookie') {
            payload.portal_cookie = (form.querySelector('input[name="portal_cookie"]')?.value || '').trim();
          } else {
            payload.username = (form.querySelector('input[name="username"]')?.value || '').trim();
            payload.password = form.querySelector('input[name="password"]')?.value || '';
          }
          btnPreview.disabled = true;
          btnSubmit.disabled = true;
          resSlot.innerHTML = `<div class="q-notice">${dryRun ? '正在只读预览门户组织树与人员…' : '正在同步门户组织树与人员入库…'}</div>`;
          const r = await api('/admin/idp/sync-portal', { method: 'POST', body: payload });
          btnPreview.disabled = false;
          btnSubmit.disabled = false;
          if (!r.ok) {
            resSlot.innerHTML = `<div class="q-notice" data-tone="danger">${esc(r.error || '同步失败')}</div>`;
            return;
          }
          const st = (r.data && r.data.stats) || {};
          if (dryRun) {
            const sample = ((r.data && r.data.sample_orgs) || [])
              .slice(0, 10)
              .map((o) => `${o.bizorg_name} (${o.bizorg_id})`)
              .join('、');
            resSlot.innerHTML = `
              <div class="q-notice" data-tone="success">
                预览成功：可拉取 <strong>${st.orgs_count ?? 0}</strong> 个组织、<strong>${st.users_count ?? 0}</strong> 名人员
                （400 抖动重试 ${st.retried_400_count ?? 0} 次，越界跳过 ${st.skipped_branches_count ?? 0} 枝）。
                ${sample ? `<div style="margin-top:4px;font-size:12px;">样例节点：${esc(sample)}</div>` : ''}
              </div>
            `;
            return;
          }
          toast(
            `已同步 ${r.data.synced_orgs ?? 0} 个组织、${r.data.synced_users ?? 0} 名人员（手动维护记录保留完好）`,
            'ok'
          );
          closeModal();
          renderUsers(view, toolsEl, opts);
        };

        btnPreview.onclick = () => runSync(true);
        form.onsubmit = (e) => {
          e.preventDefault();
          runSync(false);
        };
      },
    });
  };

  const openManualMaintainModal = (curOrgs) => {
    const orgOptions = [
      '<option value="">（设为顶层单位）</option>',
      ...curOrgs.map((o) => `<option value="${esc(o.bizorg_id)}">${esc(o.path || o.bizorg_name)} (${esc(o.bizorg_id)})</option>`),
    ].join('');
    const userOrgOptions = [
      '<option value="">（暂不挂组织）</option>',
      ...curOrgs.map((o) => `<option value="${esc(o.bizorg_id)}">${esc(o.path || o.bizorg_name)}</option>`),
    ].join('');

    openModal({
      title: '手动维护组织与成员（补充非信通单位/特批人员）',
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:flex;gap:8px;">
            <button type="button" class="q-btn q-btn--primary q-btn--sm" id="tab-manual-user">新增 / 更新成员</button>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="tab-manual-org">新增 / 更新组织</button>
          </div>
          <form id="manual-user-form" style="display:flex;flex-direction:column;gap:10px;">
            <div class="q-field">
              <label class="q-field__label">ISC 域账号（需与登录返回的 iscAdCode 一致）</label>
              <input class="q-input" name="login_name" placeholder="例如 zhangsan" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">中文姓名</label>
              <input class="q-input" name="real_name" placeholder="例如 张三" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">所属组织</label>
              <select class="q-input" name="bizorg_id">${userOrgOptions}</select>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
              <div class="q-field">
                <label class="q-field__label">岗位名称（可选）</label>
                <input class="q-input" name="position_name" placeholder="例如 专责" />
              </div>
              <div class="q-field">
                <label class="q-field__label">职务（可选）</label>
                <input class="q-input" name="duty" placeholder="例如 主任" />
              </div>
            </div>
            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-close-manual="1">取消</button>
              <button type="submit" class="q-btn q-btn--primary q-btn--sm">保存成员</button>
            </div>
          </form>
          <form id="manual-org-form" style="display:none;flex-direction:column;gap:10px;">
            <div class="q-field">
              <label class="q-field__label">组织名称</label>
              <input class="q-input" name="bizorg_name" placeholder="例如 星河供电公司 或 运行检修部" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">上级组织</label>
              <select class="q-input" name="parent_bizorg_id">${orgOptions}</select>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
              <div class="q-field">
                <label class="q-field__label">组织层级分类</label>
                <select class="q-input" name="bizorg_catlog">
                  <option value="2">部门 / 中心 / 班组</option>
                  <option value="1">单位 / 分公司 / 省公司</option>
                </select>
              </div>
              <div class="q-field">
                <label class="q-field__label">组织编号 BIZORG_ID（留空自动生成）</label>
                <input class="q-input" name="bizorg_id" placeholder="留空自动生成稳定编号" />
              </div>
            </div>
            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-close-manual="1">取消</button>
              <button type="submit" class="q-btn q-btn--primary q-btn--sm">保存组织</button>
            </div>
          </form>
        </div>
      `,
      onMount: (el) => {
        const tabUser = el.querySelector('#tab-manual-user');
        const tabOrg = el.querySelector('#tab-manual-org');
        const fUser = el.querySelector('#manual-user-form');
        const fOrg = el.querySelector('#manual-org-form');

        const setTab = (which) => {
          const isUser = which === 'user';
          fUser.style.display = isUser ? 'flex' : 'none';
          fOrg.style.display = isUser ? 'none' : 'flex';
          tabUser.className = `q-btn q-btn--${isUser ? 'primary' : 'secondary'} q-btn--sm`;
          tabOrg.className = `q-btn q-btn--${isUser ? 'secondary' : 'primary'} q-btn--sm`;
        };
        tabUser.onclick = () => setTab('user');
        tabOrg.onclick = () => setTab('org');
        el.querySelectorAll('[data-close-manual]').forEach((b) => {
          b.onclick = closeModal;
        });

        fUser.onsubmit = async (e) => {
          e.preventDefault();
          const fd = new FormData(fUser);
          const r = await api('/admin/idp/manual-user', {
            method: 'POST',
            body: {
              login_name: String(fd.get('login_name') || '').trim(),
              real_name: String(fd.get('real_name') || '').trim(),
              bizorg_id: String(fd.get('bizorg_id') || '').trim(),
              position_name: String(fd.get('position_name') || '').trim(),
              duty: String(fd.get('duty') || '').trim(),
            },
          });
          if (!r.ok) {
            toast(r.error || '保存成员失败', 'err');
            return;
          }
          toast(`已保存成员 ${r.data.username}`, 'ok');
          closeModal();
          renderUsers(view, toolsEl, opts);
        };

        fOrg.onsubmit = async (e) => {
          e.preventDefault();
          const fd = new FormData(fOrg);
          const r = await api('/admin/idp/manual-org', {
            method: 'POST',
            body: {
              bizorg_name: String(fd.get('bizorg_name') || '').trim(),
              parent_bizorg_id: String(fd.get('parent_bizorg_id') || '').trim(),
              bizorg_catlog: String(fd.get('bizorg_catlog') || '2').trim(),
              bizorg_id: String(fd.get('bizorg_id') || '').trim(),
            },
          });
          if (!r.ok) {
            toast(r.error || '保存组织失败', 'err');
            return;
          }
          toast(`已保存组织 ${r.data.bizorg_name}`, 'ok');
          closeModal();
          renderUsers(view, toolsEl, opts);
        };
      },
    });
  };

  const openRosterImportModal = () => {
    openModal({
      title: '网页导入组织架构与人员花名册 (.xlsx / .csv)',
      size: 'm',
      html: `
        <form id="roster-import-form" style="display:flex;flex-direction:column;gap:12px;">
          <div class="q-notice">
            兼容「单表部门路径花名册」（如 <code>国网重庆市电力公司/数字化工作部/人工智能处</code>）与「双工作表标准名录」，自动补齐父子组织树并关联首次 CAS 登录员工。
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <span class="q-subtle">尚未准备表格？可先下载标准空白模板填写：</span>
            <div style="display:flex;gap:8px;">
              <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/admin/idp/roster-template?format=xlsx" download>下载 Excel 模板 (.xlsx)</a>
              <a class="q-btn q-btn--ghost q-btn--sm" href="${BASE}/api/admin/idp/roster-template?format=csv" download>下载 CSV 模板</a>
            </div>
          </div>
          <div class="q-field">
            <label class="q-field__label">选择花名册文件（支持 .xlsx 或 UTF-8/GBK .csv）</label>
            <input class="q-input" type="file" name="file" id="roster-file-inp" accept=".xlsx,.csv" required style="padding-top:6px;" />
          </div>
          <div id="roster-import-result"></div>
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="roster-import-cancel">取消</button>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="roster-import-preview">先预览解析结果</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--sm" id="roster-import-submit">确认导入入库</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        const form = el.querySelector('#roster-import-form');
        const fileInp = el.querySelector('#roster-file-inp');
        const resSlot = el.querySelector('#roster-import-result');
        const btnPrev = el.querySelector('#roster-import-preview');
        const btnSub = el.querySelector('#roster-import-submit');
        el.querySelector('#roster-import-cancel').onclick = closeModal;

        const runUpload = async (dryRun) => {
          const f = fileInp.files && fileInp.files[0];
          if (!f) {
            toast('请先选择 .xlsx 或 .csv 花名册文件', 'warn');
            return;
          }
          btnPrev.disabled = true;
          btnSub.disabled = true;
          resSlot.innerHTML = `<div class="q-notice">${dryRun ? '正在解析预览花名册…' : '正在写入组织与人员名录…'}</div>`;
          const fd = new FormData();
          fd.append('file', f);
          const r = await api(`/admin/idp/import-roster${dryRun ? '?dry_run=1' : ''}`, {
            method: 'POST',
            body: fd,
          });
          btnPrev.disabled = false;
          btnSub.disabled = false;
          if (!r.ok) {
            resSlot.innerHTML = `<div class="q-notice" data-tone="danger">${esc(r.error || '导入失败')}</div>`;
            return;
          }
          const d = r.data || {};
          const st = d.stats || {};
          if (dryRun) {
            resSlot.innerHTML = `<div class="q-notice">预览解析成功：识别组织节点 <b>${Number(st.orgs_count ?? 0)}</b> 个、人员记录 <b>${Number(st.users_count ?? 0)}</b> 条。确认无误后点击「确认导入入库」。</div>`;
          } else {
            closeModal();
            toast(`已完成花名册导入：更新组织 ${Number(d.synced_orgs ?? st.orgs_count ?? 0)} 个、人员 ${Number(d.synced_users ?? st.users_count ?? 0)} 人`);
            void renderUsers(view, toolsEl, opts);
          }
        };

        btnPrev.onclick = () => void runUpload(true);
        form.onsubmit = (ev) => {
          ev.preventDefault();
          void runUpload(false);
        };
      },
    });
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-users-import-roster">导入花名册 (.xlsx/.csv)</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-sync-portal">同步门户组织架构</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-manual-maintain">手动维护组织/成员</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-users-refresh').onclick = () => renderUsers(view, toolsEl);
    toolsEl.querySelector('#btn-users-import-roster').onclick = openRosterImportModal;
    toolsEl.querySelector('#btn-users-sync-portal').onclick = openPortalSyncModal;
  }

  const [uRes, pRes, qRes, instRes] = await Promise.all([
    api('/admin/users'),
    api('/admin/access-policy'),
    api('/admin/runtime-quotas'),
    api('/admin/instances'),
  ]);
  const users = (uRes.data && uRes.data.users) || [];
  const orgs = (uRes.data && uRes.data.orgs) || [];
  if (toolsEl) {
    const manualBtn = toolsEl.querySelector('#btn-users-manual-maintain');
    if (manualBtn) manualBtn.onclick = () => openManualMaintainModal(orgs);
  }
  const savedPolicy = (pRes.data && pRes.data.policy) || (uRes.data && uRes.data.access_policy) || {
    mode: 'all',
    org_ids: [],
    usernames: [],
  };
  const quotas = (qRes.data && qRes.data.quotas) || {};
  const syncMeta = (uRes.data && uRes.data.idp_sync) || {};
  const instMap = new Map(((instRes.data && instRes.data.instances) || []).map((it) => [it.username, it]));

  const { byId, childrenMap, subtreeMap, countByOrg, userMatchesOrg, userDirectOrgs } = buildOrgTree(orgs, users);
  if (selectedOrgId && !byId.has(selectedOrgId)) selectedOrgId = '';

  // 平台准入范围草稿状态（支持实时预览授权人数，点击「保存准入策略」正式落库生效）
  let draftMode = savedPolicy.mode === 'scoped' ? 'scoped' : 'all';
  let draftOrgIds = new Set(Array.isArray(savedPolicy.org_ids) ? savedPolicy.org_ids : []);
  let draftUsernames = new Set(Array.isArray(savedPolicy.usernames) ? savedPolicy.usernames : []);
  let accessOrgKw = '';
  let whitelistSearchKw = '';

  const computeDraftAllowed = (u) => {
    const isAdm = (u.roles || []).includes('platform-admin');
    if (isAdm) return true;
    if (u.enabled === false) return false;
    if (draftMode === 'all') return true;
    if (draftUsernames.has(u.username)) return true;
    for (const checkedOid of draftOrgIds) {
      const sub = subtreeMap.get(checkedOid);
      if (!sub) continue;
      for (const uidOrg of userDirectOrgs(u)) {
        if (sub.has(uidOrg)) return true;
      }
    }
    return false;
  };

  const countDraftAuthorized = () => users.filter((u) => computeDraftAllowed(u)).length;

  const isDraftDirty = () => {
    if (draftMode !== (savedPolicy.mode || 'all')) return true;
    const origOrgs = new Set(savedPolicy.org_ids || []);
    if (origOrgs.size !== draftOrgIds.size) return true;
    for (const id of draftOrgIds) if (!origOrgs.has(id)) return true;
    const origUsers = new Set(savedPolicy.usernames || []);
    if (origUsers.size !== draftUsernames.size) return true;
    for (const un of draftUsernames) if (!origUsers.has(un)) return true;
    return false;
  };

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
          <div class="ops-tree-row" data-org-node="${esc(oid)}" data-selected="${isSel ? 'true' : 'false'}" style="padding-left:${8 + depth * 14}px;">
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
      const pfAllowed = u.platform_allowed !== false;
      if (statusFilter === 'authorized' && (!u.enabled || !pfAllowed)) return false;
      if (statusFilter === 'unauthorized' && (!u.enabled || pfAllowed)) return false;
      if (statusFilter === 'running' && !u.running) return false;
      if (statusFilter === 'keep_alive' && !u.keep_alive) return false;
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
        const pfAllowed = isAdm || u.platform_allowed !== false;
        const keepAlive = Boolean(u.keep_alive);
        const canToggleKeepAlive = keepAlive || (u.enabled !== false && pfAllowed);
        const keepAliveHint = !canToggleKeepAlive
          ? '请先启用账号并开通平台准入权限后再开启常驻保活'
          : keepAlive
            ? '常驻保活已开启：后台每 60 秒自动续期并在实例未运行时自动拉起'
            : '点击开启常驻保活：免受闲置回收影响，断线自动守护拉起';
        const inWhitelist = Boolean(u.in_access_whitelist) && savedPolicy.mode === 'scoped';
        const display = u.real_name || u.username;
        const deptText = formatUserDept(u, '未分配部门');
        const postText = formatUserPost(u);
        const inst = instMap.get(u.username) || {};
        const resHint =
          u.running && inst.mem_mb != null
            ? `${inst.mem_mb} MB${inst.cpu_pct != null ? ` · CPU ${inst.cpu_pct}%` : ''}`
            : '';

        let statusTone = 'idle';
        let statusText = '休眠待唤醒';
        if (!u.enabled) {
          statusTone = 'danger';
          statusText = '账号已停用';
        } else if (!pfAllowed) {
          statusTone = 'idle';
          statusText = '未开通准入';
        } else if (u.running) {
          statusTone = 'ok';
          statusText = '运行中';
        }

        return `
          <tr class="q-row">
            <td class="q-nowrap" title="${esc(`${display} (${u.username})`)}">
              <div style="display:flex;align-items:center;gap:6px;">
                <span style="font-weight:500;">${esc(display)}</span>
                ${inWhitelist ? '<span class="q-tag">特批白名单</span>' : ''}
              </div>
              <div class="q-subtle">${esc(u.username)}</div>
            </td>
            <td>
              <div class="q-muted">${esc(deptText)}</div>
              ${postText ? `<div class="q-subtle">${esc(postText)}</div>` : ''}
            </td>
            <td class="q-nowrap">
              ${isAdm ? '<span class="q-tag">平台管理员</span>' : '<span class="q-subtle">普通成员</span>'}
            </td>
            <td class="q-nowrap">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:nowrap;">
                <span class="q-status" data-tone="${statusTone}">
                  <i class="q-status__dot"></i>
                  <span>${statusText}</span>
                </span>
                ${keepAlive ? '<span class="q-tag">常驻保活</span>' : ''}
              </div>
              ${resHint ? `<div class="q-subtle" style="margin-top:2px;">${esc(resHint)}</div>` : u.last_activity ? `<div class="q-subtle" style="margin-top:2px;">${esc(fmtTime(u.last_activity))}</div>` : ''}
            </td>
            <td class="q-col-actions">
              <div class="q-actions">
                <button
                  type="button"
                  class="q-btn q-btn--secondary q-btn--sm"
                  role="switch"
                  aria-checked="${keepAlive ? 'true' : 'false'}"
                  data-toggle-keep-alive="${esc(u.username)}"
                  data-keep-alive="${keepAlive ? '1' : '0'}"
                  title="${esc(keepAliveHint)}"
                  style="gap:6px;"
                  ${canToggleKeepAlive ? '' : 'disabled'}
                >
                  <span class="q-switch" aria-checked="${keepAlive ? 'true' : 'false'}" aria-hidden="true" style="pointer-events:none;">
                    <span class="q-switch__thumb"></span>
                  </span>
                  <span>常驻保活</span>
                </button>
                ${
                  u.enabled && !pfAllowed
                    ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" data-quick-whitelist="${esc(u.username)}" data-realname="${esc(display)}">加入白名单</button>`
                    : u.running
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
    scopeEl.querySelectorAll('[data-toggle-keep-alive]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-toggle-keep-alive');
        const curOn = btn.getAttribute('data-keep-alive') === '1';
        if (!uname) return;
        btn.disabled = true;
        const r = await api(`/admin/instances/${encodeURIComponent(uname)}/keep-alive`, {
          method: 'PUT',
          body: { keep_alive: !curOn },
        });
        btn.disabled = false;
        if (r.ok) {
          toast(
            !curOn
              ? `已为「${uname}」开启实例常驻保活（后台每 60 秒自动续期并在未运行时拉起）`
              : `已关闭「${uname}」的实例常驻保活`,
          );
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '更新常驻保活状态失败', 'danger');
        }
      };
    });

    scopeEl.querySelectorAll('[data-quick-whitelist]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-quick-whitelist');
        const rname = btn.getAttribute('data-realname') || uname;
        if (!uname) return;
        btn.disabled = true;
        const nextUsers = Array.from(new Set([...(savedPolicy.usernames || []), uname]));
        const r = await api('/admin/access-policy', {
          method: 'PUT',
          body: {
            mode: savedPolicy.mode || 'scoped',
            org_ids: savedPolicy.org_ids || [],
            usernames: nextUsers,
          },
        });
        btn.disabled = false;
        if (r.ok) {
          toast(`已将「${rname} (${uname})」加入平台个人准入白名单，现在即可登录`);
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '加入白名单失败', 'danger');
        }
      };
    });

    scopeEl.querySelectorAll('[data-toggle-admin]').forEach((btn) => {
      btn.onclick = async () => {
        const uname = btn.getAttribute('data-toggle-admin');
        const curAdmin = btn.getAttribute('data-is-admin') === '1';
        const ok = await confirmModal({
          title: curAdmin ? `取消「${uname}」的管理员权限？` : `授予「${uname}」平台管理员权限？`,
          body: curAdmin
            ? '取消后该账号将立即无法进入运营管理台。'
            : '授予后该账号可进入运营管理台管理组织、准入范围、能力目录与安全策略。',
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
            ? '恢复后该成员在满足平台准入范围时可正常通过统一认证登录。'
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
          toast(nextEnabled ? `已恢复账号 ${uname} 的启用状态` : `已停用账号 ${uname} 并熔断在线会话`);
          void renderUsers(view, toolsEl);
        } else {
          toast(r.error || '更新账号状态失败', 'danger');
        }
      };
    });
  };

  const buildAccessOrgTreeHtml = () => {
    const { rows } = flattenOrgTree(orgs, accessOrgKw);
    if (!rows.length) {
      return `<div class="q-subtle" style="padding:18px;text-align:center;">未匹配到对应的单位、部门或班组</div>`;
    }
    return rows
      .map(({ org, depth, ancestorIds }) => {
        const oid = org.bizorg_id;
        const checked = draftOrgIds.has(oid);
        const coveredByParent = !checked && ancestorIds.some((aid) => draftOrgIds.has(aid));
        const cnt = countByOrg.get(oid) ?? 0;
        return `
          <label class="ops-org-item" style="padding-left:${12 + depth * 18}px;justify-content:space-between;">
            <span style="display:flex;align-items:center;gap:8px;min-width:0;">
              <input type="checkbox" data-acc-org="${esc(oid)}" ${checked ? 'checked' : ''} />
              <span style="font-weight:${depth <= 1 ? '600' : '400'};" class="q-nowrap">${esc(org.bizorg_name)}</span>
              ${coveredByParent ? '<span class="q-subtle q-nowrap">（已随上级覆盖）</span>' : ''}
            </span>
            <span class="ops-tree-count">${cnt} 人</span>
          </label>
        `;
      })
      .join('');
  };

  const buildWhitelistCandidatesHtml = () => {
    const kw = whitelistSearchKw.trim().toLowerCase();
    const candidates = users
      .filter((u) => {
        if (draftUsernames.has(u.username)) return false;
        if (!kw) return false;
        return `${u.real_name || ''} ${u.username || ''} ${u.company_name || ''} ${u.dept || ''}`
          .toLowerCase()
          .includes(kw);
      })
      .slice(0, 8);
    if (!kw) {
      return `<div class="q-subtle" style="font-size:12px;">输入跨单位成员姓名、登录账号或单位名称即可搜索并一键加入特批白名单（如 张外 / waibuce）。</div>`;
    }
    if (!candidates.length) {
      return `<div class="q-subtle" style="font-size:12px;">未在通讯录中找到匹配的未添加成员</div>`;
    }
    return `
      <div class="ops-org-list" style="max-height:176px;">
        ${candidates
          .map((u) => {
            const deptLabel = formatUserDept(u, '未分配部门');
            return `
              <div class="ops-org-item" style="justify-content:space-between;cursor:default;">
                <div style="min-width:0;">
                  <div style="font-weight:500;">${esc(u.real_name || u.username)} <span class="q-subtle">(${esc(u.username)})</span></div>
                  <div class="q-subtle q-nowrap">${esc(deptLabel)}</div>
                </div>
                <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-add-wl-user="${esc(u.username)}">添加</button>
              </div>
            `;
          })
          .join('')}
      </div>
    `;
  };

  const buildWhitelistMembersHtml = () => {
    const userByLogin = new Map(users.map((u) => [u.username, u]));
    const list = Array.from(draftUsernames);
    if (!list.length) {
      return `<div class="q-subtle" style="padding:20px;text-align:center;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-1);">当前暂未配置跨单位特批个人白名单账号</div>`;
    }
    return `
      <div class="ops-org-list" style="max-height:240px;">
        ${list
          .map((uname) => {
            const u = userByLogin.get(uname) || { username: uname, real_name: uname };
            const deptLabel = formatUserDept(u, '跨单位 / 外部特批账号');
            return `
              <div class="ops-org-item" style="justify-content:space-between;cursor:default;">
                <div style="min-width:0;">
                  <div style="font-weight:500;">${esc(u.real_name || uname)} <span class="q-subtle">(${esc(uname)})</span></div>
                  <div class="q-subtle q-nowrap">${esc(deptLabel)}</div>
                </div>
                <button type="button" class="q-btn q-btn--danger q-btn--sm" data-rm-wl-user="${esc(uname)}">移除</button>
              </div>
            `;
          })
          .join('')}
      </div>
    `;
  };

  const paint = () => {
    const selectedOrgName = selectedOrgId ? byId.get(selectedOrgId)?.bizorg_name || '所选组织' : '全部组织';
    const curSavedAuthCount = users.filter((u) => u.platform_allowed !== false).length;
    const liveAuthCount = countDraftAuthorized();
    const dirtyPolicy = isDraftDirty();

    view.innerHTML = `
      ${
        !uRes.ok
          ? `<div class="q-notice" data-tone="danger">加载组织与成员名录失败：${esc(uRes.error || '请点击右上角「刷新」重试')}</div>`
          : ''
      }
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'list'}" data-utab="list">
          <span>成员与实例</span>
          <span class="q-count">${users.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'access'}" data-utab="access">
          <span>平台准入范围</span>
          <span class="q-count">${curSavedAuthCount}/${users.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'quotas'}" data-utab="quotas">
          <span>运行配额</span>
        </button>
      </div>

      ${
        subTab === 'list'
          ? `
        <div class="ops-split-layout">
          <aside class="ops-tree-panel" aria-label="四级组织架构树">
            <div class="ops-tree-head">组织架构 · 含下属及兼职（自动去重）</div>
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
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'authorized'}" data-ufilter="authorized">已准入</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'unauthorized'}" data-ufilter="unauthorized">未开通</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'running'}" data-ufilter="running">运行中</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'keep_alive'}" data-ufilter="keep_alive">常驻保活</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'admin'}" data-ufilter="admin">管理员</button>
                  <button type="button" class="q-seg__item" aria-pressed="${statusFilter === 'disabled'}" data-ufilter="disabled">已停用</button>
                </div>
                <input type="search" class="q-input" id="users-search-inp" value="${esc(searchKw)}" placeholder="搜索姓名、账号、部门或岗位…" style="width:220px;" />
              </div>
              <span class="q-subtle">统一认证同步：${esc(syncMeta.last ? fmtTime(syncMeta.last) : '实时就绪')}</span>
            </div>

            <div class="q-table-wrap">
              <table class="q-table">
                <thead>
                  <tr>
                    <th style="width:132px;">姓名</th>
                    <th>部门与岗位</th>
                    <th style="width:108px;">角色</th>
                    <th style="width:176px;">工作台状态</th>
                    <th class="q-col-actions">操作</th>
                  </tr>
                </thead>
                <tbody id="users-tbody">${buildFilteredRowsHtml()}</tbody>
              </table>
            </div>
          </div>
        </div>
      `
          : subTab === 'access'
            ? `
        <section class="ops-section">
          <div class="ops-card ops-card--subtle" style="padding:16px 20px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;">
              <div style="display:flex;flex-direction:column;gap:4px;">
                <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                  <span style="font-size:15px;font-weight:600;" id="access-live-counter">
                    当前已授权可登录人数：${liveAuthCount} / ISC 同步总人数：${users.length}
                  </span>
                  <span class="q-tag" id="access-mode-badge">
                    ${draftMode === 'scoped' ? '按授权部门与人员准入' : '全员开放'}
                  </span>
                  ${dirtyPolicy ? '<span class="q-status" data-tone="warn" id="access-dirty-flag"><i class="q-status__dot"></i><span>有未保存的变更</span></span>' : ''}
                </div>
                <div class="q-subtle">
                  未纳入准入范围的统一认证账号登录时将友好提示「暂未开通平台使用权限」，不分配实例容器；缩窄范围保存时将自动停止被移出人员的在线实例。平台管理员始终保底放行。
                </div>
              </div>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="btn-save-access-policy">保存准入策略</button>
            </div>
          </div>

          <div class="ops-mode-grid">
            <button type="button" class="ops-mode-card" aria-pressed="${draftMode === 'scoped'}" data-access-mode="scoped">
              <div class="ops-mode-card__head">
                <span class="ops-mode-card__title">按授权部门与人员准入（推荐）</span>
                <span class="q-status" data-tone="${draftMode === 'scoped' ? 'ok' : 'idle'}">
                  <i class="q-status__dot"></i>
                  <span>${draftMode === 'scoped' ? '当前选中' : '点击切换'}</span>
                </span>
              </div>
              <div class="ops-mode-card__desc">
                仅向下方勾选单位/部门（自动向下覆盖全部下属处室与班组）的员工及右侧「跨单位特批个人白名单」开放平台登录权限。
              </div>
            </button>

            <button type="button" class="ops-mode-card" aria-pressed="${draftMode === 'all'}" data-access-mode="all">
              <div class="ops-mode-card__head">
                <span class="ops-mode-card__title">全员开放</span>
                <span class="q-status" data-tone="${draftMode === 'all' ? 'ok' : 'idle'}">
                  <i class="q-status__dot"></i>
                  <span>${draftMode === 'all' ? '当前选中' : '点击切换'}</span>
                </span>
              </div>
              <div class="ops-mode-card__desc">
                向 ISC 统一认证名录同步的全部在职员工开放平台使用权限（已被管理员停用的熔断账号除外）。
              </div>
            </button>
          </div>

          ${
            draftMode === 'scoped'
              ? `
            <div class="ops-card-pair" style="align-items:start;">
              <div class="ops-card">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                  <span style="font-weight:600;font-size:14.5px;">授权部门组织树（已勾选 <span id="acc-org-checked-cnt">${draftOrgIds.size}</span> 个节点）</span>
                  <span class="q-subtle">勾选父级单位自动覆盖全部下属部门与班组</span>
                </div>
                <input type="search" class="q-input q-input--sm" id="acc-org-search" value="${esc(accessOrgKw)}" placeholder="搜索单位、部门或班组名称…" />
                <div class="ops-org-list" style="max-height:360px;" id="acc-org-tree-box">${buildAccessOrgTreeHtml()}</div>
              </div>

              <div class="ops-card">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                  <span style="font-weight:600;font-size:14.5px;">跨单位特批个人白名单（已加 <span id="acc-wl-cnt">${draftUsernames.size}</span> 人）</span>
                  <span class="q-subtle">适用于外部兄弟单位联合测试或专项协作人员</span>
                </div>
                <div class="q-field">
                  <input type="search" class="q-input q-input--sm" id="acc-wl-search" value="${esc(whitelistSearchKw)}" placeholder="从全量 ISC 通讯录搜索姓名、账号或单位添加…" />
                  <div id="acc-wl-candidates" style="margin-top:6px;">${buildWhitelistCandidatesHtml()}</div>
                </div>
                <div class="q-field">
                  <label class="q-field__label">已加入个人准入白名单的账号</label>
                  <div id="acc-wl-list">${buildWhitelistMembersHtml()}</div>
                </div>
              </div>
            </div>
          `
              : `
            <div class="q-notice">
              当前处于「全员开放」模式，ISC 通讯录内的全部在用员工均可登录平台。如需按单位或部门精准控制试点开放范围，请点击上方「按授权部门与人员准入（推荐）」。
            </div>
          `
          }
        </section>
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
              <input class="q-input" name="instance_mem_limit" value="${esc(quotas.instance_mem_limit ?? '3g')}" placeholder="例如 3g 或 4g" required />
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
              <input class="q-input" type="number" min="1" max="1440" name="idle_timeout_minutes" value="${esc(quotas.idle_timeout_minutes ?? 120)}" required />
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

    // ---- 平台准入范围交互绑定 ----
    const refreshAccessStatsInDom = () => {
      const counterEl = view.querySelector('#access-live-counter');
      if (counterEl) {
        counterEl.textContent = `当前已授权可登录人数：${countDraftAuthorized()} / ISC 同步总人数：${users.length}`;
      }
      const orgCntEl = view.querySelector('#acc-org-checked-cnt');
      if (orgCntEl) orgCntEl.textContent = String(draftOrgIds.size);
      const wlCntEl = view.querySelector('#acc-wl-cnt');
      if (wlCntEl) wlCntEl.textContent = String(draftUsernames.size);
    };

    const bindAccessOrgCheckboxes = () => {
      const box = view.querySelector('#acc-org-tree-box');
      if (!box) return;
      box.querySelectorAll('[data-acc-org]').forEach((cb) => {
        cb.onchange = () => {
          const oid = cb.getAttribute('data-acc-org');
          if (cb.checked) draftOrgIds.add(oid);
          else draftOrgIds.delete(oid);
          box.innerHTML = buildAccessOrgTreeHtml();
          bindAccessOrgCheckboxes();
          refreshAccessStatsInDom();
        };
      });
    };

    const bindWhitelistButtons = () => {
      view.querySelectorAll('[data-add-wl-user]').forEach((btn) => {
        btn.onclick = () => {
          const uname = btn.getAttribute('data-add-wl-user');
          if (!uname) return;
          draftUsernames.add(uname);
          const candBox = view.querySelector('#acc-wl-candidates');
          const listBox = view.querySelector('#acc-wl-list');
          if (candBox) candBox.innerHTML = buildWhitelistCandidatesHtml();
          if (listBox) listBox.innerHTML = buildWhitelistMembersHtml();
          bindWhitelistButtons();
          refreshAccessStatsInDom();
        };
      });
      view.querySelectorAll('[data-rm-wl-user]').forEach((btn) => {
        btn.onclick = () => {
          const uname = btn.getAttribute('data-rm-wl-user');
          if (!uname) return;
          draftUsernames.delete(uname);
          const candBox = view.querySelector('#acc-wl-candidates');
          const listBox = view.querySelector('#acc-wl-list');
          if (candBox) candBox.innerHTML = buildWhitelistCandidatesHtml();
          if (listBox) listBox.innerHTML = buildWhitelistMembersHtml();
          bindWhitelistButtons();
          refreshAccessStatsInDom();
        };
      });
    };

    view.querySelectorAll('[data-access-mode]').forEach((card) => {
      card.onclick = () => {
        const m = card.getAttribute('data-access-mode');
        if (m && m !== draftMode) {
          draftMode = m;
          paint();
        }
      };
    });

    bindAccessOrgCheckboxes();
    bindWhitelistButtons();

    view.querySelector('#acc-org-search')?.addEventListener('input', (e) => {
      accessOrgKw = e.target.value;
      const box = view.querySelector('#acc-org-tree-box');
      if (box) {
        box.innerHTML = buildAccessOrgTreeHtml();
        bindAccessOrgCheckboxes();
      }
    });

    view.querySelector('#acc-wl-search')?.addEventListener('input', (e) => {
      whitelistSearchKw = e.target.value;
      const candBox = view.querySelector('#acc-wl-candidates');
      if (candBox) {
        candBox.innerHTML = buildWhitelistCandidatesHtml();
        bindWhitelistButtons();
      }
    });

    view.querySelector('#btn-save-access-policy')?.addEventListener('click', async (ev) => {
      const saveBtn = ev.currentTarget;
      saveBtn.disabled = true;
      saveBtn.textContent = '保存中…';
      const r = await api('/admin/access-policy', {
        method: 'PUT',
        body: {
          mode: draftMode,
          org_ids: Array.from(draftOrgIds),
          usernames: Array.from(draftUsernames),
        },
      });
      saveBtn.disabled = false;
      saveBtn.textContent = '保存准入策略';
      if (r.ok) {
        const stopped = Array.isArray(r.data.stopped) ? r.data.stopped : [];
        const authCnt = r.data.stats ? r.data.stats.authorized_count : countDraftAuthorized();
        toast(
          stopped.length > 0
            ? `平台准入策略已生效（当前已授权 ${authCnt} 人，已自动回收 ${stopped.length} 个移出范围的在线实例）`
            : `平台准入策略已生效（当前已授权可登录 ${authCnt} 人）`,
        );
        void renderUsers(view, toolsEl, { tab: 'access' });
      } else {
        toast(r.error || '保存平台准入策略失败', 'danger');
      }
    });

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
