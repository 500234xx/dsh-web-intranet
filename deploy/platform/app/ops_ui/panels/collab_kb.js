import { api, esc, helpTip, toast } from '../core.js';

/**
 * /ops → 服务与模型 → 协同与知识检索（子页签）
 * - 双层多令牌机制：平台配置 1..N 个公共知识底座 Bearer Token（+ 可选演示模拟制度库），员工在资料库自助绑定个人/部门专属 Token；
 * - 个人与共享草稿 100% 留存小信本地（L0/L1/L2 三层索引），不再向知识底座外推个人草稿切片；
 * - 全部参数落库 platform_config 即时生效，结构化可编辑表 + ? 帮助气泡，零裸多行文本框。
 */
export async function renderCollabKbSection(hostEl, { tiers = [] } = {}) {
  if (!hostEl) return;
  hostEl.innerHTML = '<div class="q-subtle" style="padding:18px 0;">正在加载协同文档与多令牌知识检索配置…</div>';

  let settings = null;
  let indexStatus = null;

  const ensurePublicTokensArray = (s) => {
    if (!s) return [];
    if (Array.isArray(s.kb_public_tokens) && s.kb_public_tokens.length) {
      return s.kb_public_tokens.map((t, idx) => ({
        id: String(t.id || `pub-${idx + 1}`),
        name: String(t.name || `公共令牌 ${idx + 1}`),
        token: String(t.token || ''),
        token_preview: String(t.token_preview || ''),
        has_token: Boolean(t.has_token || (t.token && t.token !== '')),
        enabled: t.enabled !== false,
      }));
    }
    if (s.kb_has_token || s.kb_bearer_token) {
      return [
        {
          id: 'pub-default',
          name: '默认公共令牌',
          token: String(s.kb_bearer_token || '******'),
          token_preview: '',
          has_token: true,
          enabled: true,
        },
      ];
    }
    return [];
  };

  const loadData = async () => {
    const [cfgRes, idxRes] = await Promise.all([
      api('/admin/collab-kb/settings', { noCache: true }),
      api('/admin/collab-kb/index-status', { noCache: true }),
    ]);
    const rawSettings = cfgRes.data?.settings || {};
    rawSettings.kb_public_tokens = ensurePublicTokensArray(rawSettings);
    settings = rawSettings;
    indexStatus = idxRes.data || {};
  };

  const paint = () => {
    if (!hostEl.isConnected) return;
    const s = settings || {};
    const counts = indexStatus?.counts || {};
    const pubTokens = Array.isArray(s.kb_public_tokens) ? s.kb_public_tokens : [];
    const tierOpts = (
      Array.isArray(tiers) && tiers.length
        ? tiers
        : [
            { id: 'dsh-fast', name: '极速模型' },
            { id: 'dsh-default', name: '思考模型' },
          ]
    )
      .map(
        (t) =>
          `<option value="${esc(t.id)}" ${t.id === (s.index_llm_tier || 'dsh-fast') ? 'selected' : ''}>${esc(t.name || t.id)} (${esc(t.id)})</option>`,
      )
      .join('');

    hostEl.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:16px;margin-top:14px;" data-testid="ops-collab-kb-panel">
        <!-- 卡片 1：公司级知识服务底座（sgcc-bdc v1.7.3）连接与双层多令牌策略 -->
        <section class="q-card" style="padding:16px 18px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15px;">公司级知识服务底座（sgcc-bdc v1.7.3）与协同引擎</h3>
              ${helpTip('采用「平台公共多 Token + 员工个人多 Token」双层只读机制：此处配置的公共令牌自动探测全公司共享知识空间向全员开放；部门或项目受限空间由员工在「资料库 → 公司知识库」中绑定本人专属 Token 隔离访问。员工个人草稿 100% 留存小信本地，绝不外推。')}
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ckb-test-btn">一键连通性测试</button>
              <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ckb-save-btn">保存全部策略</button>
            </div>
          </div>

          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;">
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;font-weight:500;">
              <input type="checkbox" id="ckb-enabled" ${s.kb_enabled ? 'checked' : ''} />
              <span>启用公司知识服务底座在线检索</span>
            </label>
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;font-weight:500;">
              <input type="checkbox" id="ckb-mock-enabled" ${s.kb_mock_enabled ? 'checked' : ''} />
              <span>启用内置演示电力制度库 ${helpTip('供无内网底座的测试或演示环境开箱体验 3 套典型电力通信、基建物资与公文规范制度库；正式内网投产关闭即可。')}</span>
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>知识底座 Base URL ${helpTip('例如 http://<内网IP>:<端口>，系统自动对接 /api/sgcc-bdc/service 与 /api/sgcc-bdc/doHttpService')}</span>
              <input class="q-input q-input--sm" id="ckb-base-url" value="${esc(s.kb_base_url || '')}" placeholder="http://10.x.x.x:8099" />
            </label>
            <label style="display:flex;flex-direction:column;gap:4px;font-size:12.5px;">
              <span>默认单空间召回条数 (recall_num)</span>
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

        <!-- 卡片 2：平台公共知识底座 Token 池（1..N 结构化可编辑表） -->
        <section class="q-card" style="padding:16px 18px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15px;">平台公共知识底座 Token 池（全员共享）</h3>
              ${helpTip('支持配置多个公共 Bearer Token（如：公司规章制度总库、电力安规公共库）。系统自动按各令牌探测在线知识空间并在问答时按归属令牌分组并发召回。非全员开放的部门专库无需在此配置，由员工在个人资料库绑定本人 Token 即可。')}
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ckb-add-pub-token-btn">+ 新增公共 Token</button>
            </div>
          </div>

          <div class="q-table-wrap">
            <table class="q-table q-table--compact" data-testid="ops-kb-public-tokens-table">
              <thead>
                <tr>
                  <th style="width:220px;">备注名称</th>
                  <th>Bearer Token（脱敏保护）</th>
                  <th style="width:110px;">启用状态</th>
                  <th style="width:150px;">操作</th>
                </tr>
              </thead>
              <tbody>
                ${
                  pubTokens.length
                    ? pubTokens
                        .map(
                          (tok, idx) => `
                      <tr class="q-row" data-ptok-idx="${idx}">
                        <td>
                          <input class="q-input q-input--sm" data-ptok-field="name" value="${esc(tok.name || '')}" placeholder="如：公司公共规章库" />
                        </td>
                        <td>
                          <div style="display:flex;align-items:center;gap:8px;">
                            <input
                              type="password"
                              class="q-input q-input--sm"
                              data-ptok-field="token"
                              value="${esc(tok.token || '')}"
                              placeholder="${tok.has_token ? `已保存（${esc(tok.token_preview || '******')}，留空不覆盖）` : '粘贴永久 Bearer Token'}"
                              autocomplete="new-password"
                            />
                            ${tok.token_preview ? `<span class="q-tag">${esc(tok.token_preview)}</span>` : ''}
                          </div>
                        </td>
                        <td>
                          <label style="display:inline-flex;align-items:center;gap:6px;font-size:12.5px;cursor:pointer;">
                            <input type="checkbox" data-ptok-field="enabled" ${tok.enabled !== false ? 'checked' : ''} />
                            <span>${tok.enabled !== false ? '已启用' : '已停用'}</span>
                          </label>
                        </td>
                        <td>
                          <div style="display:flex;align-items:center;gap:6px;">
                            <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-test-ptok="${idx}">测试</button>
                            <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-ptok="${idx}">移除</button>
                          </div>
                        </td>
                      </tr>
                    `,
                        )
                        .join('')
                    : '<tr><td colspan="4" class="q-subtle" style="text-align:center;padding:16px;">暂未配置平台公共知识令牌，点击右上角「+ 新增公共 Token」添加，或勾选上方「内置演示电力制度库」体验。</td></tr>'
                }
              </tbody>
            </table>
          </div>
        </section>

        <!-- 卡片 3：个人与共享资料库本地三层索引（L0/L1/L2）与夜间低峰调度 -->
        <section class="q-card" style="padding:16px 18px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div style="display:flex;align-items:center;gap:8px;">
              <h3 style="margin:0;font-size:15px;">本地资料库三层索引（L0/L1/L2）与夜间低峰调度</h3>
              ${helpTip('白天上传/改稿 0 大模型耗时秒级进入结构就绪（纯本地存储，不外推个人草稿）；夜间低峰时段自动按 content_hash 增量生成 L1 文档摘要与 L0 文件夹导览，失败严格标红不写假摘要。')}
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
                      (f) =>
                        `<tr><td>${esc(f.rel_path)}</td><td><code>${esc(f.space_id)}</code></td><td style="color:var(--q-danger);">${esc(f.error)}</td><td>${esc(f.updated_at)}</td></tr>`,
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

    const syncFormToState = () => {
      const nextTokens = (settings.kb_public_tokens || []).map((orig, idx) => {
        const tr = hostEl.querySelector(`tr[data-ptok-idx="${idx}"]`);
        if (!tr) return orig;
        const nm = String(tr.querySelector('[data-ptok-field="name"]')?.value || '').trim();
        const tk = String(tr.querySelector('[data-ptok-field="token"]')?.value || '').trim();
        const en = Boolean(tr.querySelector('[data-ptok-field="enabled"]')?.checked);
        return {
          ...orig,
          name: nm || `公共令牌 ${idx + 1}`,
          token: tk || (orig.has_token ? '******' : ''),
          enabled: en,
        };
      });
      settings = {
        ...settings,
        kb_enabled: Boolean(hostEl.querySelector('#ckb-enabled')?.checked),
        kb_mock_enabled: Boolean(hostEl.querySelector('#ckb-mock-enabled')?.checked),
        kb_base_url: String(hostEl.querySelector('#ckb-base-url')?.value || '').trim(),
        kb_public_tokens: nextTokens,
        kb_recall_num: Number(hostEl.querySelector('#ckb-recall-num')?.value || 10),
        kb_rerank_score: Number(hostEl.querySelector('#ckb-rerank-score')?.value || 0.35),
        univer_collab_url: String(hostEl.querySelector('#ckb-collab-url')?.value || '').trim(),
        index_night_enabled: Boolean(hostEl.querySelector('#ckb-night-enabled')?.checked),
        index_night_window: String(hostEl.querySelector('#ckb-night-window')?.value || '01:00-06:00').trim(),
        index_llm_tier: String(hostEl.querySelector('#ckb-llm-tier')?.value || 'dsh-fast').trim(),
        index_max_concurrency: Number(hostEl.querySelector('#ckb-concurrency')?.value || 2),
      };
    };

    hostEl.querySelector('#ckb-add-pub-token-btn')?.addEventListener('click', () => {
      syncFormToState();
      const seq = (settings.kb_public_tokens?.length || 0) + 1;
      settings.kb_public_tokens = [
        ...(settings.kb_public_tokens || []),
        {
          id: `pub-${Date.now().toString(36)}-${seq}`,
          name: seq === 1 ? '公司公共规章库' : `公共令牌 ${seq}`,
          token: '',
          token_preview: '',
          has_token: false,
          enabled: true,
        },
      ];
      paint();
    });

    hostEl.querySelectorAll('[data-del-ptok]').forEach((btn) => {
      btn.onclick = () => {
        syncFormToState();
        const idx = Number(btn.getAttribute('data-del-ptok'));
        settings.kb_public_tokens.splice(idx, 1);
        paint();
      };
    });

    const runTestToken = async (tokRow = null) => {
      syncFormToState();
      const outEl = hostEl.querySelector('#ckb-test-result');
      if (outEl) {
        outEl.style.color = 'var(--q-text-2)';
        outEl.textContent = tokRow ? `正在测试「${tokRow.name}」连通性…` : '正在探测公司知识服务底座…';
      }
      const r = await api('/admin/collab-kb/test', {
        method: 'POST',
        body: {
          kb_base_url: settings.kb_base_url,
          kb_mock_enabled: settings.kb_mock_enabled,
          token_id: tokRow?.id || '',
          token: tokRow?.token || '',
        },
      });
      const res = r.data || {};
      if (res.ok) {
        if (outEl) {
          outEl.style.color = 'var(--q-brand)';
          const spaceNames = (res.spaces || [])
            .slice(0, 5)
            .map((x) => x.name)
            .filter(Boolean)
            .join('、');
          outEl.textContent = res.mock_only
            ? `内置演示制度库已就绪（共 ${res.space_count} 个演示知识空间：${spaceNames}）。`
            : `连通成功（${res.latency_ms} ms）：发现知识空间 ${res.space_count} 个${spaceNames ? `（${spaceNames}）` : ''}，RAG 策略 ${res.rag_count} 个。`;
        }
      } else if (outEl) {
        outEl.style.color = 'var(--q-danger)';
        outEl.textContent = `连通失败：${res.error || r.error || '未知错误'}`;
      }
    };

    hostEl.querySelectorAll('[data-test-ptok]').forEach((btn) => {
      btn.onclick = () => {
        syncFormToState();
        const idx = Number(btn.getAttribute('data-test-ptok'));
        const row = settings.kb_public_tokens[idx];
        void runTestToken(row || null);
      };
    });

    hostEl.querySelector('#ckb-test-btn')?.addEventListener('click', () => {
      void runTestToken(null);
    });

    hostEl.querySelector('#ckb-save-btn')?.addEventListener('click', async () => {
      syncFormToState();
      const r = await api('/admin/collab-kb/settings', {
        method: 'PUT',
        body: {
          kb_enabled: settings.kb_enabled,
          kb_mock_enabled: settings.kb_mock_enabled,
          kb_base_url: settings.kb_base_url,
          kb_public_tokens: settings.kb_public_tokens,
          clear_kb_token: (settings.kb_public_tokens || []).length === 0,
          kb_recall_num: settings.kb_recall_num,
          kb_rerank_score: settings.kb_rerank_score,
          univer_collab_url: settings.univer_collab_url,
          index_night_enabled: settings.index_night_enabled,
          index_night_window: settings.index_night_window,
          index_llm_tier: settings.index_llm_tier,
          index_max_concurrency: settings.index_max_concurrency,
        },
      });
      if (!r.ok) {
        toast(r.error || '保存配置失败', 'danger');
        return;
      }
      const next = r.data?.settings || settings;
      next.kb_public_tokens = ensurePublicTokensArray(next);
      settings = next;
      toast('多令牌知识检索与协同策略已即时生效');
      paint();
    });

    hostEl.querySelector('#ckb-refresh-idx-btn')?.addEventListener('click', async () => {
      await loadData();
      paint();
    });

    hostEl.querySelector('#ckb-scan-btn')?.addEventListener('click', async () => {
      toast('正在执行本地资料库全量增量索引扫描…');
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
