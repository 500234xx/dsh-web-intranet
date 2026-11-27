import { BASE, api, closeModal, esc, fmtTime, openModal } from '../core.js';

let subTab = 'sessions'; // 'sessions' | 'events'

function openFrameZoomModal(frames, startIdx) {
  let idx = startIdx;
  const renderIdx = () => {
    const f = frames[idx];
    if (!f) return;
    const imgUrl = `${BASE}/api/admin/audit/frames/${encodeURIComponent(f.id)}.png`;
    openModal({
      title: `关键帧 #${f.step || f.id} · ${f.step_summary || f.action_type || ''}`,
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
        el.querySelector('#aud-frame-close').onclick = closeModal;
      },
    });
  };
  renderIdx();
}

async function openSessionReplayReader(sid, actor, presetLabel) {
  const replayRoot = document.getElementById('ops-replay-root');
  if (!replayRoot) return;

  const [evRes, frRes] = await Promise.all([
    api(`/admin/audit?session_id=${encodeURIComponent(sid)}&order=asc&limit=500`),
    api(`/admin/audit/sessions/${encodeURIComponent(sid)}/frames?include_image=0`),
  ]);
  const events = (evRes.data && evRes.data.events) || [];
  const frames = (frRes.data && frRes.data.frames) || [];

  replayRoot.innerHTML = `
    <section class="ops-replay-screen" role="dialog" aria-modal="true" aria-label="会话轨迹回放" data-testid="ops-session-replay">
      <header class="ops-replay-head">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;">
          <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ops-replay-back">‹ 返回审计列表</button>
          <span class="q-sep">·</span>
          <span style="font-weight:600;" class="q-nowrap">会话回放 · ${esc(actor)}</span>
          <span class="q-tag">${esc(presetLabel)}</span>
          <span class="q-subtle">共 ${events.length} 条记录 / ${frames.length} 帧网页画面</span>
        </div>
        <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ops-replay-close">关闭 (Esc)</button>
      </header>
      <div class="ops-replay-body">
        <div class="ops-replay-grid">
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div class="q-section-title">会话动作与消息时间线</div>
            ${
              events.length
                ? `<ol class="q-tl">
                    ${events
                      .map((ev) => {
                        const det = ev.detail || {};
                        const bodyParts = [
                          det.user_text,
                          det.thinking ? `【思考】${det.thinking}` : '',
                          det.reply,
                          det.command ? `$ ${det.command}` : '',
                          !det.command && det.args_json ? det.args_json : '',
                          det.output_text,
                          det.summary,
                          det.content,
                          det.output_preview,
                          det.step_summary,
                          det.reason && ev.action !== 'turn_end' ? det.reason : '',
                        ].filter(Boolean);
                        const bodyText = bodyParts.join('\n');
                        return `
                        <li class="q-tl__item" data-tone="${ev.is_error ? 'danger' : 'done'}">
                          <time class="q-tl__time">${esc(fmtTime(ev.at))}</time>
                          <div class="q-tl__main">
                            <b>${esc(ev.action)}</b>
                            <span class="q-muted"> ${esc(ev.target || '')}</span>
                            ${ev.tool_name ? `<span class="q-tag" style="margin-left:6px;">${esc(ev.tool_name)}</span>` : ''}
                          </div>
                          ${bodyText ? `<div class="q-tl__comment" style="white-space:pre-wrap;word-break:break-word;">${esc(String(bodyText).slice(0, 1200))}</div>` : ''}
                        </li>
                      `;
                      })
                      .join('')}
                  </ol>`
                : `<div class="q-subtle">该会话暂无详细动作记录</div>`
            }
          </div>

          <aside style="display:flex;flex-direction:column;gap:12px;">
            <div class="q-section-title">网页自动操作画面留痕 (${frames.length})</div>
            ${
              frames.length
                ? frames
                    .map(
                      (f, idx) => `
                  <div class="ops-frame-card" data-frame-idx="${idx}">
                    ${f.has_image !== false ? `<img src="${BASE}/api/admin/audit/frames/${encodeURIComponent(f.id)}.png" alt="关键帧" />` : ''}
                    <div class="ops-frame-card__meta">
                      <div style="font-weight:600;color:var(--q-text-1);">#${esc(f.step || f.id)} ${esc(f.step_summary || f.summary || f.action_type)}</div>
                      <div class="q-subtle q-nowrap" style="overflow:hidden;text-overflow:ellipsis;">${esc(f.target_url || '')}</div>
                    </div>
                  </div>
                `,
                    )
                    .join('')
                : `<div class="q-subtle" style="padding:18px;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-1);">本会话未触发网页自动操作</div>`
            }
          </aside>
        </div>
      </div>
    </section>
  `;

  const closeReplay = () => replayRoot.replaceChildren();
  replayRoot.querySelector('#ops-replay-back').onclick = closeReplay;
  replayRoot.querySelector('#ops-replay-close').onclick = closeReplay;
  replayRoot.querySelectorAll('[data-frame-idx]').forEach((card) => {
    card.onclick = () => openFrameZoomModal(frames, Number(card.getAttribute('data-frame-idx') || 0));
  });
}

export async function renderAudit(view, toolsEl) {
  const catRes = await api('/admin/catalog?category=preset');
  const presetMap = { standard: '通用助手' };
  for (const p of (catRes.data && catRes.data.items) || []) {
    const pid = (p.spec && p.spec.presetId) || p.item;
    presetMap[pid] = p.title;
  }

  view.innerHTML = `
    <div class="q-tabs" role="tablist">
      <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'sessions'}" id="aud-tab-sess">按会话聚合回放</button>
      <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'events'}" id="aud-tab-ev">原子动作流水</button>
    </div>

    <form id="aud-filter-form" class="ops-toolbar">
      <div class="ops-filters">
        <input class="q-input" name="actor" placeholder="按登录账号过滤…" style="width:170px;" />
        <input class="q-input" name="action" placeholder="按动作类型过滤…" style="width:170px;" />
        <input class="q-input" name="q" placeholder="搜索提问、命令或目标地址…" style="width:240px;" />
        <button type="submit" class="q-btn q-btn--primary q-btn--md">查询</button>
        <button type="reset" class="q-btn q-btn--ghost q-btn--md" id="aud-reset-btn">重置</button>
      </div>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="aud-export-csv">导出 CSV</button>
    </form>

    <div id="aud-results-box"></div>
  `;

  const form = view.querySelector('#aud-filter-form');
  const buildParams = () => {
    const fd = new FormData(form);
    const p = new URLSearchParams();
    for (const [k, v] of fd.entries()) {
      if (String(v || '').trim()) p.set(k, String(v).trim());
    }
    p.set('limit', '100');
    return p;
  };

  if (toolsEl) {
    toolsEl.innerHTML = `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-aud-refresh">刷新</button>`;
    toolsEl.querySelector('#btn-aud-refresh').onclick = () => runQuery();
  }

  const runQuery = async () => {
    const box = view.querySelector('#aud-results-box');
    if (!box) return;
    const p = buildParams();

    if (subTab === 'sessions') {
      const r = await api(`/admin/audit/sessions?${p.toString()}`);
      const sessions = (r.data && r.data.sessions) || [];
      box.innerHTML = `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th style="width:136px;">最近活跃</th>
                <th style="width:130px;">账号</th>
                <th style="width:140px;">数字员工</th>
                <th>会话标题摘要</th>
                <th style="width:200px;">轮次 / 工具 / 画面</th>
                <th class="q-col-actions" style="width:120px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                sessions.length
                  ? sessions
                      .map((s) => {
                        const pid = s.preset_id || 'standard';
                        const pLabel = presetMap[pid] || pid;
                        return `
                    <tr class="q-row">
                      <td class="q-subtle q-nowrap">${esc(fmtTime(s.last_at))}</td>
                      <td class="q-nowrap" style="font-weight:500;">${esc(s.actor)}</td>
                      <td><span class="q-tag">${esc(pLabel)}</span></td>
                      <td>${esc(s.title || s.session_id)}</td>
                      <td class="q-muted q-nowrap">${Number(s.max_turn || 0)} 轮 · ${Number(s.tool_count || 0)} 次工具 · ${Number(s.frame_count || 0)} 帧</td>
                      <td class="q-col-actions">
                        <button type="button" class="q-btn q-btn--primary q-btn--sm" data-open-replay="${esc(s.session_id)}" data-actor="${esc(s.actor)}" data-preset="${esc(pLabel)}">回放会话</button>
                      </td>
                    </tr>
                  `;
                      })
                      .join('')
                  : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">当前筛选条件下无会话记录</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `;

      box.querySelectorAll('[data-open-replay]').forEach((btn) => {
        btn.onclick = () =>
          openSessionReplayReader(
            btn.getAttribute('data-open-replay'),
            btn.getAttribute('data-actor'),
            btn.getAttribute('data-preset'),
          );
      });
    } else {
      p.set('category', 'default');
      const r = await api(`/admin/audit?${p.toString()}`);
      const events = (r.data && r.data.events) || [];
      box.innerHTML = `
        <div class="q-table-wrap">
          <table class="q-table q-table--compact">
            <thead>
              <tr>
                <th style="width:136px;">时间</th>
                <th style="width:120px;">账号</th>
                <th style="width:160px;">动作</th>
                <th>目标</th>
                <th style="width:140px;">工具</th>
                <th style="width:90px;">耗时</th>
              </tr>
            </thead>
            <tbody>
              ${
                events.length
                  ? events
                      .map(
                        (e) => `
                  <tr class="q-row">
                    <td class="q-subtle q-nowrap">${esc(fmtTime(e.at))}</td>
                    <td class="q-nowrap" style="font-weight:500;">${esc(e.actor)}</td>
                    <td><span class="q-tag">${esc(e.action)}</span></td>
                    <td class="q-muted">${esc(String(e.target || '').slice(0, 120))}</td>
                    <td class="q-subtle">${esc(e.tool_name || '—')}</td>
                    <td class="q-subtle">${e.duration_ms != null ? `${e.duration_ms} ms` : '—'}</td>
                  </tr>
                `,
                      )
                      .join('')
                  : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">当前筛选条件下无动作流水</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `;
    }
  };

  view.querySelector('#aud-tab-sess').onclick = () => {
    subTab = 'sessions';
    view.querySelector('#aud-tab-sess').setAttribute('aria-selected', 'true');
    view.querySelector('#aud-tab-ev').setAttribute('aria-selected', 'false');
    void runQuery();
  };
  view.querySelector('#aud-tab-ev').onclick = () => {
    subTab = 'events';
    view.querySelector('#aud-tab-ev').setAttribute('aria-selected', 'true');
    view.querySelector('#aud-tab-sess').setAttribute('aria-selected', 'false');
    void runQuery();
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    void runQuery();
  };
  view.querySelector('#aud-reset-btn').onclick = () => setTimeout(runQuery, 0);
  view.querySelector('#aud-export-csv').onclick = () => {
    const p = buildParams();
    window.open(`${BASE}/api/admin/audit/export.csv?${p.toString()}`, '_blank', 'noopener');
  };

  await runQuery();
}
