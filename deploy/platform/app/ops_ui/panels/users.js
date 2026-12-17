import {
  BASE,
  api,
  bindChineseFilePicker,
  bindLiveSearchInput,
  closeDrawer,
  closeModal,
  confirmModal,
  currentUser,
  esc,
  fmtTime,
  formatUserDept,
  formatUserPost,
  helpTip,
  mountListEditor,
  openDrawer,
  openModal,
  renderChineseFilePickerHtml,
  syncSubTabHash,
  toast,
} from '../core.js';

let subTab = 'list'; // 'list' | 'by_capability' | 'quotas'
let searchKw = '';
let unitFilter = '';
let deptFilter = '';
let statusFilter = 'all'; // 'all' | 'authorized' | 'unauthorized' | 'running' | 'admin' | 'granted' | 'non_isc'
let pageSize = 50;
let currentPage = 1;
let selectedCapItem = '';
let capUserSearch = '';
let capUnitFilter = '';
let capDeptFilter = '';
const selectedUserSet = new Set();

const CAT_LABELS = {
  app: '业务应用',
  plugin: '工作台插件',
  preset: '数字员工',
  skill: '技能',
  mcp: 'MCP 连接器',
};

function encodeCatalogItemPath(itemId) {
  return String(itemId || '')
    .split('/')
    .map((seg) => encodeURIComponent(seg))
    .join('/');
}

export async function renderUsers(view, toolsEl, opts = {}) {
  if (opts.tab === 'quotas' || opts.tab === 'by_capability' || opts.tab === 'list') {
    subTab = opts.tab;
  } else if (opts.tab) {
    subTab = 'list';
  }
  if (opts.item) {
    selectedCapItem = String(opts.item).trim();
  }

  const openExcelImportModal = () => {
    openModal({
      title: 'Excel 批量导入用户与权限 (.xlsx)',
      size: 'm',
      html: `
        <form id="excel-perm-import-form" style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">
            <span class="q-subtle">1. 下载含实时能力字典的模板${helpTip('模板 Sheet 2 自动附带当前已上架能力 ID；授权列留空保留原权限，填写「清空」才清除；建议先点「预检校验」确认新增与变更行数后再正式导入。')}</span>
            <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/admin/users/import-template.xlsx" download>下载导入模板 (.xlsx)</a>
          </div>
          <div class="q-field">
            <label class="q-field__label">2. 选择填好的 .xlsx 文件</label>
            ${renderChineseFilePickerHtml({
              id: 'excel-perm-file',
              name: 'file',
              accept: '.xlsx',
              required: true,
              buttonLabel: '选择 Excel 文件…',
              emptyText: '尚未选择 .xlsx 文件',
            })}
          </div>
          <div id="excel-perm-result"></div>
          <div style="display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="excel-perm-cancel">取消</button>
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="excel-perm-dryrun" data-testid="excel-perm-dryrun">预检校验（不落库）</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="excel-perm-submit">确认正式导入</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#excel-perm-cancel').onclick = closeModal;
        const fileInp = bindChineseFilePicker(el, 'excel-perm-file');
        const resSlot = el.querySelector('#excel-perm-result');
        const dryBtn = el.querySelector('#excel-perm-dryrun');
        const subBtn = el.querySelector('#excel-perm-submit');

        const renderErrorTableHtml = (errs) => `
          <div class="q-table-wrap" style="max-height:180px;overflow:auto;">
            <table class="q-table q-table--compact">
              <thead><tr><th style="width:84px;">Excel 行号</th><th style="width:110px;">账号</th><th>错误原因明细</th></tr></thead>
              <tbody>
                ${errs
                  .map(
                    (er) =>
                      `<tr class="q-row"><td class="q-nowrap">第 ${esc(er.row)} 行</td><td class="q-nowrap"><code>${esc(er.username || '—')}</code></td><td style="color:var(--q-danger);">${esc(er.error)}</td></tr>`,
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        `;

        const runExcelImport = async (isDryRun) => {
          const f = fileInp.files && fileInp.files[0];
          if (!f) {
            toast('请先选择 .xlsx 文件', 'warn');
            return;
          }
          dryBtn.disabled = true;
          subBtn.disabled = true;
          if (isDryRun) {
            dryBtn.textContent = '正在预检…';
            resSlot.innerHTML = `<div class="q-notice">正在逐行预检表格格式与能力 ID（不修改数据库）…</div>`;
          } else {
            subBtn.textContent = '正在校验导入…';
            resSlot.innerHTML = `<div class="q-notice">正在逐行校验并同步用户准入与能力授权…</div>`;
          }
          const fd = new FormData();
          fd.append('file', f);
          if (isDryRun) fd.append('dry_run', '1');
          const r = await api('/admin/users/import-excel', { method: 'POST', body: fd });
          dryBtn.disabled = false;
          subBtn.disabled = false;
          dryBtn.textContent = '预检校验（不落库）';
          subBtn.textContent = '确认正式导入';
          const d = r.data || {};
          const errs = Array.isArray(d.errors) ? d.errors : [];
          if (!r.ok && !errs.length) {
            resSlot.innerHTML = `<div class="q-notice" data-tone="danger">${esc(r.error || (isDryRun ? '预检失败' : '导入失败'))}</div>`;
            return;
          }
          const importedCnt = Number(d.imported_count ?? 0);
          if (isDryRun) {
            const createdCnt = Number(d.created_count ?? 0);
            const updatedCnt = Number(d.updated_count ?? 0);
            const previewRows = Array.isArray(d.preview) ? d.preview : [];
            const previewTableHtml = previewRows.length
              ? `
                <div class="q-table-wrap" style="max-height:180px;overflow:auto;">
                  <table class="q-table q-table--compact" data-testid="excel-dryrun-preview-table">
                    <thead>
                      <tr>
                        <th style="width:76px;">行号</th>
                        <th style="width:76px;">变更</th>
                        <th style="width:140px;">账号与姓名</th>
                        <th>单位 / 部门</th>
                        <th style="width:88px;">登录准入</th>
                        <th class="q-col-num" style="width:96px;">赋权项数</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${previewRows
                        .slice(0, 30)
                        .map(
                          (pr) => `
                        <tr class="q-row">
                          <td class="q-nowrap">第 ${esc(pr.row)} 行</td>
                          <td class="q-nowrap"><span class="q-tag" data-tone="${pr.action === 'create' ? 'brand' : ''}">${pr.action === 'create' ? '新增' : '更新'}</span></td>
                          <td class="q-nowrap"><code>${esc(pr.username)}</code> ${esc(pr.real_name || '')}</td>
                          <td class="q-muted">${esc([pr.unit_name, pr.dept_name].filter(Boolean).join(' / ') || '—')}</td>
                          <td class="q-nowrap">${pr.allowed ? '允许登录' : '拦截'}</td>
                          <td class="q-col-num">${Array.isArray(pr.next_grants) ? pr.next_grants.length : 0}</td>
                        </tr>
                      `,
                        )
                        .join('')}
                    </tbody>
                  </table>
                </div>
              `
              : '';
            resSlot.innerHTML = `
              <div style="display:flex;flex-direction:column;gap:8px;" data-testid="excel-dryrun-summary">
                <div class="q-notice" data-tone="${errs.length ? 'warn' : 'brand'}">
                  <div>预检完成（未落库）：共解析 <b>${importedCnt}</b> 行有效记录（预计新增 <b>${createdCnt}</b> 人、更新 <b>${updatedCnt}</b> 人）${
                    errs.length
                      ? `；发现 <b>${errs.length}</b> 行格式或能力 ID 问题待修正：`
                      : '，格式与能力 ID 全部通过校验，可点击「确认正式导入」正式生效。'
                  }</div>
                </div>
                ${errs.length ? renderErrorTableHtml(errs) : ''}
                ${previewTableHtml}
              </div>
            `;
            return;
          }
          if (errs.length > 0) {
            resSlot.innerHTML = `
              <div style="display:flex;flex-direction:column;gap:8px;">
                <div class="q-notice" data-tone="warn">
                  <div>已成功导入 <b>${importedCnt}</b> 行；发现 <b>${errs.length}</b> 行格式或能力 ID 问题待修正：</div>
                </div>
                ${renderErrorTableHtml(errs)}
              </div>
            `;
            if (importedCnt > 0) void renderUsers(view, toolsEl, opts);
            return;
          }
          closeModal();
          toast(`导入完成：成功更新 ${importedCnt} 名用户的档案与能力赋权`);
          void renderUsers(view, toolsEl, opts);
        };

        dryBtn.onclick = () => void runExcelImport(true);
        el.querySelector('#excel-perm-import-form').onsubmit = (ev) => {
          ev.preventDefault();
          void runExcelImport(false);
        };
      },
    });
  };

  let idpInfo = { mode: 'isc', label: '国网 ISC 统一权限平台' };
  let unitsList = [];
  let deptsList = [];
  let assignableList = [];

  const openCleanupNonIscModal = async () => {
    openModal({
      title: '清理非 ISC 本地测试账号',
      size: 'm',
      html: `<div id="cleanup-non-isc-slot" class="q-subtle" style="padding:12px;">正在扫描非 ISC 来源测试账号（平台管理员账号受硬保护不会被清理）…</div>`,
      onMount: async (el) => {
        const slot = el.querySelector('#cleanup-non-isc-slot');
        const dryRes = await api('/admin/users/cleanup-non-isc', {
          method: 'POST',
          body: { dry_run: true },
        });
        if (!dryRes.ok) {
          slot.innerHTML = `<div class="q-notice" data-tone="danger">${esc(dryRes.error || '扫描失败')}</div>`;
          return;
        }
        const candidates = Array.isArray(dryRes.data?.candidates) ? dryRes.data.candidates : [];
        const protectedAdmins = Array.isArray(dryRes.data?.protected_admins) ? dryRes.data.protected_admins : [];
        const picked = new Set(candidates.map((c) => c.username));

        slot.innerHTML = `
          <div style="display:flex;flex-direction:column;gap:14px;">
            <div class="q-notice" data-tone="${candidates.length ? 'warn' : 'brand'}">
              <div>
                ${
                  candidates.length
                    ? `共检出 <b>${candidates.length}</b> 个非 ISC 来源（手工测试/游离）账号，正式上线前建议复核后清理；<b>${protectedAdmins.length}</b> 名管理员账号与所有 ISC 同步账号均受保护不会被删除。`
                    : '未发现非 ISC 来源的测试账号，当前名录全部为受保护管理员或正式 ISC 同步账号。'
                }
              </div>
            </div>
            ${
              candidates.length
                ? `
              <div class="q-table-wrap" style="max-height:260px;overflow:auto;">
                <table class="q-table q-table--compact" data-testid="cleanup-non-isc-table">
                  <thead>
                    <tr>
                      <th style="width:40px;"><input type="checkbox" id="cleanup-sel-all" checked /></th>
                      <th>账号</th>
                      <th>姓名</th>
                      <th>来源</th>
                      <th>部门</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${candidates
                      .map(
                        (c) => `
                      <tr class="q-row">
                        <td><input type="checkbox" data-cleanup-u="${esc(c.username)}" checked /></td>
                        <td><code>${esc(c.username)}</code></td>
                        <td>${esc(c.real_name || '')}</td>
                        <td><span class="q-tag">${esc(c.source === 'local' ? '本地建档' : c.source || '非ISC')}</span></td>
                        <td class="q-subtle">${esc(c.dept || '—')}</td>
                      </tr>
                    `,
                      )
                      .join('')}
                  </tbody>
                </table>
              </div>
            `
                : ''
            }
            <div style="display:flex;justify-content:flex-end;gap:8px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" id="cleanup-cancel">关闭</button>
              ${
                candidates.length
                  ? `<button type="button" class="q-btn q-btn--danger-solid q-btn--md" id="cleanup-confirm">确认清理所选 (${candidates.length})</button>`
                  : ''
              }
            </div>
          </div>
        `;

        slot.querySelector('#cleanup-cancel').onclick = closeModal;
        const confirmBtn = slot.querySelector('#cleanup-confirm');
        const syncPickedCount = () => {
          if (confirmBtn) {
            confirmBtn.textContent = `确认清理所选 (${picked.size})`;
            confirmBtn.disabled = picked.size === 0;
          }
        };
        slot.querySelector('#cleanup-sel-all')?.addEventListener('change', (e) => {
          slot.querySelectorAll('[data-cleanup-u]').forEach((cb) => {
            cb.checked = e.target.checked;
            const u = cb.getAttribute('data-cleanup-u');
            if (e.target.checked) picked.add(u);
            else picked.delete(u);
          });
          syncPickedCount();
        });
        slot.querySelectorAll('[data-cleanup-u]').forEach((cb) => {
          cb.onchange = () => {
            const u = cb.getAttribute('data-cleanup-u');
            if (cb.checked) picked.add(u);
            else picked.delete(u);
            syncPickedCount();
          };
        });
        confirmBtn?.addEventListener('click', async () => {
          const targets = Array.from(picked);
          if (!targets.length) return;
          confirmBtn.disabled = true;
          confirmBtn.textContent = '清理中…';
          const execRes = await api('/admin/users/cleanup-non-isc', {
            method: 'POST',
            body: { dry_run: false, usernames: targets },
          });
          confirmBtn.disabled = false;
          if (!execRes.ok) {
            toast(execRes.error || '批量清理失败', 'danger');
            return;
          }
          closeModal();
          toast(`已清理 ${execRes.data?.deleted_count ?? targets.length} 个非 ISC 测试账号`);
          void renderUsers(view, toolsEl, opts);
        });
      },
    });
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/admin/users/import-template.xlsx" download>下载导入模板 (.xlsx)</a>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-import-excel">Excel 批量导入</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-cleanup-non-isc">清理非 ISC 测试账号</button>
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-users-manual-add">+ 手工建档</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-refresh">刷新</button>
    `;
  }

  const [permRes, qRes, instRes] = await Promise.all([
    api('/admin/users/permissions', { noCache: true }),
    api('/admin/runtime-quotas', { noCache: true }),
    api('/admin/instances', { noCache: true }),
  ]);
  if (!view.isConnected) return;

  const users = (permRes.data && permRes.data.users) || [];
  if (permRes.data && permRes.data.idp_info && permRes.data.idp_info.mode) {
    idpInfo = permRes.data.idp_info;
  }
  const units = (permRes.data && permRes.data.units) || [];
  const depts = (permRes.data && permRes.data.depts) || [];
  const policy = (permRes.data && permRes.data.access_policy) || {
    mode: 'all',
    default_new_user_policy: 'allow_public',
  };
  const assignableItems = (permRes.data && permRes.data.assignable_items) || [];
  unitsList = units;
  deptsList = depts;
  assignableList = assignableItems;
  const quotas = (qRes.data && qRes.data.quotas) || {};
  const quotaDefaults = (qRes.data && qRes.data.defaults) || {};
  const memDefault = String(quotaDefaults.instance_mem_limit || '4g');
  const instMap = new Map(((instRes.data && instRes.data.instances) || []).map((it) => [it.username, it]));

  const validUserSet = new Set(users.map((u) => u.username));
  for (const selU of Array.from(selectedUserSet)) {
    if (!validUserSet.has(selU)) selectedUserSet.delete(selU);
  }

  const assignedCapMeta = new Map(assignableItems.map((it) => [it.item, it]));

  const isUserAdmin = (u) => Array.isArray(u.roles) && u.roles.includes('platform-admin');
  const isUserAuthorized = (u) => u.enabled !== false && (isUserAdmin(u) || Boolean(u.allowed));
  const isNonIscUser = (u) => String(u.source || (u.user_id && !String(u.user_id).startsWith('manual-') ? 'isc' : 'local')).toLowerCase() !== 'isc';

  const getUserAssignedGrants = (u) => {
    const raw = Array.isArray(u.granted_items)
      ? u.granted_items
      : Array.isArray(u.granted_item_ids)
        ? u.granted_item_ids
        : [];
    return raw.filter((id) => {
      const meta = assignedCapMeta.get(id);
      return !meta || meta.visibility_mode !== 'public';
    });
  };
  const hasGrantedCap = (u) => getUserAssignedGrants(u).length > 0;

  const publicCapTokensText = assignableItems
    .filter((it) => it.visibility_mode === 'public')
    .map((it) => `${it.title || ''} ${it.item}`)
    .join(' ')
    .toLowerCase();

  const getBaseFilteredUsers = () => {
    const terms = searchKw.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return users.filter((u) => {
      const uUnit = String(u.unit_name || u.company_name || '').trim();
      const uDept = String(u.dept_name || u.dept || '').trim();
      if (unitFilter && uUnit !== unitFilter) return false;
      if (deptFilter && uDept !== deptFilter) return false;
      if (!terms.length) return true;
      const gList = Array.isArray(u.granted_items) ? u.granted_items : [];
      const capText = gList
        .map((id) => {
          const meta = assignedCapMeta.get(id);
          return meta ? `${meta.title || ''} ${id}` : id;
        })
        .join(' ');
      const pubText = isUserAuthorized(u) ? publicCapTokensText : '';
      const haystack = `${u.real_name || ''} ${u.username || ''} ${u.employ_no || ''} ${u.user_id || ''} ${uUnit} ${uDept} ${u.position_name || u.position || ''} ${u.job || ''} ${u.duty || ''} ${capText} ${pubText}`.toLowerCase();
      return terms.every((t) => haystack.includes(t));
    });
  };

  const matchStatusFilter = (u, st) => {
    if (st === 'authorized') return isUserAuthorized(u);
    if (st === 'unauthorized') return !isUserAuthorized(u);
    if (st === 'running') return Boolean(u.running);
    if (st === 'admin') return isUserAdmin(u);
    if (st === 'granted') return hasGrantedCap(u);
    if (st === 'non_isc') return isNonIscUser(u);
    return true;
  };

  const openUserProfileAndPermDrawer = (existing = null) => {
    const isEdit = Boolean(existing);
    const mode = String(idpInfo?.mode || 'isc');
    const canSetPassword = mode === 'mock_isc' || mode === 'local';
    const isAdm = isEdit && isUserAdmin(existing);
    const isSelfAdm = isAdm && currentUser.username && existing.username === currentUser.username;
    let draftAllowed = existing ? Boolean(existing.allowed || isAdm) : true;
    let draftEnabled = existing ? existing.enabled !== false : true;
    const grantedSet = new Set(existing ? getUserAssignedGrants(existing) : []);
    const assignedItems = assignableItems.filter((it) => it.visibility_mode !== 'public');
    const publicItems = assignableItems.filter((it) => it.visibility_mode === 'public');
    let capSearchKw = '';

    const modeHint =
      mode === 'isc'
        ? '当前认证源为国网 ISC（平台零口令存储）；手工补正的字段自动标记 manual_override，不会被后续 ISC 同步的空字段覆盖。'
        : '当前认证源支持直通设密（平台库零口令留存）；可一并完善完整 ISC 字段并开通登录与能力授权。';

    openDrawer({
      eyebrow: isEdit ? '成员完整档案与权限' : '手工建档与直通赋权',
      title: isEdit ? `${existing.real_name || existing.username} (${existing.username})` : '新建成员档案与权限',
      size: 'l',
      html: `
        <form id="udw-full-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="ops-card ops-card--subtle" style="padding:12px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
              <span class="q-subtle" style="font-size:12.5px;">认证源：<b>${esc(idpInfo.label || mode)}</b>${helpTip(modeHint)}</span>
              ${
                isEdit
                  ? `<span class="q-tag" data-tone="${isNonIscUser(existing) ? '' : 'brand'}">${isNonIscUser(existing) ? '本地建档' : 'ISC 同步'}</span>`
                  : ''
              }
              ${existing?.manual_override ? '<span class="q-tag">手工档案已保护</span>' : ''}
            </div>
            ${
              isEdit && !isSelfAdm
                ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="udw-toggle-admin">${isAdm ? '撤除平台管理员' : '授予平台管理员'}</button>`
                : isSelfAdm
                  ? '<span class="q-tag" data-tone="brand">当前登录管理员</span>'
                  : ''
            }
          </div>

          <section class="ops-card" style="padding:14px 16px;display:flex;flex-direction:column;gap:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
              <span style="font-size:13.5px;font-weight:600;color:var(--q-text-1);">1. 登录准入与专项能力授权</span>
              <div style="display:flex;gap:18px;align-items:center;flex-wrap:wrap;">
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:${isAdm ? 'default' : 'pointer'};font-size:13px;font-weight:600;">
                  <input type="checkbox" id="udw-allowed" ${draftAllowed ? 'checked' : ''} ${isAdm ? 'disabled' : ''} />
                  <span>允许登录平台</span>
                </label>
                <label style="display:inline-flex;align-items:center;gap:6px;cursor:${isAdm ? 'default' : 'pointer'};font-size:13px;">
                  <input type="checkbox" id="udw-enabled" ${draftEnabled ? 'checked' : ''} ${isAdm ? 'disabled' : ''} />
                  <span>启用该账号</span>
                </label>
              </div>
            </div>
            <div class="q-field">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <label class="q-field__label">专项能力授权（共 ${assignedItems.length} 项指定授权能力）</label>
                <input type="search" class="q-input q-input--sm" id="udw-cap-search" placeholder="筛选专项能力…" style="width:210px;" />
              </div>
              <div class="ops-org-list" id="udw-cap-list" style="max-height:176px;padding:6px 10px;"></div>
            </div>
          </section>

          <section class="ops-card" style="padding:14px 16px;display:flex;flex-direction:column;gap:12px;">
            <span style="font-size:13.5px;font-weight:600;color:var(--q-text-1);">2. 基本身份与组织归属</span>
            <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;align-items:end;">
              <div class="q-field">
                <label class="q-field__label">登录账号 *</label>
                <input class="q-input" name="login_name" value="${esc(existing?.username || '')}" ${isEdit ? 'readonly' : 'required'} placeholder="如 zhangsan" />
              </div>
              <div class="q-field">
                <label class="q-field__label">真实姓名 *</label>
                <input class="q-input" name="real_name" value="${esc(existing?.real_name || '')}" required placeholder="如 张三" />
              </div>
              <div class="q-field">
                <label class="q-field__label">员工工号</label>
                <input class="q-input" name="employ_no" value="${esc(existing?.employ_no || '')}" placeholder="如 E10086" />
              </div>
            </div>

            <div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 150px;gap:12px;align-items:end;">
              <div class="q-field">
                <label class="q-field__label">所属单位</label>
                <input class="q-input" name="company_name" list="ops-manual-units-list" value="${esc(existing?.unit_name || existing?.company_name || '')}" placeholder="例如 国网重庆市电力公司" />
                <datalist id="ops-manual-units-list">${unitsList.map((un) => `<option value="${esc(un)}"></option>`).join('')}</datalist>
              </div>
              <div class="q-field">
                <label class="q-field__label">所属部门</label>
                <input class="q-input" name="dept_name" list="ops-manual-depts-list" value="${esc(existing?.dept_name || existing?.dept || '')}" placeholder="例如 数字化部" />
                <datalist id="ops-manual-depts-list">${deptsList.map((dp) => `<option value="${esc(dp)}"></option>`).join('')}</datalist>
              </div>
              <div class="q-field">
                <label class="q-field__label">人员状态</label>
                <select class="q-input" name="user_status">
                  <option value="1" ${(existing?.user_status || '1') === '1' ? 'selected' : ''}>正常在岗</option>
                  <option value="0" ${existing?.user_status === '0' ? 'selected' : ''}>停用/调离</option>
                </select>
              </div>
            </div>

            ${
              canSetPassword
                ? `
              <div class="q-field">
                <label class="q-field__label">认证源登录口令${helpTip('仅在提交瞬间透传外部认证源校验或改密，平台数据库绝不留存任何口令。')}</label>
                <input class="q-input" type="password" name="password" autocomplete="new-password" placeholder="${isEdit ? '留空保持原口令不变' : '留空将使用认证源默认测试口令'}" />
              </div>
            `
                : ''
            }
          </section>

          <details class="ops-adv-fold" ${isEdit ? '' : 'open'} style="border:1px solid var(--q-line);border-radius:var(--q-r-md);padding:12px 16px;background:var(--q-surface-0);">
            <summary style="cursor:pointer;font-size:13.5px;font-weight:600;color:var(--q-text-1);user-select:none;">
              3. 扩展岗位、联系方式与兼职组织（ISC 完整档案）
            </summary>
            <div style="display:flex;flex-direction:column;gap:12px;padding-top:12px;">
              <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;align-items:end;">
                <div class="q-field">
                  <label class="q-field__label">统一认证用户标识</label>
                  <input class="q-input" name="user_id" value="${esc(existing?.user_id || '')}" placeholder="自动生成或填入统一标识" style="font-family:var(--q-font-mono);" />
                </div>
                <div class="q-field">
                  <label class="q-field__label">岗位名称</label>
                  <input class="q-input" name="position_name" value="${esc(existing?.position_name || existing?.position || '')}" placeholder="如 主任 / 专责" />
                </div>
                <div class="q-field">
                  <label class="q-field__label">岗位编码</label>
                  <input class="q-input" name="position_code" value="${esc(existing?.position_code || '')}" placeholder="可选岗位编码" style="font-family:var(--q-font-mono);" />
                </div>
              </div>

              <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;align-items:end;">
                <div class="q-field">
                  <label class="q-field__label">职务</label>
                  <input class="q-input" name="duty" value="${esc(existing?.duty || '')}" placeholder="可选" />
                </div>
                <div class="q-field">
                  <label class="q-field__label">职称/工种</label>
                  <input class="q-input" name="job" value="${esc(existing?.job || '')}" placeholder="可选" />
                </div>
                <div class="q-field">
                  <label class="q-field__label">手机号码</label>
                  <input class="q-input" name="mobile" value="${esc(existing?.mobile || '')}" placeholder="可选" />
                </div>
                <div class="q-field">
                  <label class="q-field__label">电子邮箱</label>
                  <input class="q-input" name="email" value="${esc(existing?.email || '')}" placeholder="可选" />
                </div>
              </div>

              <div class="q-field">
                <span class="q-field__label">兼职/多归属业务组织编码 ${helpTip('支持绑定一个或多个 ISC 业务组织编码；空表表示仅按主组织显示。')}</span>
                <div id="udw-bizorgs-editor"></div>
              </div>

              <div class="q-field">
                <label class="q-field__label">全员公开能力（准入后默认可用 · 共 ${publicItems.length} 项）</label>
                <div style="display:flex;flex-wrap:wrap;gap:6px;">
                  ${publicItems.map((it) => `<span class="q-tag">${esc(it.title)}</span>`).join('')}
                </div>
              </div>
            </div>
          </details>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="udw-cancel">取消</button>
        <button type="submit" form="udw-full-form" class="q-btn q-btn--primary q-btn--md" id="udw-save">${isEdit ? '保存档案与授权' : '保存并建档'}</button>
      `,
      onMount: (root) => {
        root.querySelector('#udw-cancel').onclick = closeDrawer;
        const initBizorgs = Array.isArray(existing?.bizorg_ids) && existing.bizorg_ids.length
          ? existing.bizorg_ids
          : existing?.bizorg_id
            ? [existing.bizorg_id]
            : [];
        const bizorgsEditor = mountListEditor(root.querySelector('#udw-bizorgs-editor'), initBizorgs, {
          colLabel: 'ISC 业务组织编码',
          addLabel: '添加归属组织编码',
          placeholder: '如 402881...',
          emptyText: '暂无多归属组织编码',
        });

        root.querySelector('#udw-allowed')?.addEventListener('change', (e) => {
          draftAllowed = e.target.checked;
        });
        root.querySelector('#udw-enabled')?.addEventListener('change', (e) => {
          draftEnabled = e.target.checked;
        });

        const capListEl = root.querySelector('#udw-cap-list');
        const paintCapChecklist = () => {
          if (!capListEl) return;
          const k = capSearchKw.trim().toLowerCase();
          const list = assignedItems.filter((it) => !k || `${it.title || ''} ${it.item}`.toLowerCase().includes(k));
          capListEl.innerHTML = list.length
            ? list
                .map(
                  (it) => `
                  <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 4px;cursor:pointer;font-size:13px;">
                    <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                      <input type="checkbox" data-udw-grant="${esc(it.item)}" ${grantedSet.has(it.item) ? 'checked' : ''} />
                      <span style="font-weight:500;">${esc(it.title)}</span>
                      <code style="font-size:11.5px;color:var(--q-text-3);">${esc(it.item)}</code>
                    </span>
                    <span class="q-tag">${esc(CAT_LABELS[it.category] || it.category)}</span>
                  </label>
                `,
                )
                .join('')
            : '<div class="q-subtle" style="padding:12px;text-align:center;">无匹配的受限（指定人员）能力条目</div>';

          capListEl.querySelectorAll('[data-udw-grant]').forEach((cb) => {
            cb.onchange = () => {
              const id = cb.getAttribute('data-udw-grant');
              if (cb.checked) grantedSet.add(id);
              else grantedSet.delete(id);
            };
          });
        };
        paintCapChecklist();
        bindLiveSearchInput(root.querySelector('#udw-cap-search'), (val) => {
          capSearchKw = val;
          paintCapChecklist();
        });

        root.querySelector('#udw-toggle-admin')?.addEventListener('click', async () => {
          const ok = await confirmModal({
            title: isAdm ? `撤除「${existing.username}」平台管理员权限？` : `授予「${existing.username}」平台管理员权限？`,
            body: isAdm
              ? '撤除后将同步移出 Hub platform-admin 组并立即关闭管理台访问权限。'
              : '授予后将同步加入 Hub platform-admin 组，可管理用户权限、开放服务与只读轨迹巡检。',
            confirmText: isAdm ? '确认撤除' : '确认授予',
            tone: isAdm ? 'danger' : 'primary',
          });
          if (!ok) return;
          const r = await api('/admin/roles', {
            method: isAdm ? 'DELETE' : 'POST',
            body: { username: existing.username, role: 'platform-admin' },
          });
          if (r.ok) {
            closeDrawer();
            toast('管理员角色已实时同步生效');
            void renderUsers(view, toolsEl, opts);
          } else {
            toast(r.error || '变更角色失败', 'danger');
          }
        });

        root.querySelector('#udw-full-form').onsubmit = async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const saveBtn = root.querySelector('#udw-save');
          const loginName = isEdit ? existing.username : String(fd.get('login_name') || '').trim();
          const pwd = canSetPassword ? String(fd.get('password') || '') : '';
          const payload = {
            login_name: loginName,
            real_name: String(fd.get('real_name') || '').trim(),
            user_id: String(fd.get('user_id') || '').trim(),
            company_name: String(fd.get('company_name') || '').trim(),
            dept_name: String(fd.get('dept_name') || '').trim(),
            bizorg_ids: bizorgsEditor.getValues(),
            employ_no: String(fd.get('employ_no') || '').trim(),
            position_name: String(fd.get('position_name') || '').trim(),
            position_code: String(fd.get('position_code') || '').trim(),
            duty: String(fd.get('duty') || '').trim(),
            job: String(fd.get('job') || '').trim(),
            mobile: String(fd.get('mobile') || '').trim(),
            email: String(fd.get('email') || '').trim(),
            user_status: String(fd.get('user_status') || '1').trim(),
            allowed: isAdm ? true : draftAllowed,
            ...(assignedItems.length > 0 ? { granted_items: Array.from(grantedSet) } : {}),
            ...(pwd ? { password: pwd } : {}),
          };
          if (saveBtn) saveBtn.disabled = true;
          const r = await api('/admin/idp/manual-user', { method: 'POST', body: payload });
          if (!r.ok) {
            if (saveBtn) saveBtn.disabled = false;
            toast(r.error || '保存成员档案失败', 'danger');
            return;
          }
          if (!isAdm) {
            const br = await api('/admin/users/permissions/batch', {
              method: 'POST',
              body: {
                usernames: [loginName],
                allowed: draftAllowed,
                enabled: draftEnabled,
                grant_mode: 'replace',
                granted_items: Array.from(grantedSet),
              },
            });
            if (!br.ok) {
              if (saveBtn) saveBtn.disabled = false;
              toast(br.error || '同步权限开关失败', 'danger');
              return;
            }
          }
          if (saveBtn) saveBtn.disabled = false;
          closeDrawer();
          toast(`已保存「${payload.real_name || loginName}」的完整档案与权限`);
          void renderUsers(view, toolsEl, opts);
        };
      },
    });
  };

  if (toolsEl) {
    toolsEl.querySelector('#btn-users-import-excel').onclick = openExcelImportModal;
    toolsEl.querySelector('#btn-users-cleanup-non-isc').onclick = () => void openCleanupNonIscModal();
    toolsEl.querySelector('#btn-users-manual-add').onclick = () => openUserProfileAndPermDrawer(null);
    toolsEl.querySelector('#btn-users-refresh').onclick = () => void renderUsers(view, toolsEl, opts);
  }

  const openBatchGrantModal = (targetUsernames) => {
    const restrictedItems = assignableItems.filter((it) => it.visibility_mode !== 'public');
    openModal({
      title: `批量配置专项权限（已选 ${targetUsernames.length} 人）`,
      size: 'm',
      html: `
        <form id="batch-grant-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-field">
            <label class="q-field__label">变更方式${helpTip('默认公开能力所有准入成员已自动可用；此处仅批量分配需按人授权的专项应用、数字员工、技能或连接器。')}</label>
            <select class="q-input" name="grant_mode">
              <option value="add">追加授予所选能力（保留原有其他授权）</option>
              <option value="remove">撤回所选能力</option>
              <option value="replace">覆写替换为所选能力集合</option>
            </select>
          </div>
          <div class="ops-org-list" style="max-height:260px;padding:8px 10px;">
            ${
              restrictedItems.length
                ? restrictedItems
                    .map(
                      (it) => `
                  <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 4px;cursor:pointer;font-size:13px;">
                    <span style="display:flex;align-items:center;gap:8px;">
                      <input type="checkbox" name="grant_item" value="${esc(it.item)}" />
                      <span style="font-weight:500;">${esc(it.title)}</span>
                      <code style="font-size:11.5px;color:var(--q-text-3);">${esc(it.item)}</code>
                    </span>
                    <span class="q-tag">${esc(CAT_LABELS[it.category] || it.category)}</span>
                  </label>
                `,
                    )
                    .join('')
                : `<div class="q-subtle" style="padding:16px;text-align:center;">当前所有上架能力均为「默认公开」，可在「能力目录 → 授权与展陈」或「按能力批量选人」中设为指定人员后再赋权</div>`
            }
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="bg-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="bg-submit" ${restrictedItems.length === 0 ? 'disabled' : ''}>应用权限变更</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#bg-cancel').onclick = closeModal;
        el.querySelector('#batch-grant-form').onsubmit = async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const grantMode = String(fd.get('grant_mode') || 'add');
          const picked = Array.from(el.querySelectorAll('input[name="grant_item"]:checked')).map((c) => c.value);
          if (grantMode !== 'replace' && picked.length === 0) {
            toast('请至少选择 1 项能力条目', 'warn');
            return;
          }
          const subBtn = el.querySelector('#bg-submit');
          if (subBtn) subBtn.disabled = true;
          const r = await api('/admin/users/permissions/batch', {
            method: 'POST',
            body: { usernames: targetUsernames, grant_mode: grantMode, granted_items: picked },
          });
          if (subBtn) subBtn.disabled = false;
          if (!r.ok) {
            toast(r.error || '批量权限变更失败', 'danger');
            return;
          }
          closeModal();
          selectedUserSet.clear();
          toast(`已为 ${targetUsernames.length} 名成员批量更新能力授权`);
          void renderUsers(view, toolsEl, opts);
        };
      },
    });
  };

  const paintByCapabilityView = () => {
    const capCandidates = assignableItems.filter((it) => it.item !== 'preset-standard');
    if (!selectedCapItem || !capCandidates.some((it) => it.item === selectedCapItem)) {
      selectedCapItem = capCandidates[0]?.item || '';
    }
    const curItem = capCandidates.find((it) => it.item === selectedCapItem) || null;
    let draftVisMode = curItem?.visibility_mode || 'assigned';
    const grantedUserSet = new Set(
      users
        .filter((u) => Array.isArray(u.granted_items) && u.granted_items.includes(selectedCapItem))
        .map((u) => u.username),
    );

    const slot = view.querySelector('#users-bycap-slot');
    if (!slot) return;
    if (!capCandidates.length) {
      slot.innerHTML = '<div class="ops-card">暂无可供按人授权的能力条目。</div>';
      return;
    }

    slot.innerHTML = `
      <div style="display:grid;grid-template-columns:300px minmax(0,1fr);gap:16px;align-items:start;">
        <section class="ops-card" style="padding:14px;display:flex;flex-direction:column;gap:8px;max-height:640px;overflow-y:auto;">
          <div style="font-size:13.5px;font-weight:600;color:var(--q-text-1);">选择目标能力 (${capCandidates.length})</div>
          ${capCandidates
            .map(
              (it) => `
              <button
                type="button"
                class="ops-nav__item"
                style="justify-content:space-between;text-align:left;"
                aria-current="${it.item === selectedCapItem ? 'page' : 'false'}"
                data-pick-cap="${esc(it.item)}"
              >
                <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(it.title)}</span>
                <span class="q-tag">${esc(CAT_LABELS[it.category] || it.category)}</span>
              </button>
            `,
            )
            .join('')}
        </section>

        <section class="ops-card" style="padding:18px 20px;display:flex;flex-direction:column;gap:14px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <h3 style="margin:0;font-size:16px;font-weight:600;">${esc(curItem?.title || '')}</h3>
                <code style="font-size:12px;color:var(--q-text-3);">${esc(selectedCapItem)}</code>
              </div>
              <div class="q-subtle" style="font-size:12px;">切换「指定人员」并勾选成员，保存后立即对相关业务应用及伴生数字员工同步生效。</div>
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <select class="q-input q-input--sm" id="bycap-vmode-sel" style="width:152px;">
                <option value="assigned" ${draftVisMode === 'assigned' ? 'selected' : ''}>指定人员可见</option>
                <option value="public" ${draftVisMode === 'public' ? 'selected' : ''}>全员默认公开</option>
              </select>
              <button type="button" class="q-btn q-btn--primary q-btn--sm" id="bycap-save-btn">保存该能力授权名单</button>
            </div>
          </div>

          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <select class="q-input q-input--sm" id="bycap-unit-sel" style="width:160px;">
              <option value="">全部单位</option>
              ${units.map((un) => `<option value="${esc(un)}" ${capUnitFilter === un ? 'selected' : ''}>${esc(un)}</option>`).join('')}
            </select>
            <select class="q-input q-input--sm" id="bycap-dept-sel" style="width:160px;">
              <option value="">全部部门</option>
              ${depts.map((dp) => `<option value="${esc(dp)}" ${capDeptFilter === dp ? 'selected' : ''}>${esc(dp)}</option>`).join('')}
            </select>
            <input type="search" class="q-input q-input--sm" id="bycap-user-search" value="${esc(capUserSearch)}" placeholder="按姓名、账号或工号搜索成员…" style="flex:1;min-width:180px;" />
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="bycap-sel-filtered">全选筛选</button>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="bycap-clr-all">清空</button>
            <span class="q-subtle" id="bycap-cnt" style="font-weight:600;color:var(--q-brand-text);">已选 ${grantedUserSet.size} 人</span>
          </div>

          <div class="q-table-wrap" style="max-height:420px;overflow:auto;">
            <table class="q-table q-table--compact" data-testid="ops-bycap-users-table">
              <thead>
                <tr>
                  <th style="width:42px;">授权</th>
                  <th>姓名与账号</th>
                  <th>单位 / 部门 / 岗位</th>
                  <th style="width:96px;">登录准入</th>
                </tr>
              </thead>
              <tbody id="bycap-tbody"></tbody>
            </table>
          </div>
        </section>
      </div>
    `;

    slot.querySelectorAll('[data-pick-cap]').forEach((b) => {
      b.onclick = () => {
        selectedCapItem = b.getAttribute('data-pick-cap') || '';
        paintByCapabilityView();
      };
    });

    const getCapFilteredUsers = () => {
      const k = capUserSearch.trim().toLowerCase();
      return users.filter((u) => {
        const uUnit = String(u.unit_name || u.company_name || '').trim();
        const uDept = String(u.dept_name || u.dept || '').trim();
        if (capUnitFilter && uUnit !== capUnitFilter) return false;
        if (capDeptFilter && uDept !== capDeptFilter) return false;
        if (!k) return true;
        return `${u.real_name || ''} ${u.username || ''} ${u.employ_no || ''} ${uUnit} ${uDept}`.toLowerCase().includes(k);
      });
    };

    const paintCapRows = () => {
      const tbody = slot.querySelector('#bycap-tbody');
      const cntEl = slot.querySelector('#bycap-cnt');
      if (cntEl) cntEl.textContent = `已选 ${grantedUserSet.size} 人`;
      if (!tbody) return;
      const rows = getCapFilteredUsers();
      tbody.innerHTML = rows.length
        ? rows
            .map(
              (u) => `
              <tr class="q-row">
                <td><input type="checkbox" data-bycap-u="${esc(u.username)}" ${grantedUserSet.has(u.username) ? 'checked' : ''} /></td>
                <td class="q-nowrap"><strong>${esc(u.real_name || u.username)}</strong> <code class="q-subtle">${esc(u.username)}</code></td>
                <td class="q-muted">${esc(formatUserDept(u, '—'))}${formatUserPost(u) ? ` · ${esc(formatUserPost(u))}` : ''}</td>
                <td class="q-nowrap">${isUserAuthorized(u) ? '<span class="q-tag" data-tone="brand">已准入</span>' : '<span class="q-tag">未准入</span>'}</td>
              </tr>
            `,
            )
            .join('')
        : '<tr><td colspan="4" class="q-subtle" style="text-align:center;padding:20px;">无匹配成员</td></tr>';

      tbody.querySelectorAll('[data-bycap-u]').forEach((cb) => {
        cb.onchange = () => {
          const uname = cb.getAttribute('data-bycap-u');
          if (cb.checked) grantedUserSet.add(uname);
          else grantedUserSet.delete(uname);
          if (cntEl) cntEl.textContent = `已选 ${grantedUserSet.size} 人`;
        };
      });
    };

    paintCapRows();
    bindLiveSearchInput(slot.querySelector('#bycap-user-search'), (kw) => {
      capUserSearch = kw;
      paintCapRows();
    });
    slot.querySelector('#bycap-unit-sel')?.addEventListener('change', (e) => {
      capUnitFilter = e.target.value;
      paintCapRows();
    });
    slot.querySelector('#bycap-dept-sel')?.addEventListener('change', (e) => {
      capDeptFilter = e.target.value;
      paintCapRows();
    });
    slot.querySelector('#bycap-vmode-sel')?.addEventListener('change', (e) => {
      draftVisMode = e.target.value;
    });
    slot.querySelector('#bycap-sel-filtered')?.addEventListener('click', () => {
      for (const u of getCapFilteredUsers()) grantedUserSet.add(u.username);
      paintCapRows();
    });
    slot.querySelector('#bycap-clr-all')?.addEventListener('click', () => {
      grantedUserSet.clear();
      paintCapRows();
    });
    slot.querySelector('#bycap-save-btn')?.addEventListener('click', async (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      const r = await api(`/admin/catalog/${encodeCatalogItemPath(selectedCapItem)}/grants`, {
        method: 'PUT',
        body: { usernames: Array.from(grantedUserSet), visibility_mode: draftVisMode },
      });
      btn.disabled = false;
      if (!r.ok) {
        toast(r.error || '保存能力授权名单失败', 'danger');
        return;
      }
      toast(`已保存「${curItem?.title || selectedCapItem}」的授权名单（${grantedUserSet.size} 人）`);
      void renderUsers(view, toolsEl, opts);
    });
  };

  const paint = () => {
    const curAuthCount = users.filter((u) => isUserAuthorized(u)).length;
    const curNewUserPolicy = policy.default_new_user_policy || 'allow_public';
    const curMode = policy.mode || 'scoped';

    view.innerHTML = `
      ${
        !permRes.ok
          ? `<div class="q-notice" data-tone="danger">加载用户与权限列表失败：${esc(permRes.error || '请点击右上角「刷新」重试')}</div>`
          : ''
      }
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'list'}" data-utab="list">
          <span>成员与能力授权</span>
          <span class="q-count">${curAuthCount}/${users.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'by_capability'}" data-utab="by_capability">
          <span>按能力批量选人</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'quotas'}" data-utab="quotas">
          <span>实例运行配额</span>
        </button>
      </div>

      ${
        subTab === 'list'
          ? `
        <section class="ops-card ops-card--subtle" style="padding:14px 18px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <span style="font-weight:600;font-size:13.5px;color:var(--q-text-1);">平台准入策略${helpTip('控制首次实名登录后是否自动允许使用平台默认公开能力；管理员可随时按人开通或撤回准入。')}</span>
            <select class="q-input q-input--sm" id="global-access-mode-sel" style="min-width:176px;width:auto;">
              <option value="scoped" ${curMode === 'scoped' ? 'selected' : ''}>按人员准入策略控制</option>
              <option value="all" ${curMode === 'all' ? 'selected' : ''}>全员无条件放行</option>
            </select>
            <select class="q-input q-input--sm" id="global-new-user-pol-sel" style="min-width:236px;width:auto;" ${curMode === 'all' ? 'disabled' : ''}>
              <option value="allow_public" ${curNewUserPolicy === 'allow_public' ? 'selected' : ''}>新实名登录默认开放默认公开能力</option>
              <option value="deny_until_granted" ${curNewUserPolicy === 'deny_until_granted' ? 'selected' : ''}>新登录默认拦截直至手动开通</option>
            </select>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-save-global-pol">应用默认策略</button>
          </div>
          <span class="q-subtle">已授权可登录 ${curAuthCount} 人 / 共 ${users.length} 人</span>
        </section>

        <div class="ops-pill-bar" id="users-pills-slot" role="group" aria-label="成员状态快筛"></div>

        <div class="ops-toolbar">
          <div class="ops-filters" style="flex:1 1 auto;">
            <select class="q-input q-input--sm" id="users-unit-filter" style="width:170px;">
              <option value="">全部单位 (${units.length})</option>
              ${units.map((un) => `<option value="${esc(un)}" ${unitFilter === un ? 'selected' : ''}>${esc(un)}</option>`).join('')}
            </select>
            <select class="q-input q-input--sm" id="users-dept-filter" style="width:170px;">
              <option value="">全部部门 (${depts.length})</option>
              ${depts.map((dp) => `<option value="${esc(dp)}" ${deptFilter === dp ? 'selected' : ''}>${esc(dp)}</option>`).join('')}
            </select>
            <input type="search" class="q-input q-input--sm" id="users-search-inp" value="${esc(searchKw)}" placeholder="搜索姓名、账号、工号、单位、部门、岗位或已开通能力（支持空格多词）…" style="flex:1 1 280px;max-width:460px;" />
          </div>
          <span class="q-subtle" id="users-range-indicator" data-testid="ops-users-range-indicator"></span>
        </div>

        <div id="users-batch-slot" style="display:contents;"></div>

        <div class="q-table-wrap">
          <table class="q-table" data-testid="ops-users-permissions-table">
            <thead>
              <tr>
                <th class="q-col-check"><input type="checkbox" id="users-select-all" aria-label="全选本页列表" /></th>
                <th style="width:180px;">姓名与账号</th>
                <th>所属单位 / 部门 / 岗位</th>
                <th style="width:116px;">登录准入</th>
                <th style="min-width:190px;">已授能力明细</th>
                <th style="width:168px;">工作台状态</th>
                <th class="q-col-actions">操作</th>
              </tr>
            </thead>
            <tbody id="users-table-tbody"></tbody>
          </table>
        </div>

        <div class="ops-pagination" id="users-pagination-slot" data-testid="ops-users-pagination"></div>
      `
          : subTab === 'by_capability'
            ? '<div id="users-bycap-slot" style="display:contents;"></div>'
            : `
        <form id="quotas-form" class="ops-card" style="max-width:880px;">
          <div class="q-section-title">工作台基础资源与超时配额${helpTip('单实例 CPU/内存/进程数与浏览器回收时长修改后对新启动或重启的工作台生效；并发上限立即生效。')}</div>
          <div class="ops-form-grid">
            <div class="q-field">
              <label class="q-field__label">单工作台 CPU 上限（核）</label>
              <input class="q-input" type="number" step="0.5" min="0.5" max="32" name="instance_cpu_limit" value="${esc(quotas.instance_cpu_limit ?? 2)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">单工作台内存上限（默认 ${esc(memDefault)}）</label>
              <input class="q-input" name="instance_mem_limit" value="${esc(quotas.instance_mem_limit || memDefault)}" placeholder="例如 ${esc(memDefault)} 或 3072m" required />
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
              <label class="q-field__label">工作台闲置自动回收（分钟）${helpTip('关闭下方「弹性容器冻结池」时，由 idle-culler 按此时长直接停机回收；开启冻结池时由冻结与硬回收策略接管。')}</label>
              <input class="q-input" type="number" min="1" max="1440" name="idle_timeout_minutes" value="${esc(quotas.idle_timeout_minutes ?? 1440)}" required />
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

          <div class="q-section-title" style="margin-top:20px;padding-top:16px;border-top:1px solid var(--q-line);">弹性容器冻结池（秒醒与内存回收）${helpTip('保存后 15 秒内自动热生效，无需重启网关。员工闲置超过阈值自动冻结释放 CPU，再次访问 1 秒原态唤醒；0-Swap 宿主机达到硬回收时长或低于内存水位时自动停机释放内存，关闭开关将立刻解冻全部已冻结实例。')}</div>
          <div style="margin-bottom:12px;">
            <label style="display:inline-flex;align-items:center;gap:8px;font-size:13px;font-weight:500;cursor:pointer;">
              <input type="checkbox" name="pause_enabled" id="quota-pause-enabled" ${quotas.pause_enabled !== false ? 'checked' : ''} style="width:15px;height:15px;accent-color:var(--q-brand);" />
              <span>启用弹性容器冻结池（闲置冻结 · 访问 1 秒原态唤醒）</span>
            </label>
          </div>
          <div class="ops-form-grid">
            <div class="q-field">
              <label class="q-field__label">闲置冻结阈值（分钟，1 ~ 720）${helpTip('员工无操作满此时长后冻结容器释放 CPU（默认 30 分钟）；已标「常驻保活」与定时任务期内的工作台自动避让。')}</label>
              <input class="q-input" type="number" min="1" max="720" name="pause_idle_minutes" value="${esc(quotas.pause_idle_minutes ?? 30)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">冻结超时硬回收（分钟，0 为不硬回收）${helpTip('0-Swap 宿主机推荐 240 分钟（4 小时）：冻结超过此时长自动优雅停机释放匿名内存，全部个人文件与历史会话完整保留。')}</label>
              <input class="q-input" type="number" min="0" max="1440" name="pause_hard_stop_minutes" value="${esc(quotas.pause_hard_stop_minutes ?? 240)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">Worker 内存安全保留水位（%，5 ~ 85）${helpTip('任一计算节点可用内存低于此比例时，按最久未用（LRU）自动回收冻结容器并暂停新预热，防止宿主机 OOM。')}</label>
              <input class="q-input" type="number" step="0.5" min="5" max="85" name="pause_min_free_mem_pct" value="${esc(quotas.pause_min_free_mem_pct ?? 20)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">最大冻结容器数（0 为按水位自动）${helpTip('同时允许保留在冻结池的非保活实例上限；填 0 表示不设固定个数上限，交由内存安全水位与超时硬回收自动控制。')}</label>
              <input class="q-input" type="number" min="0" max="500" name="pause_max_paused" value="${esc(quotas.pause_max_paused ?? 0)}" required />
            </div>
          </div>

          <div class="q-section-title" style="margin-top:20px;padding-top:16px;border-top:1px solid var(--q-line);">后台热实例预拉起池${helpTip('保存后自动热生效，无需重启网关。按常驻保活、近期活跃与管理员优先级静默预热工作台，自动遵守上方内存安全水位。')}</div>
          <div style="margin-bottom:12px;">
            <label style="display:inline-flex;align-items:center;gap:8px;font-size:13px;font-weight:500;cursor:pointer;">
              <input type="checkbox" name="prewarm_enabled" id="quota-prewarm-enabled" ${quotas.prewarm_enabled !== false ? 'checked' : ''} style="width:15px;height:15px;accent-color:var(--q-brand);" />
              <span>启用后台自动热实例预拉起</span>
            </label>
          </div>
          <div class="ops-form-grid">
            <div class="q-field">
              <label class="q-field__label">预热池总实例上限（1 ~ 200）</label>
              <input class="q-input" type="number" min="1" max="200" name="prewarm_max_instances" value="${esc(quotas.prewarm_max_instances ?? 12)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">单台 Worker 预热上限（0 为自动估算）${helpTip('多 Worker 集群下限制单台节点最多预热几个实例；填 0 时按节点内存与单工作台内存上限自动估算安全槽位。')}</label>
              <input class="q-input" type="number" min="0" max="50" name="prewarm_max_per_worker" value="${esc(quotas.prewarm_max_per_worker ?? 0)}" required />
            </div>
          </div>

          <div style="display:flex;justify-content:flex-end;padding-top:14px;">
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="quotas-submit-btn">保存全部容器策略</button>
          </div>
        </form>
      `
      }
    `;

    view.querySelectorAll('[data-utab]').forEach((b) => {
      b.onclick = () => {
        subTab = b.dataset.utab;
        syncSubTabHash(subTab === 'list' ? 'users' : `users/${subTab}`, { push: true });
        paint();
      };
    });

    if (subTab === 'quotas') {
      view.querySelector('#quotas-form')?.addEventListener('submit', async (ev) => {
        ev.preventDefault();
        const subBtn = view.querySelector('#quotas-submit-btn');
        if (subBtn) subBtn.disabled = true;
        const fd = new FormData(ev.target);
        const idleMin = Number(fd.get('idle_timeout_minutes'));
        const pauseEnabled = Boolean(view.querySelector('#quota-pause-enabled')?.checked);
        const prewarmEnabled = Boolean(view.querySelector('#quota-prewarm-enabled')?.checked);
        const payload = {
          instance_cpu_limit: Number(fd.get('instance_cpu_limit')),
          instance_mem_limit: String(fd.get('instance_mem_limit') || '').trim(),
          instance_pids_limit: Number(fd.get('instance_pids_limit')),
          max_concurrent_instances: Number(fd.get('max_concurrent_instances')),
          idle_timeout_minutes: idleMin,
          idle_timeout_seconds: idleMin * 60,
          browser_idle_minutes: Number(fd.get('browser_idle_minutes')),
          spawn_http_timeout: Number(fd.get('spawn_http_timeout')),
          pause_enabled: pauseEnabled,
          pause_idle_minutes: Number(fd.get('pause_idle_minutes')),
          pause_hard_stop_minutes: Number(fd.get('pause_hard_stop_minutes')),
          pause_min_free_mem_pct: Number(fd.get('pause_min_free_mem_pct')),
          pause_max_paused: Number(fd.get('pause_max_paused')),
          prewarm_enabled: prewarmEnabled,
          prewarm_max_instances: Number(fd.get('prewarm_max_instances')),
          prewarm_max_per_worker: Number(fd.get('prewarm_max_per_worker')),
        };
        const r = await api('/admin/runtime-quotas', { method: 'POST', body: payload });
        if (subBtn) subBtn.disabled = false;
        if (r.ok) {
          toast('容器资源、弹性冻结池与预热策略已保存并热生效');
          void renderUsers(view, toolsEl, opts);
        } else {
          toast(r.error || '保存配额失败', 'danger');
        }
      });
      return;
    }

    if (subTab === 'by_capability') {
      paintByCapabilityView();
      return;
    }

    view.querySelector('#global-access-mode-sel')?.addEventListener('change', (e) => {
      const polSel = view.querySelector('#global-new-user-pol-sel');
      if (polSel) polSel.disabled = e.target.value === 'all';
    });

    view.querySelector('#btn-save-global-pol')?.addEventListener('click', async (ev) => {
      const modeVal = view.querySelector('#global-access-mode-sel')?.value || 'scoped';
      const newPolVal = view.querySelector('#global-new-user-pol-sel')?.value || 'allow_public';
      const btn = ev.currentTarget;
      btn.disabled = true;
      const r = await api('/admin/users/permissions/batch', {
        method: 'POST',
        body: { mode: modeVal, default_new_user_policy: newPolVal },
      });
      btn.disabled = false;
      if (!r.ok) {
        toast(r.error || '更新全局准入策略失败', 'danger');
        return;
      }
      toast('全局平台准入策略已生效');
      void renderUsers(view, toolsEl, opts);
    });

    const runBatchAllow = async (allowFlag) => {
      const targets = Array.from(selectedUserSet);
      if (!targets.length) return;
      if (!allowFlag) {
        const ok = await confirmModal({
          title: `批量撤回 ${targets.length} 名用户的平台登录准入？`,
          body: '撤回后所选成员的在线会话与工作台容器将立即下线，且缓存 0ms 同步驱逐。',
          confirmText: '确认批量撤回',
          tone: 'danger',
        });
        if (!ok) return;
      }
      const r = await api('/admin/users/permissions/batch', {
        method: 'POST',
        body: { usernames: targets, allowed: allowFlag },
      });
      if (!r.ok) {
        toast(r.error || '批量变更登录准入失败', 'danger');
        return;
      }
      toast(allowFlag ? `已为 ${targets.length} 人批量开通登录准入` : `已批量撤回 ${targets.length} 人的登录准入`);
      selectedUserSet.clear();
      void renderUsers(view, toolsEl, opts);
    };

    const paintListResults = () => {
      const baseFiltered = getBaseFilteredUsers();
      const pillCounts = {
        all: baseFiltered.length,
        authorized: 0,
        unauthorized: 0,
        running: 0,
        admin: 0,
        granted: 0,
        non_isc: 0,
      };
      for (const u of baseFiltered) {
        if (isUserAuthorized(u)) pillCounts.authorized += 1;
        else pillCounts.unauthorized += 1;
        if (u.running) pillCounts.running += 1;
        if (isUserAdmin(u)) pillCounts.admin += 1;
        if (hasGrantedCap(u)) pillCounts.granted += 1;
        if (isNonIscUser(u)) pillCounts.non_isc += 1;
      }

      const filtered = statusFilter === 'all' ? baseFiltered : baseFiltered.filter((u) => matchStatusFilter(u, statusFilter));
      const totalFiltered = filtered.length;
      const totalPages = Math.max(1, Math.ceil(totalFiltered / pageSize));
      if (currentPage > totalPages) currentPage = totalPages;
      if (currentPage < 1) currentPage = 1;
      const startIdx = (currentPage - 1) * pageSize;
      const endIdx = Math.min(startIdx + pageSize, totalFiltered);
      const pageUsers = filtered.slice(startIdx, endIdx);

      const allPageSelected = pageUsers.length > 0 && pageUsers.every((u) => selectedUserSet.has(u.username));
      const allFilteredSelected =
        totalFiltered > 0 && selectedUserSet.size >= totalFiltered && filtered.every((u) => selectedUserSet.has(u.username));
      const quickPills = [
        { key: 'all', label: '全部', count: pillCounts.all },
        { key: 'authorized', label: '已准入', count: pillCounts.authorized },
        { key: 'unauthorized', label: '未准入', count: pillCounts.unauthorized },
        { key: 'running', label: '实例运行中', count: pillCounts.running },
        { key: 'admin', label: '平台管理员', count: pillCounts.admin },
        { key: 'granted', label: '有专项权限', count: pillCounts.granted },
        { key: 'non_isc', label: '非 ISC 本地账号', count: pillCounts.non_isc },
      ];

      const pillsSlot = view.querySelector('#users-pills-slot');
      if (pillsSlot) {
        pillsSlot.innerHTML = quickPills
          .map(
            (p) => `
            <button type="button" class="ops-filter-pill" aria-pressed="${statusFilter === p.key}" data-ufilter="${p.key}">
              <span>${esc(p.label)}</span>
              <span class="ops-filter-pill__count">${p.count}</span>
            </button>
          `,
          )
          .join('');
        pillsSlot.querySelectorAll('[data-ufilter]').forEach((b) => {
          b.onclick = () => {
            statusFilter = b.dataset.ufilter;
            currentPage = 1;
            paintListResults();
          };
        });
      }

      const rangeEl = view.querySelector('#users-range-indicator');
      if (rangeEl) rangeEl.textContent = `第 ${totalFiltered > 0 ? startIdx + 1 : 0}–${endIdx} 条 / 共 ${totalFiltered} 人`;

      const batchSlot = view.querySelector('#users-batch-slot');
      if (batchSlot) {
        batchSlot.innerHTML =
          selectedUserSet.size > 0
            ? `
          <div class="ops-card ops-card--subtle" style="padding:10px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <span style="font-weight:600;font-size:13px;">已勾选 ${selectedUserSet.size} 名用户${allFilteredSelected && totalFiltered > pageUsers.length ? `（已涵盖当前筛选全部 ${totalFiltered} 人）` : ''}</span>
              ${
                totalFiltered > pageUsers.length && !allFilteredSelected
                  ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-select-all-filtered">全选当前筛选结果共 ${totalFiltered} 人</button>`
                  : ''
              }
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-batch-allow-on">批量开通登录准入</button>
              <button type="button" class="q-btn q-btn--danger q-btn--sm" id="btn-batch-allow-off">批量撤回登录准入</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-batch-grant-items">批量配置专项权限…</button>
              <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-batch-clear">清空选择</button>
            </div>
          </div>
        `
            : '';
        batchSlot.querySelector('#btn-select-all-filtered')?.addEventListener('click', () => {
          for (const u of filtered) selectedUserSet.add(u.username);
          paintListResults();
        });
        batchSlot.querySelector('#btn-batch-clear')?.addEventListener('click', () => {
          selectedUserSet.clear();
          paintListResults();
        });
        batchSlot.querySelector('#btn-batch-allow-on')?.addEventListener('click', () => void runBatchAllow(true));
        batchSlot.querySelector('#btn-batch-allow-off')?.addEventListener('click', () => void runBatchAllow(false));
        batchSlot.querySelector('#btn-batch-grant-items')?.addEventListener('click', () => {
          openBatchGrantModal(Array.from(selectedUserSet));
        });
      }

      const selectAllCb = view.querySelector('#users-select-all');
      if (selectAllCb) {
        selectAllCb.checked = allPageSelected;
        selectAllCb.onchange = (e) => {
          if (e.target.checked) {
            for (const u of pageUsers) selectedUserSet.add(u.username);
          } else {
            for (const u of pageUsers) selectedUserSet.delete(u.username);
          }
          paintListResults();
        };
      }

      const tbody = view.querySelector('#users-table-tbody');
      if (tbody) {
        tbody.innerHTML = pageUsers.length
          ? pageUsers
              .map((u) => {
                const isAdm = isUserAdmin(u);
                const isSelf = currentUser.username && u.username === currentUser.username;
                const pfAllowed = isAdm || Boolean(u.allowed);
                const keepAlive = Boolean(u.keep_alive);
                const inst = instMap.get(u.username) || {};
                const isPaused = Boolean(inst.paused);
                const resHint =
                  (u.running || isPaused) && inst.mem_mb != null
                    ? `${inst.mem_mb} MB${isPaused ? ' · CPU 0%' : inst.cpu_pct != null ? ` · CPU ${inst.cpu_pct}%` : ''}`
                    : '';
                const grants = getUserAssignedGrants(u);
                const capBadges = grants.slice(0, 2).map((cid) => {
                  const title = assignedCapMeta.get(cid)?.title || cid;
                  return `<span class="q-tag" data-tone="brand">${esc(title)}</span>`;
                });
                const moreCount = grants.length > 2 ? grants.length - 2 : 0;

                let statusTone = 'idle';
                let statusText = '休眠待唤醒';
                if (!u.enabled) {
                  statusTone = 'danger';
                  statusText = '账号已停用';
                } else if (!pfAllowed) {
                  statusTone = 'idle';
                  statusText = '未开通准入';
                } else if (isPaused) {
                  statusTone = 'warn';
                  statusText = '已冻结（秒醒）';
                } else if (u.running) {
                  statusTone = 'ok';
                  statusText = '运行中';
                }

                return `
                  <tr class="q-row">
                    <td class="q-col-check"><input type="checkbox" data-sel-user="${esc(u.username)}" ${selectedUserSet.has(u.username) ? 'checked' : ''} /></td>
                    <td class="q-nowrap">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <span style="font-weight:600;">${esc(u.real_name || u.username)}</span>
                        ${isAdm ? '<span class="q-tag">管理员</span>' : ''}
                        <span class="q-tag" data-tone="${isNonIscUser(u) ? '' : 'brand'}">${isNonIscUser(u) ? '本地' : 'ISC'}</span>
                        ${u.manual_override ? '<span class="q-tag">已覆写</span>' : ''}
                      </div>
                      <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(u.username)}${u.employ_no ? ` · ${esc(u.employ_no)}` : ''}</div>
                    </td>
                    <td>
                      <div class="q-muted">${esc(formatUserDept(u, '—'))}</div>
                      ${formatUserPost(u) ? `<div class="q-subtle">${esc(formatUserPost(u))}</div>` : ''}
                    </td>
                    <td class="q-nowrap">
                      <label style="display:inline-flex;align-items:center;gap:6px;cursor:${isAdm ? 'default' : 'pointer'};">
                        <input type="checkbox" data-quick-allow="${esc(u.username)}" ${pfAllowed ? 'checked' : ''} ${isAdm ? 'disabled' : ''} />
                        <span>${pfAllowed ? '允许登录' : '已拦截'}</span>
                      </label>
                    </td>
                    <td>
                      <div style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;">
                        <span class="q-tag">默认公开</span>
                        ${capBadges.join('')}
                        ${moreCount > 0 ? `<span class="q-tag">+${moreCount}</span>` : ''}
                      </div>
                    </td>
                    <td class="q-nowrap">
                      <div style="display:flex;align-items:center;gap:6px;">
                        <span class="q-status" data-tone="${statusTone}">
                          <i class="q-status__dot"></i>
                          <span>${statusText}</span>
                        </span>
                        ${keepAlive ? '<span class="q-tag">保活</span>' : ''}
                      </div>
                      ${resHint ? `<div class="q-subtle" style="margin-top:2px;">${esc(resHint)}</div>` : u.last_activity ? `<div class="q-subtle" style="margin-top:2px;">${esc(fmtTime(u.last_activity))}</div>` : ''}
                    </td>
                    <td class="q-col-actions">
                      <div class="q-actions">
                        <button type="button" class="q-btn q-btn--primary q-btn--sm" data-open-perm-drawer="${esc(u.username)}">档案与授权</button>
                        <button
                          type="button"
                          class="q-btn q-btn--secondary q-btn--sm"
                          data-toggle-keep-alive="${esc(u.username)}"
                          data-keep-alive="${keepAlive ? '1' : '0'}"
                          ${!keepAlive && (!u.enabled || !pfAllowed) ? 'disabled' : ''}
                        >${keepAlive ? '取消保活' : '常驻保活'}</button>
                        ${
                          isPaused
                            ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-start-inst="${esc(u.username)}">解冻</button>
                               <button type="button" class="q-btn q-btn--danger q-btn--sm" data-stop-inst="${esc(u.username)}">停止</button>`
                            : u.running
                              ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-restart-inst="${esc(u.username)}">重启</button>
                                 <button type="button" class="q-btn q-btn--danger q-btn--sm" data-stop-inst="${esc(u.username)}">停止</button>`
                              : u.enabled && pfAllowed
                                ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-start-inst="${esc(u.username)}">唤醒</button>`
                                : ''
                        }
                        ${
                          !isAdm && !isSelf
                            ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-user="${esc(u.username)}" data-del-name="${esc(u.real_name || u.username)}">删除</button>`
                            : ''
                        }
                      </div>
                    </td>
                  </tr>
                `;
              })
              .join('')
          : `<tr><td colspan="7" class="q-subtle" style="padding:28px;text-align:center;">当前筛选条件下无匹配用户</td></tr>`;

        tbody.querySelectorAll('[data-sel-user]').forEach((cb) => {
          cb.onchange = () => {
            const uname = cb.getAttribute('data-sel-user');
            if (cb.checked) selectedUserSet.add(uname);
            else selectedUserSet.delete(uname);
            paintListResults();
          };
        });

        tbody.querySelectorAll('[data-quick-allow]').forEach((cb) => {
          cb.onchange = async () => {
            const uname = cb.getAttribute('data-quick-allow');
            const want = cb.checked;
            cb.disabled = true;
            const r = await api('/admin/users/permissions/batch', {
              method: 'POST',
              body: { usernames: [uname], allowed: want },
            });
            cb.disabled = false;
            if (!r.ok) {
              cb.checked = !want;
              toast(r.error || '变更登录准入失败', 'danger');
              return;
            }
            toast(want ? `已开通 ${uname} 登录准入` : `已撤回 ${uname} 登录准入并回收会话`);
            void renderUsers(view, toolsEl, opts);
          };
        });

        tbody.querySelectorAll('[data-open-perm-drawer]').forEach((btn) => {
          btn.onclick = () => {
            const found = users.find((x) => x.username === btn.getAttribute('data-open-perm-drawer'));
            if (found) openUserProfileAndPermDrawer(found);
          };
        });

        tbody.querySelectorAll('[data-toggle-keep-alive]').forEach((btn) => {
          btn.onclick = async () => {
            const uname = btn.getAttribute('data-toggle-keep-alive');
            const curOn = btn.getAttribute('data-keep-alive') === '1';
            btn.disabled = true;
            const r = await api(`/admin/instances/${encodeURIComponent(uname)}/keep-alive`, {
              method: 'PUT',
              body: { keep_alive: !curOn },
            });
            btn.disabled = false;
            if (r.ok) {
              toast(!curOn ? `已为 ${uname} 开启实例常驻保活` : `已关闭 ${uname} 实例常驻保活`);
              void renderUsers(view, toolsEl, opts);
            } else {
              toast(r.error || '更新常驻保活失败', 'danger');
            }
          };
        });

        tbody.querySelectorAll('[data-start-inst]').forEach((btn) => {
          btn.onclick = async () => {
            const uname = btn.getAttribute('data-start-inst');
            btn.disabled = true;
            const r = await api(`/admin/instances/${encodeURIComponent(uname)}/start`, { method: 'POST', body: {} });
            btn.disabled = false;
            if (r.ok) {
              toast(`已向 ${uname} 发送工作台唤醒指令`);
              void renderUsers(view, toolsEl, opts);
            } else {
              toast(r.error || '唤醒实例失败', 'danger');
            }
          };
        });

        tbody.querySelectorAll('[data-restart-inst]').forEach((btn) => {
          btn.onclick = async () => {
            const uname = btn.getAttribute('data-restart-inst');
            const ok = await confirmModal({
              title: `重启「${uname}」的工作台实例？`,
              body: '将先停止当前运行中的容器并立即重新拉起最新环境；已保存的对话与资料库文档不受影响。',
              confirmText: '确认重启',
              tone: 'danger',
            });
            if (!ok) return;
            btn.disabled = true;
            const r = await api(`/admin/instances/${encodeURIComponent(uname)}/restart`, { method: 'POST', body: {} });
            btn.disabled = false;
            if (r.ok) {
              toast(`已向 ${uname} 下发工作台重启指令`);
              void renderUsers(view, toolsEl, opts);
            } else {
              toast(r.error || '重启实例失败', 'danger');
            }
          };
        });

        tbody.querySelectorAll('[data-stop-inst]').forEach((btn) => {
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
            const r = await api(`/admin/instances/${encodeURIComponent(uname)}/stop`, { method: 'POST', body: {} });
            btn.disabled = false;
            if (r.ok) {
              toast(`已停止 ${uname} 的工作台实例`);
              void renderUsers(view, toolsEl, opts);
            } else {
              toast(r.error || '停止实例失败', 'danger');
            }
          };
        });

        tbody.querySelectorAll('[data-del-user]').forEach((btn) => {
          btn.onclick = async () => {
            const uname = btn.getAttribute('data-del-user');
            const dname = btn.getAttribute('data-del-name') || uname;
            const ok = await confirmModal({
              title: `确认删除成员「${dname} (${uname})」？`,
              body: '将移除该账号在平台库内的准入、授权与组织记录，并同步停机下线其 Hub 会话（管理员账号受保护禁止删除）。',
              confirmText: '确认删除',
              tone: 'danger',
            });
            if (!ok) return;
            const r = await api(`/admin/users/${encodeURIComponent(uname)}`, { method: 'DELETE' });
            if (!r.ok) {
              toast(r.error || '删除成员失败', 'danger');
              return;
            }
            toast(`已删除成员「${dname}」`);
            void renderUsers(view, toolsEl, opts);
          };
        });
      }

      const pagSlot = view.querySelector('#users-pagination-slot');
      if (pagSlot) {
        pagSlot.innerHTML = `
          <span class="q-subtle">第 ${totalFiltered > 0 ? startIdx + 1 : 0}–${endIdx} 条 / 共 ${totalFiltered} 人</span>
          <div class="ops-pagination__controls">
            <select class="q-input q-input--sm" id="users-page-size" style="width:126px;" aria-label="每页显示条数">
              <option value="50" ${pageSize === 50 ? 'selected' : ''}>每页 50 条</option>
              <option value="100" ${pageSize === 100 ? 'selected' : ''}>每页 100 条</option>
              <option value="200" ${pageSize === 200 ? 'selected' : ''}>每页 200 条</option>
            </select>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="users-page-prev" ${currentPage <= 1 ? 'disabled' : ''}>上一页</button>
            <span class="q-subtle" style="min-width:84px;text-align:center;">第 ${currentPage} / ${totalPages} 页</span>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="users-page-next" ${currentPage >= totalPages ? 'disabled' : ''}>下一页</button>
          </div>
        `;
        pagSlot.querySelector('#users-page-size')?.addEventListener('change', (e) => {
          const nextSize = Number.parseInt(e.target.value, 10);
          pageSize = [50, 100, 200].includes(nextSize) ? nextSize : 50;
          currentPage = 1;
          paintListResults();
        });
        pagSlot.querySelector('#users-page-prev')?.addEventListener('click', () => {
          if (currentPage > 1) {
            currentPage -= 1;
            paintListResults();
          }
        });
        pagSlot.querySelector('#users-page-next')?.addEventListener('click', () => {
          if (currentPage < totalPages) {
            currentPage += 1;
            paintListResults();
          }
        });
      }
    };

    view.querySelector('#users-unit-filter')?.addEventListener('change', (e) => {
      unitFilter = e.target.value;
      currentPage = 1;
      paintListResults();
    });
    view.querySelector('#users-dept-filter')?.addEventListener('change', (e) => {
      deptFilter = e.target.value;
      currentPage = 1;
      paintListResults();
    });
    const searchInp = view.querySelector('#users-search-inp');
    if (searchInp) {
      bindLiveSearchInput(
        searchInp,
        (val) => {
          searchKw = val;
          currentPage = 1;
          paintListResults();
        },
        { debounceMs: 80 },
      );
    }

    paintListResults();
  };

  paint();
}
