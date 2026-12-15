import {
  api,
  bindChineseFilePicker,
  bindLiveSearchInput,
  closeDrawer,
  closeModal,
  confirmModal,
  copyText,
  esc,
  fmtBytes,
  fmtDateTime,
  fmtTime,
  helpTip,
  mountKvEditor,
  mountListEditor,
  openDrawer,
  openModal,
  openOneTimeTokenModal,
  renderChineseFilePickerHtml,
  switchPanel,
  toast,
  updatePendingBadge,
} from '../core.js';

let subTab = 'presets'; // 'apps' | 'presets' | 'skills' | 'mcps' | 'plugins' | 'mirrors' | 'reviews'
let catalogMode = 'full'; // 'full' | 'excludeMirrors' | 'mirrorsOnly'
let catalogKeyword = '';
let reviewFilter = 'all'; // 'all' | 'requests' | 'workshop'
let mirrorKind = 'pypi'; // 'pypi' | 'npm' | 'artifacts' | 'requests'
let mirrorKeyword = '';
let mirrorPypiCat = 'all';
let mirrorNpmCat = 'all';
let mirrorArtifactCat = 'all';
let mirrorReqFilter = 'all'; // 'all' | 'pending' | 'done'
let mirrorShowDeps = false;
let mirrorIncludeDsh = false;

const OPS_PYPI_CATEGORIES = [
  { id: 'data', label: '数据分析与表格' },
  { id: 'office', label: '文档与办公处理' },
  { id: 'web', label: 'Web 与接口开发' },
  { id: 'db', label: '数据库与存储' },
  { id: 'parse', label: '网络爬虫与解析' },
  { id: 'deps', label: '基础依赖库' },
];

const OPS_NPM_CATEGORIES = [
  { id: 'ui', label: 'UI 组件与图标' },
  { id: 'viz', label: '图表与可视化' },
  { id: 'office', label: '文档与表格' },
  { id: 'utils', label: '网络与工具函数' },
  { id: 'build', label: '构建与工程化' },
  { id: 'deps', label: '底层依赖库' },
];

const MIRROR_ECO_LABELS = {
  pypi: 'Python (pip)',
  npm: 'Node (npm)',
  artifacts: '驱动与工具包',
};

function catLabel(cat) {
  if (cat === 'app') return '业务应用';
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '技能';
  if (cat === 'mcp') return '工具连接器';
  if (cat === 'plugin') return '工作台插件';
  return '能力';
}

function categoryToSubTab(cat) {
  if (cat === 'app') return 'apps';
  if (cat === 'preset') return 'presets';
  if (cat === 'skill') return 'skills';
  if (cat === 'mcp') return 'mcps';
  if (cat === 'plugin') return 'plugins';
  return 'presets';
}

function formTagLabel(item) {
  const sp = (item && item.spec) || {};
  if (item.category === 'app' || item.category === 'plugin') {
    if (sp.managedService) return '全栈应用 (.tgz)';
    return item.source === 'builtin' ? '平台插件' : '标准插件 (.tgz)';
  }
  if (item.category === 'preset') {
    if (item.source_kind === 'app_bundle') return '随包专员';
    return item.source === 'builtin' ? '内置角色' : '定制专员';
  }
  if (item.category === 'skill') {
    const files = Array.isArray(sp.files) ? sp.files : [];
    const hasScript = files.some((f) =>
      /(?:^|\/)scripts\/|\.(?:py|sh|mjs|js|cjs|ts)$/i.test(String((f && f.path) || '')),
    );
    if (hasScript) return `复合脚本 (${files.length})`;
    if (files.length > 0 || String(sp.skill_md || '').includes('/api/help/assets/')) {
      return files.length > 0 ? `模板与资料 (${files.length})` : '图文规范';
    }
    return '纯规范';
  }
  if (item.category === 'mcp') {
    if (String(item.item || '').startsWith('open-svc-')) return 'HTTP 转 MCP';
    const tr = (sp.mcp && sp.mcp.transport) || sp.transport || 'streamable-http';
    return tr === 'stdio' ? '本地 stdio' : '远程 HTTP/SSE';
  }
  return '';
}

function encodeCatalogItemPath(rawItem) {
  return String(rawItem || '')
    .split('/')
    .map((seg) => encodeURIComponent(seg))
    .join('/');
}

function parseSkillMarkdownMeta(rawText) {
  const txt = String(rawText || '').trim();
  let title = '';
  let description = '';
  let body = txt;
  if (txt.startsWith('---')) {
    const endIdx = txt.indexOf('\n---', 3);
    if (endIdx > 0) {
      const fm = txt.slice(3, endIdx);
      const tMatch = fm.match(/(?:^|\n)(?:title|name)\s*:\s*([^\n]+)/);
      if (tMatch) title = tMatch[1].trim().replace(/^["']|["']$/g, '');
      const dMatch = fm.match(/(?:^|\n)description\s*:\s*([^\n]+)/);
      if (dMatch) description = dMatch[1].trim().replace(/^["']|["']$/g, '');
      body = txt.slice(endIdx + 4).trim();
    }
  }
  if (!title) {
    const hMatch = body.match(/^#+\s+([^\n]+)/m);
    if (hMatch) title = hMatch[1].trim();
  }
  return { title, description, body };
}

function parseMcpServersJsonText(rawText) {
  let obj;
  try {
    obj = JSON.parse(String(rawText || '').trim());
  } catch (err) {
    throw new Error(`JSON 格式不合法：${err.message}`);
  }
  if (!obj || typeof obj !== 'object') {
    throw new Error('请粘贴合法的 mcpServers JSON 对象');
  }
  const normalizeCfg = (srvName, srvCfg) => {
    if (!srvCfg || typeof srvCfg !== 'object') throw new Error(`服务 "${srvName}" 配置无效`);
    const cmd = String(srvCfg.command || '').trim();
    const url = String(srvCfg.url || srvCfg.serverUrl || '').trim();
    if (cmd && !url) {
      const args = Array.isArray(srvCfg.args) ? srvCfg.args.map((a) => String(a ?? '').trim()).filter(Boolean) : [];
      const env = srvCfg.env && typeof srvCfg.env === 'object' ? srvCfg.env : {};
      return {
        transport: 'stdio',
        title: String(srvName || srvCfg.name || srvCfg.title || '').trim(),
        command: cmd,
        args,
        env,
      };
    }
    if (!url) throw new Error(`服务 "${srvName}" 缺少 url 或 command 字段`);
    return {
      transport: 'streamable-http',
      title: String(srvName || srvCfg.name || srvCfg.title || '').trim(),
      url,
      headers: srvCfg.headers && typeof srvCfg.headers === 'object' ? srvCfg.headers : {},
    };
  };
  const servers = obj.mcpServers && typeof obj.mcpServers === 'object' ? obj.mcpServers : null;
  if (servers) {
    const entries = Object.entries(servers);
    if (!entries.length) throw new Error('mcpServers 对象中未包含任何服务条目');
    const [srvName, srvCfg] = entries[0];
    return normalizeCfg(srvName, srvCfg);
  }
  if (obj.command || obj.url || obj.serverUrl) {
    return normalizeCfg(obj.name || obj.title || '', obj);
  }
  throw new Error('未能识别 {"mcpServers": {...}} 或包含 url / command 的连接器配置');
}

function visSummary(item) {
  if (item.visibility_mode === 'public') return '全员公开';
  const cnt = (item.usernames || []).length;
  return cnt ? `指定人员 (${cnt} 人)` : '指定人员 (待勾选)';
}

export async function renderCatalog(view, toolsEl, opts = {}) {
  if (opts.mirrorsOnly === true) {
    catalogMode = 'mirrorsOnly';
  } else if (opts.excludeMirrors === true) {
    catalogMode = 'excludeMirrors';
  } else if (opts.mirrorsOnly === false && opts.excludeMirrors === false) {
    catalogMode = 'full';
  }
  if (opts.tab) {
    if (opts.tab === 'catalog') subTab = 'presets';
    else if (opts.tab === 'tools') subTab = 'skills';
    else if (opts.tab === 'mcp') subTab = 'mcps';
    else if (opts.tab === 'workshop') {
      subTab = 'reviews';
      reviewFilter = 'workshop';
    } else {
      subTab = opts.tab;
    }
  }
  if (catalogMode === 'mirrorsOnly') {
    subTab = 'mirrors';
  } else if (catalogMode === 'excludeMirrors' && subTab === 'mirrors') {
    subTab = 'presets';
  }
  if (opts.mirrorKind) {
    mirrorKind = opts.mirrorKind;
  }

  const needCatalog = catalogMode !== 'mirrorsOnly';
  const needMirrors = catalogMode !== 'excludeMirrors';
  const emptyRes = { ok: true, data: {} };

  const [catRes, reqRes, wsRes, openSvcRes, kbSpacesRes, pypiRes, npmRes, artRes, mreqRes] = await Promise.all([
    needCatalog ? api('/admin/catalog') : Promise.resolve(emptyRes),
    needCatalog ? api('/admin/publish-requests') : Promise.resolve(emptyRes),
    needCatalog ? api('/admin/workshop-items') : Promise.resolve(emptyRes),
    needCatalog ? api('/admin/open-services', { noCache: true }) : Promise.resolve(emptyRes),
    needCatalog ? api('/library/kb/spaces') : Promise.resolve(emptyRes),
    needMirrors ? api('/pypi/packages') : Promise.resolve(emptyRes),
    needMirrors ? api(mirrorIncludeDsh ? '/mirrors/npm?include_dsh=1' : '/mirrors/npm') : Promise.resolve(emptyRes),
    needMirrors ? api('/mirrors/artifacts') : Promise.resolve(emptyRes),
    needMirrors ? api('/mirrors/requests?all=1') : Promise.resolve(emptyRes),
  ]);
  const items = (catRes.data && catRes.data.items) || [];
  const requests = (reqRes.data && reqRes.data.requests) || [];
  const wsItems = (wsRes.data && wsRes.data.items) || [];
  const openServices = Array.isArray(openSvcRes.data?.services) ? openSvcRes.data.services : [];
  const publicKbSpaces = Array.isArray(kbSpacesRes.data?.spaces)
    ? kbSpacesRes.data.spaces.filter((sp) => sp && sp.source !== 'personal')
    : [];
  const openBindings = Array.isArray(openSvcRes.data?.capability_bindings) ? openSvcRes.data.capability_bindings : [];
  const mountableServices = openServices.filter((s) => s && s.mode === 'upstream_pool');
  const serviceMap = new Map(openServices.map((s) => [s.id, s]));

  if (opts.focusItem) {
    const focusTarget = items.find((x) => x.item === opts.focusItem);
    if (focusTarget) {
      subTab = categoryToSubTab(focusTarget.category);
      catalogKeyword = '';
    }
  }

  const getServiceHealthInfo = (sid) => {
    const svc = serviceMap.get(sid);
    if (sid === 'vision' && (!svc || svc.status === 'unconfigured')) {
      const visBind = openBindings.find((b) => b && b.slot_id === 'vision_ocr');
      if (visBind && visBind.target_type === 'model_tier') {
        return {
          id: sid,
          title: (svc && svc.title) || '通用视觉与 OCR',
          status: 'online',
          label: `${sid} · 复用模型`,
          tone: 'ok',
        };
      }
    }
    if (svc && svc.status === 'online') {
      return { id: sid, title: svc.title || sid, status: 'online', label: `${sid} · 在线`, tone: 'ok' };
    }
    if (svc && svc.mode === 'native') {
      return { id: sid, title: svc.title || sid, status: 'online', label: `${sid} · 内置`, tone: 'ok' };
    }
    return {
      id: sid,
      title: (svc && svc.title) || sid,
      status: 'unconfigured',
      label: `${sid} · 待配置地址（去配置 ↗）`,
      tone: 'warn',
    };
  };

  const renderReqServicesHtml = (selectedSet, attrName, selfServiceId = '') => {
    const optsList = mountableServices.filter((s) => s.id !== selfServiceId);
    if (!optsList.length) {
      return '<div class="q-subtle" style="padding:10px;">暂无可选基础引擎</div>';
    }
    return optsList
      .map((s) => {
        const info = getServiceHealthInfo(s.id);
        return `
          <label class="ops-org-item" style="justify-content:space-between;">
            <span style="display:inline-flex;align-items:center;gap:8px;min-width:0;">
              <input type="checkbox" ${attrName}="${esc(s.id)}" ${selectedSet.has(s.id) ? 'checked' : ''} />
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(s.title)} (<code>${esc(s.id)}</code>)</span>
            </span>
            <span class="q-tag" data-tone="${info.tone === 'ok' ? 'brand' : 'warn'}">${info.tone === 'ok' ? '已就绪' : '待配地址'}</span>
          </label>
        `;
      })
      .join('');
  };

  const filterCatalogRows = (rows) => {
    const kw = String(catalogKeyword || '').trim().toLowerCase();
    if (!kw) return rows;
    return rows.filter((it) => {
      const hay = [it.title, it.item, it.description, it.owner_dept, formTagLabel(it), catLabel(it.category)]
        .map((x) => String(x || '').toLowerCase())
        .join(' ');
      return hay.includes(kw);
    });
  };

  const pypiData = pypiRes.data || {};
  const npmData = npmRes.data || {};
  const artData = artRes.data || {};
  const mreqData = mreqRes.data || {};
  const pypiProjects = Array.isArray(pypiData.projects) ? pypiData.projects : [];
  const npmPackages = Array.isArray(npmData.packages) ? npmData.packages : [];
  const artifactItems = Array.isArray(artData.items) ? artData.items : [];
  const mirrorRequests = Array.isArray(mreqData.requests) ? mreqData.requests : [];
  const mirrorPendingCount = Number(
    mreqData.pending_count ?? mirrorRequests.filter((r) => r.status === 'pending').length,
  );
  const pypiCategories =
    Array.isArray(pypiData.categories) && pypiData.categories.length
      ? pypiData.categories
      : OPS_PYPI_CATEGORIES;
  const npmCategories =
    Array.isArray(npmData.categories) && npmData.categories.length
      ? npmData.categories
      : OPS_NPM_CATEGORIES;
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
  updatePendingBadge(pendingReqs.length + mirrorPendingCount);

  const appItems = items.filter((x) => x.category === 'app');
  const presetItems = items.filter((x) => x.category === 'preset');
  const skillItems = items.filter((x) => x.category === 'skill');
  const mcpItems = items.filter((x) => x.category === 'mcp');
  const pluginItems = items.filter((x) => x.category === 'plugin');

  const openServicesDrawer = async () => {
    const svcRes = await api('/admin/services');
    const services = (svcRes.data && svcRes.data.services) || [];

    openDrawer({
      eyebrow: '运营管控',
      title: '业务应用后端服务路由配置',
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:18px;">
          <div class="q-subtle">
            独立业务应用仓库通过登记后端服务地址接入平台统一鉴权与反向代理。
          </div>
          <form id="drawer-svc-form" class="ops-card ops-card--subtle" style="padding:16px;">
            <div style="font-weight:600;font-size:13.5px;">新增后端服务路由</div>
            <div class="ops-form-grid">
              <div class="q-field">
                <label class="q-field__label">服务标识</label>
                <input class="q-input" name="name" placeholder="例如 biz-app" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">中文名称（可选）</label>
                <input class="q-input" name="title" placeholder="例如 专项业务服务" />
              </div>
            </div>
            <div class="q-field">
              <label class="q-field__label">内网服务地址</label>
              <input class="q-input" name="url" placeholder="例如 http://biz-app:8100" required />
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
                  <th class="q-col-actions">操作</th>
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
                          <div class="q-actions">
                            <button type="button" class="q-btn q-btn--danger q-btn--sm" data-revoke-svc="${esc(s.name)}">吊销</button>
                          </div>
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

  const renderSidecarMediaRowsHtml = ({ demoVideoUrl, manualUrl, screenshots }) => `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
      <div style="min-width:0;flex:1;">
        <div style="font-size:13px;font-weight:500;">演示视频 (.mp4 / .webm)</div>
        <div class="q-subtle" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${demoVideoUrl ? `<a href="${esc(demoVideoUrl)}" target="_blank" rel="noopener">${esc(demoVideoUrl)}</a>` : '尚未上传演示视频'}</div>
      </div>
      <label class="q-btn q-btn--secondary q-btn--sm" style="cursor:pointer;">
        <span data-media-lbl="video">上传视频</span>
        <input type="file" data-media-inp="video" accept=".mp4,.webm" style="display:none;" />
      </label>
    </div>
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding-top:8px;border-top:1px solid var(--q-line);">
      <div style="min-width:0;flex:1;">
        <div style="font-size:13px;font-weight:500;">操作手册文档 (.pdf / .docx / .pptx)</div>
        <div class="q-subtle" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${manualUrl ? `<a href="${esc(manualUrl)}" target="_blank" rel="noopener">${esc(manualUrl)}</a>` : '尚未上传操作手册'}</div>
      </div>
      <label class="q-btn q-btn--secondary q-btn--sm" style="cursor:pointer;">
        <span data-media-lbl="manual">上传手册</span>
        <input type="file" data-media-inp="manual" accept=".pdf,.docx,.pptx,.md" style="display:none;" />
      </label>
    </div>
    <div style="display:flex;flex-direction:column;gap:8px;padding-top:8px;border-top:1px solid var(--q-line);">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <div>
          <div style="font-size:13px;font-weight:500;">界面截图（当前 ${screenshots.length} 张）</div>
          <div class="q-subtle">在能力目录与工作台工具箱详情抽屉中展示</div>
        </div>
        <label class="q-btn q-btn--secondary q-btn--sm" style="cursor:pointer;">
          <span data-media-lbl="screenshot">添加截图</span>
          <input type="file" data-media-inp="screenshot" accept=".png,.jpg,.jpeg,.webp" style="display:none;" />
        </label>
      </div>
      ${
        screenshots.length
          ? `<div style="display:flex;flex-wrap:wrap;gap:8px;">
              ${screenshots.map((u, idx) => `<a href="${esc(u)}" target="_blank" rel="noopener" class="q-tag">截图 ${idx + 1}</a>`).join('')}
            </div>`
          : ''
      }
    </div>
  `;

  const bindSidecarMediaHost = (hostEl, itemKey, mediaState) => {
    if (!hostEl || !itemKey) return;
    const render = () => {
      hostEl.innerHTML = renderSidecarMediaRowsHtml(mediaState);
      hostEl.querySelectorAll('[data-media-inp]').forEach((inp) => {
        inp.onchange = async () => {
          const kind = inp.getAttribute('data-media-inp');
          const f = inp.files && inp.files[0];
          inp.value = '';
          if (!f || !kind) return;
          const lbl = hostEl.querySelector(`[data-media-lbl="${kind}"]`);
          const orig = lbl ? lbl.textContent : '';
          if (lbl) lbl.textContent = '上传中…';
          const fd = new FormData();
          fd.append('kind', kind);
          fd.append('file', f);
          const r = await api(`/admin/catalog/${encodeCatalogItemPath(itemKey)}/media`, {
            method: 'POST',
            body: fd,
          });
          if (lbl) lbl.textContent = orig;
          if (!r.ok) {
            toast(r.error || '上传展陈媒体失败', 'danger');
            return;
          }
          const updated = r.data?.item || {};
          mediaState.demoVideoUrl = String(updated.demo_video_url ?? mediaState.demoVideoUrl);
          mediaState.manualUrl = String(updated.manual_url ?? mediaState.manualUrl);
          if (Array.isArray(updated.screenshots)) mediaState.screenshots = [...updated.screenshots];
          toast('展陈媒体已上传并自动挂载至目录（支持 HTTP 206 流式播放）');
          render();
        };
      });
    };
    render();
  };

  const openVisualDrawer = (category, editItem = null) => {
    const isPreset = category === 'preset';
    const isSkill = category === 'skill';
    const isMcp = category === 'mcp';
    const spec = (editItem && editItem.spec) || {};
    const p = spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;
    const isSystemAssistant = Boolean(
      isPreset && editItem && (editItem.item === 'preset-standard' || p.presetId === 'standard' || p.systemAgent),
    );
    const isNativePreset = Boolean(isPreset && editItem && editItem.source_kind === 'app_bundle');
    const sysPromptOptional = isSystemAssistant || isNativePreset;
    const mcpSpec = spec.mcp && typeof spec.mcp === 'object' ? spec.mcp : {};
    const isStdioMcp = isMcp && mcpSpec.transport === 'stdio';

    let selectedSkills = new Set(Array.isArray(p.skills) ? p.skills : []);
    let selectedMcps = new Set(
      (Array.isArray(p.mcps) ? p.mcps : []).filter((id) => id && id !== 'platform'),
    );
    let selectedKbSpaces = new Set(Array.isArray(p.kb_space_ids) ? p.kb_space_ids : []);
    let visMode = isSystemAssistant ? 'public' : (editItem && editItem.visibility_mode !== 'public' ? 'assigned' : 'public');
    let defEnabled = isSystemAssistant ? true : (editItem ? Boolean(editItem.default_enabled) : !isMcp);
    let pwEnabled = Boolean(p.playwright);
    let ptcEnabled = Boolean((editItem && editItem.ptc_enabled) || p.ptc_enabled);
    let ownerDept = String((editItem && editItem.owner_dept) || '');
    let ownerContact = String((editItem && editItem.owner_contact) || '');
    let demoVideoUrl = String((editItem && editItem.demo_video_url) || '');
    let manualUrl = String((editItem && editItem.manual_url) || '');
    let screenshots = Array.isArray(editItem && editItem.screenshots) ? [...editItem.screenshots] : [];
    const selfSvcId = isMcp && editItem && String(editItem.item || '').startsWith('open-svc-')
      ? String(editItem.item).slice('open-svc-'.length)
      : '';
    let selectedReqServices = new Set(Array.isArray(editItem && editItem.required_services) ? editItem.required_services : []);
    let skillArchiveB64 = '';
    let skillArchiveName = '';
    let readingArchive = false;
    const existingFiles = Array.isArray(spec.files) ? spec.files : [];
    let keepFileSet = new Set(existingFiles.map((f) => f.path));

    const existingHeadersObj =
      mcpSpec.headers && typeof mcpSpec.headers === 'object' ? mcpSpec.headers : {};
    const initialHeadersObj =
      Object.keys(existingHeadersObj).length || !isMcp || isStdioMcp || editItem
        ? existingHeadersObj
        : { Authorization: '' };

    const initStarterPrompts = Array.isArray(p.starterPrompts)
      ? p.starterPrompts.map((s) => String(s || '').trim()).filter(Boolean)
      : [];
    const rawSkillMd =
      typeof spec.skill_md === 'string' ? spec.skill_md.replace(/^---[\s\S]*?---\s*/, '').trim() : '';

    const candidateSkills = skillItems.map((sk) => ({ id: sk.item, title: sk.title }));
    for (const sid of selectedSkills) {
      if (sid && !candidateSkills.some((x) => x.id === sid)) {
        candidateSkills.push({ id: sid, title: sid });
      }
    }
    const candidateMcps = mcpItems.map((mc) => ({ id: mc.item, title: mc.title }));
    for (const mid of selectedMcps) {
      if (mid && !candidateMcps.some((x) => x.id === mid)) {
        candidateMcps.push({ id: mid, title: mid });
      }
    }

    const stdioArgsList = isStdioMcp && Array.isArray(mcpSpec.args)
      ? mcpSpec.args.map((s) => String(s ?? '').trim()).filter(Boolean)
      : [];
    const stdioEnvObj = isStdioMcp && mcpSpec.env && typeof mcpSpec.env === 'object' ? mcpSpec.env : {};

    let starterEditor = null;
    let mcpHdrEditor = null;
    let stdioArgsEditor = null;
    let stdioEnvEditor = null;

    openDrawer({
      eyebrow: isPreset
        ? '数字员工 · 配置与展陈'
        : isSkill
          ? '技能 · 配置与展陈'
          : '工具连接器 (MCP) · 配置与展陈',
      title: editItem
        ? `配置与展陈 · ${editItem.title}`
        : isPreset
          ? '新建官方数字员工'
          : isSkill
            ? '在线编写技能'
            : '新建工具连接器',
      size: 'm',
      html: `
        <form id="visual-catalog-form" style="display:flex;flex-direction:column;gap:16px;">
          ${
            isPreset
              ? `
            ${
              isSystemAssistant
                ? ''
                : `
            <div class="ops-card ops-card--subtle" style="padding:14px 16px;gap:10px;">
              <div style="font-size:13px;font-weight:600;">一句话智能生成岗位配置${helpTip('输入岗位需求一句话即可自动草拟头像、简介、开场提问、职责规范及推荐技能。')}</div>
              <div style="display:flex;gap:8px;">
                <input class="q-input" id="vis-ai-idea" placeholder="例如：每周核对巡检表并生成通报的专员" />
                <button type="button" class="q-btn q-btn--secondary q-btn--md" id="vis-ai-draft-btn">智能生成</button>
              </div>
            </div>
            `
            }
            <div style="display:grid;grid-template-columns:96px minmax(0,1fr) minmax(0,1fr);gap:12px;">
              <div class="q-field">
                <label class="q-field__label">单字头像</label>
                <input class="q-input" name="avatarChar" maxlength="1" value="${esc(p.avatarChar || p.avatar || (editItem ? editItem.title.slice(0, 1) : '专'))}" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">数字员工名称</label>
                <input class="q-input" name="title" value="${esc(editItem ? editItem.title : '')}" placeholder="例如：安全通报拟稿专员" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">职责头衔</label>
                <input class="q-input" name="roleTitle" value="${esc(p.roleTitle || '业务协作 · 专项助手')}" placeholder="例如：日常协作 · 综合助手" />
              </div>
            </div>
          `
              : `
            <div class="q-field">
              <label class="q-field__label">${isMcp ? '连接器名称' : `技能名称${isSkill ? '（上传标准 .md / 压缩包时可自动提取）' : ''}`}</label>
              <input class="q-input" name="title" value="${esc(editItem ? editItem.title : '')}" placeholder="${isMcp ? '例如：设备台账查询连接器' : '例如：周度运行简报编写规范'}" ${isSkill ? '' : 'required'} />
            </div>
          `
          }

          <div class="q-field">
            <label class="q-field__label">适用场景简介${helpTip('员工在工作台首页与工具箱看到的一句话说明；Skill 未填写时自动提取 SKILL.md 摘要。')}</label>
            <input class="q-input" name="description" value="${esc(editItem ? editItem.description : '')}" placeholder="用平实的一句话说明能帮员工解决什么任务" ${isSkill ? '' : 'required'} />
          </div>

          ${
            isPreset
              ? `
            <div class="q-field">
              <label class="q-field__label">典型开场提问${helpTip('空白新会话输入框下方展示的可点击推荐提问胶囊，建议 3~5 条，支持上下调序。')}</label>
              <div id="vis-starter-prompts-table"></div>
            </div>
            <div class="q-field">
              <label class="q-field__label">岗位职责与输出准则${helpTip(sysPromptOptional ? '留空时沿用系统默认基线准则；填写后将作为附加角色指令即时生效。' : '写明岗位目标、排版格式要求与数据核对边界。')}</label>
              <textarea class="q-textarea" name="systemPrompt" style="min-height:140px;" placeholder="${sysPromptOptional ? '可选：填写附加角色指令（留空则使用默认基线）…' : '分条写明岗位目标、排版格式要求与数据核对边界…'}" ${sysPromptOptional ? '' : 'required'}>${esc(p.systemPrompt || '')}</textarea>
            </div>
            <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;">
              <div class="q-field">
                <label class="q-field__label">关联技能${helpTip('随该数字员工默认自动挂载的技能。')}</label>
                <div class="ops-org-list" style="max-height:150px;">
                  ${
                    candidateSkills.length
                      ? candidateSkills
                          .map(
                            (sk) => `
                        <label class="ops-org-item">
                          <input type="checkbox" data-vis-skill="${esc(sk.id)}" ${selectedSkills.has(sk.id) ? 'checked' : ''} />
                          <span>${esc(sk.title)}</span>
                        </label>
                      `,
                          )
                          .join('')
                      : '<div class="q-subtle" style="padding:10px;">暂无可选技能</div>'
                  }
                </div>
              </div>
              <div class="q-field">
                <label class="q-field__label">关联服务连接器${helpTip('随该数字员工默认挂载的外部服务工具连接器。')}</label>
                <div class="ops-org-list" style="max-height:150px;">
                  ${
                    candidateMcps.length
                      ? candidateMcps
                          .map(
                            (mc) => `
                        <label class="ops-org-item">
                          <input type="checkbox" data-vis-mcp="${esc(mc.id)}" ${selectedMcps.has(mc.id) ? 'checked' : ''} />
                          <span>${esc(mc.title)}</span>
                        </label>
                      `,
                          )
                          .join('')
                      : '<div class="q-subtle" style="padding:10px;">暂无可选连接器</div>'
                  }
                </div>
              </div>
            </div>
            ${
              publicKbSpaces.length
                ? `
              <div class="q-field">
                <label class="q-field__label">绑定公共知识库空间${helpTip('勾选后，该数字员工回答规章制度与专业问题时将优先定向检索所选公司公共知识空间。')}</label>
                <div class="ops-org-list" style="max-height:130px;">
                  ${publicKbSpaces
                    .map(
                      (sp) => `
                    <label class="ops-org-item">
                      <input type="checkbox" data-vis-kb-space="${esc(sp.space_id)}" ${selectedKbSpaces.has(sp.space_id) ? 'checked' : ''} />
                      <span>${esc(sp.name || sp.space_id)}</span>
                    </label>
                  `,
                    )
                    .join('')}
                </div>
              </div>
            `
                : ''
            }
            <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 12px;border:1px solid var(--q-line);border-radius:var(--q-r-md);cursor:pointer;">
              <span style="font-size:13.5px;font-weight:500;">默认开启网页操作能力${helpTip('开启后可直接打开受控网页抓取信息，遇到登录页自动暂停由员工亲手登录。')}</span>
              <input type="checkbox" id="vis-pw-check" ${pwEnabled ? 'checked' : ''} />
            </label>
            <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 12px;border:1px solid var(--q-line);border-radius:var(--q-r-md);cursor:pointer;">
              <span style="font-size:13.5px;font-weight:500;">开启多工具并行加速${helpTip('允许在单轮沙箱内并行编排多步工具调用，提升复杂查表与批量核验效率。')}</span>
              <input type="checkbox" id="vis-ptc-check" ${ptcEnabled ? 'checked' : ''} />
            </label>
          `
              : isSkill
                ? `
            <div class="ops-card ops-card--subtle" style="padding:12px 14px;gap:8px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                <div style="font-size:13px;font-weight:600;">导入标准技能包 (.md / .zip)${helpTip('遵循 agentskills.io 规范：支持纯规范 SKILL.md、含 references/templates/assets 的模板包，或含 scripts/ 的复合脚本包。')}</div>
                <label class="q-btn q-btn--secondary q-btn--sm" style="cursor:pointer;">
                  <span id="vis-skill-zip-label">选择技能文件 (.md / .zip)</span>
                  <input type="file" accept=".md,.zip" id="vis-skill-zip-inp" style="display:none;" />
                </label>
              </div>
              ${
                existingFiles.length
                  ? `
                <div id="vis-existing-files-box" style="padding-top:6px;border-top:1px solid var(--q-line);display:flex;flex-direction:column;gap:4px;">
                  <div class="q-subtle">已托管附属文件（${existingFiles.length} 个，取消勾选可移除）：</div>
                  <div style="display:flex;flex-wrap:wrap;gap:8px;">
                    ${existingFiles
                      .map(
                        (f) => `
                      <label style="display:inline-flex;align-items:center;gap:4px;font-size:12px;padding:2px 8px;border:1px solid var(--q-line);border-radius:var(--q-r-sm);background:var(--q-surface-0);cursor:pointer;">
                        <input type="checkbox" data-keep-file="${esc(f.path)}" checked />
                        <code>${esc(f.path)}</code>
                      </label>
                    `,
                      )
                      .join('')}
                  </div>
                </div>
              `
                  : ''
              }
            </div>
            <div class="q-field">
              <label class="q-field__label">技能规范正文 (SKILL.md)${helpTip('纯规范技能可直接在此编写；若已选择 .zip 压缩包可留空由系统自动提取。')}</label>
              <textarea class="q-textarea" name="skill_md" style="min-height:200px;" placeholder="编写作业标准、审校清单、参考资料或附属脚本调用说明…">${esc(rawSkillMd)}</textarea>
            </div>
          `
                : isStdioMcp
                  ? `
            <div class="ops-card ops-card--subtle" style="padding:14px 16px;gap:12px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                <span style="font-size:13px;font-weight:600;">本地进程连接器 (stdio)${helpTip('遵循标准 mcpServers command / args / env 协议，在每个成员独立容器沙箱内直接拉起。')}</span>
                <span class="q-tag">实例沙箱内运行</span>
              </div>
              <div class="q-field">
                <label class="q-field__label">启动命令 (command)</label>
                <input class="q-input" name="stdioCommand" id="vis-stdio-cmd" value="${esc(mcpSpec.command || '')}" placeholder="例如：npx、uvx、python3 或 node" style="font-family:var(--q-font-mono);" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">命令参数 (args)</label>
                <div id="vis-stdio-args-list"></div>
              </div>
              <div class="q-field">
                <label class="q-field__label">环境变量 (env)${helpTip('敏感凭证单向掩码存储，保持 ****** 即沿用原值。')}</label>
                <div id="vis-stdio-env-list"></div>
              </div>
            </div>
          `
                  : `
            <div class="ops-card ops-card--subtle" style="padding:14px 16px;gap:12px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <div style="font-size:13px;font-weight:600;">远程 MCP 连接配置 (Streamable-HTTP / SSE)${helpTip('支持直接填入标准 MCP 服务地址，或粘贴 Claude/Cursor 格式 mcpServers JSON。')}</div>
                <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="vis-mcp-test-btn">一键测试连通并预览工具</button>
              </div>
              <details style="border:1px solid var(--q-line);border-radius:var(--q-r-sm);padding:8px 10px;background:var(--q-surface-0);">
                <summary style="cursor:pointer;font-size:12.5px;font-weight:500;">粘贴标准 mcpServers JSON 一键填入</summary>
                <div style="display:flex;flex-direction:column;gap:8px;padding-top:8px;">
                  <textarea class="q-textarea" id="vis-mcp-json-paste" rows="4" placeholder='{"mcpServers":{"my-tool":{"url":"http://10.x.x.x:8080/mcp","headers":{"Authorization":"Bearer ..."}}}}' style="font-family:var(--q-font-mono);font-size:12px;"></textarea>
                  <div style="display:flex;justify-content:flex-end;">
                    <button type="button" class="q-btn q-btn--secondary q-btn--xs" id="vis-mcp-json-apply">解析并填入表单</button>
                  </div>
                </div>
              </details>
              <div class="q-field">
                <label class="q-field__label">服务连接地址 (URL)</label>
                <input class="q-input" name="mcpUrl" id="vis-mcp-url" value="${esc(mcpSpec.url || '')}" placeholder="例如：http://10.20.30.50:8080/mcp" required />
              </div>
              <div class="q-field">
                <label class="q-field__label">鉴权请求头${helpTip('密钥单向掩码存储，留空或保持 ****** 即沿用已存密钥。')}</label>
                <div id="vis-mcp-headers-list"></div>
              </div>
              <div id="vis-mcp-test-result" hidden></div>
            </div>
          `
          }

          <div class="q-field" style="padding-top:8px;border-top:1px solid var(--q-line);">
            <label class="q-field__label">依赖的 HTTP 基础引擎${helpTip('声明该能力运行依赖的基础算力或业务服务，列表页将实时同步健康状态并支持一键跳转配置。')}</label>
            <div class="ops-org-list" style="max-height:150px;">
              ${renderReqServicesHtml(selectedReqServices, 'data-vis-req-svc', selfSvcId)}
            </div>
          </div>

          <div class="q-field" style="padding-top:8px;border-top:1px solid var(--q-line);">
            <label class="q-field__label">可见范围${helpTip('控制全员可见或仅限在「人员与权限」中获授权的成员可见；系统主助手固定全员可见。')}</label>
            <div class="q-seg" role="group" id="vis-scope-seg">
              <button type="button" class="q-seg__item" aria-pressed="${visMode === 'public'}" data-vmode="public">默认公开 (public)</button>
              ${
                isSystemAssistant
                  ? ''
                  : `<button type="button" class="q-seg__item" aria-pressed="${visMode === 'assigned'}" data-vmode="assigned">指定人员 (assigned)</button>`
              }
            </div>
          </div>

          <div id="vis-users-notice" ${visMode === 'assigned' && !isSystemAssistant ? '' : 'hidden'}>
            <div class="q-notice">
              <span>授权人员名单统一在「人员与权限 → 按能力批量选人」集中勾选（当前已有 ${Array.isArray(editItem?.usernames) ? editItem.usernames.length : 0} 人获权）。</span>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">归口部门（可选）</label>
              <input class="q-input" name="owner_dept" value="${esc(ownerDept)}" placeholder="例如 数字化工作部" />
            </div>
            <div class="q-field">
              <label class="q-field__label">联系人 / 运维群（可选）</label>
              <input class="q-input" name="owner_contact" value="${esc(ownerContact)}" placeholder="例如 张工 / 支撑群" />
            </div>
          </div>

          <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;cursor:${isSystemAssistant ? 'default' : 'pointer'};">
            <span style="font-size:13.5px;font-weight:500;">授权范围内默认启用${helpTip('启用后成员无需前往工具箱手动打开开关即可直接使用。')}</span>
            <input type="checkbox" id="vis-def-enabled" ${defEnabled ? 'checked' : ''} ${isSystemAssistant ? 'disabled' : ''} />
          </label>

          ${
            editItem
              ? `
            <details class="ops-zero-details" style="margin-top:4px;">
              <summary>
                <span>旁路展陈媒体（视频 / 手册 / 截图）${helpTip('控制面侧挂管理演示视频、操作手册与截图，支持 HTTP 206 流式播放，不侵入标准包结构。')}</span>
                <span class="q-subtle">${demoVideoUrl || manualUrl || screenshots.length ? '已配置媒体 ›' : '展开上传 ›'}</span>
              </summary>
              <div id="vis-sidecar-media-host" style="display:flex;flex-direction:column;gap:12px;padding-top:10px;"></div>
            </details>
          `
              : ''
          }
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="vis-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="vis-submit">保存并发布</button>
      `,
      onMount: (root) => {
        const form = root.querySelector('#visual-catalog-form');
        root.querySelector('#vis-cancel').onclick = closeDrawer;
        if (isPreset) {
          starterEditor = mountListEditor(
            root.querySelector('#vis-starter-prompts-table'),
            initStarterPrompts,
            {
              colLabel: '开场提问语句',
              addLabel: '添加开场提问',
              placeholder: '例如：帮我整理一份项目周报范例',
              emptyText: '暂无开场提问，点击下方添加',
              maxRows: 8,
            },
          );
        }
        if (isMcp && isStdioMcp) {
          stdioArgsEditor = mountListEditor(
            root.querySelector('#vis-stdio-args-list'),
            stdioArgsList,
            {
              colLabel: '参数值',
              addLabel: '添加启动参数',
              placeholder: '例如 -y 或 @modelcontextprotocol/server-memory',
              emptyText: '暂无参数，点击下方添加',
            },
          );
          stdioEnvEditor = mountKvEditor(
            root.querySelector('#vis-stdio-env-list'),
            stdioEnvObj,
            {
              keyLabel: '变量名',
              valLabel: '变量值',
              addLabel: '添加环境变量',
              keyPlaceholder: '例如 API_TOKEN',
              valPlaceholder: '变量值',
              emptyText: '暂无环境变量',
            },
          );
        }
        if (isMcp && !isStdioMcp) {
          mcpHdrEditor = mountKvEditor(
            root.querySelector('#vis-mcp-headers-list'),
            initialHeadersObj,
            {
              keyLabel: 'Header 名称',
              valLabel: 'Header 值',
              addLabel: '添加请求头',
              keyPlaceholder: '例如 Authorization',
              valPlaceholder: '例如 Bearer sk-xxx',
            },
          );
        }

        if (editItem) {
          bindSidecarMediaHost(root.querySelector('#vis-sidecar-media-host'), editItem.item, {
            demoVideoUrl,
            manualUrl,
            screenshots,
          });
        }

        root.querySelectorAll('[data-vis-req-svc]').forEach((cb) => {
          cb.onchange = () => {
            const sid = cb.getAttribute('data-vis-req-svc');
            if (cb.checked) selectedReqServices.add(sid);
            else selectedReqServices.delete(sid);
          };
        });

        root.querySelectorAll('[data-vis-skill]').forEach((cb) => {
          cb.onchange = () => {
            const sid = cb.getAttribute('data-vis-skill');
            if (cb.checked) selectedSkills.add(sid);
            else selectedSkills.delete(sid);
          };
        });
        root.querySelectorAll('[data-vis-mcp]').forEach((cb) => {
          cb.onchange = () => {
            const mid = cb.getAttribute('data-vis-mcp');
            if (cb.checked) selectedMcps.add(mid);
            else selectedMcps.delete(mid);
          };
        });
        root.querySelectorAll('[data-vis-kb-space]').forEach((cb) => {
          cb.onchange = () => {
            const spId = cb.getAttribute('data-vis-kb-space');
            if (cb.checked) selectedKbSpaces.add(spId);
            else selectedKbSpaces.delete(spId);
          };
        });
        root.querySelectorAll('[data-keep-file]').forEach((cb) => {
          cb.onchange = () => {
            const fp = cb.getAttribute('data-keep-file');
            if (cb.checked) keepFileSet.add(fp);
            else keepFileSet.delete(fp);
          };
        });

        root.querySelector('#vis-pw-check')?.addEventListener('change', (e) => {
          pwEnabled = e.target.checked;
        });
        root.querySelector('#vis-ptc-check')?.addEventListener('change', (e) => {
          ptcEnabled = e.target.checked;
        });
        root.querySelector('#vis-def-enabled')?.addEventListener('change', (e) => {
          defEnabled = e.target.checked;
        });

        root.querySelector('#vis-skill-zip-inp')?.addEventListener('change', async (e) => {
          const f = e.target.files && e.target.files[0];
          if (!f) return;
          skillArchiveName = f.name;
          readingArchive = true;
          const lbl = root.querySelector('#vis-skill-zip-label');
          if (lbl) lbl.textContent = `已选择：${f.name}`;
          const existBox = root.querySelector('#vis-existing-files-box');
          if (existBox) existBox.hidden = true;
          const titleInp = form.querySelector('[name="title"]');
          const descInp = form.querySelector('[name="description"]');
          const mdInp = form.querySelector('[name="skill_md"]');
          if (/\.md$/i.test(f.name)) {
            try {
              const rawTxt = await f.text();
              const meta = parseSkillMarkdownMeta(rawTxt);
              if (titleInp && !titleInp.value.trim()) {
                titleInp.value = meta.title || f.name.replace(/\.md$/i, '');
              }
              if (descInp && !descInp.value.trim() && meta.description) {
                descInp.value = meta.description;
              }
              if (mdInp && !mdInp.value.trim()) {
                mdInp.value = rawTxt;
              }
            } catch {
              // ignore text decode fallback
            }
          } else if (titleInp && !titleInp.value.trim()) {
            titleInp.value = f.name.replace(/\.(tar\.gz|tgz|zip|md)$/i, '');
          }
          const reader = new FileReader();
          reader.onload = () => {
            skillArchiveB64 = String(reader.result || '').split(',')[1] || '';
            readingArchive = false;
          };
          reader.onerror = () => {
            readingArchive = false;
            toast('读取技能包失败，请重新选择文件', 'danger');
          };
          reader.readAsDataURL(f);
        });

        if (isMcp && !isStdioMcp) {
          root.querySelector('#vis-mcp-json-apply')?.addEventListener('click', () => {
            const rawJson = root.querySelector('#vis-mcp-json-paste')?.value || '';
            try {
              const parsed = parseMcpServersJsonText(rawJson);
              if (parsed.transport === 'stdio') {
                toast('该条目为远程 HTTP 连接器；如需接入本地命令进程请点击右上角「+ 新建连接器 → 本地进程 MCP (stdio)」', 'warn');
                return;
              }
              const tInp = form.querySelector('[name="title"]');
              const uInp = root.querySelector('#vis-mcp-url');
              if (tInp && parsed.title && !tInp.value.trim()) tInp.value = parsed.title;
              if (uInp && parsed.url) uInp.value = parsed.url;
              if (mcpHdrEditor && Object.keys(parsed.headers).length) {
                mcpHdrEditor.setObject({ ...mcpHdrEditor.getObject(), ...parsed.headers });
              }
              toast('已从 mcpServers JSON 自动填入连接器参数');
            } catch (err) {
              toast(err.message || '解析失败', 'danger');
            }
          });
          root.querySelector('#vis-mcp-test-btn')?.addEventListener('click', async (ev) => {
            const urlVal = String(root.querySelector('#vis-mcp-url')?.value || '').trim();
            if (!urlVal) {
              toast('请先填写服务连接地址 URL', 'warn');
              root.querySelector('#vis-mcp-url')?.focus();
              return;
            }
            const btn = ev.currentTarget;
            const resBox = root.querySelector('#vis-mcp-test-result');
            btn.disabled = true;
            btn.textContent = '正在探测…';
            if (resBox) {
              resBox.hidden = false;
              resBox.innerHTML = `<div class="q-subtle">正在执行服务握手与工具列表探测…</div>`;
            }
            const r = await api('/admin/catalog/test-mcp', {
              method: 'POST',
              body: {
                url: urlVal,
                headers: mcpHdrEditor ? mcpHdrEditor.getObject() : {},
                ...(editItem ? { item: editItem.item } : {}),
              },
            });
            btn.disabled = false;
            btn.textContent = '一键测试连通并预览工具';
            if (!resBox) return;
            if (!r.ok) {
              resBox.innerHTML = `<div style="padding:10px 12px;border-radius:var(--q-r-sm);background:var(--q-danger-bg);color:var(--q-danger);font-size:12.5px;">连通探测未通过：${esc(r.error || '未知错误')}</div>`;
              return;
            }
            const tools = Array.isArray(r.data.tools) ? r.data.tools : [];
            const srv = (r.data.server_info && r.data.server_info.name) ? ` · 服务 ${esc(r.data.server_info.name)}` : '';
            resBox.innerHTML = `
              <div style="padding:10px 12px;border-radius:var(--q-r-sm);border:1px solid var(--q-line);background:var(--q-surface-0);display:flex;flex-direction:column;gap:6px;">
                <div style="font-size:12.5px;font-weight:600;color:var(--q-brand-text,var(--q-brand));">
                  连接成功（耗时 ${Number(r.data.ms || 0)} ms${srv} · 发现 ${tools.length} 个工具）
                </div>
                ${
                  tools.length
                    ? `<div style="display:flex;flex-wrap:wrap;gap:6px;">${tools
                        .map(
                          (t) =>
                            `<span class="q-tag" title="${esc(t.description || t.name)}"><code>${esc(t.name)}</code></span>`,
                        )
                        .join('')}</div>`
                    : `<div class="q-subtle">握手成功，该服务当前返回 0 个工具</div>`
                }
              </div>
            `;
          });
        }

        root.querySelectorAll('[data-vmode]').forEach((btn) => {
          btn.onclick = () => {
            visMode = btn.getAttribute('data-vmode');
            root.querySelectorAll('[data-vmode]').forEach((b) => {
              b.setAttribute('aria-pressed', b.getAttribute('data-vmode') === visMode ? 'true' : 'false');
            });
            const noticeBox = root.querySelector('#vis-users-notice');
            if (noticeBox) noticeBox.hidden = visMode !== 'assigned';
          };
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
          if (Array.isArray(d.starterPrompts) && d.starterPrompts.length && starterEditor) {
            starterEditor.setValues(d.starterPrompts);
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
          if (!title && !(isSkill && skillArchiveB64)) {
            toast('请填写名称', 'warn');
            return;
          }
          const unameArr = Array.isArray(editItem?.usernames) ? [...editItem.usernames] : [];
          const payload = {
            category,
            ...(editItem ? { item: editItem.item } : {}),
            title,
            description,
            visibility_mode: visMode,
            usernames: unameArr,
            default_enabled: defEnabled,
            owner_dept: String(fd.get('owner_dept') || '').trim(),
            owner_contact: String(fd.get('owner_contact') || '').trim(),
            ptc_enabled: ptcEnabled,
            required_services: Array.from(selectedReqServices),
          };
          if (isPreset) {
            const sysPrompt = String(fd.get('systemPrompt') || '').trim();
            if (!sysPrompt && !sysPromptOptional) {
              toast('请填写岗位职责与输出准则', 'warn');
              return;
            }
            payload.avatarChar = String(fd.get('avatarChar') || title.slice(0, 1) || '专').trim().slice(0, 1);
            payload.roleTitle = String(fd.get('roleTitle') || '').trim();
            payload.systemPrompt = sysPrompt;
            payload.starterPrompts = starterEditor ? starterEditor.getValues() : [];
            payload.skills = Array.from(selectedSkills);
            payload.mcps = ['platform', ...Array.from(selectedMcps)];
            payload.kb_space_ids = Array.from(selectedKbSpaces);
            payload.playwright = pwEnabled;
          } else if (isSkill) {
            const skillMd = String(fd.get('skill_md') || '').trim();
            if (!skillMd && !skillArchiveB64) {
              toast('请编写技能规范正文或选择技能文件（.md / .zip）', 'warn');
              return;
            }
            payload.skill_md = skillMd;
            if (skillArchiveB64) {
              payload.archive_b64 = skillArchiveB64;
              payload.filename = skillArchiveName;
            } else if (existingFiles.length) {
              payload.keep_files = Array.from(keepFileSet);
            }
          } else if (isStdioMcp) {
            const cmdVal = String(fd.get('stdioCommand') || '').trim();
            if (!cmdVal) {
              toast('请填写 stdio 启动命令 (command)', 'warn');
              return;
            }
            payload.transport = 'stdio';
            payload.command = cmdVal;
            payload.args = stdioArgsEditor ? stdioArgsEditor.getValues() : [];
            payload.env = stdioEnvEditor ? stdioEnvEditor.getObject() : {};
          } else {
            const urlVal = String(fd.get('mcpUrl') || '').trim();
            if (!urlVal) {
              toast('请填写远程连接器的服务地址 URL', 'warn');
              return;
            }
            payload.transport = 'streamable-http';
            payload.url = urlVal;
            payload.headers = mcpHdrEditor ? mcpHdrEditor.getObject() : {};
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
            void renderCatalog(view, toolsEl, { tab: categoryToSubTab(category) });
          } else {
            toast(r.error || '保存失败', 'danger');
          }
        };
      },
    });
  };

  const openMcpOnboardingDrawer = async ({ initialMode = 'remote', preselectServiceId = '' } = {}) => {
    let mode = ['remote', 'stdio', 'openapi'].includes(initialMode) ? initialMode : 'remote';
    let svcList = [];
    let parsedEndpoints = [];
    let selectedSvcId = String(preselectServiceId || '').trim();
    if (mode === 'openapi' || selectedSvcId) {
      const sRes = await api('/admin/open-services', { noCache: true });
      svcList = (Array.isArray(sRes.data?.services) ? sRes.data.services : []).filter(
        (s) => s && s.mode === 'upstream_pool' && s.id !== 'decision',
      );
    }

    openDrawer({
      eyebrow: 'MCP 工具连接器',
      title: '新建 / 接入工具连接器',
      size: 'l',
      html: `
        <div style="display:flex;flex-direction:column;gap:16px;" data-testid="ops-mcp-onboarding-drawer">
          <div class="q-seg" role="tablist" aria-label="MCP 接入方式">
            <button type="button" class="q-seg__item" aria-pressed="${mode === 'remote'}" data-mcp-mode="remote">远程 MCP (HTTP/SSE)</button>
            <button type="button" class="q-seg__item" aria-pressed="${mode === 'stdio'}" data-mcp-mode="stdio">本地进程 MCP (stdio)</button>
            <button type="button" class="q-seg__item" aria-pressed="${mode === 'openapi'}" data-mcp-mode="openapi">OpenAPI / HTTP 转 MCP</button>
          </div>

          <div data-mcp-pane="remote" ${mode === 'remote' ? '' : 'hidden'} style="display:flex;flex-direction:column;gap:12px;">
            <details style="border:1px solid var(--q-line);border-radius:var(--q-r-md);padding:10px 12px;background:var(--q-surface-0);" data-testid="mcp-json-paste-box">
              <summary style="cursor:pointer;font-size:13px;font-weight:600;">粘贴标准 mcpServers JSON 一键填入</summary>
              <div style="display:flex;flex-direction:column;gap:8px;padding-top:8px;">
                <textarea class="q-textarea" id="onb-mcp-json-inp" rows="4" placeholder='{"mcpServers":{"device-api":{"url":"http://10.x.x.x:8080/mcp","headers":{"Authorization":"Bearer ..."}}}}' style="font-family:var(--q-font-mono);font-size:12px;"></textarea>
                <div style="display:flex;justify-content:flex-end;">
                  <button type="button" class="q-btn q-btn--secondary q-btn--xs" id="onb-mcp-json-btn">解析并填入</button>
                </div>
              </div>
            </details>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
              <div class="q-field">
                <label class="q-field__label">连接器名称</label>
                <input class="q-input" id="onb-mcp-title" placeholder="例如：设备台账查询连接器" />
              </div>
              <div class="q-field">
                <label class="q-field__label">用途简介</label>
                <input class="q-input" id="onb-mcp-desc" placeholder="一句话说明该工具集能力" />
              </div>
            </div>

            <div class="q-field">
              <label class="q-field__label">远程 MCP 地址 (Streamable-HTTP / SSE URL)</label>
              <div style="display:flex;gap:8px;">
                <input class="q-input" id="onb-mcp-url" placeholder="http://10.x.x.x:8080/mcp" style="flex:1;font-family:var(--q-font-mono);" />
                <button type="button" class="q-btn q-btn--secondary q-btn--md" id="onb-mcp-probe-btn">测试连通</button>
              </div>
            </div>

            <div class="q-field">
              <label class="q-field__label">鉴权请求头 (可选)</label>
              <div id="onb-mcp-headers-host"></div>
            </div>

            <div id="onb-mcp-probe-result" hidden></div>

            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" data-onb-close>取消</button>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="onb-mcp-save-remote">保存并上架连接器</button>
            </div>
          </div>

          <div data-mcp-pane="stdio" ${mode === 'stdio' ? '' : 'hidden'} style="display:flex;flex-direction:column;gap:12px;">
            <details style="border:1px solid var(--q-line);border-radius:var(--q-r-md);padding:10px 12px;background:var(--q-surface-0);" data-testid="mcp-stdio-json-paste-box">
              <summary style="cursor:pointer;font-size:13px;font-weight:600;">粘贴标准 mcpServers JSON 一键填入</summary>
              <div style="display:flex;flex-direction:column;gap:8px;padding-top:8px;">
                <textarea class="q-textarea" id="onb-stdio-json-inp" rows="4" placeholder='{"mcpServers":{"memory":{"command":"npx","args":["-y","@modelcontextprotocol/server-memory"],"env":{"API_TOKEN":"..."}}}}' style="font-family:var(--q-font-mono);font-size:12px;"></textarea>
                <div style="display:flex;justify-content:flex-end;">
                  <button type="button" class="q-btn q-btn--secondary q-btn--xs" id="onb-stdio-json-btn">解析并填入</button>
                </div>
              </div>
            </details>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
              <div class="q-field">
                <label class="q-field__label">连接器名称</label>
                <input class="q-input" id="onb-stdio-title" placeholder="例如：知识图谱记忆连接器" />
              </div>
              <div class="q-field">
                <label class="q-field__label">用途简介</label>
                <input class="q-input" id="onb-stdio-desc" placeholder="一句话说明该本地命令行工具集能力" />
              </div>
            </div>

            <div class="q-field">
              <label class="q-field__label">启动命令 (command)${helpTip('遵循 MCP stdio 标准协议，直接填写容器沙箱内可执行程序（如 npx、uvx、python3、node 等），运行时自动下发并受环境变量白名单保护。')}</label>
              <input class="q-input" id="onb-stdio-cmd" placeholder="例如：npx、uvx、python3 或 node" style="font-family:var(--q-font-mono);" />
            </div>

            <div class="q-field">
              <label class="q-field__label">命令参数 (args)</label>
              <div id="onb-stdio-args-host"></div>
            </div>

            <div class="q-field">
              <label class="q-field__label">环境变量 (env)</label>
              <div id="onb-stdio-env-host"></div>
            </div>

            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" data-onb-close>取消</button>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="onb-mcp-save-stdio">保存并上架连接器</button>
            </div>
          </div>

          <div data-mcp-pane="openapi" ${mode === 'openapi' ? '' : 'hidden'} style="display:flex;flex-direction:column;gap:12px;">
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
              <div class="q-field">
                <label class="q-field__label">关联已有 HTTP 服务或新建</label>
                <select class="q-input" id="onb-oa-svc-sel">
                  <option value="__new__">+ 新建独立 HTTP 转 MCP 服务</option>
                  ${svcList
                    .map((s) => `<option value="${esc(s.id)}" ${s.id === selectedSvcId ? 'selected' : ''}>${esc(s.title)} (${esc(s.id)})</option>`)
                    .join('')}
                </select>
              </div>
              <div class="q-field">
                <label class="q-field__label">服务英文标识 (Service ID)</label>
                <input class="q-input" id="onb-oa-id" value="${esc(selectedSvcId)}" placeholder="例如：seal-verify" style="font-family:var(--q-font-mono);" />
              </div>
            </div>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
              <div class="q-field">
                <label class="q-field__label">连接器展示名称</label>
                <input class="q-input" id="onb-oa-title" placeholder="例如：电子签章验真工具集" />
              </div>
              <div class="q-field">
                <label class="q-field__label">后端基础地址 (URL)</label>
                <input class="q-input" id="onb-oa-url" placeholder="http://10.x.x.x:8090" style="font-family:var(--q-font-mono);" />
              </div>
            </div>

            <div class="q-field">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                <label class="q-field__label">粘贴 OpenAPI 3.0/3.1 (JSON/YAML) 或 cURL</label>
                <button type="button" class="q-btn q-btn--secondary q-btn--xs" id="onb-oa-parse-btn">解析规范并预览 MCP 工具</button>
              </div>
              <textarea class="q-textarea" id="onb-oa-raw" rows="6" placeholder='粘贴 OpenAPI 3.x JSON/YAML 或 curl -X POST https://... 命令' style="font-family:var(--q-font-mono);font-size:12px;"></textarea>
            </div>

            <div id="onb-oa-preview-slot" class="ops-card ops-card--subtle" style="padding:12px 14px;display:none;flex-direction:column;gap:8px;"></div>

            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" data-onb-close>取消</button>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="onb-oa-publish-btn">编译并上架为 MCP 连接器</button>
            </div>
          </div>
        </div>
      `,
      onMount: (root) => {
        root.querySelectorAll('[data-onb-close]').forEach((b) => {
          b.onclick = closeDrawer;
        });
        const hdrEditor = mountKvEditor(root.querySelector('#onb-mcp-headers-host'), { Authorization: '' }, {
          keyLabel: 'Header 名称',
          valLabel: 'Header 值',
          addLabel: '添加请求头',
          emptyText: '暂无请求头',
        });
        const stdioArgsEditor = mountListEditor(root.querySelector('#onb-stdio-args-host'), [], {
          colLabel: '参数值',
          addLabel: '添加启动参数',
          placeholder: '例如 -y 或 @modelcontextprotocol/server-memory',
          emptyText: '暂无参数，点击下方添加',
        });
        const stdioEnvEditor = mountKvEditor(root.querySelector('#onb-stdio-env-host'), {}, {
          keyLabel: '变量名',
          valLabel: '变量值',
          addLabel: '添加环境变量',
          keyPlaceholder: '例如 API_TOKEN',
          valPlaceholder: '变量值',
          emptyText: '暂无环境变量',
        });

        const oaSvcSel = root.querySelector('#onb-oa-svc-sel');
        const oaIdInp = root.querySelector('#onb-oa-id');
        const oaTitleInp = root.querySelector('#onb-oa-title');
        const oaUrlInp = root.querySelector('#onb-oa-url');
        const oaPreviewSlot = root.querySelector('#onb-oa-preview-slot');

        const switchOnbMode = async (nextMode) => {
          mode = nextMode;
          root.querySelectorAll('[data-mcp-mode]').forEach((b) => {
            b.setAttribute('aria-pressed', b.getAttribute('data-mcp-mode') === mode ? 'true' : 'false');
          });
          root.querySelectorAll('[data-mcp-pane]').forEach((p) => {
            p.hidden = p.getAttribute('data-mcp-pane') !== mode;
          });
          if (mode === 'openapi') await ensureSvcDropdownLoaded();
        };

        const fillFromSvc = (sid) => {
          const found = svcList.find((x) => x.id === sid);
          if (!found) {
            if (oaIdInp) oaIdInp.disabled = false;
            return;
          }
          if (oaIdInp) {
            oaIdInp.value = found.id;
            oaIdInp.disabled = true;
          }
          if (oaTitleInp && !oaTitleInp.value.trim()) oaTitleInp.value = found.title || found.id;
          if (oaUrlInp && !oaUrlInp.value.trim() && Array.isArray(found.urls) && found.urls.length) {
            oaUrlInp.value = found.urls[0];
          }
          if (Array.isArray(found.endpoints) && found.endpoints.length) {
            parsedEndpoints = found.endpoints.map((ep) => ({ ...ep }));
            paintOaPreview();
          }
        };

        const paintOaPreview = () => {
          if (!oaPreviewSlot) return;
          if (!parsedEndpoints.length) {
            oaPreviewSlot.style.display = 'none';
            return;
          }
          oaPreviewSlot.style.display = 'flex';
          const sidSlug = String(oaIdInp?.value || 'svc').trim().toLowerCase() || 'svc';
          oaPreviewSlot.innerHTML = `
            <div style="font-size:12.5px;font-weight:600;color:var(--q-text-1);">已解析 ${parsedEndpoints.length} 个 MCP 工具预览：</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              ${parsedEndpoints
                .slice(0, 20)
                .map(
                  (ep) =>
                    `<span class="q-tag" title="${esc(ep.summary || ep.path)}"><code>${esc(sidSlug)}__${esc(ep.operation_id || ep.path)}</code></span>`,
                )
                .join('')}
            </div>
          `;
        };

        const ensureSvcDropdownLoaded = async () => {
          if (svcList.length || !oaSvcSel) return;
          const sRes = await api('/admin/open-services', { noCache: true });
          svcList = (Array.isArray(sRes.data?.services) ? sRes.data.services : []).filter(
            (s) => s && s.mode === 'upstream_pool' && s.id !== 'decision',
          );
          oaSvcSel.innerHTML = `
            <option value="__new__">+ 新建独立 HTTP 转 MCP 服务</option>
            ${svcList
              .map((s) => `<option value="${esc(s.id)}" ${s.id === selectedSvcId ? 'selected' : ''}>${esc(s.title)} (${esc(s.id)})</option>`)
              .join('')}
          `;
          if (selectedSvcId) fillFromSvc(selectedSvcId);
        };

        if (selectedSvcId) fillFromSvc(selectedSvcId);

        oaSvcSel?.addEventListener('change', () => {
          const val = oaSvcSel.value;
          if (val === '__new__') {
            if (oaIdInp) {
              oaIdInp.disabled = false;
              oaIdInp.value = '';
            }
            if (oaTitleInp) oaTitleInp.value = '';
            if (oaUrlInp) oaUrlInp.value = '';
            parsedEndpoints = [];
            paintOaPreview();
          } else {
            fillFromSvc(val);
          }
        });

        root.querySelectorAll('[data-mcp-mode]').forEach((btn) => {
          btn.onclick = async () => {
            await switchOnbMode(btn.getAttribute('data-mcp-mode') || 'remote');
          };
        });

        const applyMcpJsonText = async (rawText) => {
          try {
            const parsed = parseMcpServersJsonText(rawText);
            if (parsed.transport === 'stdio') {
              await switchOnbMode('stdio');
              const tEl = root.querySelector('#onb-stdio-title');
              const cEl = root.querySelector('#onb-stdio-cmd');
              if (tEl && parsed.title) tEl.value = parsed.title;
              if (cEl && parsed.command) cEl.value = parsed.command;
              stdioArgsEditor.setValues(parsed.args || []);
              stdioEnvEditor.setObject(parsed.env || {});
              toast('已识别为 stdio 本地进程配置并填入参数');
            } else {
              await switchOnbMode('remote');
              const tEl = root.querySelector('#onb-mcp-title');
              const uEl = root.querySelector('#onb-mcp-url');
              if (tEl && parsed.title) tEl.value = parsed.title;
              if (uEl && parsed.url) uEl.value = parsed.url;
              if (Object.keys(parsed.headers || {}).length) hdrEditor.setObject(parsed.headers);
              toast('已从 mcpServers JSON 填入参数');
            }
          } catch (err) {
            toast(err.message || 'JSON 解析失败', 'danger');
          }
        };

        root.querySelector('#onb-mcp-json-btn')?.addEventListener('click', () => {
          void applyMcpJsonText(root.querySelector('#onb-mcp-json-inp')?.value || '');
        });

        root.querySelector('#onb-stdio-json-btn')?.addEventListener('click', () => {
          void applyMcpJsonText(root.querySelector('#onb-stdio-json-inp')?.value || '');
        });

        root.querySelector('#onb-mcp-probe-btn')?.addEventListener('click', async (ev) => {
          const urlVal = String(root.querySelector('#onb-mcp-url')?.value || '').trim();
          const resBox = root.querySelector('#onb-mcp-probe-result');
          if (!urlVal) {
            toast('请先填写 MCP URL', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '探测中…';
          const r = await api('/admin/catalog/test-mcp', {
            method: 'POST',
            body: { url: urlVal, headers: hdrEditor.getObject() },
          });
          btn.disabled = false;
          btn.textContent = '测试连通';
          if (!resBox) return;
          resBox.hidden = false;
          if (!r.ok) {
            resBox.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(r.error || '连接失败')}</div></div>`;
            return;
          }
          const tools = Array.isArray(r.data?.tools) ? r.data.tools : [];
          resBox.innerHTML = `
            <div class="ops-card ops-card--subtle" style="padding:10px 12px;display:flex;flex-direction:column;gap:6px;">
              <div style="font-size:12.5px;font-weight:600;color:var(--q-brand-text);">
                连接成功（${esc(r.data?.ms ?? 0)} ms · 发现 ${tools.length} 个工具）
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">
                ${tools.map((t) => `<span class="q-tag"><code>${esc(t.name)}</code></span>`).join('')}
              </div>
            </div>
          `;
        });

        root.querySelector('#onb-mcp-save-remote')?.addEventListener('click', async (ev) => {
          const title = String(root.querySelector('#onb-mcp-title')?.value || '').trim();
          const description = String(root.querySelector('#onb-mcp-desc')?.value || '').trim();
          const url = String(root.querySelector('#onb-mcp-url')?.value || '').trim();
          if (!title || !url) {
            toast('请填写连接器名称与远程 URL', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          const r = await api('/admin/catalog/visual', {
            method: 'POST',
            body: {
              category: 'mcp',
              transport: 'streamable-http',
              title,
              description,
              url,
              headers: hdrEditor.getObject(),
              visibility_mode: 'public',
              default_enabled: false,
            },
          });
          btn.disabled = false;
          if (!r.ok) {
            toast(r.error || '上架连接器失败', 'danger');
            return;
          }
          closeDrawer();
          toast(`已上架连接器「${r.data?.item?.title || title}」`);
          void renderCatalog(view, toolsEl, { tab: 'mcps' });
        });

        root.querySelector('#onb-mcp-save-stdio')?.addEventListener('click', async (ev) => {
          const title = String(root.querySelector('#onb-stdio-title')?.value || '').trim();
          const description = String(root.querySelector('#onb-stdio-desc')?.value || '').trim();
          const command = String(root.querySelector('#onb-stdio-cmd')?.value || '').trim();
          if (!title || !command) {
            toast('请填写连接器名称与启动命令 (command)', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          const r = await api('/admin/catalog/visual', {
            method: 'POST',
            body: {
              category: 'mcp',
              transport: 'stdio',
              title,
              description,
              command,
              args: stdioArgsEditor.getValues(),
              env: stdioEnvEditor.getObject(),
              visibility_mode: 'public',
              default_enabled: false,
            },
          });
          btn.disabled = false;
          if (!r.ok) {
            toast(r.error || '上架连接器失败', 'danger');
            return;
          }
          closeDrawer();
          toast(`已上架 stdio 连接器「${r.data?.item?.title || title}」`);
          void renderCatalog(view, toolsEl, { tab: 'mcps' });
        });

        root.querySelector('#onb-oa-parse-btn')?.addEventListener('click', async (ev) => {
          const raw = String(root.querySelector('#onb-oa-raw')?.value || '').trim();
          if (!raw) {
            toast('请先粘贴 OpenAPI JSON/YAML 或 cURL 命令', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          const r = await api('/admin/open-services/parse-spec', { method: 'POST', body: { raw } });
          btn.disabled = false;
          if (!r.ok || !r.data?.draft) {
            toast(r.error || '规范解析失败', 'danger');
            return;
          }
          const d = r.data.draft;
          if (oaIdInp && !oaIdInp.disabled && !oaIdInp.value.trim() && d.suggested_id) oaIdInp.value = d.suggested_id;
          if (oaTitleInp && !oaTitleInp.value.trim() && d.title) oaTitleInp.value = d.title;
          if (oaUrlInp && !oaUrlInp.value.trim() && Array.isArray(d.urls) && d.urls.length) oaUrlInp.value = d.urls[0];
          parsedEndpoints = Array.isArray(d.endpoints) ? d.endpoints : [];
          paintOaPreview();
          toast(`已解析 ${parsedEndpoints.length} 个接口端点为 MCP 工具`);
        });

        root.querySelector('#onb-oa-publish-btn')?.addEventListener('click', async (ev) => {
          const sid = String(oaIdInp?.value || '').trim().toLowerCase();
          const title = String(oaTitleInp?.value || '').trim();
          const baseUrl = String(oaUrlInp?.value || '').trim();
          if (!sid || !baseUrl || !parsedEndpoints.length) {
            toast('请填写服务标识、后端地址并先解析 OpenAPI / cURL 规范以生成 MCP 工具', 'warn');
            return;
          }
          const existingSvc = svcList.find((x) => x.id === sid);
          const preservedUrls =
            existingSvc && Array.isArray(existingSvc.urls) && existingSvc.urls.length > 1 && existingSvc.urls[0] === baseUrl
              ? existingSvc.urls
              : [baseUrl];
          const btn = ev.currentTarget;
          btn.disabled = true;
          const r = await api('/admin/open-services', {
            method: 'POST',
            body: {
              id: sid,
              title: title || sid,
              urls: preservedUrls,
              ...(existingSvc && Array.isArray(existingSvc.instances) && existingSvc.instances.length > 1 && existingSvc.urls?.[0] === baseUrl
                ? { instances: existingSvc.instances }
                : {}),
              endpoints: parsedEndpoints,
              expose_as_plugin: true,
            },
          });
          btn.disabled = false;
          if (!r.ok) {
            toast(r.error || '生成 MCP 连接器失败', 'danger');
            return;
          }
          closeDrawer();
          toast(`已将「${title || sid}」编译上架为 MCP 连接器 (open-svc-${sid})`);
          void renderCatalog(view, toolsEl, { tab: 'mcps' });
        });
      },
    });
  };

  const openMcpToolDebugDrawer = async (item) => {
    let toolsList = [];
    let activeTool = null;

    openDrawer({
      eyebrow: 'MCP 工具调试台',
      title: `${item.title} · 工具实测`,
      size: 'xl',
      html: `
        <div style="display:grid;grid-template-columns:280px 1fr;gap:14px;min-height:380px;" data-testid="ops-mcp-debug-drawer">
          <div class="ops-card ops-card--subtle" style="padding:12px;display:flex;flex-direction:column;gap:8px;overflow:auto;">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span style="font-size:13px;font-weight:600;">可用工具 (tools/list)</span>
              <span class="q-subtle" id="mcp-dbg-latency">加载中…</span>
            </div>
            <div id="mcp-dbg-tools-list" style="display:flex;flex-direction:column;gap:6px;"></div>
          </div>

          <div class="ops-card" style="padding:14px;display:flex;flex-direction:column;gap:12px;" id="mcp-dbg-workpane">
            <div class="q-subtle">正在拉取连接器工具与参数 Schema…</div>
          </div>
        </div>
      `,
      footerHtml: `<button type="button" class="q-btn q-btn--secondary q-btn--md" id="mcp-dbg-close">关闭</button>`,
      onMount: async (root) => {
        root.querySelector('#mcp-dbg-close').onclick = closeDrawer;
        const listHost = root.querySelector('#mcp-dbg-tools-list');
        const workHost = root.querySelector('#mcp-dbg-workpane');
        const latEl = root.querySelector('#mcp-dbg-latency');

        const paintWorkpane = () => {
          if (!workHost) return;
          if (!activeTool) {
            workHost.innerHTML = '<div class="q-subtle" style="padding:20px;text-align:center;">请先从左侧选择 1 个工具，或在确认目标服务暴露 tools/list 后重试。</div>';
            return;
          }
          const schema = activeTool.inputSchema && typeof activeTool.inputSchema === 'object' ? activeTool.inputSchema : { type: 'object', properties: {} };
          const props = schema.properties && typeof schema.properties === 'object' ? schema.properties : {};
          const requiredSet = new Set(Array.isArray(schema.required) ? schema.required : []);
          const propEntries = Object.entries(props);
          const defaultArgsObj = {};
          for (const [k, def] of propEntries) {
            if (def && def.default !== undefined) defaultArgsObj[k] = def.default;
          }

          workHost.innerHTML = `
            <div style="display:flex;flex-direction:column;gap:12px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <div>
                  <div style="font-weight:600;font-size:14px;"><code>${esc(activeTool.name)}</code></div>
                  <div class="q-subtle" style="font-size:12.5px;">${esc(activeTool.description || '无工具说明')}</div>
                </div>
                <button type="button" class="q-btn q-btn--primary q-btn--sm" id="mcp-dbg-call-btn">执行工具 (tools/call)</button>
              </div>

              ${
                propEntries.length
                  ? `
                <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;" id="mcp-dbg-schema-fields">
                  ${propEntries
                    .map(([k, def]) => {
                      const t = String(def?.type || 'string');
                      const isReq = requiredSet.has(k);
                      const hint = def?.description || t;
                      return `
                        <div class="q-field">
                          <label class="q-field__label">
                            <code>${esc(k)}</code>${isReq ? ' *' : ''}
                            <span class="q-subtle" style="font-weight:400;">(${esc(t)})</span>
                          </label>
                          <input class="q-input q-input--sm" data-mcp-arg="${esc(k)}" data-arg-type="${esc(t)}" placeholder="${esc(hint)}" />
                        </div>
                      `;
                    })
                    .join('')}
                </div>
              `
                  : ''
              }

              <div class="q-field">
                <label class="q-field__label">请求参数 JSON (arguments)</label>
                <textarea class="q-textarea" id="mcp-dbg-args-json" rows="4" style="font-family:var(--q-font-mono);font-size:12px;">${esc(JSON.stringify(defaultArgsObj, null, 2))}</textarea>
              </div>

              <div id="mcp-dbg-call-output"></div>
            </div>
          `;

          const jsonTa = workHost.querySelector('#mcp-dbg-args-json');
          workHost.querySelectorAll('[data-mcp-arg]').forEach((inp) => {
            inp.addEventListener('input', () => {
              let curObj = {};
              try {
                curObj = JSON.parse(jsonTa?.value || '{}');
                if (!curObj || typeof curObj !== 'object' || Array.isArray(curObj)) curObj = {};
              } catch {
                curObj = {};
              }
              const k = inp.getAttribute('data-mcp-arg');
              const t = inp.getAttribute('data-arg-type');
              const v = inp.value;
              if (v === '') delete curObj[k];
              else if (t === 'number' || t === 'integer') curObj[k] = Number.isNaN(Number(v)) ? v : Number(v);
              else if (t === 'boolean') curObj[k] = v.toLowerCase() === 'true';
              else curObj[k] = v;
              if (jsonTa) jsonTa.value = JSON.stringify(curObj, null, 2);
            });
          });

          workHost.querySelector('#mcp-dbg-call-btn')?.addEventListener('click', async (ev) => {
            let parsedArgs = {};
            try {
              parsedArgs = JSON.parse(jsonTa?.value || '{}');
            } catch (err) {
              toast(`参数 JSON 格式错误：${err.message}`, 'danger');
              return;
            }
            const btn = ev.currentTarget;
            const outSlot = workHost.querySelector('#mcp-dbg-call-output');
            btn.disabled = true;
            btn.textContent = '执行中…';
            const r = await api('/admin/catalog/test-mcp', {
              method: 'POST',
              body: { item: item.item, call_tool: { name: activeTool.name, arguments: parsedArgs } },
            });
            btn.disabled = false;
            btn.textContent = '执行工具 (tools/call)';
            if (!outSlot) return;
            const res = r.data?.call_result || {};
            const ok = r.ok && r.data?.ok && !res.isError;
            const textOut = Array.isArray(res.content)
              ? res.content.map((c) => c.text || JSON.stringify(c)).join('\n')
              : JSON.stringify(r.data || res, null, 2);
            outSlot.innerHTML = `
              <div style="display:flex;flex-direction:column;gap:6px;">
                <div style="display:flex;gap:8px;align-items:center;">
                  <span class="q-tag" data-tone="${ok ? 'ok' : 'danger'}">${ok ? '执行成功' : '执行报错'}</span>
                  <span class="q-subtle">${esc(r.data?.ms ?? 0)} ms</span>
                </div>
                <pre style="margin:0;max-height:220px;overflow:auto;padding:10px;border-radius:var(--q-r-sm);background:var(--q-surface-0);border:1px solid var(--q-line);font-size:12px;font-family:var(--q-font-mono);white-space:pre-wrap;">${esc(textOut || r.error || '')}</pre>
              </div>
            `;
          });
        };

        const r = await api('/admin/catalog/test-mcp', { method: 'POST', body: { item: item.item } });
        if (latEl) latEl.textContent = r.ok ? `${Number(r.data?.ms ?? 0)} ms` : '失败';
        if (!r.ok) {
          if (listHost) listHost.innerHTML = '';
          if (workHost) workHost.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(r.error || '探测工具失败')}</div></div>`;
          return;
        }
        toolsList = Array.isArray(r.data?.tools) ? r.data.tools : [];
        activeTool = toolsList[0] || null;
        if (listHost) {
          listHost.innerHTML = toolsList.length
            ? toolsList
                .map(
                  (t, idx) => `
              <button type="button" class="q-btn ${idx === 0 ? 'q-btn--primary' : 'q-btn--ghost'} q-btn--sm" style="justify-content:flex-start;text-align:left;" data-pick-mcp-tool="${idx}">
                <code style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(t.name)}</code>
              </button>
            `,
                )
                .join('')
            : '<div class="q-subtle">暂无暴露工具</div>';
          listHost.querySelectorAll('[data-pick-mcp-tool]').forEach((b) => {
            b.onclick = () => {
              const i = Number(b.getAttribute('data-pick-mcp-tool'));
              activeTool = toolsList[i] || null;
              listHost.querySelectorAll('[data-pick-mcp-tool]').forEach((x, xi) => {
                x.className = `q-btn ${xi === i ? 'q-btn--primary' : 'q-btn--ghost'} q-btn--sm`;
              });
              paintWorkpane();
            };
          });
        }
        paintWorkpane();
      },
    });
  };

  const openPreflightTesterModal = () => {
    openModal({
      title: '扩展包离线兼容性预检（零副作用内存沙箱）',
      size: 'l',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-subtle" style="line-height:1.6;">
            支持上传标准 DSH 业务应用与插件包（<code>.tgz</code>，含随包数字员工）或标准技能包（<code>.zip / .md</code>），在写入制品源前自动完成契约结构、离线依赖闭包、零公网地址、槽位子路径防撞车、青衡设计门禁、前端沙箱加载与后端健康探针 7 项合规体检。
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">
            <span style="font-size:13px;font-weight:500;color:var(--q-text-1);">选择本地待检包文件（上限 50 MB）</span>
            <label class="q-btn q-btn--primary q-btn--sm" id="ops-preflight-pick-lbl" style="cursor:pointer;">
              <span id="ops-preflight-pick-txt">选择文件并开始体检</span>
              <input type="file" id="ops-preflight-file" accept=".tgz,.tar.gz,.zip,.md" style="display:none;" />
            </label>
          </div>
          <div id="ops-preflight-result-slot">
            <div class="q-subtle" style="padding:18px;text-align:center;">上传文件后在此展示 7 项结构化诊断报告</div>
          </div>
          <div style="display:flex;justify-content:flex-end;">
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="ops-preflight-close">关闭</button>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#ops-preflight-close').onclick = closeModal;
        const inp = el.querySelector('#ops-preflight-file');
        const slot = el.querySelector('#ops-preflight-result-slot');
        const txt = el.querySelector('#ops-preflight-pick-txt');
        inp.onchange = async () => {
          const f = inp.files && inp.files[0];
          inp.value = '';
          if (!f) return;
          inp.disabled = true;
          txt.textContent = '正在执行 7 项体检…';
          slot.innerHTML = `<div class="q-notice"><div>正在内存沙箱中检验 <b>${esc(f.name)}</b>…</div></div>`;
          const fd = new FormData();
          fd.append('file', f);
          const r = await api('/admin/catalog/preflight', { method: 'POST', body: fd });
          inp.disabled = false;
          txt.textContent = '重新选择文件体检';
          if (!r.ok) {
            slot.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(r.error || '预检请求失败')}</div></div>`;
            return;
          }
          const d = r.data || {};
          const checks = Array.isArray(d.checks) ? d.checks : [];
          const presets = Array.isArray(d.native_presets) ? d.native_presets : [];
          slot.innerHTML = `
            <div style="display:flex;flex-direction:column;gap:10px;">
              <div class="q-notice" data-tone="${d.passed ? '' : 'danger'}">
                <div>
                  <b>${d.passed ? '兼容性体检通过，可直接导入上架' : '检测到阻断项，请按下方详情修复后再上架'}</b>
                  · 识别制品：<code>${esc(d.artifact_name || f.name)}</code>（类型：<code>${esc(d.detected_kind || 'unknown')}</code>）
                  ${presets.length ? ` · 随包原生数字员工：${esc(presets.map((p) => p.title || p.id).join('、'))}` : ''}
                </div>
              </div>
              <div class="q-table-wrap">
                <table class="q-table q-table--compact">
                  <thead>
                    <tr>
                      <th style="width:230px;">检查维度</th>
                      <th style="width:92px;">结论</th>
                      <th>诊断详情</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${checks
                      .map((c) => {
                        const tone = c.status === 'pass' ? 'ok' : c.status === 'warn' ? 'warn' : 'danger';
                        const label = c.status === 'pass' ? '通过' : c.status === 'warn' ? '提示' : '阻断';
                        return `
                          <tr class="q-row">
                            <td style="font-weight:500;">${esc(c.title)}</td>
                            <td class="q-nowrap"><span class="q-status" data-tone="${tone}"><i class="q-status__dot"></i><span>${label}</span></span></td>
                            <td class="q-muted">${esc(c.detail || '')}</td>
                          </tr>
                        `;
                      })
                      .join('')}
                  </tbody>
                </table>
              </div>
            </div>
          `;
        };
      },
    });
  };

  const syncTopbarTools = () => {
    if (!toolsEl) return;
    if (catalogMode === 'mirrorsOnly') {
      toolsEl.innerHTML = `
        <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-refresh">刷新软件源</button>
      `;
      toolsEl.querySelector('#btn-cat-refresh')?.addEventListener('click', () =>
        renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorsOnly: true }),
      );
      return;
    }
    const isNativePkgTab = subTab === 'apps' || subTab === 'plugins';
    toolsEl.innerHTML = `
      ${
        subTab === 'presets'
          ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-cat-new-preset">+ 新建数字员工</button>`
          : subTab === 'skills'
            ? `
              <label class="q-btn q-btn--primary q-btn--sm" id="ops-skill-pkg-btn" style="cursor:pointer;" title="遵循 agentskills.io 规范，一键导入 .zip 技能包或标准 SKILL.md 文件">
                <span id="ops-skill-pkg-label">+ 导入技能 (.zip / .md)</span>
                <input type="file" accept=".md,.zip" id="ops-skill-pkg-upload" style="display:none;" />
              </label>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-new-skill">+ 在线编写技能</button>
            `
            : subTab === 'mcps'
              ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-cat-new-mcp">+ 新建连接器</button>`
              : ''
      }
      ${
        isNativePkgTab
          ? `
        <label class="q-btn q-btn--primary q-btn--sm" id="ops-tgz-upload-btn" style="cursor:pointer;" title="导入符合原生 package.json + dsh.kind=plugin 规范的标准 .tgz 制品包">
          <span id="ops-tgz-upload-label">导入标准包 (.tgz)</span>
          <input type="file" accept=".tgz,.tar.gz" id="ops-tgz-upload" style="display:none;" />
        </label>
        <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-preflight">兼容性预检</button>
      `
          : ''
      }
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-cat-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-cat-new-preset')?.addEventListener('click', () => openVisualDrawer('preset', null));
    toolsEl.querySelector('#btn-cat-new-skill')?.addEventListener('click', () => openVisualDrawer('skill', null));
    toolsEl.querySelector('#btn-cat-new-mcp')?.addEventListener('click', () => void openMcpOnboardingDrawer({ initialMode: 'remote' }));
    toolsEl.querySelector('#btn-cat-preflight')?.addEventListener('click', openPreflightTesterModal);
    toolsEl.querySelector('#btn-cat-refresh')?.addEventListener('click', () =>
      renderCatalog(view, toolsEl, { tab: subTab }),
    );
    const skillPkgInp = toolsEl.querySelector('#ops-skill-pkg-upload');
    if (skillPkgInp) {
      skillPkgInp.onchange = async (ev) => {
        const inp = ev.target;
        const f = inp.files && inp.files[0];
        inp.value = '';
        if (!f || inp.disabled) return;
        const lbl = toolsEl.querySelector('#ops-skill-pkg-label');
        inp.disabled = true;
        if (lbl) lbl.textContent = '导入中…';
        try {
          let title = f.name.replace(/\.(zip|md)$/i, '');
          let description = '';
          let skillMd = '';
          if (/\.md$/i.test(f.name)) {
            const rawTxt = await f.text();
            const meta = parseSkillMarkdownMeta(rawTxt);
            if (meta.title) title = meta.title;
            if (meta.description) description = meta.description;
            skillMd = rawTxt;
          }
          const archiveB64 = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result || '').split(',')[1] || '');
            reader.onerror = () => reject(new Error('读取技能文件失败'));
            reader.readAsDataURL(f);
          });
          const r = await api('/admin/catalog/visual', {
            method: 'POST',
            body: {
              category: 'skill',
              title,
              description,
              skill_md: skillMd,
              archive_b64: archiveB64,
              filename: f.name,
              visibility_mode: 'public',
              default_enabled: false,
            },
          });
          if (!r.ok) {
            toast(r.error || '导入技能失败', 'danger');
            return;
          }
          const saved = r.data?.item || {};
          toast(`已导入技能「${saved.title || title}」`);
          await renderCatalog(view, toolsEl, { tab: 'skills', focusItem: saved.item });
        } catch (err) {
          toast(err.message || '导入技能失败', 'danger');
        } finally {
          inp.disabled = false;
          if (lbl) lbl.textContent = '+ 导入技能 (.zip / .md)';
        }
      };
    }
    const tgzInp = toolsEl.querySelector('#ops-tgz-upload');
    if (tgzInp) {
      tgzInp.onchange = async (ev) => {
        const inp = ev.target;
        const f = inp.files && inp.files[0];
        inp.value = '';
        if (!f || inp.disabled) return;
        const btnWrap = toolsEl.querySelector('#ops-tgz-upload-btn');
        const lbl = toolsEl.querySelector('#ops-tgz-upload-label');
        inp.disabled = true;
        if (btnWrap) btnWrap.setAttribute('aria-busy', 'true');
        if (lbl) lbl.innerHTML = `<span class="q-spin"></span><span>正在解析部署…</span>`;
        toast(`正在上传并自动识别「${f.name}」，如含后端容器将自动构建并探活…`);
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
          if (lbl) lbl.textContent = '导入标准包 (.tgz)';
        }
        if (!r.ok && r.networkError) {
          await new Promise((res) => setTimeout(res, 500));
          const latest = await renderCatalog(view, toolsEl, { tab: subTab });
          const added = (latest || []).find((x) => !prevKeys.has(`${x.item}@${x.version}`));
          if (added) {
            const destTab = categoryToSubTab(added.category);
            toast(`已识别为${catLabel(added.category)}「${added.title}」v${added.version} 并归入对应栏目`);
            await renderCatalog(view, toolsEl, {
              tab: destTab,
              ...(added.category === 'app' ? { openAclItem: added.item } : {}),
            });
            return;
          }
        }
        if (r.ok) {
          const upItem = r.data.item;
          const upCat = (upItem && upItem.category) || r.data.category || 'plugin';
          const destTab = categoryToSubTab(upCat);
          const hasManagedSvc = upItem && upItem.spec && upItem.spec.managedService;
          toast(
            hasManagedSvc
              ? `全栈${catLabel(upCat)}「${upItem.title || r.data.name}」v${r.data.version} 容器已就绪，请核对授权范围`
              : `已识别为${catLabel(upCat)}「${upItem?.title || r.data.name}」v${r.data.version} 并归入对应栏目`,
          );
          await renderCatalog(view, toolsEl, {
            tab: destTab,
            ...(upCat === 'app' && upItem ? { openAclItem: upItem.item } : {}),
          });
        } else {
          toast(r.error || '导入标准包失败', 'danger');
        }
      };
    }
  };

  const openAclDrawer = (item) => {
    let visMode = item.visibility_mode === 'public' ? 'public' : 'assigned';
    let selectedUserSet = new Set(item.usernames || []);
    let selectedUsers = (item.usernames || []).join(', ');
    let defEnabled = Boolean(item.default_enabled);
    let ptcEnabled = Boolean(item.ptc_enabled);
    let ownerDept = String(item.owner_dept || '');
    let ownerContact = String(item.owner_contact || '');
    let selectedReqServices = new Set(Array.isArray(item.required_services) ? item.required_services : []);
    const mediaState = {
      demoVideoUrl: String(item.demo_video_url || ''),
      manualUrl: String(item.manual_url || ''),
      screenshots: Array.isArray(item.screenshots) ? [...item.screenshots] : [],
    };

    openDrawer({
      eyebrow: `${catLabel(item.category)} · 控制面旁路治理`,
      title: `${item.title} · 配置与展陈`,
      size: 'm',
      html: `<div id="acl-drawer-inner"></div>`,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="acl-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="acl-save">保存治理配置</button>
      `,
      onMount: (root) => {
        const inner = root.querySelector('#acl-drawer-inner');

        const renderInner = () => {
          const isSystemItem = Boolean(
            item.item === 'preset-standard' ||
              (item.spec && (item.spec.systemAgent || (item.spec.preset && item.spec.preset.systemAgent))),
          );
          if (isSystemItem) visMode = 'public';

          inner.innerHTML = `
            <div style="display:flex;flex-direction:column;gap:16px;">
              <div class="q-field">
                <label class="q-field__label">可见范围模式${helpTip('全员公开：所有已获准入成员默认可用；指定人员：仅在「人员与权限」获授权成员可见。')}</label>
                <div class="q-seg" role="group">
                  <button type="button" class="q-seg__item" aria-pressed="${visMode === 'public'}" data-vis="public">全员公开</button>
                  ${
                    isSystemItem
                      ? ''
                      : `<button type="button" class="q-seg__item" aria-pressed="${visMode === 'assigned'}" data-vis="assigned">指定人员</button>`
                  }
                </div>
              </div>

              ${
                visMode === 'assigned' && !isSystemItem
                  ? `
                <div class="q-notice" style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
                  <span>当前已指定授权 <strong>${selectedUserSet.size}</strong> 名成员（授权名单统一在「人员与权限」维护）。</span>
                  <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="acl-goto-bycap">前往批量勾选名单 →</button>
                </div>
              `
                  : `<div class="q-notice">所有获平台登录准入的员工均可在工具箱查看并使用该能力。</div>`
              }

              <div class="q-field">
                <label class="q-field__label">依赖的 HTTP 基础引擎${helpTip('声明该能力运行依赖的基础算力或业务服务，目录列表将同步显示运行状态并支持快捷跳转。')}</label>
                <div class="ops-org-list" style="max-height:140px;">
                  ${renderReqServicesHtml(selectedReqServices, 'data-acl-req-svc')}
                </div>
              </div>

              <div class="ops-card ops-card--subtle" style="padding:14px 16px;display:flex;flex-direction:column;gap:12px;">
                <div style="font-size:13.5px;font-weight:600;color:var(--q-text-1);">旁路展陈媒体${helpTip('在平台控制面侧挂管理演示视频、操作手册与截图，不侵入标准 .tgz 包体结构。')}</div>
                <div id="acl-sidecar-media-host" style="display:flex;flex-direction:column;gap:12px;"></div>
              </div>

              <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
                <div class="q-field">
                  <label class="q-field__label">归口部门</label>
                  <input class="q-input q-input--sm" id="acl-owner-dept" value="${esc(ownerDept)}" placeholder="例如 数字化工作部" />
                </div>
                <div class="q-field">
                  <label class="q-field__label">联系人 / 运维支撑群</label>
                  <input class="q-input q-input--sm" id="acl-owner-contact" value="${esc(ownerContact)}" placeholder="例如 张工 / 内网支撑群" />
                </div>
              </div>

              ${
                item.category === 'preset'
                  ? `
                <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:8px;border-top:1px solid var(--q-line);cursor:pointer;">
                  <span style="font-size:13.5px;font-weight:500;">开启多工具并行加速${helpTip('允许该数字员工在沙箱内单轮并行调用多步工具。')}</span>
                  <input type="checkbox" id="acl-ptc" ${ptcEnabled ? 'checked' : ''} />
                </label>
              `
                  : ''
              }

              <label style="display:flex;align-items:center;justify-content:space-between;gap:12px;${item.category === 'preset' ? '' : 'padding-top:8px;border-top:1px solid var(--q-line);'}cursor:${isSystemItem ? 'default' : 'pointer'};">
                <span style="font-size:13.5px;font-weight:500;">授权范围内默认开启${helpTip('开启后无需员工手动前往工具箱打开开关。')}</span>
                <input type="checkbox" id="acl-def-enabled" ${isSystemItem || defEnabled ? 'checked' : ''} ${isSystemItem ? 'disabled' : ''} />
              </label>
            </div>
          `;

          inner.querySelectorAll('[data-vis]').forEach((b) => {
            b.onclick = () => {
              visMode = b.dataset.vis;
              renderInner();
            };
          });

          inner.querySelectorAll('[data-acl-req-svc]').forEach((cb) => {
            cb.onchange = () => {
              const sid = cb.getAttribute('data-acl-req-svc');
              if (cb.checked) selectedReqServices.add(sid);
              else selectedReqServices.delete(sid);
            };
          });

          bindSidecarMediaHost(inner.querySelector('#acl-sidecar-media-host'), item.item, mediaState);

          inner.querySelector('#acl-goto-bycap')?.addEventListener('click', () => {
            closeDrawer();
            void switchPanel('users', { tab: 'by_capability', item: item.item, pushHistory: true });
          });

          inner.querySelector('#acl-owner-dept')?.addEventListener('input', (e) => {
            ownerDept = e.target.value;
          });
          inner.querySelector('#acl-owner-contact')?.addEventListener('input', (e) => {
            ownerContact = e.target.value;
          });
          inner.querySelector('#acl-ptc')?.addEventListener('change', (e) => {
            ptcEnabled = e.target.checked;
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
          const r = await api(`/admin/catalog/${encodeCatalogItemPath(item.item)}`, {
            method: 'PATCH',
            body: {
              visibility_mode: visMode,
              usernames: unameArr,
              default_enabled: defEnabled,
              owner_dept: ownerDept.trim(),
              owner_contact: ownerContact.trim(),
              ptc_enabled: ptcEnabled,
              required_services: Array.from(selectedReqServices),
            },
          });
          saveBtn.disabled = false;
          if (r.ok) {
            closeDrawer();
            toast(`已保存「${item.title}」的配置与展陈`);
            void renderCatalog(view, toolsEl, { tab: subTab });
          } else {
            toast(r.error || '保存配置失败', 'danger');
          }
        };
      },
    });
  };

  // 五类标准业务用途清单已在顶部提取（appItems / presetItems / skillItems / mcpItems / pluginItems）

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

  const openManagedAppRuntimeDrawer = async (svcName, appTitle) => {
    const [cfgRes, mtRes] = await Promise.all([
      api(`/admin/apps/${encodeURIComponent(svcName)}/runtime-config`, { noCache: true }),
      api('/admin/model-tiers'),
    ]);
    if (!cfgRes.ok) {
      toast(cfgRes.error || '加载应用运行参数失败', 'danger');
      return;
    }
    const cfg = (cfgRes.data && cfgRes.data.runtime_config) || {};
    const tiers = (mtRes.data && mtRes.data.tiers) || [];
    let envKvEditor = null;

    openDrawer({
      eyebrow: '独立应用运行参数热配置',
      title: `${appTitle || svcName} · 运行参数`,
      size: 'm',
      html: `
        <form id="app-rtcfg-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-field">
            <label class="q-field__label">默认逻辑模型档位${helpTip('指定该应用在独立服务后端调用平台模型网关时的默认模型档位；修改后即时重建容器配置，保留数据库数据。')}</label>
            <select class="q-input" name="default_model_tier">
              <option value="" ${!cfg.default_model_tier ? 'selected' : ''}>跟随平台默认对话档位</option>
              ${tiers
                .map(
                  (t) =>
                    `<option value="${esc(t.id)}" ${cfg.default_model_tier === t.id ? 'selected' : ''}>${esc(t.name || t.id)} (${esc(t.id)})</option>`,
                )
                .join('')}
            </select>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;">
            <div class="q-field">
              <label class="q-field__label">容器内存上限</label>
              <input class="q-input" name="mem_limit" value="${esc(cfg.mem_limit || '1g')}" placeholder="例如 1g / 2g / 4g" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">容器 CPU 核数上限</label>
              <input class="q-input" name="cpu_limit" type="number" step="0.5" min="0.5" max="16" value="${esc(cfg.cpu_limit ?? 2)}" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">代理流式超时 (秒)${helpTip('网关反代请求独立应用容器的超时上限，默认 300 秒（适配大模型流式生成与长耗时分析），范围 15–1800 秒。')}</label>
              <input class="q-input" name="proxy_timeout_sec" type="number" min="15" max="1800" value="${esc(cfg.proxy_timeout_sec ?? 300)}" required />
            </div>
          </div>
          <div class="q-field">
            <label class="q-field__label">运行环境变量覆盖${helpTip('向托管应用容器注入环境变量（如业务阈值、开关等）；含敏感名称的变量值保存后按 ****** 掩码存储。')}</label>
            <div id="app-rtcfg-env-table"></div>
          </div>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="app-rtcfg-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="app-rtcfg-save">保存并秒级热更新</button>
      `,
      onMount: (root) => {
        root.querySelector('#app-rtcfg-cancel').onclick = closeDrawer;
        envKvEditor = mountKvEditor(
          root.querySelector('#app-rtcfg-env-table'),
          cfg.env_overrides || {},
          {
            keyLabel: '环境变量名',
            valLabel: '变量值',
            addLabel: '添加环境变量',
            keyPlaceholder: '例如 AUDIT_MAX_CONCURRENCY',
            valPlaceholder: '变量值',
          },
        );
        root.querySelector('#app-rtcfg-save').onclick = async (ev) => {
          const btn = ev.currentTarget;
          const form = root.querySelector('#app-rtcfg-form');
          const fd = new FormData(form);
          btn.disabled = true;
          btn.textContent = '热更新中…';
          const r = await api(`/admin/apps/${encodeURIComponent(svcName)}/runtime-config`, {
            method: 'PUT',
            body: {
              default_model_tier: String(fd.get('default_model_tier') || '').trim(),
              mem_limit: String(fd.get('mem_limit') || '1g').trim(),
              cpu_limit: Number(fd.get('cpu_limit') || 2),
              proxy_timeout_sec: Number(fd.get('proxy_timeout_sec') || 300),
              env_overrides: envKvEditor ? envKvEditor.getObject() : {},
            },
          });
          btn.disabled = false;
          btn.textContent = '保存并秒级热更新';
          if (!r.ok) {
            toast(r.error || '更新应用运行参数失败', 'danger');
            return;
          }
          closeDrawer();
          toast(r.data && r.data.reconfigured ? `「${appTitle || svcName}」容器配置已热更新生效` : '已保存运行参数');
          void renderCatalog(view, toolsEl, { tab: 'apps' });
        };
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
              <th style="width:148px;white-space:nowrap;">形态与来源</th>
              <th style="min-width:176px;white-space:nowrap;">可见与授权范围</th>
              <th style="min-width:96px;white-space:nowrap;">默认状态</th>
              <th class="q-col-actions" style="min-width:220px;white-space:nowrap;">操作</th>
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
                const canVisualEdit =
                  it.category === 'preset' || it.category === 'skill' || it.category === 'mcp';
                const canDebugMcp = Boolean(
                  it.category === 'mcp' &&
                    ((sp.mcp && sp.mcp.transport !== 'stdio') || String(it.item || '').startsWith('open-svc-')),
                );
                const isSystemAssistant = Boolean(
                  it.category === 'preset' && (it.item === 'preset-standard' || pr.presetId === 'standard' || pr.systemAgent),
                );
                const isCoreProtected = Boolean(
                  it.core_protected ||
                    isSystemAssistant ||
                    it.item === 'dsh-univer-office' ||
                    it.item === 'dsh-ppt' ||
                    it.item === 'skill-platform-help',
                );
                const canUnpublish = !isCoreProtected;
                const fTag = formTagLabel(it);
                const reqSvcs = Array.isArray(it.required_services) ? it.required_services : [];
                const reqSvcHtml = reqSvcs.length
                  ? `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:6px;">
                      ${reqSvcs
                        .map((sid) => {
                          const info = getServiceHealthInfo(sid);
                          return `<button type="button" class="q-tag" data-tone="${info.tone === 'ok' ? 'brand' : 'warn'}" style="cursor:pointer;border:1px solid var(--q-line);" data-jump-svc="${esc(sid)}" title="点击前往「服务与模型」查看或配置 ${esc(info.title)}">依赖引擎：${esc(info.label)}</button>`;
                        })
                        .join('')}
                    </div>`
                  : '';
                const sourceLabel = isCoreProtected ? '核心内置' : it.source === 'builtin' ? '平台内置' : '扩展接入';
                return `
              <tr class="q-row" data-cat-row="${esc(it.item)}">
                <td>
                  <div style="display:flex;align-items:center;gap:10px;">
                    ${it.category === 'preset' ? `<span class="ops-emp-avatar">${esc(char)}</span>` : ''}
                    <div style="min-width:0;">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <span style="font-weight:600;color:var(--q-text-1);">${esc(it.title)}</span>
                        ${isSystemAssistant ? `<span class="q-tag">默认主助手</span>` : ''}
                        ${it.demo_video_url ? `<span class="q-tag">含视频</span>` : ''}
                        ${it.manual_url ? `<span class="q-tag">含手册</span>` : ''}
                        ${
                          hasManagedBackend
                            ? `<span class="q-status" data-tone="${rtOk ? 'ok' : 'danger'}"><i class="q-status__dot"></i><span>${esc(managedBadgeText)}</span></span>`
                            : ''
                        }
                      </div>
                      <div class="q-subtle" style="max-width:min(380px,24vw);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:2px;">${esc(subSummary)}</div>
                      ${reqSvcHtml}
                    </div>
                  </div>
                </td>
                <td class="q-nowrap">
                  <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start;">
                    <span class="q-tag">${esc(fTag || catLabel(it.category))}</span>
                    <span class="q-subtle" style="font-size:11.5px;">${esc(sourceLabel)}</span>
                  </div>
                </td>
                <td class="q-muted q-nowrap" style="min-width:176px;white-space:nowrap;" data-testid="catalog-enabled-users-${esc(it.item)}">${esc(visSummary(it))} · ${Number(it.enabled_user_count || it.installed_users || 0)} 人启用</td>
                <td class="q-nowrap" style="min-width:96px;white-space:nowrap;">
                  <button
                    type="button"
                    class="q-btn q-btn--ghost q-btn--sm"
                    style="padding:0 8px;margin-left:-8px;"
                    title="${isCoreProtected ? '系统核心底座能力固定开启' : '点击切换授权范围内默认开启或按需开启'}"
                    data-toggle-def="${esc(it.item)}"
                    data-cur-def="${it.default_enabled ? '1' : '0'}"
                    ${isCoreProtected ? 'disabled' : ''}
                  >
                    <span class="q-status" data-tone="${it.default_enabled ? 'ok' : 'idle'}">
                      <i class="q-status__dot"></i>
                      <span>${it.default_enabled ? '默认开启' : '按需开启'}</span>
                    </span>
                  </button>
                </td>
                <td class="q-col-actions">
                  <div class="q-actions">
                    ${
                      hasManagedBackend
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-rtcfg-svc="${esc(managedSvc)}" data-rtcfg-title="${esc(it.title)}">运行参数</button>
                           <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-logs-svc="${esc(managedSvc)}" data-logs-title="${esc(it.title)}">运行日志</button>`
                        : ''
                    }
                    ${
                      canDebugMcp
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-debug-mcp="${esc(it.item)}">调试工具</button>`
                        : ''
                    }
                    ${
                      it.category === 'skill'
                        ? `<a class="q-btn q-btn--secondary q-btn--sm" href="api/admin/catalog/${encodeCatalogItemPath(it.item)}/export-skill" download="${esc(it.item)}.zip" data-export-skill="${esc(it.item)}">导出 (.zip)</a>`
                        : ''
                    }
                    ${
                      canVisualEdit
                        ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-visual="${esc(it.item)}">配置与展陈</button>`
                        : `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-acl-item="${esc(it.item)}">配置与展陈</button>`
                    }
                    ${
                      !isSystemAssistant
                        ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-grant-bycap="${esc(it.item)}">人员授权</button>`
                        : ''
                    }
                    ${
                      canUnpublish
                        ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-item="${esc(it.item)}" data-del-title="${esc(it.title)}" data-is-builtin="${it.source === 'builtin' ? '1' : '0'}" data-has-svc="${hasManagedBackend ? '1' : '0'}">下架</button>`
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
  const mirrorOverride = String(
    pypiData.mirror_public_origin || npmData.mirror_public_origin || artData.mirror_public_origin || '',
  )
    .trim()
    .replace(/\/+$/, '');
  const effectiveOrigin = mirrorOverride || browserOrigin;
  let effectiveHostname = location.hostname || '127.0.0.1';
  try {
    effectiveHostname = new URL(effectiveOrigin).hostname || effectiveHostname;
  } catch {
    // fallback
  }
  const pypiIndexUrl = `${effectiveOrigin}/pypi/simple/`;
  const pypiTrustedHost = pypiData.trusted_host || effectiveHostname;
  const npmRegistryUrl = `${effectiveOrigin}/npm/`;
  const artifactsBaseUrl = `${effectiveOrigin}/artifacts`;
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
            ${renderChineseFilePickerHtml({
              id: 'ops-art-drawer-files',
              name: 'files',
              multiple: true,
              required: true,
              buttonLabel: '选择上传文件…',
              emptyText: '尚未选择文件（支持多选）',
            })}
          </div>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-art-up-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="ops-art-up-submit">开始上传</button>
      `,
      onMount: (root) => {
        bindChineseFilePicker(root, 'ops-art-drawer-files');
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

  const openPkgUploadDrawer = (ecosystem) => {
    const isPypi = ecosystem === 'pypi';
    const cats = isPypi ? pypiCategories : npmCategories;
    openDrawer({
      eyebrow: isPypi ? '内网软件源 · Python (pip)' : '内网软件源 · Node (npm)',
      title: isPypi ? '批量上传 Python 离线包 (.whl / .tar.gz)' : '上传通用 Node / 前端离线包 (.tgz)',
      size: 's',
      html: `
        <form id="ops-pkg-upload-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-subtle">
            ${
              isPypi
                ? '支持同时选择多个主包及其依赖轮子（上限 200 MB/文件）。指定非依赖业务分类时默认自动设为「推荐主包」在员工端首屏展示。'
                : '请上传标准 npm pack 生成的 .tgz 包（上限 50 MB/文件）。注意：DSH 工作台插件或全栈应用请前往对应目录上架，此处专供通用前端/Node 开发库。'
            }
          </div>
          <div class="q-field">
            <label class="q-field__label">所属业务分类</label>
            <select class="q-select" name="category" id="ops-pkg-up-cat">
              <option value="auto">按内置黄金包字典自动匹配（未命中归入底层依赖）</option>
              ${cats.map((c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join('')}
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">中文用途简介（可选，单包主推时建议填写）</label>
            <input class="q-input" name="summary_zh" maxlength="300" placeholder="例如：达梦 DM8 数据库 Python 官方连接驱动" />
          </div>
          <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;color:var(--q-text-1);">
            <input type="checkbox" name="featured" id="ops-pkg-up-featured" style="width:16px;height:16px;accent-color:var(--q-brand);" />
            <span>设为推荐主包（在员工端软件源首屏直接呈现）</span>
          </label>
          <div class="q-field">
            <label class="q-field__label">选择包文件（支持多选）</label>
            ${renderChineseFilePickerHtml({
              id: 'ops-pkg-up-files',
              name: 'files',
              accept: isPypi ? '.whl,.tar.gz' : '.tgz,.tar.gz',
              multiple: true,
              required: true,
              buttonLabel: '选择离线包…',
              emptyText: isPypi ? '尚未选择 .whl / .tar.gz 包文件' : '尚未选择 .tgz 包文件',
            })}
          </div>
        </form>
      `,
      footerHtml: `
        <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-pkg-up-cancel">取消</button>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="ops-pkg-up-submit">开始导入</button>
      `,
      onMount: (root) => {
        bindChineseFilePicker(root, 'ops-pkg-up-files');
        const catSel = root.querySelector('#ops-pkg-up-cat');
        const featChk = root.querySelector('#ops-pkg-up-featured');
        if (catSel && featChk) {
          catSel.onchange = () => {
            const val = catSel.value;
            if (val && val !== 'auto' && val !== 'deps') {
              featChk.checked = true;
            } else if (val === 'deps') {
              featChk.checked = false;
            }
          };
        }
        root.querySelector('#ops-pkg-up-cancel').onclick = closeDrawer;
        root.querySelector('#ops-pkg-up-submit').onclick = async (ev) => {
          const form = root.querySelector('#ops-pkg-upload-form');
          const fileInp = root.querySelector('#ops-pkg-up-files');
          const selected = fileInp && fileInp.files ? Array.from(fileInp.files) : [];
          if (!selected.length) {
            toast('请先选择要上传的包文件', 'warn');
            return;
          }
          const fd = new FormData();
          const chosenCat = String(form.querySelector('[name="category"]').value || 'auto');
          const chosenSum = String(form.querySelector('[name="summary_zh"]').value || '').trim();
          const isFeat = Boolean(featChk && featChk.checked);
          if (chosenCat !== 'auto') {
            fd.set('category', chosenCat);
            fd.set('featured', isFeat ? 'true' : 'false');
          } else if (chosenSum || isFeat) {
            fd.set('featured', isFeat ? 'true' : 'false');
          }
          if (chosenSum) {
            fd.set('summary_zh', chosenSum);
          }
          for (const f of selected) fd.append('files', f, f.name);

          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '正在导入…';
          const endpoint = isPypi ? '/admin/pypi/packages' : '/admin/mirrors/npm';
          const r = await api(endpoint, { method: 'POST', body: fd });
          btn.disabled = false;
          btn.textContent = '开始导入';
          if (r.ok) {
            closeDrawer();
            toast(`已成功导入 ${r.data.count || selected.length} 个离线包`);
            void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: isPypi ? 'pypi' : 'npm' });
          } else {
            toast(r.error || '导入离线包失败', 'danger');
          }
        };
      },
    });
  };

  const openEditMirrorMetaModal = (ecosystem, item) => {
    const isPypi = ecosystem === 'pypi';
    const pkgKey = isPypi ? item.normalized_name || item.name : item.name;
    const displayName = item.name || pkgKey;
    const cats = isPypi ? pypiCategories : npmCategories;
    const curCat = item.category || 'deps';
    const curSum = item.summary_zh || item.summary || item.description || '';
    const curFeat = item.featured !== false;

    openModal({
      title: `编辑归类 · ${displayName}`,
      size: 'm',
      dismissible: true,
      html: `
        <form id="ops-mirror-meta-form" style="display:flex;flex-direction:column;gap:14px;">
          <div class="q-field">
            <label class="q-field__label">所属业务分类</label>
            <select class="q-select" name="category" required>
              ${cats
                .map((c) => `<option value="${esc(c.id)}" ${c.id === curCat ? 'selected' : ''}>${esc(c.label)}</option>`)
                .join('')}
            </select>
          </div>
          <div class="q-field">
            <label class="q-field__label">中文用途简介</label>
            <input class="q-input" name="summary_zh" maxlength="300" value="${esc(curSum)}" placeholder="填写简明准确的中文一句话用途说明…" />
          </div>
          <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;color:var(--q-text-1);">
            <input type="checkbox" name="featured" ${curFeat ? 'checked' : ''} style="width:16px;height:16px;accent-color:var(--q-brand);" />
            <span>设为推荐主包（在员工端内网软件源首屏默认展示）</span>
          </label>
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-meta-cancel">取消</button>
            <button type="submit" class="q-btn q-btn--primary q-btn--md" id="ops-meta-save">保存配置</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#ops-meta-cancel').onclick = closeModal;
        el.querySelector('#ops-mirror-meta-form').onsubmit = async (ev) => {
          ev.preventDefault();
          const fd = new FormData(ev.target);
          const saveBtn = el.querySelector('#ops-meta-save');
          saveBtn.disabled = true;
          const r = await api('/admin/mirrors/meta', {
            method: 'PUT',
            body: {
              ecosystem,
              pkg_key: pkgKey,
              category: String(fd.get('category') || 'deps'),
              summary_zh: String(fd.get('summary_zh') || '').trim(),
              featured: Boolean(ev.target.querySelector('[name="featured"]').checked),
            },
          });
          saveBtn.disabled = false;
          if (r.ok) {
            closeModal();
            toast(`已更新「${displayName}」分类与展示配置`);
            void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: ecosystem });
          } else {
            toast(r.error || '更新包元数据失败', 'danger');
          }
        };
      },
    });
  };

  const renderMirrorsTableHtml = () => {
    const kw = String(mirrorKeyword || '').trim().toLowerCase();

    if (mirrorKind === 'requests') {
      const filteredReqs = mirrorRequests.filter((r) => {
        if (mirrorReqFilter === 'pending' && r.status !== 'pending') return false;
        if (mirrorReqFilter === 'done' && r.status === 'pending') return false;
        if (!kw) return true;
        const hay = `${r.pkg_name || ''} ${r.version_hint || ''} ${r.reason || ''} ${r.requester_name || ''} ${r.requester || ''} ${r.dept_path || ''}`.toLowerCase();
        return hay.includes(kw);
      });
      if (!filteredReqs.length) {
        return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${kw || mirrorReqFilter !== 'all' ? '当前筛选条件下暂无缺包申请记录' : '暂无员工提交的缺包补录申请'}</span></div>`;
      }
      return `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th style="min-width:168px;">申请包名与版本</th>
                <th style="width:120px;">所属生态</th>
                <th style="width:168px;max-width:196px;">申请人 / 部门</th>
                <th style="min-width:180px;">业务用途与处理备注</th>
                <th style="width:104px;">状态</th>
                <th style="width:128px;">提交时间</th>
                <th class="q-col-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              ${filteredReqs
                .map((r) => {
                  const stTone = r.status === 'fulfilled' ? 'ok' : r.status === 'rejected' ? 'danger' : 'warn';
                  const stText = r.status === 'fulfilled' ? '已上线' : r.status === 'rejected' ? '已驳回' : '待处理';
                  const ecoText = MIRROR_ECO_LABELS[r.ecosystem] || r.ecosystem;
                  return `
                <tr class="q-row">
                  <td style="min-width:168px;">
                    <div style="font-weight:600;color:var(--q-text-1);"><code>${esc(r.pkg_name)}</code></div>
                    ${r.version_hint ? `<div class="q-subtle">期望版本：${esc(r.version_hint)}</div>` : ''}
                  </td>
                  <td class="q-nowrap"><span class="q-tag">${esc(ecoText)}</span></td>
                  <td class="q-nowrap" style="max-width:196px;">
                    <div style="overflow:hidden;text-overflow:ellipsis;">${esc(r.requester_name || r.requester)}</div>
                    ${r.dept_path ? `<div class="q-subtle" style="max-width:172px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(r.dept_path)}">${esc(r.dept_path)}</div>` : ''}
                  </td>
                  <td style="min-width:180px;">
                    <div class="q-muted">${esc(r.reason || '—')}</div>
                    ${r.admin_note ? `<div class="q-subtle">处理备注：${esc(r.admin_note)}</div>` : ''}
                  </td>
                  <td class="q-nowrap">
                    <span class="q-status" data-tone="${stTone}">
                      <i class="q-status__dot"></i>
                      <span>${stText}</span>
                    </span>
                  </td>
                  <td class="q-subtle q-nowrap">${esc(fmtTime(r.created_at))}</td>
                  <td class="q-col-actions">
                    <div class="q-actions">
                      ${
                        r.status === 'pending'
                          ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" data-fulfill-mreq="${r.id}" data-mreq-pkg="${esc(r.pkg_name)}">标记已上线</button>
                             <button type="button" class="q-btn q-btn--danger q-btn--sm" data-reject-mreq="${r.id}" data-mreq-pkg="${esc(r.pkg_name)}">驳回</button>`
                          : `<span class="q-subtle">${esc(r.handled_by ? `${r.handled_by} 已办结` : '已办结')}</span>`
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

    if (mirrorKind === 'pypi') {
      if (!pypiRes.ok && !pypiProjects.length) {
        return `<div class="q-notice" data-tone="warn">暂无法读取 Python 离线软件源：${esc(pypiRes.error || '服务尚未就绪')}</div>`;
      }
      const flatFiles = [];
      for (const proj of pypiProjects) {
        if (!mirrorShowDeps && !kw && proj.featured === false) continue;
        const projCat = proj.category || 'deps';
        if (mirrorPypiCat !== 'all' && projCat !== mirrorPypiCat) continue;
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
          const hay = `${proj.name || ''} ${proj.normalized_name || ''} ${proj.summary_zh || ''} ${proj.category_label || ''} ${f.filename || ''} ${f.version || ''} ${f.summary || proj.summary || ''}`.toLowerCase();
          if (kw && !hay.includes(kw)) continue;
          flatFiles.push({ proj, file: f });
        }
      }
      if (!flatFiles.length) {
        return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${kw ? '未检索到匹配的 Python 离线包' : !mirrorShowDeps && pypiProjects.length ? '当前分类暂无推荐主包，可勾选「显示底层依赖包」查看全部轮子制品' : '当前尚未收录 Python 离线包，可点击右上角批量上传 .whl 或 .tar.gz'}</span></div>`;
      }
      return `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th style="width:248px;max-width:264px;">包名与制品文件</th>
                <th style="width:132px;">分类与层级</th>
                <th style="width:116px;">版本</th>
                <th style="min-width:180px;">中文用途说明</th>
                <th class="q-col-num" style="width:88px;">体积</th>
                <th style="width:116px;">SHA256 前缀</th>
                <th class="q-col-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              ${flatFiles
                .map(({ proj, file }) => {
                  const installCmd = `pip install ${proj.name}${file.version ? `==${file.version}` : ''} -i ${pypiIndexUrl}${pipTrustArg}`;
                  const dlHref = file.download_url || `${browserOrigin}/pypi/packages/${encodeURIComponent(file.filename)}`;
                  const shaShort = file.sha256 ? String(file.sha256).slice(0, 12) : '—';
                  const pKey = proj.normalized_name || proj.name;
                  return `
                <tr class="q-row">
                  <td style="max-width:264px;">
                    <div style="font-weight:600;color:var(--q-text-1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(proj.name)}">${esc(proj.name)}</div>
                    <div class="q-subtle" style="max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(file.filename)}"><code>${esc(file.filename)}</code></div>
                  </td>
                  <td class="q-nowrap">
                    <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start;">
                      <span class="q-tag">${esc(proj.category_label || '基础依赖库')}</span>
                      <span class="q-subtle">${proj.featured !== false ? '推荐主包' : '底层依赖'}</span>
                    </div>
                  </td>
                  <td class="q-nowrap">
                    <code>${esc(file.version || proj.latest_version || '—')}</code>
                    ${file.requires_python ? `<div class="q-subtle">Python ${esc(file.requires_python)}</div>` : ''}
                  </td>
                  <td class="q-muted" style="min-width:180px;">${esc(proj.summary_zh || proj.summary || file.summary || 'Python 标准离线依赖包')}</td>
                  <td class="q-col-num q-subtle">${esc(fmtBytes(file.size))}</td>
                  <td class="q-nowrap"><code>${esc(shaShort)}</code></td>
                  <td class="q-col-actions">
                    <div class="q-actions">
                      <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-meta-eco="pypi" data-edit-meta-key="${esc(pKey)}">编辑归类</button>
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
        if (!mirrorShowDeps && !kw && pkg.featured === false && !pkg.is_dsh_exclusive) return false;
        const pkgCat = pkg.category || 'deps';
        if (mirrorNpmCat !== 'all' && pkgCat !== mirrorNpmCat) return false;
        if (!kw) return true;
        const hay = `${pkg.name || ''} ${pkg.latest_version || ''} ${pkg.summary_zh || ''} ${pkg.description || ''} ${pkg.category_label || ''}`.toLowerCase();
        return hay.includes(kw);
      });
      if (!filteredNpm.length) {
        return `<div class="ops-card ops-card--subtle" style="text-align:center;padding:32px;"><span class="q-subtle">${kw ? '未检索到匹配的 npm 包' : !mirrorShowDeps && npmPackages.length ? '当前分类暂无推荐前端包，可勾选「显示底层依赖包」查看全部子包' : '当前尚未收录 npm 包'}</span></div>`;
      }
      return `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th style="max-width:248px;">包名</th>
                <th style="width:140px;">分类与层级</th>
                <th style="width:124px;">最新版本</th>
                <th style="min-width:180px;">中文用途说明</th>
                <th style="width:124px;">更新时间</th>
                <th class="q-col-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              ${filteredNpm
                .map((pkg) => {
                  const installCmd = `npm install ${pkg.name} --registry ${npmRegistryUrl}`;
                  const verCount = Array.isArray(pkg.versions) ? pkg.versions.length : 1;
                  return `
                <tr class="q-row">
                  <td style="max-width:248px;">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span style="font-weight:600;color:var(--q-text-1);max-width:224px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(pkg.name)}"><code>${esc(pkg.name)}</code></span>
                      ${pkg.is_dsh_exclusive ? '<span class="q-tag">DSH 专属底层包</span>' : pkg.is_system ? '<span class="q-tag">系统核心件</span>' : ''}
                    </div>
                  </td>
                  <td class="q-nowrap">
                    <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start;">
                      <span class="q-tag">${esc(pkg.category_label || '底层依赖库')}</span>
                      <span class="q-subtle">${pkg.is_dsh_exclusive ? '仅管理员巡检可见' : pkg.featured !== false ? '推荐主包' : '底层依赖'}</span>
                    </div>
                  </td>
                  <td class="q-nowrap">
                    <code>${esc(pkg.latest_version || '—')}</code>
                    ${verCount > 1 ? `<div class="q-subtle">共 ${verCount} 个版本</div>` : ''}
                  </td>
                  <td class="q-muted" style="min-width:180px;">${esc(pkg.summary_zh || pkg.description || 'Node / 前端离线依赖组件')}</td>
                  <td class="q-subtle q-nowrap">${esc(pkg.updated_at ? fmtTime(pkg.updated_at) : '内置同步')}</td>
                  <td class="q-col-actions">
                    <div class="q-actions">
                      ${
                        !pkg.is_dsh_exclusive
                          ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-meta-eco="npm" data-edit-meta-key="${esc(pkg.name)}">编辑归类</button>`
                          : ''
                      }
                      <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-cmd="${esc(installCmd)}">复制命令</button>
                      ${
                        !pkg.is_system && !pkg.is_dsh_exclusive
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
              <th style="max-width:264px;">文件名与分类</th>
              <th style="width:110px;">版本</th>
              <th style="min-width:180px;">说明</th>
              <th class="q-col-num" style="width:96px;">体积</th>
              <th style="width:128px;">SHA256 前缀</th>
              <th class="q-col-actions">操作</th>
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
                <td style="max-width:264px;">
                  <div style="font-weight:600;color:var(--q-text-1);max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(it.filename)}"><code>${esc(it.filename)}</code></div>
                  <div style="margin-top:4px;"><span class="q-tag">${esc(it.category_label || it.category)}</span></div>
                </td>
                <td class="q-nowrap"><code>${esc(it.version || '—')}</code></td>
                <td class="q-muted" style="min-width:180px;">${esc(it.description || '离线驱动与辅助工具包')}</td>
                <td class="q-col-num q-subtle">${esc(fmtBytes(it.size))}</td>
                <td class="q-nowrap"><code>${esc(shaShort)}</code></td>
                <td class="q-col-actions">
                  <div class="q-actions">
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

    hostEl.querySelectorAll('[data-edit-meta-key]').forEach((btn) => {
      btn.onclick = () => {
        const eco = btn.getAttribute('data-edit-meta-eco') || 'pypi';
        const key = btn.getAttribute('data-edit-meta-key') || '';
        const found =
          eco === 'pypi'
            ? pypiProjects.find((p) => (p.normalized_name || p.name) === key)
            : npmPackages.find((p) => p.name === key);
        if (found) openEditMirrorMetaModal(eco, found);
      };
    });

    hostEl.querySelectorAll('[data-fulfill-mreq]').forEach((btn) => {
      btn.onclick = () => {
        const reqId = btn.getAttribute('data-fulfill-mreq') || '';
        const pkgName = btn.getAttribute('data-mreq-pkg') || '';
        openModal({
          title: `标记「${pkgName}」已入库上线`,
          size: 's',
          dismissible: true,
          html: `
            <form id="ops-mreq-fulfill-form" style="display:flex;flex-direction:column;gap:14px;">
              <div class="q-muted" style="line-height:1.6;">
                确认已完成该依赖包的离线导入后，系统将通知申请员工在软件源中直接检索拉取。
              </div>
              <div class="q-field">
                <label class="q-field__label">反馈说明（可选）</label>
                <input class="q-input" name="admin_note" maxlength="500" value="已完成安全审核并导入内网软件源，可直接检索安装" />
              </div>
              <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
                <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-mreq-fulfill-cancel">取消</button>
                <button type="submit" class="q-btn q-btn--primary q-btn--md" id="ops-mreq-fulfill-ok">确认标记已上线</button>
              </div>
            </form>
          `,
          onMount: (el) => {
            el.querySelector('#ops-mreq-fulfill-cancel').onclick = closeModal;
            el.querySelector('#ops-mreq-fulfill-form').onsubmit = async (ev) => {
              ev.preventDefault();
              const note = String(new FormData(ev.target).get('admin_note') || '').trim();
              const okBtn = el.querySelector('#ops-mreq-fulfill-ok');
              okBtn.disabled = true;
              const r = await api(`/admin/mirrors/requests/${encodeURIComponent(reqId)}`, {
                method: 'PATCH',
                body: { status: 'fulfilled', admin_note: note },
              });
              okBtn.disabled = false;
              if (r.ok) {
                closeModal();
                toast(`已标记「${pkgName}」上线完成`);
                void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'requests' });
              } else {
                toast(r.error || '更新申请状态失败', 'danger');
              }
            };
          },
        });
      };
    });

    hostEl.querySelectorAll('[data-reject-mreq]').forEach((btn) => {
      btn.onclick = async () => {
        const reqId = btn.getAttribute('data-reject-mreq') || '';
        const pkgName = btn.getAttribute('data-mreq-pkg') || '';
        const note = await confirmModal({
          title: `驳回「${pkgName}」补包申请`,
          confirmText: '确认驳回',
          tone: 'danger',
          inputLabel: '驳回原因说明',
          inputPlaceholder: '请说明不予导入原因或替代建议…',
        });
        if (!note) return;
        btn.disabled = true;
        const r = await api(`/admin/mirrors/requests/${encodeURIComponent(reqId)}`, {
          method: 'PATCH',
          body: { status: 'rejected', admin_note: note },
        });
        btn.disabled = false;
        if (r.ok) {
          toast(`已驳回「${pkgName}」申请`);
          void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'requests' });
        } else {
          toast(r.error || '驳回操作失败', 'danger');
        }
      };
    });

    hostEl.querySelectorAll('[data-del-pypi]').forEach((btn) => {
      btn.onclick = async () => {
        const fn = btn.getAttribute('data-del-pypi') || '';
        const pkgName = btn.getAttribute('data-del-pypi-pkg') || fn;
        const ok = await confirmModal({
          title: `移除 Python 包「${pkgName}」？`,
          body: `将从内网软件源永久移除制品文件 ${fn}（若为内置种子轮子，重启容器也不会自动恢复）。`,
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
        ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ops-pypi-upload-btn">+ 批量上传 Python 包 (.whl / .tar.gz)</button>`
        : mirrorKind === 'npm'
          ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ops-npm-upload-btn">+ 上传 npm 包 (.tgz)</button>`
          : mirrorKind === 'artifacts'
            ? `<button type="button" class="q-btn q-btn--primary q-btn--sm" id="ops-artifact-upload-btn">+ 上传驱动或工具包</button>`
            : '';

    const pypiDepCnt = (pypiData.stats && pypiData.stats.dep_count) ?? pypiProjects.filter((p) => p.featured === false).length;
    const npmDepCnt = (npmData.stats && npmData.stats.dep_count) ?? npmPackages.filter((p) => p.featured === false && !p.is_dsh_exclusive).length;
    const npmDshCnt =
      (npmData.stats && (npmData.stats.dsh_exclusive_count ?? npmData.stats.hidden_dsh_count)) || 0;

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
            <button type="button" class="q-seg__item" aria-pressed="${mirrorKind === 'requests'}" data-mirror-tab="requests">
              <span>缺包需求（待处理 ${mirrorPendingCount}）</span>
            </button>
          </div>
          <div>${uploadControlHtml}</div>
        </div>

        ${
          mirrorKind !== 'requests'
            ? `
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
        `
            : ''
        }

        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          ${
            mirrorKind === 'pypi'
              ? `
            <div class="q-seg" role="group">
              <button type="button" class="q-seg__item" aria-pressed="${mirrorPypiCat === 'all'}" data-pypi-cat="all">全部</button>
              ${pypiCategories
                .map(
                  (c) => `<button type="button" class="q-seg__item" aria-pressed="${mirrorPypiCat === c.id}" data-pypi-cat="${esc(c.id)}">${esc(c.label)}</button>`,
                )
                .join('')}
            </div>
          `
              : mirrorKind === 'npm'
                ? `
            <div class="q-seg" role="group">
              <button type="button" class="q-seg__item" aria-pressed="${mirrorNpmCat === 'all'}" data-npm-cat="all">全部</button>
              ${npmCategories
                .map(
                  (c) => `<button type="button" class="q-seg__item" aria-pressed="${mirrorNpmCat === c.id}" data-npm-cat="${esc(c.id)}">${esc(c.label)}</button>`,
                )
                .join('')}
            </div>
          `
                : mirrorKind === 'artifacts'
                  ? `
            <div class="q-seg" role="group">
              <button type="button" class="q-seg__item" aria-pressed="${mirrorArtifactCat === 'all'}" data-art-cat="all">全部 (${artifactItems.length})</button>
              ${artifactCategories
                .map(
                  (c) => `<button type="button" class="q-seg__item" aria-pressed="${mirrorArtifactCat === c.id}" data-art-cat="${esc(c.id)}">${esc(c.label)}</button>`,
                )
                .join('')}
            </div>
          `
                  : `
            <div class="q-seg" role="group">
              <button type="button" class="q-seg__item" aria-pressed="${mirrorReqFilter === 'all'}" data-mreq-filter="all">全部 (${mirrorRequests.length})</button>
              <button type="button" class="q-seg__item" aria-pressed="${mirrorReqFilter === 'pending'}" data-mreq-filter="pending">待处理 (${mirrorPendingCount})</button>
              <button type="button" class="q-seg__item" aria-pressed="${mirrorReqFilter === 'done'}" data-mreq-filter="done">已办结 (${Math.max(0, mirrorRequests.length - mirrorPendingCount)})</button>
            </div>
          `
          }

          <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;">
            ${
              mirrorKind === 'pypi' || mirrorKind === 'npm'
                ? `
              <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--q-text-2);cursor:pointer;user-select:none;">
                <input type="checkbox" id="ops-mirror-toggle-deps" ${mirrorShowDeps ? 'checked' : ''} style="width:15px;height:15px;accent-color:var(--q-brand);" />
                <span>显示底层依赖包 (${mirrorKind === 'pypi' ? pypiDepCnt : npmDepCnt})</span>
              </label>
            `
                : ''
            }
            ${
              mirrorKind === 'npm'
                ? `
              <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;color:var(--q-text-2);cursor:pointer;user-select:none;">
                <input type="checkbox" id="ops-mirror-toggle-dsh" ${mirrorIncludeDsh ? 'checked' : ''} style="width:15px;height:15px;accent-color:var(--q-brand);" />
                <span>查看 DSH 系统与插件底层包 (${npmDshCnt})</span>
              </label>
            `
                : ''
            }
            <input
              type="search"
              class="q-input q-input--sm"
              id="ops-mirror-search"
              value="${esc(mirrorKeyword)}"
              placeholder="${mirrorKind === 'requests' ? '检索包名、申请人或用途…' : '实时检索包名、版本号或中文说明…'}"
              style="width:260px;max-width:100%;"
            />
          </div>
        </div>

        <div id="ops-mirror-table-host">
          ${renderMirrorsTableHtml()}
        </div>
      </div>
    `;
  };

  const currentCatalogEmptyText = () => {
    if (catalogKeyword.trim()) return `未找到匹配「${catalogKeyword.trim()}」的能力条目`;
    if (subTab === 'apps') return '暂未导入独立业务应用包（点击右上角「导入标准包 (.tgz)」即可一键自动识别部署并配置人员权限）';
    if (subTab === 'presets') return '暂无数字员工';
    if (subTab === 'skills') return '暂无技能（点击右上角「+ 导入技能 (.zip / .md)」或「+ 在线编写技能」）';
    if (subTab === 'mcps') return '暂无工具连接器（点击右上角「+ 新建连接器」或从「服务与模型」转 MCP）';
    return '暂无工作台插件';
  };

  const renderActiveCatalogRowsHtml = () => {
    const srcRows =
      subTab === 'apps'
        ? appItems
        : subTab === 'presets'
          ? presetItems
          : subTab === 'skills'
            ? skillItems
            : subTab === 'mcps'
              ? mcpItems
              : pluginItems;
    return renderCatalogTable(filterCatalogRows(srcRows), currentCatalogEmptyText());
  };

  const paint = () => {
    syncTopbarTools();
    view.innerHTML = `
      ${
        catalogMode === 'mirrorsOnly'
          ? ''
          : `
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'apps'}" data-ctab="apps" data-cat-tab="apps">
          <span>业务应用</span>
          <span class="q-count">${appItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'presets'}" data-ctab="presets" data-cat-tab="presets">
          <span>数字员工</span>
          <span class="q-count">${presetItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'skills'}" data-ctab="skills" data-cat-tab="skills">
          <span>技能</span>
          <span class="q-count">${skillItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'mcps'}" data-ctab="mcps" data-cat-tab="mcps">
          <span>工具连接器 (MCP)</span>
          <span class="q-count">${mcpItems.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'plugins'}" data-ctab="plugins" data-cat-tab="plugins">
          <span>工作台插件</span>
          <span class="q-count">${pluginItems.length}</span>
        </button>
        ${
          catalogMode === 'excludeMirrors'
            ? ''
            : `
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'mirrors'}" data-ctab="mirrors" data-cat-tab="mirrors">
          <span>内网软件源</span>
          <span class="q-count" data-tone="${mirrorPendingCount ? 'warn' : ''}">${mirrorPendingCount || mirrorsTotalCount}</span>
        </button>
        `
        }
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'reviews'}" data-ctab="reviews" data-cat-tab="reviews">
          <span>上架审批</span>
          <span class="q-count" data-tone="${pendingReqs.length ? 'warn' : ''}">${pendingReqs.length || wsItems.length}</span>
        </button>
      </div>
      `
      }

      ${
        ['apps', 'presets', 'skills', 'mcps', 'plugins'].includes(subTab)
          ? `
        <div class="ops-toolbar">
          <div style="display:flex;align-items:center;gap:4px;">
            ${
              subTab === 'apps'
                ? `<span class="q-section-title">已上架业务应用 (${appItems.length})</span>${helpTip('已授权业务应用自动挂载至获权成员左侧导航栏；含托管后端容器的应用支持「运行参数」秒级热更新与实时日志查看。')}`
                : subTab === 'presets'
                  ? `<span class="q-section-title">数字员工名录 (${presetItems.length})</span>${helpTip('统一管理「通用助手」及平台组装/应用随包自带的数字员工，支持在线配置角色指令、技能、依赖引擎与展陈媒体。')}`
                  : subTab === 'skills'
                    ? `<span class="q-section-title">办公技能库 (${skillItems.length})</span>${helpTip('遵循 agentskills.io 规范，兼容纯规范 SKILL.md 与含 scripts/references/assets 的标准 .zip 技能包，支持一键导出 .zip。')}`
                    : subTab === 'mcps'
                      ? `<span class="q-section-title">工具连接器 (MCP) (${mcpItems.length})</span>${helpTip('支持标准远程 Streamable-HTTP/SSE、本地进程 stdio (command/args/env) 与 OpenAPI/HTTP 转 MCP 工具服务。')}`
                      : `<span class="q-section-title">工作台插件 (${pluginItems.length})</span>${helpTip('控制工作台标准 .tgz 插件的启用范围、旁路展陈媒体及人员授权；除平台核心文档引擎外均可按需下架。')}`
            }
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            ${subTab === 'apps' ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-open-svc-drawer">后端服务路由配置</button>` : ''}
            <input class="q-input ops-search-sm" id="ops-cat-search" type="search" placeholder="搜索名称、标识或场景说明…" value="${esc(catalogKeyword)}" />
          </div>
        </div>
        <div id="ops-cat-table-host">${renderActiveCatalogRowsHtml()}</div>
      `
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
                    <th style="min-width:180px;">能力名称与说明</th>
                    <th style="width:96px;">分类</th>
                    <th style="width:168px;max-width:196px;">申请人 / 部门</th>
                    <th style="width:136px;">拟发布可见范围</th>
                    <th style="width:104px;">状态</th>
                    <th style="width:128px;">提交时间</th>
                    <th class="q-col-actions">操作</th>
                  </tr>
                </thead>
                <tbody>
                  ${
                    requests.length
                      ? requests
                          .map((r) => {
                            const scopeText =
                              r.target_scope === 'public' || r.target_scope === 'company'
                                ? '全员公开'
                                : '指定人员可用';
                            return `
                        <tr class="q-row">
                          <td style="min-width:180px;">
                            <div style="font-weight:500;">${esc(r.title)}</div>
                            <div class="q-subtle">${esc(r.note || r.description || '—')}</div>
                          </td>
                          <td class="q-nowrap"><span class="q-tag">${esc(catLabel(r.category))}</span></td>
                          <td class="q-nowrap" style="max-width:196px;">
                            <div style="overflow:hidden;text-overflow:ellipsis;">${esc(r.real_name || r.username)}</div>
                            ${r.dept_path ? `<div class="q-subtle" style="max-width:172px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(r.dept_path)}">${esc(r.dept_path)}</div>` : ''}
                          </td>
                          <td class="q-muted q-nowrap">${esc(scopeText)}</td>
                          <td class="q-nowrap">
                            <span class="q-status" data-tone="${r.status === 'approved' ? 'ok' : r.status === 'rejected' ? 'danger' : 'warn'}">
                              <i class="q-status__dot"></i>
                              <span>${r.status === 'approved' ? '已批准' : r.status === 'rejected' ? '已退回' : '待审核'}</span>
                            </span>
                          </td>
                          <td class="q-subtle q-nowrap">${esc(fmtTime(r.created_at))}</td>
                          <td class="q-col-actions">
                            <div class="q-actions">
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
                    <th style="min-width:160px;">自建能力名称</th>
                    <th style="width:96px;">分类</th>
                    <th style="width:168px;max-width:196px;">创建人 / 部门</th>
                    <th style="min-width:180px;">职责或接口摘要</th>
                    <th style="width:104px;">合规状态</th>
                    <th style="width:128px;">更新时间</th>
                    <th class="q-col-actions">操作</th>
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
                          <td style="font-weight:500;min-width:160px;">${esc(w.title)}</td>
                          <td class="q-nowrap"><span class="q-tag">${esc(catLabel(w.category))}</span></td>
                          <td class="q-nowrap" style="max-width:196px;">
                            <div style="overflow:hidden;text-overflow:ellipsis;">${esc(w.real_name || w.username)}</div>
                            ${w.dept_path ? `<div class="q-subtle" style="max-width:172px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(w.dept_path)}">${esc(w.dept_path)}</div>` : ''}
                          </td>
                          <td class="q-muted" style="min-width:180px;">${esc(summary)}</td>
                          <td class="q-nowrap">
                            <span class="q-status" data-tone="${banned ? 'danger' : 'ok'}">
                              <i class="q-status__dot"></i>
                              <span>${banned ? '已封禁' : '正常'}</span>
                            </span>
                          </td>
                          <td class="q-subtle q-nowrap">${esc(fmtTime(w.updated_at))}</td>
                          <td class="q-col-actions">
                            <div class="q-actions">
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

    view.querySelectorAll('[data-pypi-cat]').forEach((b) => {
      b.onclick = () => {
        mirrorPypiCat = b.getAttribute('data-pypi-cat') || 'all';
        paint();
      };
    });

    view.querySelectorAll('[data-npm-cat]').forEach((b) => {
      b.onclick = () => {
        mirrorNpmCat = b.getAttribute('data-npm-cat') || 'all';
        paint();
      };
    });

    view.querySelectorAll('[data-art-cat]').forEach((b) => {
      b.onclick = () => {
        mirrorArtifactCat = b.getAttribute('data-art-cat') || 'all';
        paint();
      };
    });

    view.querySelectorAll('[data-mreq-filter]').forEach((b) => {
      b.onclick = () => {
        mirrorReqFilter = b.getAttribute('data-mreq-filter') || 'all';
        paint();
      };
    });

    view.querySelector('#ops-mirror-toggle-deps')?.addEventListener('change', (ev) => {
      mirrorShowDeps = Boolean(ev.target.checked);
      paint();
    });

    view.querySelector('#ops-mirror-toggle-dsh')?.addEventListener('change', (ev) => {
      mirrorIncludeDsh = Boolean(ev.target.checked);
      void renderCatalog(view, toolsEl, { tab: 'mirrors', mirrorKind: 'npm' });
    });

    view.querySelector('#ops-mirror-copy-setup')?.addEventListener('click', (ev) => {
      void copyText(ev.currentTarget.getAttribute('data-setup-cmd') || '', '已复制本机源配置命令');
    });

    const mirrorSearchEl = view.querySelector('#ops-mirror-search');
    if (mirrorSearchEl) {
      bindLiveSearchInput(
        mirrorSearchEl,
        (val) => {
          mirrorKeyword = val;
          const hostEl = view.querySelector('#ops-mirror-table-host');
          if (hostEl) {
            hostEl.innerHTML = renderMirrorsTableHtml();
            bindMirrorsTableActions(hostEl);
          }
        },
        { debounceMs: 80 },
      );
    }

    view.querySelector('#ops-artifact-upload-btn')?.addEventListener('click', () => {
      openArtifactUploadDrawer();
    });

    view.querySelector('#ops-pypi-upload-btn')?.addEventListener('click', () => {
      openPkgUploadDrawer('pypi');
    });

    view.querySelector('#ops-npm-upload-btn')?.addEventListener('click', () => {
      openPkgUploadDrawer('npm');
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

    const bindCatalogTableActions = (scopeEl) => {
      if (!scopeEl) return;
      scopeEl.querySelectorAll('[data-rtcfg-svc]').forEach((btn) => {
        btn.onclick = () => {
          const svc = btn.getAttribute('data-rtcfg-svc');
          const title = btn.getAttribute('data-rtcfg-title') || svc;
          if (svc) void openManagedAppRuntimeDrawer(svc, title);
        };
      });

      scopeEl.querySelectorAll('[data-logs-svc]').forEach((btn) => {
        btn.onclick = () => {
          const svc = btn.getAttribute('data-logs-svc');
          const title = btn.getAttribute('data-logs-title') || svc;
          if (svc) void openManagedAppLogsDrawer(svc, title);
        };
      });

      scopeEl.querySelectorAll('[data-jump-svc]').forEach((btn) => {
        btn.onclick = () => {
          const sid = btn.getAttribute('data-jump-svc') || '';
          if (sid) void switchPanel('resources', { tab: 'api', editServiceId: sid, pushHistory: true });
        };
      });

      scopeEl.querySelectorAll('[data-debug-mcp]').forEach((btn) => {
        btn.onclick = () => {
          const key = btn.getAttribute('data-debug-mcp');
          const found = items.find((x) => x.item === key);
          if (found) void openMcpToolDebugDrawer(found);
        };
      });

      scopeEl.querySelectorAll('[data-edit-visual]').forEach((btn) => {
        btn.onclick = () => {
          const key = btn.getAttribute('data-edit-visual');
          const found = items.find((x) => x.item === key);
          if (found) openVisualDrawer(found.category, found);
        };
      });

      scopeEl.querySelectorAll('[data-acl-item]').forEach((btn) => {
        btn.onclick = () => {
          const key = btn.getAttribute('data-acl-item');
          const found = items.find((x) => x.item === key);
          if (found) openAclDrawer(found);
        };
      });

      scopeEl.querySelectorAll('[data-grant-bycap]').forEach((btn) => {
        btn.onclick = () => {
          const key = btn.getAttribute('data-grant-bycap');
          if (key) void switchPanel('users', { tab: 'by_capability', item: key, pushHistory: true });
        };
      });

      scopeEl.querySelectorAll('[data-toggle-def]').forEach((btn) => {
        btn.onclick = async () => {
          const key = btn.getAttribute('data-toggle-def');
          const curDef = btn.getAttribute('data-cur-def') === '1';
          const nextDef = !curDef;
          const found = items.find((x) => x.item === key);
          btn.disabled = true;
          const r = await api(`/admin/catalog/${encodeCatalogItemPath(key)}`, {
            method: 'PATCH',
            body: { default_enabled: nextDef },
          });
          btn.disabled = false;
          if (r.ok) {
            toast(`已将「${(found && found.title) || key}」设为${nextDef ? '默认开启' : '按需开启'}`);
            void renderCatalog(view, toolsEl, { tab: subTab });
          } else {
            toast(r.error || '切换默认状态失败', 'danger');
          }
        };
      });

      scopeEl.querySelectorAll('[data-del-item]').forEach((btn) => {
        btn.onclick = async () => {
          const key = btn.getAttribute('data-del-item');
          const title = btn.getAttribute('data-del-title') || key;
          const hasSvc = btn.getAttribute('data-has-svc') === '1';
          const isBuiltin = btn.getAttribute('data-is-builtin') === '1';
          const curTab = subTab;
          const ok = await confirmModal({
            title: `下架「${title}」？`,
            body: hasSvc
              ? '下架后该应用将从平台目录及成员工作台中移除，并自动停止清理关联的托管后端容器（历史业务数据卷保留）。'
              : isBuiltin
                ? '下架后该内置能力将从平台目录及成员工作台中永久移除，系统重启也不会自动复活（如需恢复可重新导入或接入）。'
                : '下架后该能力将从平台目录及成员工作台中移除。',
            confirmText: '确认下架',
            tone: 'danger',
          });
          if (!ok) return;
          btn.disabled = true;
          const r = await api(`/admin/catalog/${encodeCatalogItemPath(key)}`, { method: 'DELETE' });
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
    };

    const catSearchEl = view.querySelector('#ops-cat-search');
    if (catSearchEl) {
      bindLiveSearchInput(
        catSearchEl,
        (val) => {
          catalogKeyword = val;
          const hostEl = view.querySelector('#ops-cat-table-host');
          if (hostEl) {
            hostEl.innerHTML = renderActiveCatalogRowsHtml();
            bindCatalogTableActions(hostEl);
          }
        },
        { debounceMs: 80 },
      );
    }

    bindCatalogTableActions(view.querySelector('#ops-cat-table-host') || view);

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

    view.querySelectorAll('[data-approve-req]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-approve-req');
        const ok = await confirmModal({
          title: '批准上架该能力？',
          body: '批准后将按所选可见与授权范围发布至能力目录，后续可随时在「授权与展陈」中调整。',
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

  if (opts.focusItem) {
    const rows = Array.from(view.querySelectorAll('[data-cat-row]'));
    const targetRow = rows.find((el) => el.getAttribute('data-cat-row') === opts.focusItem);
    if (targetRow) {
      targetRow.setAttribute('aria-selected', 'true');
      targetRow.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  }

  if (opts.openNewPreset) {
    openVisualDrawer('preset', null);
  } else if (opts.openApiFromServiceId) {
    void openMcpOnboardingDrawer({ initialMode: 'openapi', preselectServiceId: opts.openApiFromServiceId });
  } else if (opts.openAclItem) {
    const aclTarget = items.find((x) => x.item === opts.openAclItem);
    if (aclTarget) openAclDrawer(aclTarget);
  }
  return items;
}
