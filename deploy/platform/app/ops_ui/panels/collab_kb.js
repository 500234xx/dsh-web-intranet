import { api, esc, helpTip, toast } from '../core.js';

/**
 * /ops → 服务与模型 → 协同与知识检索（子页签）
 * - 全部参数落库 platform_config 即时生效，零硬编码；
 * - 严禁裸多行文本框，使用结构化表格与 ? 帮助气泡。
 */
export async function renderCollabKbSection(hostEl, { tiers = [] } = {}) {
  if (!hostEl) return;
  hostEl.innerHTML = '<div class="q-subtle" style="padding:18px 0;">正在加载协同文档与知识检索配置…</div>';

  let settings = null;
  let indexStatus = null;
  let remoteSpaces = [];
  let remoteRags = [];
  let directoryUsers = [];

  const loadData = async () => {
    const [cfgRes, idxRes, dirRes] = await Promise.all([
      api('/admin/collab-kb/settings', { noCache: true }),
      api('/admin/collab-kb/index-status', { noCache: true }),
      api('/idp/directory', { noCache: true }).catch(() => ({ ok: false, data: {} })),
    ]);
    settings = cfgRes.data?.settings || {};
    indexStatus = idxRes.data || {};
    directoryUsers = Array.isArray(dirRes.data?.users) ? dirRes.data.users.filter((u) => u.enabled !== false) : [];
  };

  const paint = () => {
    if (!hostEl.isConnected) return;
    const s = settings || {};
    const counts = indexStatus?.counts || {};
    const pubSpaces = Array.isArray(s.kb_public_spaces) ? s.kb_public_spaces : [];
    const tierOpts = (Array.isArray(tiers) && tiers.length ? tiers : [{ id: 'dsh-fast', name: '极速模型' }, { id: 'dsh-default', name: '思考模型' }])
      .map(
        (t) =>
          `<option value="${esc(t.id)}" ${t.id === (s.index_llm_tier || 'dsh-fast') ? 'selected' : ''}>${esc(t.name || t.id)} (${esc(t.id)})</option>`,
      )
      .join('');

    hostEl.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;margin-top:14px;" data-testid="ops-collab-kb-panel">
        <!-- 卡片 1：公司级知识服务底座（sgcc-bdc v1.7.3）连接与精排 -->
        <section class="q-card" style="padding:16px 18px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15px;">公司级知识服务底座（sgcc-bdc v1.7.3）与协同引擎</h3>
              ${helpTip('统一采用单一永久 Authorization: Bearer Token，支持批量写切片（2.4.5）、非空保护删切片（2.4.7）、ReRank 混合召回（2.1.5，强制关闭文档详情）与公共知识空间直连（2.3.1 / 2.1.6）。未启用时自动降级本地 PostgreSQL 全文检索。')}
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ckb-test-btn">一键连通性测试</button>
              <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ckb-save-btn">保存全部策略</button>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;">
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;font-weight:500;">
              <input type="checkbox" id="ckb-enabled" ${s.kb_enabled ? 'checked' : ''} />
              <span>启用公司知识服务底座向量检索与 ReRank</span>
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>知识底座 Base URL ${helpTip('例如 http://<内网IP>:<端口>，系统自动拼接 /api/sgcc-bdc/service 与 /api/sgcc-bdc/doHttpService')}</span>
              <input class="q-input q-input--sm" id="ckb-base-url" value="${esc(s.kb_base_url || '')}" placeholder="http://10.x.x.x:8099" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>永久 Bearer Token（脱敏存储）${helpTip('留空或保持 ****** 不覆盖已保存令牌')}</span>
              <input type="password" class="q-input q-input--sm" id="ckb-token" value="${esc(s.kb_bearer_token || '')}" placeholder="${s.kb_has_token ? '已配置（留空保持不变）' : '输入永久 Bearer Token'}" autocomplete="new-password" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>DSH 专用向量知识库 ID ${helpTip('供个人/共享资料库 L2 语义切片落库的 knowledge_base_id（2.4.5 / 2.4.7）')}</span>
              <input class="q-input q-input--sm" id="ckb-kb-id" value="${esc(s.kb_knowledge_base_id || '')}" placeholder="sgcc_xxxxxxxxxxxx" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>默认召回条数 (recall_num)</span>
              <input type="number" min="1" max="50" class="q-input q-input--sm" id="ckb-recall-num" value="${esc(s.kb_recall_num ?? 10)}" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>ReRank 精排阈值 (rerank_score)</span>
              <input type="number" step="0.05" min="0" max="1" class="q-input q-input--sm" id="ckb-rerank-score" value="${esc(s.kb_rerank_score ?? 0.35)}" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>平台协同引擎地址 (univer-collab) ${helpTip('默认 http://univer-collab:8095，通常无需修改')}</span>
              <input class="q-input q-input--sm" id="ckb-collab-url" value="${esc(s.univer_collab_url || 'http://univer-collab:8095')}" />
            </label>
          </div>
          <div id="ckb-test-result" style="margin-top:10px;font-size:12.5px;"></div>
        </section>

        <!-- 卡片 2：公司既有公共知识空间开放配置（结构化可编辑表） -->
        <section class="q-card" style="padding:16px 18px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15px;">开放的公司公共知识空间</h3>
              ${helpTip('从公司知识底座在线拉取既有知识空间（2.3.1）及可选 RAG 策略（2.3.8），勾选开放后员工可在对话 @引用资料库 中直接引用问答，无需搬迁原文件。')}
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ckb-fetch-spaces-btn">拉取在线知识空间</button>
              <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ckb-add-manual-space-btn">+ 手工登记空间</button>
            </div>
          </div>

          ${
            remoteSpaces.length
              ? `
            <div style="margin-bottom:12px;padding:10px;border:1px solid var(--q-line);border-radius:8px;background:var(--q-surface-2);">
              <div style="font-size:12.5px;font-weight:600;margin-bottom:6px;">在线知识空间（点击勾选加入开放列表）：</div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">
                ${remoteSpaces
                  .map((sp) => {
                    const exists = pubSpaces.some((x) => x.space_id === sp.space_id);
                    return `<button type="button" class="q-btn q-btn--sm ${exists ? 'q-btn--primary' : 'q-btn--secondary'}" data-toggle-remote-space="${esc(sp.space_id)}">${exists ? '已加入 · ' : '+ '}${esc(sp.name)} (${esc(sp.doc_num || 0)}篇)</button>`;
                  })
                  .join('')}
              </div>
            </div>
          `
              : ''
          }

          <div class="q-table-wrap">
            <table class="q-table q-table--compact">
              <thead>
                <tr>
                  <th>空间名称</th>
                  <th style="width:180px;">空间 ID</th>
                  <th style="width:180px;">RAG 策略 ID（可选）</th>
                  <th style="width:130px;">可见范围</th>
                  <th>授权人员（指定范围时生效）</th>
                  <th style="width:72px;">操作</th>
                </tr>
              </thead>
              <tbody>
                ${
                  pubSpaces.length
                    ? pubSpaces
                        .map(
                          (sp, idx) => `
                      <tr class="q-row" data-pub-idx="${idx}">
                        <td><input class="q-input q-input--sm" data-ps-field="name" value="${esc(sp.name)}" /></td>
                        <td><input class="q-input q-input--sm" data-ps-field="space_id" value="${esc(sp.space_id)}" /></td>
                        <td>
                          ${
                            remoteRags.length
                              ? `<select class="q-input q-input--sm" data-ps-field="rag_id">
                                   <option value="">直连 chunksQuery (2.1.5)</option>
                                   ${remoteRags.map((rg) => `<option value="${esc(rg.rag_id)}" ${rg.rag_id === (sp.rag_id || '') ? 'selected' : ''}>${esc(rg.name)}</option>`).join('')}
                                 </select>`
                              : `<input class="q-input q-input--sm" data-ps-field="rag_id" value="${esc(sp.rag_id || '')}" placeholder="留空直连 2.1.5" />`
                          }
                        </td>
                        <td>
                          <select class="q-input q-input--sm" data-ps-field="access_mode">
                            <option value="all" ${sp.access_mode !== 'assigned' ? 'selected' : ''}>全员可见</option>
                            <option value="assigned" ${sp.access_mode === 'assigned' ? 'selected' : ''}>指定人员</option>
                          </select>
                        </td>
                        <td>
                          ${
                            sp.access_mode === 'assigned'
                              ? `<div style="display:flex;flex-wrap:wrap;gap:4px;align-items:center;">
                                   ${(sp.allowed_users || [])
                                     .map(
                                       (u) =>
                                         `<span class="q-tag" style="display:inline-flex;align-items:center;gap:4px;">${esc(u)} <button type="button" style="border:0;background:none;cursor:pointer;padding:0;" data-rm-ps-user="${idx}:${esc(u)}">×</button></span>`,
                                     )
                                     .join('')}
                                   <select class="q-input q-input--sm" style="width:130px;" data-add-ps-user="${idx}">
                                     <option value="">+ 添加成员</option>
                                     ${directoryUsers
                                       .filter((u) => !(sp.allowed_users || []).includes(u.username))
                                       .slice(0, 80)
                                       .map((u) => `<option value="${esc(u.username)}">${esc(u.real_name || u.username)} (${esc(u.username)})</option>`)
                                       .join('')}
                                   </select>
                                 </div>`
                              : '<span class="q-subtle">全员自动可见</span>'
                          }
                        </td>
                        <td><button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-ps="${idx}">移除</button></td>
                      </tr>
                    `,
                        )
                        .join('')
                    : '<tr><td colspan="6" class="q-subtle" style="text-align:center;padding:16px;">暂未开放公司公共知识空间，可点击右上角「拉取在线知识空间」勾选添加。</td></tr>'
                }
              </tbody>
            </table>
          </div>
        </section>

        <!-- 卡片 3：资料库三层索引与夜间空闲调度 -->
        <section class="q-card" style="padding:16px 18px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15px;">资料库三层索引（L0/L1/L2）与夜间低峰调度</h3>
              ${helpTip('白天上传/改稿 0 大模型耗时秒级进入结构就绪（可搜索、可按章节精读）；夜间低峰时段自动按 content_hash 增量生成 L1 文档摘要与 L0 文件夹导览，失败严格标红不写假摘要。')}
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ckb-refresh-idx-btn">刷新队列状态</button>
              <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ckb-scan-btn">立即触发增量扫描</button>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-bottom:14px;">
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;font-weight:500;">
              <input type="checkbox" id="ckb-night-enabled" ${s.index_night_enabled !== false ? 'checked' : ''} />
              <span>启用夜间空闲自动生成 L1/L0 摘要</span>
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>夜间调度时间窗（东八区 HH:MM-HH:MM）</span>
              <input class="q-input q-input--sm" id="ckb-night-window" value="${esc(s.index_night_window || '01:00-06:00')}" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>索引摘要专用模型档位</span>
              <select class="q-input q-input--sm" id="ckb-llm-tier">${tierOpts}</select>
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>最大并发任务数（1–8）</span>
              <input type="number" min="1" max="8" class="q-input q-input--sm" id="ckb-concurrency" value="${esc(s.index_max_concurrency ?? 2)}" />
            </label>
          </div>

          <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px;" data-testid="ops-index-status-badges">
            <span class="q-tag">总文档：${esc(indexStatus?.total_docs ?? 0)}</span>
            <span class="q-tag">L0 目录导览：${esc(indexStatus?.folder_summaries ?? 0)}</span>
            <span class="q-tag" style="color:var(--q-brand);">语义就绪：${esc(counts.ready ?? 0)}</span>
            <span class="q-tag">结构就绪：${esc(counts.structural_ready ?? 0)}</span>
            <span class="q-tag">索引中：${esc(counts.indexing ?? 0)}</span>
            ${(counts.skipped || 0) > 0 ? `<span class="q-tag">非文本免索引：${esc(counts.skipped)}</span>` : ''}
            <span class="q-tag" style="${(counts.failed || 0) > 0 ? 'color:var(--q-danger);' : ''}">失败待重试：${esc(counts.failed ?? 0)}</span>
          </div>

          ${
            Array.isArray(indexStatus?.recent_failures) && indexStatus.recent_failures.length
              ? `
            <div class="q-table-wrap">
              <table class="q-table q-table--compact">
                <thead>
                  <tr><th>文档路径</th><th>空间</th><th>失败原因（Fail-Loud）</th><th>时间</th></tr>
                </thead>
                <tbody>
                  ${indexStatus.recent_failures
                    .map(
                      (f) => `<tr><td>${esc(f.rel_path)}</td><td><code>${esc(f.space_id)}</code></td><td style="color:var(--q-danger);">${esc(f.error)}</td><td>${esc(f.updated_at)}</td></tr>`,
                    )
                    .join('')}
                </tbody>
              </table>
            </div>
          `
              : ''
          }
        </section>
      </div>
    `;

    // 同步当前表单值至 settings 内存快照
    const syncFormToState = () => {
      settings = {
        ...settings,
        kb_enabled: Boolean(hostEl.querySelector('#ckb-enabled')?.checked),
        kb_base_url: String(hostEl.querySelector('#ckb-base-url')?.value || '').trim(),
        kb_bearer_token: String(hostEl.querySelector('#ckb-token')?.value || '').trim(),
        kb_knowledge_base_id: String(hostEl.querySelector('#ckb-kb-id')?.value || '').trim(),
        kb_recall_num: Number(hostEl.querySelector('#ckb-recall-num')?.value || 10),
        kb_rerank_score: Number(hostEl.querySelector('#ckb-rerank-score')?.value || 0.35),
        univer_collab_url: String(hostEl.querySelector('#ckb-collab-url')?.value || '').trim(),
        index_night_enabled: Boolean(hostEl.querySelector('#ckb-night-enabled')?.checked),
        index_night_window: String(hostEl.querySelector('#ckb-night-window')?.value || '01:00-06:00').trim(),
        index_llm_tier: String(hostEl.querySelector('#ckb-llm-tier')?.value || 'dsh-fast').trim(),
        index_max_concurrency: Number(hostEl.querySelector('#ckb-concurrency')?.value || 2),
      };
    };

    hostEl.querySelectorAll('tr[data-pub-idx]').forEach((tr) => {
      const idx = Number(tr.getAttribute('data-pub-idx'));
      tr.querySelectorAll('[data-ps-field]').forEach((el) => {
        el.onchange = () => {
          syncFormToState();
          const field = el.getAttribute('data-ps-field');
          if (!settings.kb_public_spaces[idx]) return;
          settings.kb_public_spaces[idx][field] = el.value;
          if (field === 'access_mode') paint();
        };
      });
    });

    hostEl.querySelectorAll('[data-del-ps]').forEach((btn) => {
      btn.onclick = () => {
        syncFormToState();
        const idx = Number(btn.getAttribute('data-del-ps'));
        settings.kb_public_spaces.splice(idx, 1);
        paint();
      };
    });

    hostEl.querySelectorAll('[data-add-ps-user]').forEach((sel) => {
      sel.onchange = () => {
        if (!sel.value) return;
        syncFormToState();
        const idx = Number(sel.getAttribute('data-add-ps-user'));
        const row = settings.kb_public_spaces[idx];
        if (row) {
          row.allowed_users = Array.from(new Set([...(row.allowed_users || []), sel.value]));
          paint();
        }
      };
    });

    hostEl.querySelectorAll('[data-rm-ps-user]').forEach((btn) => {
      btn.onclick = () => {
        syncFormToState();
        const [idxStr, uname] = String(btn.getAttribute('data-rm-ps-user') || '').split(':');
        const row = settings.kb_public_spaces[Number(idxStr)];
        if (row) {
          row.allowed_users = (row.allowed_users || []).filter((u) => u !== uname);
          paint();
        }
      };
    });

    hostEl.querySelectorAll('[data-toggle-remote-space]').forEach((btn) => {
      btn.onclick = () => {
        syncFormToState();
        const sid = btn.getAttribute('data-toggle-remote-space');
        const existsIdx = settings.kb_public_spaces.findIndex((x) => x.space_id === sid);
        if (existsIdx >= 0) {
          settings.kb_public_spaces.splice(existsIdx, 1);
        } else {
          const found = remoteSpaces.find((x) => x.space_id === sid);
          if (found) {
            settings.kb_public_spaces.push({
              space_id: found.space_id,
              name: found.name,
              rag_id: '',
              synopsis: found.synopsis || '',
              doc_num: found.doc_num || '',
              access_mode: 'all',
              allowed_users: [],
            });
          }
        }
        paint();
      };
    });

    hostEl.querySelector('#ckb-add-manual-space-btn')?.addEventListener('click', () => {
      syncFormToState();
      settings.kb_public_spaces = [
        ...(settings.kb_public_spaces || []),
        { space_id: '', name: '新建公共知识空间', rag_id: '', access_mode: 'all', allowed_users: [] },
      ];
      paint();
    });

    hostEl.querySelector('#ckb-save-btn')?.addEventListener('click', async () => {
      syncFormToState();
      const r = await api('/admin/collab-kb/settings', { method: 'PUT', body: settings });
      if (!r.ok) {
        toast(r.error || '保存配置失败', 'danger');
        return;
      }
      settings = r.data?.settings || settings;
      toast('协同与知识检索策略已即时生效');
      paint();
    });

    hostEl.querySelector('#ckb-test-btn')?.addEventListener('click', async () => {
      syncFormToState();
      const outEl = hostEl.querySelector('#ckb-test-result');
      if (outEl) outEl.textContent = '正在探测公司知识服务底座…';
      const r = await api('/admin/collab-kb/test', {
        method: 'POST',
        body: {
          kb_base_url: settings.kb_base_url,
          kb_bearer_token: settings.kb_bearer_token,
          kb_knowledge_base_id: settings.kb_knowledge_base_id,
        },
      });
      const res = r.data || {};
      if (res.ok) {
        remoteSpaces = Array.isArray(res.spaces) ? res.spaces : remoteSpaces;
        remoteRags = Array.isArray(res.rags) ? res.rags : remoteRags;
        if (outEl) {
          outEl.style.color = 'var(--q-brand)';
          outEl.textContent = `连通成功（${res.latency_ms} ms）：在线知识空间 ${res.space_count} 个，RAG 策略 ${res.rag_count} 个。`;
        }
      } else if (outEl) {
        outEl.style.color = 'var(--q-danger)';
        outEl.textContent = `连通失败：${res.error || r.error || '未知错误'}`;
      }
    });

    hostEl.querySelector('#ckb-fetch-spaces-btn')?.addEventListener('click', async () => {
      const r = await api('/admin/collab-kb/remote-spaces', { noCache: true });
      if (!r.ok) {
        toast(r.error || '拉取在线知识空间失败（请先保存 Base URL 与 Token）', 'danger');
        return;
      }
      remoteSpaces = Array.isArray(r.data?.spaces) ? r.data.spaces : [];
      remoteRags = Array.isArray(r.data?.rags) ? r.data.rags : [];
      toast(`已拉取 ${remoteSpaces.length} 个在线知识空间`);
      paint();
    });

    hostEl.querySelector('#ckb-refresh-idx-btn')?.addEventListener('click', async () => {
      await loadData();
      paint();
    });

    hostEl.querySelector('#ckb-scan-btn')?.addEventListener('click', async () => {
      toast('正在执行全库增量索引扫描…');
      const r = await api('/admin/collab-kb/index-scan', { method: 'POST', body: { force: false } });
      if (!r.ok) {
        toast(r.error || '增量扫描失败', 'danger');
        return;
      }
      const d = r.data || {};
      toast(`增量扫描完成：处理 ${d.processed || 0} 篇（成功 ${d.succeeded || 0}，失败 ${d.failed || 0}）`);
      await loadData();
      paint();
    });
  };

  await loadData();
  paint();
}
