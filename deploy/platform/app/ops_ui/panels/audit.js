import {
  ACTION_FILTER_OPTIONS,
  BASE,
  actionLabel,
  api,
  auditActorLabel,
  auditTargetLabel,
  closeModal,
  esc,
  flattenOrgTree,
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

async function openSessionReplayReader(sid, actorLabel, presetLabel) {
  const replayRoot = document.getElementById('ops-replay-root');
  if (!replayRoot) return;

  const [evRes, frRes] = await Promise.all([
    api(`/admin/audit?session_id=${encodeURIComponent(sid)}&order=asc&limit=500`),
    api(`/admin/audit/sessions/${encodeURIComponent(sid)}/frames?include_image=0`),
  ]);
  if (!evRes.ok) {
    toast(evRes.error || '加载会话轨迹记录失败', 'danger');
    return;
  }
  const events = (evRes.data && evRes.data.events) || [];
  const frames = (frRes.data && frRes.data.frames) || [];

  replayRoot.innerHTML = `
    <section class="ops-replay-screen" role="dialog" aria-modal="true" aria-label="会话轨迹回放" data-testid="ops-session-replay">
      <header class="ops-replay-head">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;">
          <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ops-replay-back">‹ 返回审计列表</button>
          <span class="q-sep">·</span>
          <span style="font-weight:600;" class="q-nowrap">会话回放 · ${esc(actorLabel)}</span>
          <span class="q-tag">${esc(presetLabel)}</span>
          <span class="q-subtle">共 ${events.length} 条记录 / ${frames.length} 帧网页画面</span>
        </div>
        <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ops-replay-close">关闭 (Esc)</button>
      </header>
      <div class="ops-replay-body">
        <div class="ops-replay-grid">
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div class="q-section-title">对话过程与操作时间线</div>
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
                        const targetDisp = auditTargetLabel(ev);
                        const toolBadge = ev.tool_name ? toolNameLabel(ev.tool_name) : '';
                        return `
                        <li class="q-tl__item" data-tone="${ev.is_error ? 'danger' : 'done'}">
                          <time class="q-tl__time">${esc(fmtTime(ev.at))}</time>
                          <div class="q-tl__main">
                            <b>${esc(actionLabel(ev.action))}</b>
                            ${targetDisp ? `<span class="q-muted"> ${esc(targetDisp)}</span>` : ''}
                            ${toolBadge ? `<span class="q-tag" style="margin-left:6px;">${esc(toolBadge)}</span>` : ''}
                          </div>
                          ${bodyText ? `<div class="q-tl__comment" style="white-space:pre-wrap;word-break:break-word;">${esc(String(bodyText).slice(0, 1200))}</div>` : ''}
                        </li>
                      `;
                      })
                      .join('')}
                  </ol>`
                : `<div class="q-subtle">该会话暂无详细记录</div>`
            }
          </div>

          <aside style="display:flex;flex-direction:column;gap:12px;">
            <div class="q-section-title">网页操作红框关键帧 (${frames.length})</div>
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
                : `<div class="q-subtle" style="padding:18px;border:1px solid var(--q-line);border-radius:var(--q-r-md);background:var(--q-surface-1);">本会话未涉及网页操作画面</div>`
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
  const [catRes, uRes] = await Promise.all([
    api('/admin/catalog?category=preset'),
    api('/admin/users'),
  ]);
  const presetMap = { standard: '通用助手' };
  for (const p of (catRes.data && catRes.data.items) || []) {
    const pid = (p.spec && p.spec.presetId) || p.item;
    presetMap[pid] = p.title;
  }
  const users = (uRes.data && uRes.data.users) || [];
  const orgs = (uRes.data && uRes.data.orgs) || [];
  const userNameMap = new Map(users.map((u) => [u.username, u.real_name ? `${u.real_name} (${u.username})` : u.username]));

  view.innerHTML = `
    <div class="ops-toolbar">
      <div class="q-seg" role="group">
        <button type="button" class="q-seg__item" aria-pressed="${subTab === 'sessions'}" id="aud-tab-sess">对话会话与画面回放</button>
        <button type="button" class="q-seg__item" aria-pressed="${subTab === 'events'}" id="aud-tab-ev">平台与安全事件流水</button>
      </div>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="aud-export-csv">导出审计 CSV</button>
    </div>

    <form id="aud-filter-form" class="ops-toolbar">
      <div class="ops-filters">
        <select class="q-input" name="org_id" style="width:196px;">
          <option value="">全部部门组织</option>
          ${flattenOrgTree(orgs)
            .rows.map(
              ({ org: o, depth }) =>
                `<option value="${esc(o.bizorg_id)}">${'\u00A0\u00A0'.repeat(depth)}${esc(o.bizorg_name)}</option>`,
            )
            .join('')}
        </select>
        <select class="q-input" name="action" style="width:186px;">
          ${ACTION_FILTER_OPTIONS.map((opt) => `<option value="${esc(opt.value)}">${esc(opt.label)}</option>`).join('')}
        </select>
        <input class="q-input" name="actor" placeholder="按成员账号筛选…" style="width:156px;" />
        <input class="q-input" name="q" placeholder="搜索提问内容、网址或会话标识…" style="width:236px;" />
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
                <th style="width:132px;">最近活跃</th>
                <th style="width:160px;">成员</th>
                <th style="width:148px;">选用数字员工</th>
                <th>会话摘要</th>
                <th style="width:210px;">交互规模</th>
                <th class="q-col-actions" style="width:120px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                sessions.length
                  ? sessions
                      .map((s) => {
                        const pid = s.preset_id || 'standard';
                        const pLabel = presetMap[pid] || '通用助手';
                        const actorDisp = auditActorLabel(s.actor, userNameMap);
                        return `
                    <tr class="q-row">
                      <td class="q-subtle q-nowrap">${esc(fmtTime(s.last_at))}</td>
                      <td class="q-nowrap" style="font-weight:500;">${esc(actorDisp)}</td>
                      <td><span class="q-tag">${esc(pLabel)}</span></td>
                      <td>${esc(s.title || '日常对话会话')}</td>
                      <td class="q-muted q-nowrap">${Number(s.max_turn || 0)} 轮 · ${Number(s.tool_count || 0)} 次工具 · ${Number(s.frame_count || 0)} 帧画面</td>
                      <td class="q-col-actions">
                        <button type="button" class="q-btn q-btn--primary q-btn--sm" data-open-replay="${esc(s.session_id)}" data-actor="${esc(actorDisp)}" data-preset="${esc(pLabel)}">回放会话</button>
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
                <th style="width:132px;">时间</th>
                <th style="width:160px;">操作成员</th>
                <th style="width:168px;">事件类型</th>
                <th>关联目标或说明</th>
                <th style="width:96px;">耗时</th>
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
                    <td><span class="q-tag">${esc(actionLabel(e.action))}</span></td>
                    <td class="q-muted">${esc(String(auditTargetLabel(e) || '—').slice(0, 140))}</td>
                    <td class="q-subtle">${e.duration_ms != null ? `${e.duration_ms} ms` : '—'}</td>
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
    const p = buildParams();
    window.open(`${BASE}/api/admin/audit/export.csv?${p.toString()}`, '_blank', 'noopener');
  };

  await runQuery();
}
