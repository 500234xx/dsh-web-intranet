import {
  api,
  closeDrawer,
  confirmModal,
  esc,
  flattenOrgTree,
  fmtBytes,
  fmtDateTime,
  fmtTime,
  openDrawer,
  openOneTimeTokenModal,
  toast,
  updatePendingBadge,
} from '../core.js';

let subTab = 'presets'; // 'apps' | 'presets' | 'tools' | 'mirrors' | 'reviews'
let reviewFilter = 'all'; // 'all' | 'requests' | 'workshop'
let mirrorKind = 'pypi'; // 'pypi' | 'npm' | 'artifacts'
let mirrorKeyword = '';
let mirrorArtifactCat = 'all';

async function copyText(text, msg = '已复制命令至剪贴板') {
  const val = String(text || '');
  if (!val) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(val);
      toast(msg);
      return;
    }
  } catch {
    // fallback for HTTP intranet origins
  }
  const ta = document.createElement('textarea');
  ta.value = val;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    toast(msg);
  } catch {
    toast('浏览器不支持自动复制，请手动选中文本复制', 'warn');
  } finally {
    ta.remove();
  }
}

function catLabel(cat) {
  if (cat === 'app') return '业务应用';
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '办公技能';
  if (cat === 'mcp') return '扩展工具连接器';
  return '能力';
}

function visSummary(item, orgMap) {
  if (item.visibility_mode === 'public') return '全员公开';
  if (item.visibility_mode === 'users') {
    const cnt = (item.usernames || []).length;
    return cnt ? `指定成员 (${cnt} 人)` : '未指定成员';
  }
  const oids = item.org_ids || [];
  if (!oids.length) return '暂未授权部门';
  const names = oids.map((id) => (orgMap.get(id) && orgMap.get(id).bizorg_name) || id);
  return names.length <= 2 ? names.join('、') : `${names.slice(0, 2).join('、')} 等 ${names.length} 个部门`;
}

export async function renderCatalog(view, toolsEl, opts = {}) {
  if (opts.tab) {
    if (opts.tab === 'catalog') subTab = 'presets';
    else if (opts.tab === 'workshop') {
      subTab = 'reviews';
      reviewFilter = 'workshop';
    } else {
      subTab = opts.tab;
    }
  }
  if (opts.mirrorKind) {
    mirrorKind = opts.mirrorKind;
  }

  const [catRes, reqRes, wsRes, uRes, pypiRes, npmRes, artRes] = await Promise.all([
    api('/admin/catalog'),
    api('/admin/publish-requests'),
    api('/admin/workshop-items'),
    api('/admin/users'),
    api('/pypi/packages'),
    api('/mirrors/npm'),
    api('/mirrors/artifacts'),
  ]);
  const items = (catRes.data && catRes.data.items) || [];
  const requests = (reqRes.data && reqRes.data.requests) || [];
  const wsItems = (wsRes.data && wsRes.data.items) || [];
  const orgs = (uRes.data && uRes.data.orgs) || [];
  const users = (uRes.data && uRes.data.users) || [];
  const orgMap = new Map(orgs.map((o) => [o.bizorg_id, o]));

  const pypiData = pypiRes.data || {};
  const npmData = npmRes.data || {};
  const artData = artRes.data || {};
  const pypiProjects = Array.isArray(pypiData.projects) ? pypiData.projects : [];
  const npmPackages = Array.isArray(npmData.packages) ? npmData.packages : [];
  const artifactItems = Array.isArray(artData.items) ? artData.items : [];
  const artifactCategories = Array.isArray(artData.categories) && artData.categories.length
    ? artData.categories
    : [
        { id: 'db-drivers', label: '数据库客户端与驱动' },
        { id: 'runtimes', label: '开发运行时与安装包' },
        { id: 'cli-tools', label: '命令行与编辑器插件' },
        { id: 'fonts-docs', label: '字体与办公组件' },
      ];
  const mirrorsTotalCount = pypiProjects.length + npmPackages.length + artifactItems.length;

  if (!view.isConnected) return items;
  const pendingReqs = requests.filter((r) => r.status === 'pending');
  updatePendingBadge(pendingReqs.length);

  const skillItems = items.filter((x) => x.category === 'skill');

  const openServicesDrawer = async () => {
    const svcRes = await api('/admin/services');
    const services = (svcRes.data && svcRes.data.services) || [];

    openDrawer({
      eyebrow: '应用与能力中心',
      title: '业务应用后端服务路由配置',
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:18px;">
          <div class="q-subtle">
            独立业务应用仓库（如督办工作台、专项知识应用）通过登记后端服务地址接入平台统一鉴权与反向代理。
          </div>
          <form id="drawer-svc-form" class="ops-card ops-card--subtle" style="padding:16px;">
            <div style="font-weight:600;font-size:13.5px;">新增后端服务路由</div>
            <div class="ops-form-grid">
              <div class="q-field">
                <label class="q-field__label">服务标识</label>
                <input class="q-input" name="name" placeholder="例如 supervision" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">中文名称（可选）</label>
                <input class="q-input" name="title" placeholder="例如 重点督办服务" />
              </div>
            </div>
            <div class="q-field">
              <label class="q-field__label">内网服务地址</label>
              <input class="q-input" name="url" placeholder="例如 http://supervision-svc:8100" required />
            </div>
            <div style="display:flex;justify-content:flex-end;">
              <button type="submit" class="q-btn q-btn--primary q-btn--sm">登记并签发接入令牌</button>
            </div>
          </form>

          <div class="q-table-wrap">
            <table class="q-table q-table--compact">
              <thead>
                <tr>
                  <th>服务名称</th>
                  <th>后端地址</th>
                  <th class="q-col-actions" style="width:90px;">操作</th>
                </tr>
              </thead>
              <tbody>
                ${
                  services.length
                    ? services
                        .map(
                          (s) => `
                      <tr class="q-row">
                        <td>
                          <div style="font-weight:500;">${esc(s.title || s.name)}</div>
                          <div class="q-subtle">${esc(s.name)}</div>
                        </td>
                        <td><code>${esc(s.url)}</code></td>
                        <td class="q-col-actions">
                          <button type="button" class="q-btn q-btn--danger q-btn--sm" data-revoke-svc="${esc(s.name)}">吊销</button>
                        </td>
                      </tr>
                    `,
                        )
                        .join('')
                    : `<tr><td colspan="3" class="q-subtle" style="padding:20px;text-align:center;">暂无已登记的外部业务后端服务</td></tr>`
                }
              </tbody>
            </table>
          </div>
        </div>
      `,
      footerHtml: `<button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-drawer-close">关闭</button>`,
      onMount: (root) => {
        root.querySelector('#svc-drawer-close').onclick = closeDrawer;
        root.querySelector('#drawer-svc-form')?.addEventListener('submit', async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const r = await api('/admin/services', {
            method: 'POST',
            body: {
              name: String(fd.get('name') || '').trim(),
              title: String(fd.get('title') || '').trim(),
              url: String(fd.get('url') || '').trim(),
            },
          });
          if (r.ok && r.data.service) {
            closeDrawer();
            openOneTimeTokenModal(r.data.service);
          } else {
            toast(r.error || '登记服务失败', 'danger');
          }
        });
        root.querySelectorAll('[data-revoke-svc]').forEach((btn) => {
          btn.onclick = async () => {
            const sname = btn.getAttribute('data-revoke-svc');
            const ok = await confirmModal({
              title: `吊销业务服务「${sname}」？`,
              body: '吊销后，该服务的接入令牌将立即失效。',
              confirmText: '确认吊销',
              tone: 'danger',
            });
            if (!ok) return;
            const r = await api(`/admin/services/${encodeURIComponent(sname)}`, { method: 'DELETE' });
            if (r.ok) {
              toast(`已吊销服务 ${sname}`);
              void openServicesDrawer();
            } else {
              toast(r.error || '吊销失败', 'danger');
            }
          };
        });
      },
    });
  };

  const openVisualDrawer = (category, editItem = null) => {
    const isPreset = category === 'preset';
    const spec = (editItem && editItem.spec) || {};
    const p = spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;

    let selectedSkills = new Set(Array.isArray(p.skills) ? p.skills : []);
    let visMode = (editItem && editItem.visibility_mode) || 'public';
    let selectedOrgs = new Set((editItem && editItem.org_ids) || []);
    let defEnabled = editItem ? Boolean(editItem.default_enabled) : true;
    let pwEnabled = Boolean(p.playwright);
    let skillArchiveB64 = '';
    let skillArchiveName = '';
    let readingArchive = false;
    const existingFiles = Array.isArray(spec.files) ? spec.files : [];

    const starterLines = Array.isArray(p.starterPrompts) ? p.starterPrompts.join('\n') : '';
    const rawSkillMd =
      typeof spec.skill_md === 'string' ? spec.skill_md.replace(/^---[\s\S]*?---\s*/, '').trim() : '';

    const candidateSkills = [
      { id: 'office-docx', title: 'Word 公文与文档生成' },
      { id: 'office-pptx', title: 'PPT 汇报课件生成' },
      { id: 'office-xlsx', title: 'Excel 表格统计建模' },
      ...skillItems.map((sk) => ({ id: sk.item, title: sk.title })),
    ];

    openDrawer({
      eyebrow: isPreset ? '官方数字员工编排' : '官方办公技能编排',
      title: editItem
        ? `编辑「${editItem.title}」`
        : isPreset
          ? '新建官方数字员工'
          : '新建官方办公技能',
      size: 'm',
      html: `
        <form id="visual-catalog-form" style="display:flex;flex-direction:column;gap:16px;">
          ${
            isPreset
              ? `
            <div class="ops-card ops-card--subtle" style="padding:14px 16px;gap:10px;">
              <div style="font-size:13px;font-weight:600;">一句话智能生成岗位配置</div>
              <div style="display:flex;gap:8px;">
                <input class="q-input" id="vis-ai-idea" placeholder="例如：帮我做一个每周核对机房巡检表并生成隐患通报的专员" />
                <button type="button" class="q-btn q-btn--secondary q-btn--md" id="vis-ai-draft-btn">智能生成</button>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:96px minmax(0,1fr) minmax(0,1fr);gap:12px;">
              <div class="q-field">
                <label class="q-field__label">单字头像</label>
                <input class="q-input" name="avatarChar" maxlength="1" value="${esc(p.avatarChar || p.avatar || (editItem ? editItem.title.slice(0, 1) : '专'))}" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">数字员工名称</label>
                <input class="q-input" name="title" value="${esc(editItem ? editItem.title : '')}" placeholder="例如：安监通报拟稿专员" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">职责头衔</label>
                <input class="q-input" name="roleTitle" value="${esc(p.roleTitle || '业务协作 · 专项助手')}" placeholder="例如：安全管理 · 隐患通报" />
              </div>
            </div>
          `
              : `
            <div class="q-field">
              <label class="q-field__label">技能名称</label>
              <input class="q-input" name="title" value="${esc(editItem ? editItem.title : '')}" placeholder="例如：周度运行简报编写规范" required />
            </div>
          `
          }

          <div class="q-field">
            <label class="q-field__label">适用场景简介（员工在首页与工具箱看到的说明）</label>
            <input class="q-input" name="description" value="${esc(editItem ? editItem.description : '')}" placeholder="用平实易懂的一句话说明能帮员工解决什么日常任务" required />
          </div>

          ${
            isPreset
              ? `
            <div class="q-field">
              <label class="q-field__label">典型开场示例（每行一条，建议填写 3 条日常可直接点击的提问）</label>
              <textarea class="q-textarea" name="starterPrompts" style="min-height:84px;" placeholder="例如：\n起草一份冬季办公场所用电安全检查通知\n把下面的巡检记录整理成隐患整改清单表\n汇总本月各部门安全检查完成情况">${esc(starterLines)}</textarea>
            </div>
            <div class="q-field">
              <label class="q-field__label">岗位职责与输出准则</label>
              <textarea class="q-textarea" name="systemPrompt" style="min-height:160px;" placeholder="分条写明岗位目标、排版格式要求与数据核对边界…" required>${esc(p.systemPrompt || '')}</textarea>
            </div>
            <div class="q-field">
              <label class="q-field__label">配套办公技能（按需勾选）</label>
              <div class="ops-org-list" style="max-height:160px;">
                ${candidateSkills
                  .map(
                    (sk) => `
                  <label class="ops-org-item">
                    <input type="checkbox" data-vis-skill="${esc(sk.id)}" ${selectedSkills.has(sk.id) ? 'checked' : ''} />
                    <span>${esc(sk.title)}</span>
                  </label>
                `,
                  )
                  .join('')}
              </div>
            </div>
            <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 12px;border:1px solid var(--q-line);border-radius:var(--q-r-md);cursor:pointer;">
              <div>
                <div style="font-size:13.5px;font-weight:500;">默认开启网页操作能力</div>
                <div class="q-subtle">开启后可直接打开门户网站或使用百度等搜索引擎查询公开动态</div>
              </div>
              <input type="checkbox" id="vis-pw-check" ${pwEnabled ? 'checked' : ''} />
            </label>
          `
              : `
            <div class="ops-card ops-card--subtle" style="padding:12px 14px;gap:8px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                <div>
                  <div style="font-size:13px;font-weight:600;">上传带脚本或模板的复合技能包（.zip，可选）</div>
                  <div class="q-subtle">支持包含 SKILL.md、scripts/*.py（数据/文档/Playwright 脚本）与 resources/* 模板的 .zip 包，自动下发至各员工隔离容器沙箱</div>
                </div>
                <label class="q-btn q-btn--secondary q-btn--sm" style="cursor:pointer;">
                  <span id="vis-skill-zip-label">选择 .zip 技能包</span>
                  <input type="file" accept=".zip,.md" id="vis-skill-zip-inp" style="display:none;" />
                </label>
              </div>
              ${
                existingFiles.length
                  ? `<div class="q-subtle">当前已内置附属脚本/资源（${existingFiles.length} 个）：${existingFiles.map((f) => `<code>${esc(f.path)}</code>`).join('、')}</div>`
                  : ''
              }
            </div>
            <div class="q-field">
              <label class="q-field__label">技能作业规范正文（SKILL.md，若已选择 .zip 包可留空自动读取包内说明）</label>
              <textarea class="q-textarea" name="skill_md" style="min-height:200px;" placeholder="编写具体的作业步骤要求、附属脚本调用方式（如 python3 scripts/check.py）与输出标准…">${esc(rawSkillMd)}</textarea>
            </div>
          `
          }

          <div class="q-field" style="padding-top:8px;border-top:1px solid var(--q-line);">
            <label class="q-field__label">可见范围</label>
            <div class="q-seg" role="group" id="vis-scope-seg">
              <button type="button" class="q-seg__item" aria-pressed="${visMode === 'public'}" data-vmode="public">全员公开</button>
              <button type="button" class="q-seg__item" aria-pressed="${visMode === 'orgs'}" data-vmode="orgs">指定部门</button>
            </div>
          </div>

          <div id="vis-orgs-box" ${visMode === 'orgs' ? '' : 'hidden'}>
            <div style="display:flex;flex-direction:column;gap:8px;">
              <input type="search" class="q-input q-input--sm" id="vis-org-search" placeholder="搜索单位、部门或班组名称…" />
              <div class="ops-org-list" style="max-height:180px;" id="vis-org-list">
                ${flattenOrgTree(orgs)
                  .rows.map(
                    ({ org: o, depth }) => `
                  <label class="ops-org-item" style="padding-left:${12 + depth * 18}px;">
                    <input type="checkbox" data-vis-org="${esc(o.bizorg_id)}" ${selectedOrgs.has(o.bizorg_id) ? 'checked' : ''} />
                    <span style="font-weight:${depth <= 1 ? '600' : '400'};">${esc(o.bizorg_name)}</span>
                  </label>
                `,
                  )
                  .join('')}
              </div>
            </div>
          </div>

          <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;cursor:pointer;">
            <div>
              <div style="font-size:13.5px;font-weight:500;">在授权范围内默认启用</div>
              <div class="q-subtle">启用后员工无需去工具箱手动开启即可直接使用</div>
            </div>
            <input type="checkbox" id="vis-def-enabled" ${defEnabled ? 'checked' : ''} />
          </label>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="vis-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="vis-submit">保存并发布</button>
      `,
      onMount: (root) => {
        const form = root.querySelector('#visual-catalog-form');
        root.querySelector('#vis-cancel').onclick = closeDrawer;

        root.querySelectorAll('[data-vis-skill]').forEach((cb) => {
          cb.onchange = () => {
            const sid = cb.getAttribute('data-vis-skill');
            if (cb.checked) selectedSkills.add(sid);
            else selectedSkills.delete(sid);
          };
        });

        root.querySelector('#vis-pw-check')?.addEventListener('change', (e) => {
          pwEnabled = e.target.checked;
        });
        root.querySelector('#vis-def-enabled')?.addEventListener('change', (e) => {
          defEnabled = e.target.checked;
        });

        root.querySelector('#vis-skill-zip-inp')?.addEventListener('change', (e) => {
          const f = e.target.files && e.target.files[0];
          if (!f) return;
          skillArchiveName = f.name;
          readingArchive = true;
          const lbl = root.querySelector('#vis-skill-zip-label');
          if (lbl) lbl.textContent = `已选择：${f.name}`;
          const titleInp = form.querySelector('[name="title"]');
          if (titleInp && !titleInp.value.trim()) {
            titleInp.value = f.name.replace(/\.(zip|md)$/i, '');
          }
          const reader = new FileReader();
          reader.onload = () => {
            skillArchiveB64 = String(reader.result || '').split(',')[1] || '';
            readingArchive = false;
          };
          reader.onerror = () => {
            readingArchive = false;
            toast('读取技能压缩包失败，请重新选择文件', 'danger');
          };
          reader.readAsDataURL(f);
        });

        root.querySelectorAll('[data-vmode]').forEach((btn) => {
          btn.onclick = () => {
            visMode = btn.getAttribute('data-vmode');
            root.querySelectorAll('[data-vmode]').forEach((b) => {
              b.setAttribute('aria-pressed', b.getAttribute('data-vmode') === visMode ? 'true' : 'false');
            });
            const orgBox = root.querySelector('#vis-orgs-box');
            if (orgBox) orgBox.hidden = visMode !== 'orgs';
          };
        });

        const bindVisOrgCheckboxes = () => {
          root.querySelectorAll('[data-vis-org]').forEach((cb) => {
            cb.onchange = () => {
              const oid = cb.getAttribute('data-vis-org');
              if (cb.checked) selectedOrgs.add(oid);
              else selectedOrgs.delete(oid);
            };
          });
        };
        bindVisOrgCheckboxes();

        root.querySelector('#vis-org-search')?.addEventListener('input', (e) => {
          const kw = e.target.value;
          const listEl = root.querySelector('#vis-org-list');
          if (!listEl) return;
          const { rows } = flattenOrgTree(orgs, kw);
          listEl.innerHTML = rows.length
            ? rows
                .map(
                  ({ org: o, depth }) => `
                <label class="ops-org-item" style="padding-left:${12 + depth * 18}px;">
                  <input type="checkbox" data-vis-org="${esc(o.bizorg_id)}" ${selectedOrgs.has(o.bizorg_id) ? 'checked' : ''} />
                  <span style="font-weight:${depth <= 1 ? '600' : '400'};">${esc(o.bizorg_name)}</span>
                </label>
              `,
                )
                .join('')
            : `<div class="q-subtle" style="padding:14px;text-align:center;">未匹配到对应的组织或部门</div>`;
          bindVisOrgCheckboxes();
        });

        root.querySelector('#vis-ai-draft-btn')?.addEventListener('click', async (ev) => {
          const ideaInp = root.querySelector('#vis-ai-idea');
          const idea = String(ideaInp?.value || '').trim();
          if (!idea) {
            toast('请先输入一句话需求描述', 'warn');
            ideaInp?.focus();
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '生成中…';
          const r = await api('/workshop/ai-draft', { method: 'POST', body: { idea } });
          btn.disabled = false;
          btn.textContent = '智能生成';
          if (!r.ok) {
            toast(r.error || '智能生成失败', 'danger');
            return;
          }
          const d = r.data.draft || r.data || {};
          if (d.title) form.querySelector('[name="title"]').value = d.title;
          if (d.avatarChar) form.querySelector('[name="avatarChar"]').value = String(d.avatarChar).slice(0, 1);
          if (d.roleTitle) form.querySelector('[name="roleTitle"]').value = d.roleTitle;
          if (d.description) form.querySelector('[name="description"]').value = d.description;
          if (d.systemPrompt) form.querySelector('[name="systemPrompt"]').value = d.systemPrompt;
          if (Array.isArray(d.starterPrompts) && d.starterPrompts.length) {
            form.querySelector('[name="starterPrompts"]').value = d.starterPrompts.join('\n');
          }
          if (Array.isArray(d.skills)) {
            selectedSkills = new Set(d.skills);
            root.querySelectorAll('[data-vis-skill]').forEach((cb) => {
              cb.checked = selectedSkills.has(cb.getAttribute('data-vis-skill'));
            });
          }
          if (typeof d.playwright === 'boolean') {
            pwEnabled = d.playwright;
            const pwEl = root.querySelector('#vis-pw-check');
            if (pwEl) pwEl.checked = pwEnabled;
          }
          toast('已自动填充岗位配置，确认后点击「保存并发布」即可生效');
        });

        root.querySelector('#vis-submit').onclick = async (ev) => {
          if (readingArchive) {
            toast('正在读取技能包文件，请稍候再点保存', 'warn');
            return;
          }
          const fd = new FormData(form);
          const title = String(fd.get('title') || '').trim();
          const description = String(fd.get('description') || '').trim();
          if (!title) {
            toast('请填写名称', 'warn');
            return;
          }
          if (visMode === 'orgs' && selectedOrgs.size === 0) {
            toast('请至少勾选一个授权开放的部门', 'warn');
            return;
          }
          const payload = {
            category,
            ...(editItem ? { item: editItem.item } : {}),
            title,
            description,
            visibility_mode: visMode,
            org_ids: Array.from(selectedOrgs),
            default_enabled: defEnabled,
          };
          if (isPreset) {
            const sysPrompt = String(fd.get('systemPrompt') || '').trim();
            if (!sysPrompt) {
              toast('请填写岗位职责与输出准则', 'warn');
              return;
            }
            payload.avatarChar = String(fd.get('avatarChar') || title.slice(0, 1) || '专').trim().slice(0, 1);
            payload.roleTitle = String(fd.get('roleTitle') || '').trim();
            payload.systemPrompt = sysPrompt;
            payload.starterPrompts = String(fd.get('starterPrompts') || '')
              .split('\n')
              .map((s) => s.trim())
              .filter(Boolean);
            payload.skills = Array.from(selectedSkills);
            payload.playwright = pwEnabled;
          } else {
            const skillMd = String(fd.get('skill_md') || '').trim();
            if (!skillMd && !skillArchiveB64) {
              toast('请填写技能规范正文或选择 .zip 技能包', 'warn');
              return;
            }
            payload.skill_md = skillMd;
            if (skillArchiveB64) {
              payload.archive_b64 = skillArchiveB64;
              payload.filename = skillArchiveName;
            }
          }

          const subBtn = ev.currentTarget;
          subBtn.disabled = true;
          subBtn.textContent = '保存中…';
          const r = await api('/admin/catalog/visual', { method: 'POST', body: payload });
          subBtn.disabled = false;
          subBtn.textContent = '保存并发布';
          if (r.ok) {
            closeDrawer();
            toast(`已保存并发布「${r.data.item.title}」`);
            void renderCatalog(view, toolsEl, { tab: isPreset ? 'presets' : 'tools' });
          } else {
            toast(r.error || '保存失败', 'danger');
          }
        };
      },
    });
  };

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-cat-new-preset">+ 新建数字员工</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-new-skill">+ 新建技能</button>
      <label class="q-btn q-btn--secondary q-btn--sm" id="ops-tgz-upload-btn" style="cursor:pointer;">
        <span id="ops-tgz-upload-label">上传能力包 (.tgz)</span>
        <input type="file" accept=".tgz,.tar.gz" id="ops-tgz-upload" style="display:none;" />
      </label>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-cat-new-preset').onclick = () => openVisualDrawer('preset', null);
    toolsEl.querySelector('#btn-cat-new-skill').onclick = () => openVisualDrawer('skill', null);
    toolsEl.querySelector('#btn-cat-refresh').onclick = () => renderCatalog(view, toolsEl, { tab: subTab });
    toolsEl.querySelector('#ops-tgz-upload').onchange = async (ev) => {
      const inp = ev.target;
      const f = inp.files && inp.files[0];
      inp.value = '';
      if (!f || inp.disabled) return;
      const btnWrap = toolsEl.querySelector('#ops-tgz-upload-btn');
      const lbl = toolsEl.querySelector('#ops-tgz-upload-label');
      inp.disabled = true;
      if (btnWrap) btnWrap.setAttribute('aria-busy', 'true');
      if (lbl) lbl.innerHTML = `<span class="q-spin"></span><span>正在部署…</span>`;
      toast(`正在上传并部署「${f.name}」，如含后端服务将自动构建并探活容器…`);
      const prevKeys = new Set(items.map((x) => `${x.item}@${x.version}`));
      let r;
      try {
        const buf = await f.arrayBuffer();
        r = await api('/admin/catalog', {
          method: 'POST',
          headers: { 'Content-Type': 'application/gzip' },
          body: buf,
        });
      } finally {
        inp.disabled = false;
        if (btnWrap) btnWrap.removeAttribute('aria-busy');
        if (lbl) lbl.textContent = '上传能力包 (.tgz)';
      }
      if (!r.ok && r.networkError) {
        await new Promise((res) => setTimeout(res, 500));
        const latest = await renderCatalog(view, toolsEl, { tab: subTab });
        const added = (latest || []).find((x) => !prevKeys.has(`${x.item}@${x.version}`));
        if (added) {
          toast(`全栈应用「${added.title}」v${added.version} 已部署就绪，请勾选授权开放的部门`);
          if (added.category === 'app') {
            await renderCatalog(view, toolsEl, { tab: 'apps', openAclItem: added.item });
          }
          return;
        }
      }
      if (r.ok) {
        const upItem = r.data.item;
        const hasManagedSvc = upItem && upItem.spec && upItem.spec.managedService;
        toast(
          hasManagedSvc
            ? `全栈应用「${upItem.title || r.data.name}」v${r.data.version} 前后端已启动就绪，请勾选授权开放的部门`
            : `已上传 ${upItem?.title || r.data.name} v${r.data.version}`,
        );
        if (upItem && upItem.category === 'app') {
          await renderCatalog(view, toolsEl, { tab: 'apps', openAclItem: upItem.item });
        } else {
          void renderCatalog(view, toolsEl, { tab: subTab });
        }
      } else {
        toast(r.error || '上传能力包失败', 'danger');
      }
    };
  }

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
        const buildOrgListHtml = () => {
          const { rows } = flattenOrgTree(orgs, orgKw);
          if (!rows.length) {
            return `<div class="q-subtle" style="padding:16px;text-align:center;">未匹配到对应的组织或部门</div>`;
          }
          return rows
            .map(({ org: o, depth, ancestorIds }) => {
              const checked = selectedOrgs.has(o.bizorg_id);
              const coveredByParent = !checked && ancestorIds.some((aid) => selectedOrgs.has(aid));
              return `
                <label class="ops-org-item" style="padding-left:${12 + depth * 18}px;">
                  <input type="checkbox" data-oid="${esc(o.bizorg_id)}" ${checked ? 'checked' : ''} />
                  <span style="font-weight:${depth <= 1 ? '600' : '400'};">${esc(o.bizorg_name)}</span>
                  ${coveredByParent ? '<span class="q-subtle">（已随上级部门覆盖）</span>' : ''}
                </label>
              `;
            })
            .join('');
        };

        const bindOrgCheckboxes = (listEl, countEl) => {
          listEl.querySelectorAll('[data-oid]').forEach((cb) => {
            cb.onchange = () => {
              const oid = cb.getAttribute('data-oid');
              if (cb.checked) selectedOrgs.add(oid);
              else selectedOrgs.delete(oid);
              if (countEl) countEl.textContent = String(selectedOrgs.size);
              listEl.innerHTML = buildOrgListHtml();
              bindOrgCheckboxes(listEl, countEl);
            };
          });
        };

        const renderInner = () => {
          inner.innerHTML = `
            <div style="display:flex;flex-direction:column;gap:16px;">
              <div class="q-field">
                <label class="q-field__label">可见范围模式</label>
                <div class="q-seg" role="group">
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'orgs'}" data-vis="orgs">按部门组织树</button>
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'public'}" data-vis="public">全员公开</button>
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'users'}" data-vis="users">指定账号</button>
                </div>
              </div>

              ${
                visMode === 'orgs'
                  ? `
                <div class="q-field">
                  <label class="q-field__label">勾选授权部门（自动覆盖下属处室与班组 · 已选 <span id="acl-org-count">${selectedOrgs.size}</span> 项）</label>
                  <input type="search" class="q-input q-input--sm" id="acl-org-search" value="${esc(orgKw)}" placeholder="搜索单位、部门或班组名称…" />
                  <div class="ops-org-list" id="acl-org-list">${buildOrgListHtml()}</div>
                </div>
              `
                  : visMode === 'users'
                    ? `
                <div class="q-field">
                  <label class="q-field__label">指定登录账号（逗号分隔）</label>
                  <input class="q-input" id="acl-users-inp" value="${esc(selectedUsers)}" placeholder="例如 zhangsan, lisi" />
                  <div class="q-field__hint">当前在册成员共 ${users.length} 人</div>
                </div>
              `
                    : `<div class="q-notice">设为全员公开后，所有登录员工均可在工作台看到并使用该能力。</div>`
              }

              <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:10px;border-top:1px solid var(--q-line);cursor:pointer;">
                <div>
                  <div style="font-size:13.5px;font-weight:500;">授权范围内默认开启</div>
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
          const orgList = inner.querySelector('#acl-org-list');
          const orgCount = inner.querySelector('#acl-org-count');
          if (orgList) bindOrgCheckboxes(orgList, orgCount);
          if (orgSearch && orgList) {
            orgSearch.addEventListener('input', (e) => {
              orgKw = e.target.value;
              orgList.innerHTML = buildOrgListHtml();
              bindOrgCheckboxes(orgList, orgCount);
            });
          }

          inner.querySelector('#acl-users-inp')?.addEventListener('input', (e) => {
            selectedUsers = e.target.value;
          });

          inner.querySelector('#acl-def-enabled')?.addEventListener('change', (e) => {
            defEnabled = e.target.checked;
          });
        };

        renderInner();

        root.querySelector('#acl-cancel').onclick = closeDrawer;
        root.querySelector('#acl-save').onclick = async (ev) => {
          const unameArr = selectedUsers
            .split(/[,\s，]+/)
            .map((s) => s.trim())
            .filter(Boolean);
          const saveBtn = ev.currentTarget;
          saveBtn.disabled = true;
          const r = await api(`/admin/catalog/${encodeURIComponent(item.item)}`, {
            method: 'PATCH',
            body: {
              visibility_mode: visMode,
              org_ids: Array.from(selectedOrgs),
              usernames: unameArr,
              default_enabled: defEnabled,
            },
          });
          saveBtn.disabled = false;
          if (r.ok) {
            closeDrawer();
            toast(`已更新「${item.title}」的授权范围`);
            void renderCatalog(view, toolsEl, { tab: subTab });
          } else {
            toast(r.error || '保存授权失败', 'danger');
          }
        };
      },
    });
  };

  const appItems = items.filter((x) => x.category === 'app');
  const presetItems = items.filter((x) => x.category === 'preset');
  const toolItems = items.filter((x) => x.category === 'skill' || x.category === 'mcp');

  const openManagedAppLogsDrawer = async (svcName, appTitle) => {
    const loadAndRender = async (innerEl) => {
      innerEl.innerHTML = `<div class="q-subtle" style="padding:18px 0;">正在读取托管容器 <code>dsh-app-${esc(svcName)}</code> 实时状态与日志…</div>`;
      const r = await api(`/admin/apps/${encodeURIComponent(svcName)}/logs?tail=150`);
      if (!r.ok) {
        innerEl.innerHTML = `
          <div class="q-notice" data-tone="danger">
            无法读取容器运行状态：${esc(r.error || '容器可能已停止或尚未拉起')}
          </div>
        `;
        return;
      }
      const d = r.data || {};
      const running = Boolean(d.running);
      const healthOk = d.health_ok !== false;
      const tone = running && healthOk ? 'ok' : running ? 'warn' : 'danger';
      const stLabel = running && healthOk ? '运行正常' : running ? '进程在线 · 健康检查异常' : `容器未运行 (${d.status || 'stopped'})`;
      const healthText =
        d.health_ok == null
          ? '未配置'
          : d.health_ok
            ? `HTTP ${d.health_status || 200} (${d.health_ms ?? 0} ms)`
            : '探测未就绪';
      innerEl.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="ops-card ops-card--subtle" style="padding:14px 16px;gap:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:8px;">
                <span class="q-status" data-tone="${tone}">
                  <i class="q-status__dot"></i>
                  <span>${esc(stLabel)}</span>
                </span>
                <span class="q-tag"><code>${esc(d.container || `dsh-app-${svcName}`)}</code></span>
                <span class="q-tag">内存上限 ${esc(d.mem_limit_mb || 512)} MB</span>
              </div>
              <span class="q-subtle">健康探活：${esc(healthText)}</span>
            </div>
            <div class="q-subtle" style="display:flex;gap:16px;flex-wrap:wrap;">
              <span>同源安全网关：<code>${esc(d.gateway_prefix || `/services/platform/apps/${svcName}`)}</code></span>
              ${d.started_at ? `<span>启动时间：${esc(fmtDateTime(d.started_at))}（北京时间）</span>` : ''}
              <span>异常重启次数：${Number(d.restart_count || 0)}</span>
            </div>
          </div>
          <div class="q-field">
            <label class="q-field__label">最近标准输出与错误日志（最新 150 行 · 敏感凭据自动脱敏）</label>
            <pre style="margin:0;padding:14px;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-1);color:var(--q-text-1);font:12px/1.55 var(--q-font-mono);max-height:56vh;overflow:auto;white-space:pre-wrap;word-break:break-word;">${esc(d.logs && d.logs.trim() ? d.logs : '（当前容器暂无日志输出）')}</pre>
          </div>
        </div>
      `;
    };

    openDrawer({
      eyebrow: '全栈业务应用容器监控',
      title: `${appTitle || svcName} · 运行状态与日志`,
      size: 'm',
      html: `<div id="app-logs-drawer-body"></div>`,
      footerHtml: `
        <button type="button" class="q-btn q-btn--secondary q-btn--md" id="app-logs-refresh">刷新日志</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="app-logs-close">关闭</button>
      `,
      onMount: (root) => {
        const bodyEl = root.querySelector('#app-logs-drawer-body');
        root.querySelector('#app-logs-close').onclick = closeDrawer;
        root.querySelector('#app-logs-refresh').onclick = () => {
          if (bodyEl) void loadAndRender(bodyEl);
        };
        if (bodyEl) void loadAndRender(bodyEl);
      },
    });
  };

  const openWorkshopDetailDrawer = (entry, isPublishReq = false) => {
    const spec = (isPublishReq ? entry.payload : entry.spec) || {};
    const cat = entry.category || 'preset';
    const files = Array.isArray(spec.files) ? spec.files : [];
    const headersObj = spec.headers && typeof spec.headers === 'object' ? spec.headers : {};
    const headerEntries = Object.entries(headersObj);
    const detailContent =
      cat === 'preset'
        ? spec.systemPrompt || spec.prompt || '（未填写职责说明）'
        : cat === 'skill'
          ? spec.skill_md || '（未填写技能规范正文）'
          : spec.url || '（未配置连接地址）';

    openDrawer({
      eyebrow: isPublishReq ? '能力上架审批详情' : '员工工坊自建能力巡检详情',
      title: `${entry.title || entry.slug} · 内容核查`,
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="ops-card ops-card--subtle" style="padding:14px 16px;gap:8px;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="q-tag">${esc(catLabel(cat))}</span>
              <span style="font-weight:600;">创建人：${esc(entry.real_name || entry.username)} (${esc(entry.username)})</span>
              ${entry.dept_path ? `<span class="q-subtle">${esc(entry.dept_path)}</span>` : ''}
            </div>
            <div class="q-muted">${esc(entry.description || entry.note || '无补充说明')}</div>
          </div>
          ${
            cat === 'mcp'
              ? `
            <div class="q-field">
              <label class="q-field__label">远程连接地址</label>
              <div class="ops-card ops-card--subtle" style="padding:10px 12px;"><code>${esc(spec.url || '')}</code></div>
            </div>
            <div class="q-field">
              <label class="q-field__label">鉴权请求头（单向掩码保护，不回显明文密钥）</label>
              <div class="ops-card ops-card--subtle" style="padding:10px 12px;">
                ${
                  headerEntries.length
                    ? headerEntries.map(([hk, hv]) => `<div><code>${esc(hk)}: ${esc(hv)}</code></div>`).join('')
                    : '<span class="q-subtle">未配置额外鉴权请求头</span>'
                }
              </div>
            </div>
          `
              : `
            <div class="q-field">
              <label class="q-field__label">${cat === 'preset' ? '岗位职责指令全文' : 'SKILL.md 技能规范全文'}</label>
              <pre style="margin:0;padding:14px;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-1);color:var(--q-text-1);font:12.5px/1.6 var(--q-font-mono);max-height:46vh;overflow:auto;white-space:pre-wrap;word-break:break-word;">${esc(detailContent)}</pre>
            </div>
            ${
              files.length
                ? `
              <div class="q-field">
                <label class="q-field__label">附属受控脚本与资源文件 (${files.length})</label>
                <div class="ops-card ops-card--subtle" style="padding:10px 12px;gap:6px;">
                  ${files.map((f) => `<div><code>${esc(f.path)}</code></div>`).join('')}
                </div>
              </div>
            `
                : ''
            }
          `
          }
        </div>
      `,
      footerHtml: `<button type="button" class="q-btn q-btn--primary q-btn--md" id="ws-detail-close">关闭</button>`,
      onMount: (root) => {
        root.querySelector('#ws-detail-close').onclick = closeDrawer;
      },
    });
  };

  const renderCatalogTable = (rows, emptyText) => {
    if (!rows.length) {
      return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${esc(emptyText)}</span></div>`;
    }
    return `
      <div class="q-table-wrap">
        <table class="q-table">
          <thead>
            <tr>
              <th>名称与场景说明</th>
              <th style="width:104px;">分类</th>
              <th style="width:200px;">可见组织范围</th>
              <th style="width:110px;">默认状态</th>
              <th class="q-col-actions" style="width:276px;">操作</th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map((it) => {
                const sp = it.spec || {};
                const pr = sp.preset && typeof sp.preset === 'object' ? { ...sp, ...sp.preset } : sp;
                const char = pr.avatarChar || pr.avatar || String(it.title || '专').slice(0, 1);
                const subSummary =
                  it.category === 'preset' && pr.roleTitle
                    ? `${pr.roleTitle} · ${it.description || ''}`
                    : it.description || '已上架就绪';
                const managedSvc = sp.managedService || '';
                const hasManagedBackend = Boolean(managedSvc);
                const rt = it.managed_runtime || {};
                const rtKnown = Object.prototype.hasOwnProperty.call(rt, 'running');
                const rtOk = !rtKnown || Boolean(rt.running);
                const managedBadgeText = rtOk ? '全栈一体包 · 后端运行正常' : `全栈一体包 · 容器异常 (${rt.status || '未运行'})`;
                const canVisualEdit = it.category === 'preset' || it.category === 'skill';
                return `
              <tr class="q-row">
                <td>
                  <div style="display:flex;align-items:center;gap:10px;">
                    ${it.category === 'preset' ? `<span class="ops-emp-avatar">${esc(char)}</span>` : ''}
                    <div style="min-width:0;">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <span style="font-weight:600;color:var(--q-text-1);">${esc(it.title)}</span>
                        ${
                          hasManagedBackend
                            ? `<span class="q-status" data-tone="${rtOk ? 'ok' : 'danger'}"><i class="q-status__dot"></i><span>${esc(managedBadgeText)}</span></span>`
                            : ''
                        }
                      </div>
                      <div class="q-subtle" style="max-width:440px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(subSummary)}</div>
                    </div>
                  </div>
                </td>
                <td><span class="q-tag">${esc(catLabel(it.category))}</span></td>
                <td class="q-muted">${esc(visSummary(it, orgMap))}</td>
                <td>
                  <span class="q-status" data-tone="${it.default_enabled ? 'ok' : 'idle'}">
                    <i class="q-status__dot"></i>
                    <span>${it.default_enabled ? '默认开启' : '按需开启'}</span>
                  </span>
                </td>
                <td class="q-col-actions">
                  <div style="display:inline-flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
                    ${
                      hasManagedBackend
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-logs-svc="${esc(managedSvc)}" data-logs-title="${esc(it.title)}">运行日志</button>`
                        : ''
                    }
                    ${
                      canVisualEdit
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-visual="${esc(it.item)}">编辑</button>`
                        : ''
                    }
                    <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-acl-item="${esc(it.item)}">授权范围</button>
                    ${
                      it.source !== 'builtin'
                        ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-item="${esc(it.item)}" data-del-title="${esc(it.title)}" data-has-svc="${hasManagedBackend ? '1' : '0'}">下架</button>`
                        : ''
                    }
                  </div>
                </td>
              </tr>
            `;
              })
              .join('')}
          </tbody>
        </table>
      </div>
    `;
  };

  const browserOrigin = location.origin.replace(/\/+$/, '');
  const pypiIndexUrl = pypiData.public_index_url || `${browserOrigin}/pypi/simple/`;
  const pypiTrustedHost = pypiData.trusted_host || location.hostname || '127.0.0.1';
  const npmRegistryUrl = npmData.public_registry_url || `${browserOrigin}/npm/`;
  const artifactsBaseUrl = artData.public_base_url || `${browserOrigin}/artifacts`;
  const isHttpOrigin = pypiIndexUrl.startsWith('http://');
  const pipTrustArg = isHttpOrigin ? ` --trusted-host ${pypiTrustedHost}` : '';

  const openArtifactUploadDrawer = () => {
    openDrawer({
      eyebrow: '内网软件源 · 驱动与离线工具库',
      title: '上传通用驱动或离线工具包',
      size: 's',
      html: `
        <form id="ops-artifact-upload-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-subtle">
            上传后的驱动动态库、安装包或插件将通过同源直链面向全员只读提供下载，容器与脚本可直接拉取。
          </div>
          <div class="q-field">
            <label class="q-field__label">所属分类</label>
            <select class="q-select" name="category" required>
              ${artifactCategories
                .map(
                  (c) =>
                    `<option value="${esc(c.id)}" ${mirrorArtifactCat !== 'all' && mirrorArtifactCat === c.id ? 'selected' : ''}>${esc(c.label)}</option>`,
                )
                .join('')}
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">版本号（可选）</label>
            <input class="q-input" name="version" placeholder="例如：8.1.3 或 1.0.0" />
          </div>
          <div class="q-field">
            <label class="q-field__label">用途与适用系统说明</label>
            <input class="q-input" name="description" placeholder="例如：达梦 DM8 Linux x86_64 ODBC 与 Python 客户端动态库" />
          </div>
          <div class="q-field">
            <label class="q-field__label">选择文件（支持多选，单文件上限 300 MB）</label>
            <input class="q-input" type="file" name="files" id="ops-art-drawer-files" multiple required style="padding-top:6px;" />
          </div>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-art-up-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="ops-art-up-submit">开始上传</button>
      `,
      onMount: (root) => {
        root.querySelector('#ops-art-up-cancel').onclick = closeDrawer;
        root.querySelector('#ops-art-up-submit').onclick = async (ev) => {
          const form = root.querySelector('#ops-artifact-upload-form');
          const fileInp = root.querySelector('#ops-art-drawer-files');
          const selected = fileInp && fileInp.files ? Array.from(fileInp.files) : [];
          if (!selected.length) {
            toast('请先选择要上传的文件', 'warn');
            return;
          }
          const fd = new FormData();
          fd.set('category', String(form.querySelector('[name="category"]').value || 'db-drivers'));
          fd.set('version', String(form.querySelector('[name="version"]').value || '').trim());
          fd.set('description', String(form.querySelector('[name="description"]').value || '').trim());
          for (const f of selected) fd.append('files', f, f.name);

          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '正在上传…';
          const r = await api('/admin/mirrors/artifacts', { method: 'POST', body: fd });
          btn.disabled = false;
          btn.textContent = '开始上传';
          if (r.ok) {
            closeDrawer();
            toast(`已上传 ${r.data.count || selected.length} 个离线工具文件`);
            void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'artifacts' });
          } else {
            toast(r.error || '上传驱动或工具包失败', 'danger');
          }
        };
      },
    });
  };

  const renderMirrorsTableHtml = () => {
    const kw = String(mirrorKeyword || '').trim().toLowerCase();

    if (mirrorKind === 'pypi') {
      if (!pypiRes.ok && !pypiProjects.length) {
        return `<div class="q-notice" data-tone="warn">暂无法读取 Python 离线软件源：${esc(pypiRes.error || '服务尚未就绪')}</div>`;
      }
      const flatFiles = [];
      for (const proj of pypiProjects) {
        const pFiles = Array.isArray(proj.files) && proj.files.length
          ? proj.files
          : [
              {
                filename: `${proj.normalized_name || proj.name}-${proj.latest_version || '0'}.whl`,
                version: proj.latest_version || '',
                summary: proj.summary || '',
                requires_python: proj.requires_python || '',
                size: proj.total_bytes || 0,
                sha256: '',
                download_url: '',
              },
            ];
        for (const f of pFiles) {
          const hay = `${proj.name || ''} ${proj.normalized_name || ''} ${f.filename || ''} ${f.version || ''} ${f.summary || proj.summary || ''}`.toLowerCase();
          if (kw && !hay.includes(kw)) continue;
          flatFiles.push({ proj, file: f });
        }
      }
      if (!flatFiles.length) {
        return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${kw ? '未检索到匹配的 Python 离线包' : '当前尚未收录 Python 离线包，可点击右上角批量上传 .whl 或 .tar.gz'}</span></div>`;
      }
      return `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>包名与制品文件</th>
                <th style="width:128px;">版本</th>
                <th>功能说明</th>
                <th style="width:96px;">体积</th>
                <th style="width:128px;">SHA256 前缀</th>
                <th class="q-col-actions" style="width:248px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${flatFiles
                .map(({ proj, file }) => {
                  const installCmd = `pip install ${proj.name}${file.version ? `==${file.version}` : ''} -i ${pypiIndexUrl}${pipTrustArg}`;
                  const dlHref = file.download_url || `${browserOrigin}/pypi/packages/${encodeURIComponent(file.filename)}`;
                  const shaShort = file.sha256 ? String(file.sha256).slice(0, 12) : '—';
                  return `
                <tr class="q-row">
                  <td>
                    <div style="font-weight:600;color:var(--q-text-1);">${esc(proj.name)}</div>
                    <div class="q-subtle"><code>${esc(file.filename)}</code></div>
                  </td>
                  <td>
                    <code>${esc(file.version || proj.latest_version || '—')}</code>
                    ${file.requires_python ? `<div class="q-subtle">Python ${esc(file.requires_python)}</div>` : ''}
                  </td>
                  <td class="q-muted">${esc(file.summary || proj.summary || 'Python 标准离线依赖包')}</td>
                  <td class="q-subtle q-nowrap">${esc(fmtBytes(file.size))}</td>
                  <td><code>${esc(shaShort)}</code></td>
                  <td class="q-col-actions">
                    <div style="display:inline-flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
                      <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-cmd="${esc(installCmd)}">复制命令</button>
                      <a class="q-btn q-btn--secondary q-btn--sm" href="${esc(dlHref)}" download="${esc(file.filename)}" style="text-decoration:none;">下载</a>
                      <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-pypi="${esc(file.filename)}" data-del-pypi-pkg="${esc(proj.name)}">移除</button>
                    </div>
                  </td>
                </tr>
              `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      `;
    }

    if (mirrorKind === 'npm') {
      if (!npmRes.ok && !npmPackages.length) {
        return `<div class="q-notice" data-tone="warn">暂无法读取 Node (npm) 离线源：${esc(npmRes.error || '服务尚未就绪')}</div>`;
      }
      const filteredNpm = npmPackages.filter((pkg) => {
        if (!kw) return true;
        const hay = `${pkg.name || ''} ${pkg.latest_version || ''} ${pkg.description || ''}`.toLowerCase();
        return hay.includes(kw);
      });
      if (!filteredNpm.length) {
        return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${kw ? '未检索到匹配的 npm 包' : '当前尚未收录 npm 包'}</span></div>`;
      }
      return `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>包名</th>
                <th style="width:136px;">最新版本</th>
                <th>功能说明</th>
                <th style="width:132px;">更新时间</th>
                <th class="q-col-actions" style="width:210px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${filteredNpm
                .map((pkg) => {
                  const installCmd = `npm install ${pkg.name} --registry ${npmRegistryUrl}`;
                  const verCount = Array.isArray(pkg.versions) ? pkg.versions.length : 1;
                  return `
                <tr class="q-row">
                  <td>
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                      <span style="font-weight:600;color:var(--q-text-1);"><code>${esc(pkg.name)}</code></span>
                      ${pkg.is_system ? '<span class="q-tag">系统内置</span>' : ''}
                    </div>
                  </td>
                  <td>
                    <code>${esc(pkg.latest_version || '—')}</code>
                    ${verCount > 1 ? `<div class="q-subtle">共 ${verCount} 个版本</div>` : ''}
                  </td>
                  <td class="q-muted">${esc(pkg.description || 'Node / 前端离线依赖组件')}</td>
                  <td class="q-subtle q-nowrap">${esc(pkg.updated_at ? fmtTime(pkg.updated_at) : '内置同步')}</td>
                  <td class="q-col-actions">
                    <div style="display:inline-flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
                      <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-cmd="${esc(installCmd)}">复制命令</button>
                      ${
                        !pkg.is_system
                          ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-npm="${esc(pkg.name)}">移除</button>`
                          : ''
                      }
                    </div>
                  </td>
                </tr>
              `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      `;
    }

    if (!artRes.ok && !artifactItems.length) {
      return `<div class="q-notice" data-tone="warn">暂无法读取驱动与离线工具库：${esc(artRes.error || '服务尚未就绪')}</div>`;
    }
    const filteredArts = artifactItems.filter((it) => {
      if (mirrorArtifactCat !== 'all' && it.category !== mirrorArtifactCat) return false;
      if (!kw) return true;
      const hay = `${it.filename || ''} ${it.category_label || ''} ${it.version || ''} ${it.description || ''}`.toLowerCase();
      return hay.includes(kw);
    });
    if (!filteredArts.length) {
      return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${kw || mirrorArtifactCat !== 'all' ? '未检索到匹配的驱动或离线工具包' : '当前分类暂无文件，可点击右上角上传驱动或工具包'}</span></div>`;
    }
    return `
      <div class="q-table-wrap">
        <table class="q-table">
          <thead>
            <tr>
              <th>文件名与分类</th>
              <th style="width:110px;">版本</th>
              <th>说明</th>
              <th style="width:96px;">体积</th>
              <th style="width:128px;">SHA256 前缀</th>
              <th class="q-col-actions" style="width:248px;">操作</th>
            </tr>
          </thead>
          <tbody>
            ${filteredArts
              .map((it) => {
                const dlUrl = it.download_url || `${artifactsBaseUrl}/${encodeURIComponent(it.category)}/${encodeURIComponent(it.filename)}`;
                const curlCmd = `curl -LO "${dlUrl}"`;
                const shaShort = it.sha256 ? String(it.sha256).slice(0, 12) : '—';
                return `
              <tr class="q-row">
                <td>
                  <div style="font-weight:600;color:var(--q-text-1);"><code>${esc(it.filename)}</code></div>
                  <div style="margin-top:4px;"><span class="q-tag">${esc(it.category_label || it.category)}</span></div>
                </td>
                <td><code>${esc(it.version || '—')}</code></td>
                <td class="q-muted">${esc(it.description || '离线驱动与辅助工具包')}</td>
                <td class="q-subtle q-nowrap">${esc(fmtBytes(it.size))}</td>
                <td><code>${esc(shaShort)}</code></td>
                <td class="q-col-actions">
                  <div style="display:inline-flex;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
                    <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-cmd="${esc(curlCmd)}">复制命令</button>
                    <a class="q-btn q-btn--secondary q-btn--sm" href="${esc(dlUrl)}" download="${esc(it.filename)}" style="text-decoration:none;">下载</a>
                    <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-art-cat="${esc(it.category)}" data-del-art-fn="${esc(it.filename)}">移除</button>
                  </div>
                </td>
              </tr>
            `;
              })
              .join('')}
          </tbody>
        </table>
      </div>
    `;
  };

  const bindMirrorsTableActions = (hostEl) => {
    if (!hostEl) return;
    hostEl.querySelectorAll('[data-copy-cmd]').forEach((btn) => {
      btn.onclick = () => {
        void copyText(btn.getAttribute('data-copy-cmd') || '', '已复制安装命令');
      };
    });

    hostEl.querySelectorAll('[data-del-pypi]').forEach((btn) => {
      btn.onclick = async () => {
        const fn = btn.getAttribute('data-del-pypi') || '';
        const pkgName = btn.getAttribute('data-del-pypi-pkg') || fn;
        const ok = await confirmModal({
          title: `移除 Python 包「${pkgName}」？`,
          body: `将从内网软件源永久移除制品文件 ${fn}。`,
          confirmText: '确认移除',
          tone: 'danger',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api(`/admin/pypi/packages/${encodeURIComponent(fn)}`, { method: 'DELETE' });
        btn.disabled = false;
        if (r.ok) {
          toast(`已移除 ${fn}`);
          void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'pypi' });
        } else {
          toast(r.error || '移除失败', 'danger');
        }
      };
    });

    hostEl.querySelectorAll('[data-del-npm]').forEach((btn) => {
      btn.onclick = async () => {
        const pkgName = btn.getAttribute('data-del-npm') || '';
        const ok = await confirmModal({
          title: `移除 npm 包「${pkgName}」？`,
          body: '移除后本机与容器将无法再从内网 npm 源安装该包。',
          confirmText: '确认移除',
          tone: 'danger',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api(`/admin/mirrors/npm?name=${encodeURIComponent(pkgName)}`, { method: 'DELETE' });
        btn.disabled = false;
        if (r.ok) {
          toast(`已移除 ${pkgName}`);
          void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'npm' });
        } else {
          toast(r.error || '移除失败', 'danger');
        }
      };
    });

    hostEl.querySelectorAll('[data-del-art-fn]').forEach((btn) => {
      btn.onclick = async () => {
        const cat = btn.getAttribute('data-del-art-cat') || '';
        const fn = btn.getAttribute('data-del-art-fn') || '';
        const ok = await confirmModal({
          title: `移除离线工具包「${fn}」？`,
          body: '移除后该直链下载地址将立即失效。',
          confirmText: '确认移除',
          tone: 'danger',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api(`/admin/mirrors/artifacts/${encodeURIComponent(cat)}/${encodeURIComponent(fn)}`, {
          method: 'DELETE',
        });
        btn.disabled = false;
        if (r.ok) {
          toast(`已移除 ${fn}`);
          void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'artifacts' });
        } else {
          toast(r.error || '移除失败', 'danger');
        }
      };
    });
  };

  const renderMirrorsSectionHtml = () => {
    const setupCmd =
      mirrorKind === 'pypi'
        ? isHttpOrigin
          ? `pip config set global.index-url ${pypiIndexUrl} && pip config set global.trusted-host ${pypiTrustedHost}`
          : `pip config set global.index-url ${pypiIndexUrl}`
        : mirrorKind === 'npm'
          ? `npm config set registry ${npmRegistryUrl}`
          : `curl -LO "${artifactsBaseUrl}/db-drivers/<文件名>"`;

    const setupLabel =
      mirrorKind === 'pypi'
        ? '本机终端一键绑定内网 pip 源'
        : mirrorKind === 'npm'
          ? '本机终端一键绑定内网 npm 源（含 @dsh-web/ui 青衡组件库）'
          : '本机或容器终端直链拉取驱动与离线工具包示例';

    const uploadControlHtml =
      mirrorKind === 'pypi'
        ? `
          <label class="q-btn q-btn--primary q-btn--sm" id="ops-pypi-upload-wrap" style="cursor:pointer;">
            <span id="ops-pypi-upload-lbl">批量上传 Python 包 (.whl / .tar.gz)</span>
            <input type="file" accept=".whl,.tar.gz" multiple id="ops-pypi-upload-inp" style="display:none;" />
          </label>
        `
        : mirrorKind === 'npm'
          ? `
          <label class="q-btn q-btn--primary q-btn--sm" id="ops-npm-upload-wrap" style="cursor:pointer;">
            <span id="ops-npm-upload-lbl">上传 npm 包 (.tgz)</span>
            <input type="file" accept=".tgz,.tar.gz" multiple id="ops-npm-upload-inp" style="display:none;" />
          </label>
        `
          : `
          <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ops-artifact-upload-btn">+ 上传驱动或工具包</button>
        `;

    return `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="ops-toolbar" style="justify-content:space-between;flex-wrap:wrap;gap:10px;">
          <div class="q-seg" role="group" aria-label="内网软件源类型">
            <button type="button" class="q-seg__item" aria-pressed="${mirrorKind === 'pypi'}" data-mirror-tab="pypi">
              Python (pip) (${pypiProjects.length})
            </button>
            <button type="button" class="q-seg__item" aria-pressed="${mirrorKind === 'npm'}" data-mirror-tab="npm">
              Node (npm) (${npmPackages.length})
            </button>
            <button type="button" class="q-seg__item" aria-pressed="${mirrorKind === 'artifacts'}" data-mirror-tab="artifacts">
              驱动与工具包 (${artifactItems.length})
            </button>
          </div>
          <div>${uploadControlHtml}</div>
        </div>

        <div class="ops-card ops-card--subtle" style="padding:14px 16px;display:flex;flex-direction:column;gap:10px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <span style="font-weight:600;color:var(--q-text-1);">${esc(setupLabel)}</span>
            <span class="q-status" data-tone="ok">
              <i class="q-status__dot"></i>
              <span>智能体对话沙箱、个人工坊与全栈应用构建已自动绑定内网源，免配置直连</span>
            </span>
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-0);flex-wrap:wrap;">
            <code style="font:12.5px/1.5 var(--q-font-mono);word-break:break-all;color:var(--q-text-1);">${esc(setupCmd)}</code>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ops-mirror-copy-setup" data-setup-cmd="${esc(setupCmd)}">复制命令</button>
          </div>
        </div>

        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          ${
            mirrorKind === 'artifacts'
              ? `
            <div class="q-seg" role="group">
              <button type="button" class="q-seg__item" aria-pressed="${mirrorArtifactCat === 'all'}" data-art-cat="all">全部 (${artifactItems.length})</button>
              ${artifactCategories
                .map(
                  (c) => `
                <button type="button" class="q-seg__item" aria-pressed="${mirrorArtifactCat === c.id}" data-art-cat="${esc(c.id)}">${esc(c.label)}</button>
              `,
                )
                .join('')}
            </div>
          `
              : `<div class="q-subtle">${
                  mirrorKind === 'pypi'
                    ? `共收录 ${pypiProjects.length} 个项目、${(pypiData.stats && pypiData.stats.file_count) || 0} 个轮子制品（总计 ${fmtBytes(pypiData.stats && pypiData.stats.total_bytes)}）`
                    : `共收录 ${npmPackages.length} 个前端与 Node 软件包（外部拉取只读，写入仅限管理员受控发布）`
                }</div>`
          }
          <input
            type="search"
            class="q-input q-input--sm"
            id="ops-mirror-search"
            value="${esc(mirrorKeyword)}"
            placeholder="实时检索包名、版本号或功能说明…"
            style="width:280px;max-width:100%;"
          />
        </div>

        <div id="ops-mirror-table-host">
          ${renderMirrorsTableHtml()}
        </div>
      </div>
    `;
  };

  const paint = () => {
    view.innerHTML = `
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'apps'}" data-ctab="apps" data-cat-tab="apps">
          <span>业务应用</span>
          <span class="q-count">${appItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'presets'}" data-ctab="presets" data-cat-tab="presets">
          <span>官方数字员工</span>
          <span class="q-count">${presetItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'tools'}" data-ctab="tools" data-cat-tab="tools">
          <span>技能与扩展工具连接器</span>
          <span class="q-count">${toolItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'mirrors'}" data-ctab="mirrors" data-cat-tab="mirrors">
          <span>内网软件源</span>
          <span class="q-count">${mirrorsTotalCount}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'reviews'}" data-ctab="reviews" data-cat-tab="reviews">
          <span>审核与合规巡检</span>
          <span class="q-count" data-tone="${pendingReqs.length ? 'warn' : ''}">${pendingReqs.length || wsItems.length}</span>
        </button>
      </div>

      ${
        subTab === 'apps'
          ? `
        <div class="ops-toolbar">
          <div class="q-subtle">已授权的业务应用会自动展示在对应部门员工工作台的左侧主导航栏，无需员工手动安装。</div>
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-open-svc-drawer">后端服务路由配置</button>
        </div>
        ${renderCatalogTable(appItems, '暂未上传独立业务应用包（可通过右上角上传 .tgz 应用制品并配置部门权限）')}
      `
          : subTab === 'presets'
            ? renderCatalogTable(presetItems, '暂无官方数字员工')
            : subTab === 'tools'
              ? renderCatalogTable(toolItems, '暂无技能或连接器')
              : subTab === 'mirrors'
                ? renderMirrorsSectionHtml()
                : `
        <div class="ops-toolbar">
          <div class="q-seg" role="group">
            <button type="button" class="q-seg__item" aria-pressed="${reviewFilter === 'all'}" data-rfilter="all">全部治理视图</button>
            <button type="button" class="q-seg__item" aria-pressed="${reviewFilter === 'requests'}" data-rfilter="requests">上架审批队列 (${requests.length})</button>
            <button type="button" class="q-seg__item" aria-pressed="${reviewFilter === 'workshop'}" data-rfilter="workshop">员工自建巡检 (${wsItems.length})</button>
          </div>
        </div>

        ${
          reviewFilter !== 'workshop'
            ? `
          <section class="ops-section">
            <div class="q-section-head">
              <span class="q-section-title">员工申请共享上架审批 (${pendingReqs.length} 项待审)</span>
            </div>
            <div class="q-table-wrap">
              <table class="q-table">
                <thead>
                  <tr>
                    <th>能力名称与说明</th>
                    <th style="width:96px;">分类</th>
                    <th>申请人 / 部门</th>
                    <th>拟共享范围</th>
                    <th style="width:110px;">状态</th>
                    <th style="width:128px;">提交时间</th>
                    <th class="q-col-actions" style="width:208px;">操作</th>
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
                            <div class="q-subtle">${esc(r.note || r.description || '—')}</div>
                          </td>
                          <td><span class="q-tag">${esc(catLabel(r.category))}</span></td>
                          <td class="q-nowrap">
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
                            <div style="display:inline-flex;gap:6px;align-items:center;">
                              <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-view-req="${r.id}">详情</button>
                              ${
                                r.status === 'pending'
                                  ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" data-approve-req="${r.id}">批准</button>
                                     <button type="button" class="q-btn q-btn--danger q-btn--sm" data-reject-req="${r.id}">退回</button>`
                                  : `<span class="q-subtle">${esc(r.reviewer || '已归档')}</span>`
                              }
                            </div>
                          </td>
                        </tr>
                      `;
                          })
                          .join('')
                      : `<tr><td colspan="7" class="q-subtle" style="padding:24px;text-align:center;">暂无员工提交的上架审批申请</td></tr>`
                  }
                </tbody>
              </table>
            </div>
          </section>
        `
            : ''
        }

        ${
          reviewFilter !== 'requests'
            ? `
          <section class="ops-section">
            <div class="q-section-head">
              <span class="q-section-title">全员个人工坊自建能力巡检 (${wsItems.length})</span>
            </div>
            <div class="q-table-wrap">
              <table class="q-table">
                <thead>
                  <tr>
                    <th>自建能力名称</th>
                    <th style="width:96px;">分类</th>
                    <th>创建人 / 部门</th>
                    <th>职责或接口摘要</th>
                    <th style="width:110px;">合规状态</th>
                    <th style="width:128px;">更新时间</th>
                    <th class="q-col-actions" style="width:156px;">操作</th>
                  </tr>
                </thead>
                <tbody>
                  ${
                    wsItems.length
                      ? wsItems
                          .map((w) => {
                            const banned = w.status === 'banned';
                            const summary =
                              w.category === 'mcp' && w.spec && w.spec.url
                                ? w.spec.url
                                : w.description || '个人工作空间自用';
                            return `
                        <tr class="q-row">
                          <td style="font-weight:500;">${esc(w.title)}</td>
                          <td><span class="q-tag">${esc(catLabel(w.category))}</span></td>
                          <td class="q-nowrap">
                            <span>${esc(w.real_name || w.username)}</span>
                            ${w.dept_path ? `<div class="q-subtle">${esc(w.dept_path)}</div>` : ''}
                          </td>
                          <td class="q-muted">${esc(summary)}</td>
                          <td>
                            <span class="q-status" data-tone="${banned ? 'danger' : 'ok'}">
                              <i class="q-status__dot"></i>
                              <span>${banned ? '已封禁' : '正常'}</span>
                            </span>
                          </td>
                          <td class="q-subtle q-nowrap">${esc(fmtTime(w.updated_at))}</td>
                          <td class="q-col-actions">
                            <div style="display:inline-flex;gap:6px;">
                              <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-view-ws="${w.id}">详情</button>
                              ${
                                banned
                                  ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-unban-ws="${w.id}">解封</button>`
                                  : `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-ban-ws="${w.id}">封禁</button>`
                              }
                            </div>
                          </td>
                        </tr>
                      `;
                          })
                          .join('')
                      : `<tr><td colspan="7" class="q-subtle" style="padding:24px;text-align:center;">暂无员工个人工坊自建条目</td></tr>`
                  }
                </tbody>
              </table>
            </div>
          </section>
        `
            : ''
        }
      `
      }
    `;

    view.querySelectorAll('[data-ctab]').forEach((b) => {
      b.onclick = () => {
        subTab = b.dataset.ctab;
        paint();
      };
    });

    view.querySelectorAll('[data-mirror-tab]').forEach((b) => {
      b.onclick = () => {
        mirrorKind = b.getAttribute('data-mirror-tab') || 'pypi';
        paint();
      };
    });

    view.querySelectorAll('[data-art-cat]').forEach((b) => {
      b.onclick = () => {
        mirrorArtifactCat = b.getAttribute('data-art-cat') || 'all';
        paint();
      };
    });

    view.querySelector('#ops-mirror-copy-setup')?.addEventListener('click', (ev) => {
      void copyText(ev.currentTarget.getAttribute('data-setup-cmd') || '', '已复制本机源配置命令');
    });

    view.querySelector('#ops-mirror-search')?.addEventListener('input', (ev) => {
      mirrorKeyword = ev.target.value;
      const hostEl = view.querySelector('#ops-mirror-table-host');
      if (hostEl) {
        hostEl.innerHTML = renderMirrorsTableHtml();
        bindMirrorsTableActions(hostEl);
      }
    });

    view.querySelector('#ops-artifact-upload-btn')?.addEventListener('click', () => {
      openArtifactUploadDrawer();
    });

    view.querySelector('#ops-pypi-upload-inp')?.addEventListener('change', async (ev) => {
      const inp = ev.target;
      const chosen = inp.files ? Array.from(inp.files) : [];
      inp.value = '';
      if (!chosen.length || inp.disabled) return;
      const wrap = view.querySelector('#ops-pypi-upload-wrap');
      const lbl = view.querySelector('#ops-pypi-upload-lbl');
      inp.disabled = true;
      if (wrap) wrap.setAttribute('aria-busy', 'true');
      if (lbl) lbl.innerHTML = `<span class="q-spin"></span><span>正在上传 (${chosen.length})…</span>`;
      const fd = new FormData();
      for (const f of chosen) fd.append('files', f, f.name);
      let r;
      try {
        r = await api('/admin/pypi/packages', { method: 'POST', body: fd });
      } finally {
        inp.disabled = false;
        if (wrap) wrap.removeAttribute('aria-busy');
        if (lbl) lbl.textContent = '批量上传 Python 包 (.whl / .tar.gz)';
      }
      if (r.ok) {
        toast(`成功导入 ${r.data.count || chosen.length} 个 Python 离线包`);
        void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'pypi' });
      } else {
        toast(r.error || '上传 Python 包失败', 'danger');
      }
    });

    view.querySelector('#ops-npm-upload-inp')?.addEventListener('change', async (ev) => {
      const inp = ev.target;
      const chosen = inp.files ? Array.from(inp.files) : [];
      inp.value = '';
      if (!chosen.length || inp.disabled) return;
      const wrap = view.querySelector('#ops-npm-upload-wrap');
      const lbl = view.querySelector('#ops-npm-upload-lbl');
      inp.disabled = true;
      if (wrap) wrap.setAttribute('aria-busy', 'true');
      if (lbl) lbl.innerHTML = `<span class="q-spin"></span><span>正在发布 (${chosen.length})…</span>`;
      const fd = new FormData();
      for (const f of chosen) fd.append('files', f, f.name);
      let r;
      try {
        r = await api('/admin/mirrors/npm', { method: 'POST', body: fd });
      } finally {
        inp.disabled = false;
        if (wrap) wrap.removeAttribute('aria-busy');
        if (lbl) lbl.textContent = '上传 npm 包 (.tgz)';
      }
      if (r.ok) {
        toast(`成功入库 ${r.data.count || chosen.length} 个 npm 离线包`);
        void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'npm' });
      } else {
        toast(r.error || '上传 npm 包失败', 'danger');
      }
    });

    bindMirrorsTableActions(view.querySelector('#ops-mirror-table-host'));

    view.querySelectorAll('[data-rfilter]').forEach((b) => {
      b.onclick = () => {
        reviewFilter = b.dataset.rfilter;
        paint();
      };
    });

    view.querySelector('#btn-open-svc-drawer')?.addEventListener('click', () => {
      void openServicesDrawer();
    });

    view.querySelectorAll('[data-logs-svc]').forEach((btn) => {
      btn.onclick = () => {
        const svc = btn.getAttribute('data-logs-svc');
        const title = btn.getAttribute('data-logs-title') || svc;
        if (svc) void openManagedAppLogsDrawer(svc, title);
      };
    });

    view.querySelectorAll('[data-view-req]').forEach((btn) => {
      btn.onclick = () => {
        const id = Number(btn.getAttribute('data-view-req') || 0);
        const found = requests.find((x) => Number(x.id) === id);
        if (found) openWorkshopDetailDrawer(found, true);
      };
    });

    view.querySelectorAll('[data-view-ws]').forEach((btn) => {
      btn.onclick = () => {
        const id = Number(btn.getAttribute('data-view-ws') || 0);
        const found = wsItems.find((x) => Number(x.id) === id);
        if (found) openWorkshopDetailDrawer(found, false);
      };
    });

    view.querySelectorAll('[data-edit-visual]').forEach((btn) => {
      btn.onclick = () => {
        const key = btn.getAttribute('data-edit-visual');
        const found = items.find((x) => x.item === key);
        if (found) openVisualDrawer(found.category, found);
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
        const title = btn.getAttribute('data-del-title') || key;
        const hasSvc = btn.getAttribute('data-has-svc') === '1';
        const curTab = subTab;
        const ok = await confirmModal({
          title: `下架「${title}」？`,
          body: hasSvc
            ? '下架后该应用将从平台目录及成员工作台中移除，并自动停止清理关联的托管后端容器（历史业务数据卷保留）。'
            : '下架后该能力将从平台目录及成员工作台中移除。',
          confirmText: '确认下架',
          tone: 'danger',
        });
        if (!ok) return;
        btn.disabled = true;
        const r = await api(`/admin/catalog/${encodeURIComponent(key)}`, { method: 'DELETE' });
        if (!r.ok && r.networkError) {
          await new Promise((res) => setTimeout(res, 400));
        }
        const latestItems = await renderCatalog(view, toolsEl, { tab: curTab });
        const stillExists = Array.isArray(latestItems) && latestItems.some((x) => x.item === key);
        if (r.ok || !stillExists) {
          toast(`已下架「${title}」`);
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
          body: '系统将自动按申请人提交的部门组织范围发布至能力广场。',
          confirmText: '批准上架',
        });
        if (!ok) return;
        const r = await api(`/admin/publish-requests/${id}/approve`, { method: 'POST', body: {} });
        if (r.ok) {
          toast('已批准并发布至能力目录');
          void renderCatalog(view, toolsEl, { tab: subTab });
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
          inputLabel: '退回修改建议',
          inputPlaceholder: '请说明需补充完善的事项…',
        });
        if (!reason) return;
        const r = await api(`/admin/publish-requests/${id}/reject`, {
          method: 'POST',
          body: { review_note: reason },
        });
        if (r.ok) {
          toast('已退回该上架申请');
          void renderCatalog(view, toolsEl, { tab: subTab });
        } else {
          toast(r.error || '操作失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-ban-ws]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-ban-ws');
        const reason = await confirmModal({
          title: '封禁该自建工坊能力',
          body: '封禁后该条目将从成员工作台中停用，若已上架也会同步撤下。',
          confirmText: '确认封禁',
          tone: 'danger',
          inputLabel: '合规封禁原因',
          inputPlaceholder: '请输入封禁说明…',
        });
        if (!reason) return;
        const r = await api(`/admin/workshop-items/${id}/ban`, {
          method: 'POST',
          body: { reason },
        });
        if (r.ok) {
          toast('已执行合规封禁');
          void renderCatalog(view, toolsEl, { tab: subTab });
        } else {
          toast(r.error || '封禁失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-unban-ws]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-unban-ws');
        const r = await api(`/admin/workshop-items/${id}/unban`, { method: 'POST', body: {} });
        if (r.ok) {
          toast('已解除封禁');
          void renderCatalog(view, toolsEl, { tab: subTab });
        } else {
          toast(r.error || '解封失败', 'danger');
        }
      };
    });
  };

  paint();

  if (opts.openNewPreset) {
    openVisualDrawer('preset', null);
  } else if (opts.openAclItem) {
    const aclTarget = items.find((x) => x.item === opts.openAclItem);
    if (aclTarget) openAclDrawer(aclTarget);
  }
  return items;
}
