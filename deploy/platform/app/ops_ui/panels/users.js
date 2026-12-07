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
  openDrawer,
  openModal,
  renderChineseFilePickerHtml,
  syncSubTabHash,
  toast,
} from '../core.js';

let subTab = 'list'; // 'list' | 'quotas'
let searchKw = '';
let statusFilter = 'all'; // 'all' | 'authorized' | 'unauthorized' | 'running' | 'admin' | 'granted'
let pageSize = 50;
let currentPage = 1;
const selectedUserSet = new Set();

const CAT_LABELS = {
  app: '业务应用',
  plugin: '工作台插件',
  preset: '数字员工',
  skill: '办公技能',
  mcp: '服务连接器',
};

export async function renderUsers(view, toolsEl, opts = {}) {
  if (opts.tab === 'quotas') subTab = 'quotas';
  else if (opts.tab) subTab = 'list';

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
          subBtn.textContent = '开始导入赋权';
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

        dryBtn.onclick = () => {
          void runExcelImport(true);
        };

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

  const openManualUserModal = (existing = null) => {
    const mode = String(idpInfo?.mode || 'isc');
    const canSetPassword = mode === 'mock_isc' || mode === 'local';
    const isExistingAdmin = Array.isArray(existing?.roles) && existing.roles.includes('platform-admin');
    const defaultAllowed = existing ? Boolean(existing.allowed || isExistingAdmin) : true;
    const restrictedItems = assignableList.filter((it) => it.visibility_mode !== 'public');
    const preGrantedSet = new Set(
      Array.isArray(existing?.granted_items)
        ? existing.granted_items
        : Array.isArray(existing?.granted_item_ids)
          ? existing.granted_item_ids
          : [],
    );
    const modeHint =
      mode === 'isc'
        ? '当前认证源为国网 ISC 统一认证（平台不保存任何口令），成员使用既有域账号单点登录，此处仅登记账号、准入开关与专项权限。'
        : mode === 'mock_isc'
          ? '当前认证源为模拟 ISC 联调环境（平台不留存口令），设置口令后直通认证源并一步开通准入与专项权限。'
          : '当前认证源为平台本地账号认证，口令将加盐哈希保存在认证网关。';

    openModal({
      title: existing ? `编辑成员与权限 · ${existing.username}` : '新增或更新成员',
      size: 'm',
      html: `
        <form id="manual-user-form" style="display:flex;flex-direction:column;gap:12px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span class="q-subtle" style="font-size:12.5px;">认证源：<b>${esc(idpInfo.label || mode)}</b>${helpTip(modeHint)}</span>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">登录账号${helpTip('须与统一身份账号标识（iscAdCode）一致')}</label>
              <input class="q-input" name="login_name" value="${esc(existing?.username || '')}" ${existing ? 'readonly' : 'required'} placeholder="例如 zhangsan" />
            </div>
            <div class="q-field">
              <label class="q-field__label">姓名</label>
              <input class="q-input" name="real_name" value="${esc(existing?.real_name || '')}" required placeholder="例如 张三" />
            </div>
          </div>
          ${
            canSetPassword
              ? `
            <div class="q-field">
              <label class="q-field__label">登录口令</label>
              <input class="q-input" type="password" name="password" autocomplete="new-password" placeholder="${existing ? '留空保持原口令不变' : '留空默认设为统一测试口令'}" />
            </div>
          `
              : ''
          }
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">所属单位（可选或直输文本）</label>
              <input class="q-input" name="company_name" list="ops-manual-units-list" value="${esc(existing?.unit_name || existing?.company_name || '')}" placeholder="例如 重庆公司" />
              <datalist id="ops-manual-units-list">
                ${unitsList.map((un) => `<option value="${esc(un)}"></option>`).join('')}
              </datalist>
            </div>
            <div class="q-field">
              <label class="q-field__label">所属部门（可选或直输文本）</label>
              <input class="q-input" name="dept_name" list="ops-manual-depts-list" value="${esc(existing?.dept_name || existing?.dept || '')}" placeholder="例如 数字化部" />
              <datalist id="ops-manual-depts-list">
                ${deptsList.map((dp) => `<option value="${esc(dp)}"></option>`).join('')}
              </datalist>
            </div>
          </div>
          <div class="q-field">
            <label class="q-field__label">岗位名称（可选文本）</label>
            <input class="q-input" name="position_name" value="${esc(existing?.position || '')}" placeholder="例如 主任 / 专责" />
          </div>
          <label style="display:flex;align-items:center;gap:8px;cursor:${isExistingAdmin ? 'default' : 'pointer'};font-size:13px;padding:4px 0;">
            <input type="checkbox" name="allowed" ${defaultAllowed ? 'checked' : ''} ${isExistingAdmin ? 'disabled' : ''} />
            <span style="font-weight:500;color:var(--q-text-1);">同时开通平台登录准入</span>
            <span class="q-subtle">（勾选后保存即可直接登录工作台）</span>
          </label>
          <div class="q-field">
            <label class="q-field__label">直接勾选受限业务应用与能力（可选）</label>
            <div class="ops-org-list" style="max-height:168px;padding:6px 10px;">
              ${
                restrictedItems.length
                  ? restrictedItems
                      .map(
                        (it) => `
                    <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 2px;cursor:pointer;font-size:12.5px;">
                      <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                        <input type="checkbox" data-manual-grant="${esc(it.item)}" ${preGrantedSet.has(it.item) ? 'checked' : ''} />
                        <span style="font-weight:500;">${esc(it.title)}</span>
                      </span>
                      <span class="q-tag">${esc(CAT_LABELS[it.category] || it.category)}</span>
                    </label>
                  `,
                      )
                      .join('')
                  : `<div class="q-subtle" style="padding:10px;text-align:center;">当前全部上架能力均为「全员公开」，准入后默认可用</div>`
              }
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="manual-u-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="manual-u-submit">保存成员</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#manual-u-cancel').onclick = closeModal;
        el.querySelector('#manual-user-form').onsubmit = async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const submitBtn = el.querySelector('#manual-u-submit');
          const allowedInput = el.querySelector('input[name="allowed"]');
          const allowedVal = isExistingAdmin ? true : Boolean(allowedInput ? allowedInput.checked : true);
          const pwd = canSetPassword ? String(fd.get('password') || '') : '';
          const pickedGrants = Array.from(el.querySelectorAll('[data-manual-grant]:checked'))
            .map((cb) => cb.getAttribute('data-manual-grant'))
            .filter(Boolean);
          const payload = {
            login_name: String(fd.get('login_name') || '').trim(),
            real_name: String(fd.get('real_name') || '').trim(),
            company_name: String(fd.get('company_name') || '').trim(),
            dept_name: String(fd.get('dept_name') || '').trim(),
            position_name: String(fd.get('position_name') || '').trim(),
            allowed: allowedVal,
            ...(restrictedItems.length > 0 ? { granted_items: pickedGrants } : {}),
            ...(pwd ? { password: pwd } : {}),
          };
          if (submitBtn) submitBtn.disabled = true;
          const r = await api('/admin/idp/manual-user', {
            method: 'POST',
            body: payload,
          });
          if (submitBtn) submitBtn.disabled = false;
          if (!r.ok) {
            toast(r.error || '保存用户失败', 'danger');
            return;
          }
          closeModal();
          const syncHint = r.data && r.data.password_synced ? '（登录口令已同步生效）' : '';
          toast(`已保存成员 ${r.data.username}${syncHint}`);
          void renderUsers(view, toolsEl, opts);
        };
      },
    });
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/admin/users/import-template.xlsx" download>下载导入模板 (.xlsx)</a>
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-users-import-excel">Excel 批量导入</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-manual-add">+ 新增/更新成员</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-users-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-users-import-excel').onclick = openExcelImportModal;
    toolsEl.querySelector('#btn-users-manual-add').onclick = () => openManualUserModal(null);
    toolsEl.querySelector('#btn-users-refresh').onclick = () => renderUsers(view, toolsEl, opts);
  }

  const [permRes, qRes, instRes] = await Promise.all([
    api('/admin/users/permissions'),
    api('/admin/runtime-quotas'),
    api('/admin/instances'),
  ]);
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
    if (!terms.length) return users;
    return users.filter((u) => {
      const gList = Array.isArray(u.granted_items) ? u.granted_items : [];
      const capText = gList
        .map((id) => {
          const meta = assignedCapMeta.get(id);
          return meta ? `${meta.title || ''} ${id}` : id;
        })
        .join(' ');
      const pubText = isUserAuthorized(u) ? publicCapTokensText : '';
      const haystack = `${u.real_name || ''} ${u.username || ''} ${u.employ_no || ''} ${u.unit_name || u.company_name || ''} ${u.dept_name || u.dept || ''} ${u.position || ''} ${capText} ${pubText}`.toLowerCase();
      return terms.every((t) => haystack.includes(t));
    });
  };

  const matchStatusFilter = (u, st) => {
    if (st === 'authorized') return isUserAuthorized(u);
    if (st === 'unauthorized') return !isUserAuthorized(u);
    if (st === 'running') return Boolean(u.running);
    if (st === 'admin') return isUserAdmin(u);
    if (st === 'granted') return hasGrantedCap(u);
    return true;
  };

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
                    <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                      <input type="checkbox" data-batch-item="${esc(it.item)}" />
                      <span style="font-weight:500;">${esc(it.title)}</span>
                    </span>
                    <span class="q-tag">${esc(CAT_LABELS[it.category] || it.category)}</span>
                  </label>
                `,
                    )
                    .join('')
                : `<div class="q-subtle" style="padding:16px;text-align:center;">当前全部上架能力均为「全员公开」，暂无受限指定人员能力</div>`
            }
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="batch-grant-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="batch-grant-save">确认批量应用</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#batch-grant-cancel').onclick = closeModal;
        el.querySelector('#batch-grant-form').onsubmit = async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const mode = String(fd.get('grant_mode') || 'add');
          const picked = Array.from(el.querySelectorAll('[data-batch-item]:checked')).map((cb) =>
            cb.getAttribute('data-batch-item'),
          );
          if (mode !== 'replace' && !picked.length) {
            toast('请至少勾选 1 项受限能力', 'warn');
            return;
          }
          const btn = el.querySelector('#batch-grant-save');
          if (btn) btn.disabled = true;
          const r = await api('/admin/users/permissions/batch', {
            method: 'POST',
            body: {
              usernames: targetUsernames,
              grant_mode: mode,
              granted_items: picked,
            },
          });
          if (btn) btn.disabled = false;
          if (!r.ok) {
            toast(r.error || '批量赋权失败', 'danger');
            return;
          }
          closeModal();
          toast(`已为 ${targetUsernames.length} 名成员批量更新能力授权`);
          void renderUsers(view, toolsEl, opts);
        };
      },
    });
  };

  const openUserPermissionDrawer = (u) => {
    const isAdm = (u.roles || []).includes('platform-admin');
    const isSelfAdm = isAdm && currentUser.username && u.username === currentUser.username;
    let draftAllowed = Boolean(u.allowed);
    let draftEnabled = u.enabled !== false;
    const grantedSet = new Set(getUserAssignedGrants(u));
    const publicItems = assignableItems.filter((it) => it.visibility_mode === 'public');
    const assignedItems = assignableItems.filter((it) => it.visibility_mode !== 'public');

    openDrawer({
      eyebrow: '成员权限与档案',
      title: `${u.real_name || u.username} (${u.username})`,
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:16px;">
          <div class="ops-card ops-card--subtle" style="padding:14px 16px;display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;">
              <div>
                <div style="font-weight:600;color:var(--q-text-1);">允许登录平台${helpTip('关闭准入或停用账号将 0ms 清除身份缓存并立即下线在线工作台实例。')}</div>
              </div>
              <input type="checkbox" id="udw-allowed" ${draftAllowed || isAdm ? 'checked' : ''} ${isAdm ? 'disabled' : ''} />
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:8px;border-top:1px solid var(--q-line);">
              <div>
                <div style="font-weight:600;color:var(--q-text-1);">账号启用状态</div>
                <div class="q-subtle">${esc(formatUserDept(u, '未填写单位/部门'))}${formatUserPost(u) ? ` · ${esc(formatUserPost(u))}` : ''}</div>
              </div>
              <input type="checkbox" id="udw-enabled" ${draftEnabled ? 'checked' : ''} ${isAdm ? 'disabled' : ''} />
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;padding-top:6px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="udw-edit-profile">${idpInfo.mode === 'isc' ? '修改单位/部门/姓名' : '修改资料与口令'}</button>
              ${
                isSelfAdm
                  ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" disabled>当前登录管理员</button>`
                  : `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="udw-toggle-admin">${isAdm ? '撤除平台管理员' : '授予平台管理员'}</button>`
              }
            </div>
          </div>

          <div class="q-field">
            <label class="q-field__label">专项权限${helpTip('勾选为该成员开通仅限指定人员可见的业务应用、数字员工、技能或连接器。')}</label>
            <div class="ops-org-list" style="max-height:300px;padding:8px 10px;">
              ${
                assignedItems.length
                  ? assignedItems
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
                  : `<div class="q-subtle" style="padding:16px;text-align:center;">当前暂无受限（指定人员）能力条目</div>`
              }
            </div>
          </div>

          <div class="q-field">
            <label class="q-field__label">全员公开能力（准入后默认可用 · 共 ${publicItems.length} 项）</label>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              ${publicItems.map((it) => `<span class="q-tag">${esc(it.title)}</span>`).join('')}
            </div>
          </div>
        </div>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="udw-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="udw-save">保存用户权限</button>
      `,
      onMount: (root) => {
        root.querySelector('#udw-cancel').onclick = closeDrawer;
        root.querySelector('#udw-allowed')?.addEventListener('change', (e) => {
          draftAllowed = e.target.checked;
        });
        root.querySelector('#udw-enabled')?.addEventListener('change', (e) => {
          draftEnabled = e.target.checked;
        });
        root.querySelectorAll('[data-udw-grant]').forEach((cb) => {
          cb.onchange = () => {
            const id = cb.getAttribute('data-udw-grant');
            if (cb.checked) grantedSet.add(id);
            else grantedSet.delete(id);
          };
        });
        root.querySelector('#udw-edit-profile').onclick = () => {
          closeDrawer();
          openManualUserModal(u);
        };
        root.querySelector('#udw-toggle-admin')?.addEventListener('click', async () => {
          const ok = await confirmModal({
            title: isAdm ? `撤除「${u.username}」平台管理员权限？` : `授予「${u.username}」平台管理员权限？`,
            body: isAdm
              ? '撤除后将同步移出 Hub platform-admin 组并立即关闭管理台访问权限。'
              : '授予后将同步加入 Hub platform-admin 组，可管理用户权限、开放服务与只读轨迹巡检。',
            confirmText: isAdm ? '确认撤除' : '确认授予',
            tone: isAdm ? 'danger' : 'primary',
          });
          if (!ok) return;
          const r = await api('/admin/roles', {
            method: isAdm ? 'DELETE' : 'POST',
            body: { username: u.username, role: 'platform-admin' },
          });
          if (r.ok) {
            closeDrawer();
            toast('管理员角色已实时同步生效');
            void renderUsers(view, toolsEl, opts);
          } else {
            toast(r.error || '变更角色失败', 'danger');
          }
        });
        root.querySelector('#udw-save').onclick = async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          const body = {
            usernames: [u.username],
            grant_mode: 'replace',
            granted_items: Array.from(grantedSet),
          };
          if (!isAdm) {
            body.allowed = draftAllowed;
            body.enabled = draftEnabled;
          }
          const r = await api('/admin/users/permissions/batch', { method: 'POST', body });
          btn.disabled = false;
          if (!r.ok) {
            toast(r.error || '保存用户权限失败', 'danger');
            return;
          }
          closeDrawer();
          toast(`已保存「${u.real_name || u.username}」的准入与能力授权`);
          void renderUsers(view, toolsEl, opts);
        };
      },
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
          <span>用户与权限</span>
          <span class="q-count">${curAuthCount}/${users.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'quotas'}" data-utab="quotas">
          <span>运行配额</span>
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
            <input type="search" class="q-input q-input--sm" id="users-search-inp" value="${esc(searchKw)}" placeholder="搜索姓名、账号、工号、单位、部门、岗位或已开通能力（支持空格多词）…" style="flex:1 1 320px;max-width:520px;" />
          </div>
          <span class="q-subtle" id="users-range-indicator" data-testid="ops-users-range-indicator"></span>
        </div>

        <div id="users-batch-slot" style="display:contents;"></div>

        <div class="q-table-wrap">
          <table class="q-table" data-testid="ops-users-permissions-table">
            <thead>
              <tr>
                <th class="q-col-check"><input type="checkbox" id="users-select-all" aria-label="全选本页列表" /></th>
                <th style="width:154px;">姓名与账号</th>
                <th>所属单位 / 部门 / 岗位</th>
                <th style="width:116px;">登录准入</th>
                <th style="width:168px;">能力权限</th>
                <th style="width:168px;">工作台状态</th>
                <th class="q-col-actions">操作</th>
              </tr>
            </thead>
            <tbody id="users-table-tbody"></tbody>
          </table>
        </div>

        <div class="ops-pagination" id="users-pagination-slot" data-testid="ops-users-pagination"></div>
      `
          : `
        <form id="quotas-form" class="ops-card" style="max-width:780px;">
          <div class="q-section-title">工作台资源配额与回收策略${helpTip('修改后对新启动或重启的工作台生效。')}</div>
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
              <label class="q-field__label">工作台闲置自动回收（分钟，不少于 1 分钟）</label>
              <input class="q-input" type="number" min="1" max="10080" name="idle_timeout_minutes" value="${esc(quotas.idle_timeout_minutes ?? 1440)}" required />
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
        syncSubTabHash(subTab === 'quotas' ? 'foundation/quotas' : 'foundation/users', { push: true });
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
          void renderUsers(view, toolsEl, opts);
        } else {
          toast(r.error || '保存配额失败', 'danger');
        }
      });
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
      };
      for (const u of baseFiltered) {
        if (isUserAuthorized(u)) pillCounts.authorized += 1;
        else pillCounts.unauthorized += 1;
        if (u.running) pillCounts.running += 1;
        if (isUserAdmin(u)) pillCounts.admin += 1;
        if (hasGrantedCap(u)) pillCounts.granted += 1;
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
        totalFiltered > 0 &&
        selectedUserSet.size >= totalFiltered &&
        filtered.every((u) => selectedUserSet.has(u.username));
      const quickPills = [
        { key: 'all', label: '全部', count: pillCounts.all },
        { key: 'authorized', label: '已准入', count: pillCounts.authorized },
        { key: 'unauthorized', label: '未准入', count: pillCounts.unauthorized },
        { key: 'running', label: '实例运行中', count: pillCounts.running },
        { key: 'admin', label: '平台管理员', count: pillCounts.admin },
        { key: 'granted', label: '有专项权限', count: pillCounts.granted },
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
      if (rangeEl) {
        rangeEl.textContent = `第 ${totalFiltered > 0 ? startIdx + 1 : 0}–${endIdx} 条 / 共 ${totalFiltered} 人`;
      }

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
                const isAdm = (u.roles || []).includes('platform-admin');
                const pfAllowed = isAdm || Boolean(u.allowed);
                const keepAlive = Boolean(u.keep_alive);
                const inst = instMap.get(u.username) || {};
                const resHint =
                  u.running && inst.mem_mb != null
                    ? `${inst.mem_mb} MB${inst.cpu_pct != null ? ` · CPU ${inst.cpu_pct}%` : ''}`
                    : '';
                const grantCount = getUserAssignedGrants(u).length;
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
                    <td class="q-col-check"><input type="checkbox" data-sel-user="${esc(u.username)}" ${selectedUserSet.has(u.username) ? 'checked' : ''} /></td>
                    <td class="q-nowrap">
                      <div style="display:flex;align-items:center;gap:6px;">
                        <span style="font-weight:600;">${esc(u.real_name || u.username)}</span>
                        ${isAdm ? '<span class="q-tag">管理员</span>' : ''}
                      </div>
                      <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(u.username)}</div>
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
                    <td class="q-nowrap">
                      <span class="q-tag">默认公开${grantCount > 0 ? ` + 专项 ${grantCount} 项` : ''}</span>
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
                        <button type="button" class="q-btn q-btn--primary q-btn--sm" data-open-perm-drawer="${esc(u.username)}">权限设置</button>
                        <button
                          type="button"
                          class="q-btn q-btn--secondary q-btn--sm"
                          data-toggle-keep-alive="${esc(u.username)}"
                          data-keep-alive="${keepAlive ? '1' : '0'}"
                          ${!keepAlive && (!u.enabled || !pfAllowed) ? 'disabled' : ''}
                        >${keepAlive ? '取消保活' : '常驻保活'}</button>
                        ${
                          u.running
                            ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-stop-inst="${esc(u.username)}">停止</button>`
                            : u.enabled && pfAllowed
                              ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-start-inst="${esc(u.username)}">唤醒</button>`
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
            const uname = btn.getAttribute('data-open-perm-drawer');
            const found = users.find((x) => x.username === uname);
            if (found) openUserPermissionDrawer(found);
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
