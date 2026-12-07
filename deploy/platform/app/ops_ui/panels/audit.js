import {
  ACTION_FILTER_OPTIONS,
  BASE,
  actionLabel,
  api,
  auditActorLabel,
  auditTargetLabel,
  buildCatalogTitleMap,
  closeModal,
  confirmModal,
  esc,
  fmtTime,
  openModal,
  toast,
  toolNameLabel,
} from '../core.js';

let subTab = 'sessions'; // 'sessions' | 'events'

function frameSummaryLabel(f) {
  const raw = String((f && (f.step_summary || f.summary)) || '').trim();
  if (!raw) return actionLabel(f && f.action_type);
  const m = raw.match(/^(?:mcp__[^_]+__)?(browser_[a-z_]+)(?:\s*·\s*(.*))?$/i);
  if (m) {
    const base = toolNameLabel(m[1]);
    const rest = String(m[2] || '').replace(/\[ref=[^\]]*\]/g, '').trim();
    return rest ? `${base} · ${rest}` : base;
  }
  return raw;
}

export async function openNativeTrajectoryInspector(actorUsername, sessionId, isCurrentlyRunning = true) {
  const uname = String(actorUsername || '').trim();
  const sid = String(sessionId || '').trim();
  if (!uname || !sid) {
    toast('该记录缺少关联成员账号或原生会话标识', 'warn');
    return;
  }
  const targetUrl = `/user/${encodeURIComponent(uname)}/#inspect_session=${encodeURIComponent(sid)}`;

  if (!isCurrentlyRunning) {
    const okWake = await confirmModal({
      title: `唤醒「${uname}」的工作台并打开只读轨迹巡检？`,
      body: '该成员个人工作台当前处于休眠状态。确认后将唤醒其实例并以服务端强制只读护栏模式打开原生对话轨迹（全程记录 admin_inspect_instance 审计，禁止任何写操作）。',
      confirmText: '唤醒并打开只读巡检',
    });
    if (!okWake) return;
    const startRes = await api(`/admin/instances/${encodeURIComponent(uname)}/start`, {
      method: 'POST',
      body: {},
    });
    if (!startRes.ok) {
      toast(startRes.error || `唤醒 ${uname} 工作台实例失败`, 'danger');
      return;
    }
    toast(`已下发 ${uname} 实例唤醒指令，正在新标签页打开原生轨迹巡检…`);
    window.open(targetUrl, '_blank', 'noopener');
    return;
  }

  const okInspect = await confirmModal({
    title: `打开「${uname}」原生轨迹只读巡检？`,
    body: '将在新标签页以服务端只读护栏（front-proxy 拦截全部非 GET 请求）打开该会话的原生思维链、工具参数与文件预览，并写入 admin_inspect_instance 审计流水。',
    confirmText: '新标签页打开只读巡检',
  });
  if (!okInspect) return;
  window.open(targetUrl, '_blank', 'noopener');
}

function openFrameZoomModal(frames, startIdx) {
  let idx = startIdx;
  let keyHandler = null;
  const cleanupModal = () => {
    if (keyHandler) {
      document.removeEventListener('keydown', keyHandler);
      keyHandler = null;
    }
    closeModal();
  };
  const renderIdx = () => {
    const f = frames[idx];
    if (!f) return;
    const imgUrl = `${BASE}/api/admin/audit/frames/${encodeURIComponent(f.id)}.png`;
    const stepNo = f.step || f.id;
    openModal({
      title: `第 ${stepNo} 帧画面 · ${frameSummaryLabel(f)}`,
      size: 'l',
      dismissible: true,
      html: `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div style="display:flex;justify-content:center;background:var(--q-surface-1);padding:12px;border-radius:var(--q-r-md);border:1px solid var(--q-line);">
            <img src="${esc(imgUrl)}" alt="网页操作关键帧" style="max-width:100%;max-height:70vh;object-fit:contain;" />
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
            <span class="q-subtle">${esc(f.target_url || '')}</span>
            <div style="display:flex;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="aud-frame-prev" ${idx <= 0 ? 'disabled' : ''}>上一帧</button>
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="aud-frame-next" ${idx >= frames.length - 1 ? 'disabled' : ''}>下一帧</button>
              <button type="button" class="q-btn q-btn--primary q-btn--sm" id="aud-frame-close">关闭</button>
            </div>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#aud-frame-prev').onclick = () => {
          if (idx > 0) {
            idx -= 1;
            renderIdx();
          }
        };
        el.querySelector('#aud-frame-next').onclick = () => {
          if (idx < frames.length - 1) {
            idx += 1;
            renderIdx();
          }
        };
        el.querySelector('#aud-frame-close').onclick = cleanupModal;
        if (!keyHandler) {
          keyHandler = (ev) => {
            if (!document.getElementById('aud-frame-close')) {
              document.removeEventListener('keydown', keyHandler);
              keyHandler = null;
              return;
            }
            if (ev.key === 'ArrowLeft' && idx > 0) {
              idx -= 1;
              renderIdx();
            } else if (ev.key === 'ArrowRight' && idx < frames.length - 1) {
              idx += 1;
              renderIdx();
            }
          };
          document.addEventListener('keydown', keyHandler);
        }
      },
    });
  };
  renderIdx();
}

async function openBrowserFramesViewer(sid, actorUsername, actorLabel, presetLabel, isRunning, catalogTitleMap) {
  const replayRoot = document.getElementById('ops-replay-root');
  if (!replayRoot) return;

  const [evRes, frRes] = await Promise.all([
    api(`/admin/audit?session_id=${encodeURIComponent(sid)}&order=asc&limit=200`),
    api(`/admin/audit/sessions/${encodeURIComponent(sid)}/frames?include_image=0`),
  ]);
  if (!evRes.ok) {
    toast(evRes.error || '加载会话审计摘要失败', 'danger');
    return;
  }
  const events = (evRes.data && evRes.data.events) || [];
  const frames = (frRes.data && frRes.data.frames) || [];

  replayRoot.innerHTML = `
    <section class="ops-replay-screen" role="dialog" aria-modal="true" aria-label="受控网页关键帧与审计摘要" data-testid="ops-session-replay">
      <header class="ops-replay-head">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;flex-wrap:wrap;">
          <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ops-replay-back">‹ 返回审计列表</button>
          <span class="q-sep">·</span>
          <span style="font-weight:600;" class="q-nowrap">会话巡检 · ${esc(actorLabel)}</span>
          <span class="q-tag">${esc(presetLabel)}</span>
          <span class="q-subtle">共 ${events.length} 条审计摘要 / ${frames.length} 帧受控浏览器红框画面</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ops-replay-open-native">新标签页打开原生轨迹巡检</button>
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ops-replay-close">关闭 (Esc)</button>
        </div>
      </header>
      <div class="ops-replay-body">
        <div class="ops-replay-grid">
          <div style="display:flex;flex-direction:column;gap:12px;">
            <div class="ops-card ops-card--subtle" style="padding:14px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
              <div>
                <div style="font-weight:600;color:var(--q-text-1);">完整无截断思维链、工具参数与产出文档预览请使用原生轨迹只读巡检</div>
                <div class="q-subtle">下方仅展示平台侧轻量脱敏动作索引，点击右上角「新标签页打开原生轨迹巡检」可零失真查看完整原生界面。</div>
              </div>
            </div>
            <div class="q-section-title">轻量动作审计索引 (${events.length})</div>
            ${
              events.length
                ? `<ol class="q-tl">
                    ${events
                      .map((ev) => {
                        const targetDisp = auditTargetLabel(ev, catalogTitleMap);
                        const toolBadge = ev.tool_name ? toolNameLabel(ev.tool_name) : '';
                        return `
                        <li class="q-tl__item" data-tone="${ev.is_error ? 'danger' : 'done'}">
                          <time class="q-tl__time">${esc(fmtTime(ev.at))}</time>
                          <div class="q-tl__main">
                            <b>${esc(actionLabel(ev.action))}</b>
                            ${targetDisp ? `<span class="q-muted"> ${esc(targetDisp)}</span>` : ''}
                            ${toolBadge ? `<span class="q-tag" style="margin-left:6px;">${esc(toolBadge)}</span>` : ''}
                          </div>
                        </li>
                      `;
                      })
                      .join('')}
                  </ol>`
                : `<div class="q-subtle">该会话暂无动作记录</div>`
            }
          </div>

          <aside style="display:flex;flex-direction:column;gap:12px;">
            <div class="q-section-title">受控浏览器红框关键帧 (${frames.length})</div>
            ${
              frames.length
                ? frames
                    .map(
                      (f, idx) => `
                  <div class="ops-frame-card" data-frame-idx="${idx}">
                    ${f.has_image !== false ? `<img src="${BASE}/api/admin/audit/frames/${encodeURIComponent(f.id)}.png" alt="关键帧" />` : ''}
                    <div class="ops-frame-card__meta">
                      <div style="font-weight:600;color:var(--q-text-1);">步骤 ${esc(f.step || f.id)} · ${esc(frameSummaryLabel(f))}</div>
                      <div class="q-subtle q-nowrap" style="overflow:hidden;text-overflow:ellipsis;">${esc(f.target_url || '')}</div>
                    </div>
                  </div>
                `,
                    )
                    .join('')
                : `<div class="q-subtle" style="padding:18px;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-1);">本会话未涉及受控浏览器网页画面</div>`
            }
          </aside>
        </div>
      </div>
    </section>
  `;

  const closeReplay = () => replayRoot.replaceChildren();
  replayRoot.querySelector('#ops-replay-back').onclick = closeReplay;
  replayRoot.querySelector('#ops-replay-close').onclick = closeReplay;
  replayRoot.querySelector('#ops-replay-open-native').onclick = () => {
    void openNativeTrajectoryInspector(actorUsername, sid, isRunning);
  };
  replayRoot.querySelectorAll('[data-frame-idx]').forEach((card) => {
    card.onclick = () => openFrameZoomModal(frames, Number(card.getAttribute('data-frame-idx') || 0));
  });
}

export async function renderAudit(view, toolsEl) {
  const [catRes, uRes, instRes] = await Promise.all([
    api('/admin/catalog'),
    api('/admin/users/permissions'),
    api('/admin/instances'),
  ]);
  const catalogTitleMap = buildCatalogTitleMap((catRes.data && catRes.data.items) || []);
  const users = (uRes.data && uRes.data.users) || [];
  const units = (uRes.data && uRes.data.units) || [];
  const runningUsers = new Set(
    ((instRes.data && instRes.data.instances) || [])
      .filter((it) => it.running)
      .map((it) => it.username),
  );
  for (const u of users) {
    if (u.running) runningUsers.add(u.username);
  }
  const userNameMap = new Map(
    users.map((u) => [u.username, u.real_name ? `${u.real_name} (${u.username})` : u.username]),
  );
  const unitUserSetMap = new Map();
  for (const u of users) {
    const un = String(u.unit_name || u.company_name || '').trim();
    if (un) {
      if (!unitUserSetMap.has(un)) unitUserSetMap.set(un, new Set());
      unitUserSetMap.get(un).add(u.username);
    }
  }

  view.innerHTML = `
    <div class="ops-toolbar">
      <div class="q-seg" role="group">
        <button type="button" class="q-seg__item" aria-pressed="${subTab === 'sessions'}" id="aud-tab-sess">智能体会话轨迹与浏览器关键帧</button>
        <button type="button" class="q-seg__item" aria-pressed="${subTab === 'events'}" id="aud-tab-ev">平台治理与安全事件流水</button>
      </div>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="aud-export-csv">导出审计 CSV</button>
    </div>

    <form id="aud-filter-form" class="ops-toolbar">
      <div class="ops-filters">
        <select class="q-input" name="unit_filter" style="width:190px;">
          <option value="">全部所属单位</option>
          ${units.map((un) => `<option value="${esc(un)}">${esc(un)}</option>`).join('')}
        </select>
        <select class="q-input" name="action" style="width:186px;">
          ${ACTION_FILTER_OPTIONS.map((opt) => `<option value="${esc(opt.value)}">${esc(opt.label)}</option>`).join('')}
        </select>
        <input class="q-input" name="actor" placeholder="按成员账号筛选…" style="width:156px;" />
        <input class="q-input" name="q" placeholder="搜索提问摘要、网址或会话标识…" style="width:236px;" />
        <button type="submit" class="q-btn q-btn--primary q-btn--md">查询</button>
        <button type="reset" class="q-btn q-btn--ghost q-btn--md" id="aud-reset-btn">重置</button>
      </div>
    </form>

    <div id="aud-results-box"></div>
  `;

  const form = view.querySelector('#aud-filter-form');
  const buildParams = () => {
    const fd = new FormData(form);
    const p = new URLSearchParams();
    for (const [k, v] of fd.entries()) {
      if (k === 'unit_filter') continue;
      if (String(v || '').trim()) p.set(k, String(v).trim());
    }
    p.set('limit', '100');
    return { params: p, unitFilter: String(fd.get('unit_filter') || '').trim() };
  };

  if (toolsEl) {
    toolsEl.innerHTML = `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-aud-refresh">刷新</button>`;
    toolsEl.querySelector('#btn-aud-refresh').onclick = () => runQuery();
  }

  const runQuery = async () => {
    const box = view.querySelector('#aud-results-box');
    if (!box) return;
    const { params: p, unitFilter } = buildParams();
    const allowedUnitUsers = unitFilter ? unitUserSetMap.get(unitFilter) || new Set() : null;

    if (subTab === 'sessions') {
      const r = await api(`/admin/audit/sessions?${p.toString()}`);
      let sessions = (r.data && r.data.sessions) || [];
      if (allowedUnitUsers) {
        sessions = sessions.filter((s) => allowedUnitUsers.has(s.actor));
      }
      box.innerHTML = `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th style="width:132px;">最近活跃</th>
                <th style="width:168px;">成员</th>
                <th style="width:148px;">选用数字员工</th>
                <th style="min-width:168px;">会话摘要</th>
                <th style="width:200px;">交互规模</th>
                <th class="q-col-actions">巡检与关键帧</th>
              </tr>
            </thead>
            <tbody>
              ${
                sessions.length
                  ? sessions
                      .map((s) => {
                        const pid = s.preset_id || 'standard';
                        const pLabel = catalogTitleMap.get(pid) || '通用助手';
                        const actorDisp = auditActorLabel(s.actor, userNameMap);
                        const isRun = runningUsers.has(s.actor);
                        const fCnt = Number(s.frame_count || 0);
                        return `
                    <tr class="q-row">
                      <td class="q-subtle q-nowrap">${esc(fmtTime(s.last_at))}</td>
                      <td class="q-nowrap" style="font-weight:500;">${esc(actorDisp)}</td>
                      <td class="q-nowrap"><span class="q-tag">${esc(pLabel)}</span></td>
                      <td style="min-width:168px;">${esc(s.title || '日常对话会话')}</td>
                      <td class="q-muted q-nowrap">${Number(s.max_turn || 0)} 轮 · ${Number(s.tool_count || 0)} 次工具 · ${fCnt} 帧画面</td>
                      <td class="q-col-actions">
                        <div class="q-actions">
                          ${
                            fCnt > 0
                              ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-open-frames="${esc(s.session_id)}" data-raw-actor="${esc(s.actor)}" data-actor="${esc(actorDisp)}" data-preset="${esc(pLabel)}">红框关键帧 (${fCnt})</button>`
                              : `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-open-frames="${esc(s.session_id)}" data-raw-actor="${esc(s.actor)}" data-actor="${esc(actorDisp)}" data-preset="${esc(pLabel)}">摘要</button>`
                          }
                          <button type="button" class="q-btn q-btn--primary q-btn--sm" data-inspect-native="${esc(s.session_id)}" data-raw-actor="${esc(s.actor)}" data-running="${isRun ? '1' : '0'}">新标签页打开原生轨迹巡检</button>
                        </div>
                      </td>
                    </tr>
                  `;
                      })
                      .join('')
                  : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">当前筛选条件下无对话会话记录</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `;

      box.querySelectorAll('[data-inspect-native]').forEach((btn) => {
        btn.onclick = () =>
          void openNativeTrajectoryInspector(
            btn.getAttribute('data-raw-actor'),
            btn.getAttribute('data-inspect-native'),
            btn.getAttribute('data-running') === '1',
          );
      });

      box.querySelectorAll('[data-open-frames]').forEach((btn) => {
        btn.onclick = () => {
          const rawActor = btn.getAttribute('data-raw-actor') || '';
          void openBrowserFramesViewer(
            btn.getAttribute('data-open-frames'),
            rawActor,
            btn.getAttribute('data-actor'),
            btn.getAttribute('data-preset'),
            runningUsers.has(rawActor),
            catalogTitleMap,
          );
        };
      });
    } else {
      p.set('category', 'default');
      const r = await api(`/admin/audit?${p.toString()}`);
      let events = (r.data && r.data.events) || [];
      if (allowedUnitUsers) {
        events = events.filter((e) => allowedUnitUsers.has(e.actor));
      }
      box.innerHTML = `
        <div class="q-table-wrap">
          <table class="q-table q-table--compact">
            <thead>
              <tr>
                <th style="width:132px;">时间</th>
                <th style="width:160px;">操作成员</th>
                <th style="width:176px;">事件类型</th>
                <th>关联目标或说明</th>
                <th class="q-col-num" style="width:96px;">耗时</th>
              </tr>
            </thead>
            <tbody>
              ${
                events.length
                  ? events
                      .map((e) => {
                        const actorDisp = auditActorLabel(e.actor, userNameMap);
                        return `
                  <tr class="q-row">
                    <td class="q-subtle q-nowrap">${esc(fmtTime(e.at))}</td>
                    <td class="q-nowrap" style="font-weight:500;">${esc(actorDisp)}</td>
                    <td class="q-nowrap"><span class="q-tag">${esc(actionLabel(e.action))}</span></td>
                    <td class="q-muted">${esc(String(auditTargetLabel(e, catalogTitleMap) || '—').slice(0, 140))}</td>
                    <td class="q-col-num q-subtle">${e.duration_ms != null ? `${e.duration_ms} ms` : '—'}</td>
                  </tr>
                `;
                      })
                      .join('')
                  : `<tr><td colspan="5" class="q-subtle" style="padding:28px;text-align:center;">当前筛选条件下无事件记录</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `;
    }
  };

  view.querySelector('#aud-tab-sess').onclick = () => {
    subTab = 'sessions';
    view.querySelector('#aud-tab-sess').setAttribute('aria-pressed', 'true');
    view.querySelector('#aud-tab-ev').setAttribute('aria-pressed', 'false');
    void runQuery();
  };
  view.querySelector('#aud-tab-ev').onclick = () => {
    subTab = 'events';
    view.querySelector('#aud-tab-ev').setAttribute('aria-pressed', 'true');
    view.querySelector('#aud-tab-sess').setAttribute('aria-pressed', 'false');
    void runQuery();
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    void runQuery();
  };
  view.querySelector('#aud-reset-btn').onclick = () => setTimeout(runQuery, 0);
  view.querySelector('#aud-export-csv').onclick = () => {
    const { params: p } = buildParams();
    window.open(`${BASE}/api/admin/audit/export.csv?${p.toString()}`, '_blank', 'noopener');
  };

  await runQuery();
}
