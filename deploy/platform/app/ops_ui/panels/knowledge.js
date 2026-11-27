import { BASE, api, confirmModal, esc, fmtBytes, fmtTime, toast } from '../core.js';

let subTab = 'templates'; // 'templates' | 'spaces'

function spaceTypeLabel(kind) {
  if (kind === 'company_templates') return '公共模板';
  if (kind === 'dept') return '部门知识库';
  if (kind === 'team' || kind === 'project') return '项目空间';
  if (kind === 'personal') return '个人空间';
  return kind || '团队空间';
}

function docExtTag(doc) {
  const ext = String(doc.ext || '').toLowerCase() || (String(doc.title || '').match(/\.[a-z0-9]+$/i)?.[0] ?? '');
  if (ext === '.docx' || ext === '.doc') return 'Word 模板';
  if (ext === '.pptx' || ext === '.ppt') return 'PPT 模板';
  if (ext === '.xlsx' || ext === '.xls') return 'Excel 模板';
  if (ext === '.md') return '云文档模板';
  return ext.replace('.', '').toUpperCase() || '文档';
}

function loadOnlyOfficeScript(src) {
  if (window.DocsAPI && window.DocsAPI.DocEditor) {
    return Promise.resolve(window.DocsAPI);
  }
  return new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[data-oo-script="${src}"]`);
    if (existing) {
      existing.addEventListener('load', () => resolve(window.DocsAPI));
      existing.addEventListener('error', () => reject(new Error('无法加载在线协同编辑脚本')));
      return;
    }
    const s = document.createElement('script');
    s.src = src;
    s.async = true;
    s.dataset.ooScript = src;
    s.onload = () => {
      if (window.DocsAPI && window.DocsAPI.DocEditor) resolve(window.DocsAPI);
      else reject(new Error('在线协同文档服务未就绪'));
    };
    s.onerror = () => reject(new Error('在线协同文档服务未启动或不可达'));
    document.head.appendChild(s);
  });
}

async function openTemplateEditorOverlay(doc, onRefresh) {
  const replayRoot = document.getElementById('ops-replay-root');
  if (!replayRoot) return;

  const ext = String(doc.ext || '').toLowerCase();
  const isOffice = ['.docx', '.doc', '.pptx', '.ppt', '.xlsx', '.xls'].includes(ext);

  if (!isOffice) {
    const dRes = await api(`/library/docs/${encodeURIComponent(doc.id)}`);
    if (!dRes.ok) {
      toast(dRes.error || '读取模板内容失败', 'danger');
      return;
    }
    const fullDoc = dRes.data.doc || doc;
    replayRoot.innerHTML = `
      <section class="ops-replay-screen" role="dialog" aria-modal="true" aria-label="在线编辑公共模板">
        <header class="ops-replay-head">
          <div style="display:flex;align-items:center;gap:10px;min-width:0;">
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="tpl-ed-back">‹ 返回模板库</button>
            <span class="q-sep">·</span>
            <input class="q-input q-input--sm" id="tpl-ed-title" value="${esc(fullDoc.title)}" style="width:320px;font-weight:600;" />
            <span class="q-subtle">版本 v${Number(fullDoc.version_no || 1)}</span>
          </div>
          <div style="display:flex;gap:8px;">
            <button type="button" class="q-btn q-btn--primary q-btn--sm" id="tpl-ed-save">保存修订</button>
            <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="tpl-ed-close">关闭</button>
          </div>
        </header>
        <div class="ops-replay-body">
          <div style="max-width:860px;margin:0 auto;">
            <textarea class="q-textarea q-textarea--doc" id="tpl-ed-content" style="min-height:calc(100vh - 150px);">${esc(fullDoc.content_text || '')}</textarea>
          </div>
        </div>
      </section>
    `;
    const closeEd = () => replayRoot.replaceChildren();
    replayRoot.querySelector('#tpl-ed-back').onclick = closeEd;
    replayRoot.querySelector('#tpl-ed-close').onclick = closeEd;
    replayRoot.querySelector('#tpl-ed-save').onclick = async () => {
      const nextTitle = String(replayRoot.querySelector('#tpl-ed-title').value || '').trim() || fullDoc.title;
      const nextContent = replayRoot.querySelector('#tpl-ed-content').value;
      const r = await api(`/library/docs/${encodeURIComponent(fullDoc.id)}`, {
        method: 'PUT',
        body: {
          title: nextTitle,
          content_text: nextContent,
          base_version: fullDoc.version_no,
        },
      });
      if (r.ok) {
        toast('模板内容已保存并生成新版本');
        closeEd();
        if (onRefresh) onRefresh();
      } else {
        toast(r.error || '保存失败', 'danger');
      }
    };
    return;
  }

  let ooInstance = null;
  replayRoot.innerHTML = `
    <section class="ops-replay-screen" role="dialog" aria-modal="true" aria-label="OnlyOffice 在线协同编辑">
      <header class="ops-replay-head">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;">
          <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="oo-ed-back">‹ 返回模板库</button>
          <span class="q-sep">·</span>
          <span style="font-weight:600;" class="q-nowrap">${esc(doc.title)}</span>
          <span class="q-tag">多人实时协同编辑</span>
        </div>
        <div style="display:flex;gap:8px;">
          <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/library/docs/${encodeURIComponent(doc.id)}/raw" target="_blank" rel="noopener">下载原件</a>
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="oo-ed-close">完成并关闭</button>
        </div>
      </header>
      <div style="flex:1;position:relative;min-height:0;background:var(--q-surface-1);" id="oo-stage-wrap">
        <div id="oo-editor-mount" style="width:100%;height:100%;"></div>
      </div>
    </section>
  `;

  const cleanup = () => {
    try {
      if (ooInstance && typeof ooInstance.destroyEditor === 'function') {
        ooInstance.destroyEditor();
      }
    } catch {
      // ignore
    }
    replayRoot.replaceChildren();
    if (onRefresh) onRefresh();
  };
  replayRoot.querySelector('#oo-ed-back').onclick = cleanup;
  replayRoot.querySelector('#oo-ed-close').onclick = cleanup;

  const cfgRes = await api(`/library/docs/${encodeURIComponent(doc.id)}/onlyoffice-config`);
  const stage = replayRoot.querySelector('#oo-stage-wrap');
  if (!cfgRes.ok) {
    const prevRes = await fetch(`${BASE}/api/library/docs/${encodeURIComponent(doc.id)}/preview`, {
      credentials: 'same-origin',
    }).catch(() => null);
    const prevHtml = prevRes && prevRes.ok ? await prevRes.text() : '';
    if (stage) {
      stage.style.overflowY = 'auto';
      stage.style.padding = '24px 28px';
      stage.innerHTML = `
        <div style="max-width:900px;margin:0 auto;display:flex;flex-direction:column;gap:16px;">
          <div class="q-notice">
            在线协同文档服务当前未启用或正在启动（${esc(cfgRes.error || '请确认 OnlyOffice 容器已运行')}）。以下为当前模板版式预览，您也可直接下载原件修改后重新上传更新。
          </div>
          <div class="ops-card">${prevHtml || '<span class="q-subtle">暂无预览内容</span>'}</div>
        </div>
      `;
    }
    return;
  }

  const rawData = cfgRes.data || {};
  const editorConfig = rawData.config || rawData;
  const scriptSrc =
    rawData.script_url ||
    rawData.api_js_url ||
    '/onlyoffice/web-apps/apps/api/documents/api.js';

  try {
    const DocsAPI = await loadOnlyOfficeScript(scriptSrc);
    ooInstance = new DocsAPI.DocEditor('oo-editor-mount', editorConfig);
  } catch (err) {
    if (stage) {
      stage.style.padding = '28px';
      stage.innerHTML = `
        <div class="q-notice" style="max-width:720px;margin:0 auto;">
          ${esc(err.message || '在线协同编辑器加载失败')}。请确认已启动 OnlyOffice 服务，或点击右上角「下载原件」本地编辑后重新上传。
        </div>
      `;
    }
  }
}

export async function renderKnowledge(view, toolsEl, opts = {}) {
  if (opts.tab) subTab = opts.tab;

  if (toolsEl) {
    toolsEl.innerHTML = `
      <label class="q-btn q-btn--primary q-btn--sm" style="cursor:pointer;">
        <span>+ 上传标准模板</span>
        <input type="file" accept=".docx,.pptx,.xlsx,.md" id="ops-tpl-upload" style="display:none;" />
      </label>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-know-new-md">+ 新建云文档模板</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-know-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-know-refresh').onclick = () => renderKnowledge(view, toolsEl);
    toolsEl.querySelector('#ops-tpl-upload').onchange = async (ev) => {
      const f = ev.target.files && ev.target.files[0];
      ev.target.value = '';
      if (!f) return;
      const extMatch = f.name.match(/\.[a-z0-9]+$/i);
      const ext = extMatch ? extMatch[0].toLowerCase() : '';
      if (ext === '.md') {
        const txt = await f.text();
        const r = await api('/library/docs', {
          method: 'POST',
          body: {
            space_id: 'sp-company-templates',
            title: f.name,
            ext: '.md',
            content_text: txt,
          },
        });
        if (r.ok) {
          toast(`已上传标准模板「${f.name}」`);
          void renderKnowledge(view, toolsEl);
        } else {
          toast(r.error || '上传模板失败', 'danger');
        }
        return;
      }
      const buf = await f.arrayBuffer();
      const qs = new URLSearchParams({
        space_id: 'sp-company-templates',
        title: f.name,
        ...(ext ? { ext } : {}),
      });
      const r = await api(`/library/docs?${qs.toString()}`, {
        method: 'POST',
        headers: { 'Content-Type': f.type || 'application/octet-stream' },
        body: buf,
      });
      if (r.ok) {
        toast(`已上传公共标准模板「${f.name}」`);
        void renderKnowledge(view, toolsEl);
      } else {
        toast(r.error || '上传模板失败', 'danger');
      }
    };
    toolsEl.querySelector('#btn-know-new-md').onclick = async () => {
      const title = await confirmModal({
        title: '新建公共云文档模板',
        confirmText: '创建并编辑',
        inputLabel: '模板名称',
        inputPlaceholder: '例如：跨部门项目周报标准模板.md',
      });
      if (!title) return;
      const finalTitle = title.endsWith('.md') ? title : `${title}.md`;
      const r = await api('/library/docs', {
        method: 'POST',
        body: {
          space_id: 'sp-company-templates',
          title: finalTitle,
          ext: '.md',
          content_text: `# ${title.replace(/\.md$/i, '')}\n\n## 一、本期工作概述\n\n## 二、重点事项进展\n\n## 三、下阶段工作计划\n`,
        },
      });
      if (r.ok && r.data.doc) {
        toast(`已创建模板「${finalTitle}」`);
        await renderKnowledge(view, toolsEl);
        void openTemplateEditorOverlay(r.data.doc, () => renderKnowledge(view, toolsEl));
      } else {
        toast(r.error || '创建模板失败', 'danger');
      }
    };
  }

  const [tplRes, spSummaryRes] = await Promise.all([
    api('/library/docs?view=space&space_id=sp-company-templates'),
    api('/admin/library/spaces-summary').catch(() => ({ ok: false, status: 404, data: {} })),
  ]);

  const templates = ((tplRes.data && tplRes.data.docs) || []).filter((d) => !d.is_folder);

  let spacesList = [];
  if (spSummaryRes.ok && spSummaryRes.data) {
    spacesList = spSummaryRes.data.spaces || spSummaryRes.data.items || [];
  } else if (spSummaryRes.status === 404) {
    const fallbackSp = await api('/library/spaces').catch(() => ({ ok: false, data: {} }));
    spacesList = ((fallbackSp.data && fallbackSp.data.spaces) || []).filter((s) => s.kind !== 'personal');
  }

  const paint = () => {
    view.innerHTML = `
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'templates'}" data-ktab="templates">
          <span>公共标准模板库</span>
          <span class="q-count">${templates.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'spaces'}" data-ktab="spaces">
          <span>部门与团队知识库</span>
          <span class="q-count">${spacesList.length}</span>
        </button>
      </div>

      ${
        subTab === 'templates'
          ? `
        <div class="q-subtle">
          公共标准模板面向全员只读开放，员工可在「知识库 → 模板中心」一键选用或让数字员工直接套用红头公文、汇报 PPT 规范格式。
        </div>

        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>模板名称</th>
                <th style="width:120px;">类型</th>
                <th style="width:96px;">当前版本</th>
                <th style="width:110px;">文件大小</th>
                <th style="width:140px;">最近修订</th>
                <th class="q-col-actions" style="width:210px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                templates.length
                  ? templates
                      .map(
                        (doc) => `
                    <tr class="q-row">
                      <td style="font-weight:500;">${esc(doc.title)}</td>
                      <td><span class="q-tag">${esc(docExtTag(doc))}</span></td>
                      <td class="q-subtle">v${Number(doc.version_no || 1)}</td>
                      <td class="q-subtle">${esc(fmtBytes(doc.size_bytes))}</td>
                      <td class="q-subtle q-nowrap">${esc(fmtTime(doc.updated_at || doc.created_at))}</td>
                      <td class="q-col-actions">
                        <div style="display:inline-flex;gap:6px;">
                          <button type="button" class="q-btn q-btn--primary q-btn--sm" data-edit-tpl="${esc(doc.id)}">在线编辑</button>
                          <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/library/docs/${encodeURIComponent(doc.id)}/raw" target="_blank" rel="noopener">下载</a>
                          <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-tpl="${esc(doc.id)}" data-tpl-title="${esc(doc.title)}">删除</button>
                        </div>
                      </td>
                    </tr>
                  `,
                      )
                      .join('')
                  : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">暂无公共标准模板，点击右上角「+ 上传标准模板」导入 .docx / .pptx / .xlsx / .md 文件</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `
          : `
        <div class="q-subtle">
          汇总展示全平台公共模板库、各部门自动映射知识库及跨部门项目协作空间的文档沉淀规模。
        </div>

        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>知识库空间名称</th>
                <th style="width:140px;">空间类型</th>
                <th style="width:130px;">沉淀文档数</th>
                <th style="width:140px;">占用存储</th>
                <th style="width:150px;">创建人 / 归属</th>
              </tr>
            </thead>
            <tbody>
              ${
                spacesList.length
                  ? spacesList
                      .map((sp) => {
                        const docCnt = sp.doc_count ?? sp.docs_count ?? sp.document_count ?? 0;
                        const bytes = sp.total_bytes ?? sp.size_bytes ?? sp.storage_bytes ?? 0;
                        return `
                      <tr class="q-row">
                        <td style="font-weight:500;">${esc(sp.name || sp.title || sp.id)}</td>
                        <td><span class="q-tag">${esc(spaceTypeLabel(sp.kind || sp.space_type || sp.type))}</span></td>
                        <td class="q-muted">${Number(docCnt)} 篇</td>
                        <td class="q-subtle">${esc(fmtBytes(bytes))}</td>
                        <td class="q-subtle">${esc(sp.owner || sp.created_by || '平台自动分配')}</td>
                      </tr>
                    `;
                      })
                      .join('')
                  : `<tr><td colspan="5" class="q-subtle" style="padding:28px;text-align:center;">暂无部门与团队知识库统计记录</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `
      }
    `;

    view.querySelectorAll('[data-ktab]').forEach((b) => {
      b.onclick = () => {
        subTab = b.dataset.ktab;
        paint();
      };
    });

    view.querySelectorAll('[data-edit-tpl]').forEach((btn) => {
      btn.onclick = () => {
        const id = btn.getAttribute('data-edit-tpl');
        const found = templates.find((x) => x.id === id);
        if (found) {
          void openTemplateEditorOverlay(found, () => renderKnowledge(view, toolsEl));
        }
      };
    });

    view.querySelectorAll('[data-del-tpl]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-del-tpl');
        const title = btn.getAttribute('data-tpl-title') || id;
        const ok = await confirmModal({
          title: `删除公共标准模板「${title}」？`,
          body: '删除后员工将无法在模板中心继续引用该模板，已复制到个人空间的副本不受影响。',
          confirmText: '确认删除',
          tone: 'danger',
        });
        if (!ok) return;
        const r = await api(`/library/docs/${encodeURIComponent(id)}`, { method: 'DELETE' });
        if (r.ok) {
          toast(`已删除模板「${title}」`);
          void renderKnowledge(view, toolsEl);
        } else {
          toast(r.error || '删除模板失败', 'danger');
        }
      };
    });
  };

  paint();
}
