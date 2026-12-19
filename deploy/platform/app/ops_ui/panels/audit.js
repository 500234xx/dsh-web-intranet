import {
  ACTION_FILTER_OPTIONS,
  BASE,
  actionLabel,
  api,
  auditActorLabel,
  auditTargetLabel,
  bindLiveSearchInput,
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

export async function openNativeTrajectoryInspector(actorUsername, sessionId, stateOrRunning = 'running') {
  const uname = String(actorUsername || '').trim();
  const sid = String(sessionId || '').trim();
  if (!uname || !sid) {
    toast('该记录缺少关联成员账号或原生会话标识', 'warn');
    return;
  }
  const instState =
    typeof stateOrRunning === 'string'
      ? stateOrRunning
      : stateOrRunning
        ? 'running'
        : 'stopped';
  const targetUrl = `/user/${encodeURIComponent(uname)}/#inspect_session=${encodeURIComponent(sid)}`;

  if (instState !== 'running') {
    const isPaused = instState === 'paused';
    const okWake = await confirmModal({
      title: isPaused
        ? `解冻「${uname}」的工作台并打开只读轨迹巡检？`
        : `唤醒「${uname}」的工作台并打开只读轨迹巡检？`,
      body: isPaused
        ? '该成员个人工作台当前处于闲置挂起（热休眠）状态，确认后将秒级解冻并以服务端强制只读护栏模式打开原生对话轨迹（全程记录 admin_inspect_instance 审计，禁止任何写操作）。'
        : '该成员个人工作台当前处于休眠状态。确认后将唤醒其实例并以服务端强制只读护栏模式打开原生对话轨迹（全程记录 admin_inspect_instance 审计，禁止任何写操作）。',
      confirmText: isPaused ? '秒级解冻并打开只读巡检' : '唤醒并打开只读巡检',
    });
    if (!okWake) return;
    const startRes = await api(`/admin/instances/${encodeURIComponent(uname)}/start`, {
      method: 'POST',
      body: {},
    });
    if (!startRes.ok) {
      toast(startRes.error || `${isPaused ? '解冻' : '唤醒'} ${uname} 工作台实例失败`, 'danger');
      return;
    }
    toast(`已下发 ${uname} 实例${isPaused ? '解冻' : '唤醒'}指令，正在新标签页打开原生轨迹巡检…`);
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

const TRACE_EXPORT_POLL_INTERVAL_MS = 1200;
const TRACE_EXPORT_WAKE_TIMEOUT_MS = 45000;

async function fetchInstanceState(username) {
  const uname = String(username || '').trim();
  if (!uname) return 'stopped';
  const r = await api('/admin/instances', { noCache: true });
  if (!r.ok) return null;
  const list = (r.data && r.data.instances) || [];
  const hit = list.find((it) => it && it.username === uname);
  if (!hit) return 'stopped';
  if (hit.paused) return 'paused';
  return hit.running ? 'running' : 'stopped';
}

async function waitForInstanceReady(username, onProgress, isCancelled = null) {
  const deadline = Date.now() + TRACE_EXPORT_WAKE_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (typeof isCancelled === 'function' && isCancelled()) return false;
    const st = await fetchInstanceState(username);
    if (typeof isCancelled === 'function' && isCancelled()) return false;
    if (st === 'running') return true;
    if (typeof onProgress === 'function') {
      const remain = Math.max(1, Math.ceil((deadline - Date.now()) / 1000));
      onProgress(st === 'paused' ? `正在解冻工作台实例…（剩余约 ${remain}s）` : `正在等待工作台实例就绪…（剩余约 ${remain}s）`);
    }
    await new Promise((resolve) => setTimeout(resolve, TRACE_EXPORT_POLL_INTERVAL_MS));
  }
  return false;
}

export function openTraceExportModal(actorUsername, sessionId, opts = {}) {
  const uname = String(actorUsername || '').trim();
  const sid = String(sessionId || '').trim();
  if (!uname || !sid) {
    toast('该记录缺少关联成员账号或原生会话标识', 'warn');
    return;
  }
  const actorLabel = String(opts.actorLabel || uname);
  const title = String(opts.title || '日常对话会话');
  const initialState = String(opts.state || 'stopped');
  let busy = false;
  let cancelled = false;
  let fetchAc = null;

  const stateHint =
    initialState === 'running'
      ? '成员工作台在线，点击后将直接拉取脱敏诊断轨迹。'
      : initialState === 'paused'
        ? '成员工作台当前处于弹性冻结状态，点击导出将自动瞬时解冻并下载脱敏轨迹。'
        : '成员工作台当前已休眠，点击导出将先唤醒其实例（约 5–20 秒）并自动下载脱敏轨迹。';

  const mdLabel = initialState === 'stopped' ? '唤醒并导出诊断报告 (.md)' : '导出诊断报告 (.md)';
  const jsonLabel = initialState === 'stopped' ? '唤醒并导出原始事件 (.json)' : '导出原始事件 (.json)';

  openModal({
    title: '导出会话诊断轨迹',
    size: 'm',
    dismissible: true,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="ops-card ops-card--subtle" style="padding:12px 14px;display:flex;flex-direction:column;gap:6px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span style="font-weight:600;color:var(--q-text-1);">${esc(actorLabel)}</span>
            <span class="q-tag">${initialState === 'running' ? '工作台在线' : initialState === 'paused' ? '已冻结（自动解冻）' : '已休眠（需唤醒）'}</span>
          </div>
          <div class="q-subtle" style="word-break:break-all;">会话：${esc(title)}（<code>${esc(sid)}</code>）</div>
          <div class="q-subtle">${esc(stateHint)}</div>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="aud-trace-export-md" data-testid="ops-trace-export-md" style="height:auto;padding:10px 12px;display:flex;flex-direction:column;align-items:flex-start;gap:3px;text-align:left;">
            <span style="font-weight:600;">${esc(mdLabel)}</span>
            <span style="font-size:12px;opacity:0.86;font-weight:400;">含性能体检、压缩记录、报错速览与时间线（推荐）</span>
          </button>
          <button type="button" class="q-btn q-btn--secondary q-btn--md" id="aud-trace-export-json" data-testid="ops-trace-export-json" style="height:auto;padding:10px 12px;display:flex;flex-direction:column;align-items:flex-start;gap:3px;text-align:left;">
            <span style="font-weight:600;">${esc(jsonLabel)}</span>
            <span style="font-size:12px;color:var(--q-text-3);font-weight:400;">完整脱敏结构化事件流，便于深度回放排障</span>
          </button>
        </div>
        <div id="aud-trace-export-status" class="q-subtle" style="min-height:18px;"></div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;border-top:1px solid var(--q-line);padding-top:10px;">
          <span class="q-subtle" style="font-size:12px;">导出时自动抹除密码、Cookie、TGC、API 密钥与大体积图片载荷；跨成员巡检导出同步写入管理员审计日志。</span>
          <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="aud-trace-export-close">取消</button>
        </div>
      </div>
    `,
    onClose: () => {
      cancelled = true;
      if (fetchAc) {
        try {
          fetchAc.abort();
        } catch {}
        fetchAc = null;
      }
    },
    onMount: (el) => {
      const btnMd = el.querySelector('#aud-trace-export-md');
      const btnJson = el.querySelector('#aud-trace-export-json');
      const btnClose = el.querySelector('#aud-trace-export-close');
      const statusEl = el.querySelector('#aud-trace-export-status');

      const setStatus = (msg, tone = 'muted') => {
        if (cancelled || !statusEl || !statusEl.isConnected) return;
        statusEl.textContent = msg;
        statusEl.style.color =
          tone === 'danger'
            ? 'var(--q-danger)'
            : tone === 'ok'
              ? 'var(--q-brand-text)'
              : 'var(--q-text-3)';
      };

      const setBusy = (nextBusy) => {
        busy = nextBusy;
        if (btnMd) btnMd.disabled = nextBusy;
        if (btnJson) btnJson.disabled = nextBusy;
      };

      const doExport = async (fmt) => {
        if (busy || cancelled) return;
        setBusy(true);
        fetchAc = typeof AbortController !== 'undefined' ? new AbortController() : null;
        try {
          const liveState = (await fetchInstanceState(uname)) || initialState;
          if (cancelled) return;
          if (liveState !== 'running') {
            setStatus(liveState === 'paused' ? '正在解冻成员工作台实例…' : '正在唤醒成员工作台实例，请稍候…');
            const startRes = await api(`/admin/instances/${encodeURIComponent(uname)}/start`, {
              method: 'POST',
              body: {},
            });
            if (cancelled) return;
            if (!startRes.ok) {
              setStatus(startRes.error || `唤醒 ${uname} 工作台实例失败`, 'danger');
              return;
            }
            const ready = await waitForInstanceReady(uname, (msg) => setStatus(msg), () => cancelled);
            if (cancelled) return;
            if (!ready) {
              setStatus('唤醒工作台超时，请稍后刷新重试', 'danger');
              return;
            }
          }

          setStatus(fmt === 'json' ? '正在打包脱敏事件数据 (.json)…' : '正在生成脱敏诊断报告 (.md)…');
          const url = `/user/${encodeURIComponent(uname)}/api/dsh-web-nav/session-trace/export?session_id=${encodeURIComponent(sid)}&format=${encodeURIComponent(fmt)}`;
          const resp = await fetch(url, {
            credentials: 'same-origin',
            cache: 'no-store',
            ...(fetchAc ? { signal: fetchAc.signal } : {}),
          });
          if (cancelled) return;
          const ctype = String(resp.headers.get('content-type') || '').toLowerCase();
          if (!resp.ok) {
            let errText = `导出失败（HTTP ${resp.status}）`;
            if (ctype.includes('application/json')) {
              const d = await resp.json().catch(() => null);
              if (d && d.error) errText = d.error;
            }
            setStatus(errText, 'danger');
            return;
          }
          if (ctype.includes('text/html')) {
            setStatus('导出接口返回异常页面（可能未完成身份认证或实例尚未就绪），请重试', 'danger');
            return;
          }
          const blob = await resp.blob();
          if (cancelled) return;
          const disp = resp.headers.get('content-disposition') || '';
          const fnMatch = disp.match(/filename\*?=(?:UTF-8''|")?([^";\r\n"]+)/i);
          const filename =
            fnMatch && fnMatch[1]
              ? decodeURIComponent(fnMatch[1].replace(/"/g, ''))
              : `trace-${uname}-${sid.slice(0, 8)}.${fmt === 'json' ? 'json' : 'md'}`;
          const objUrl = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = objUrl;
          a.download = filename;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
          toast(`已导出 ${filename}`);
          closeModal();
        } catch (err) {
          if (cancelled || (err && err.name === 'AbortError')) return;
          setStatus(`导出失败：${err && err.message ? err.message : String(err)}`, 'danger');
        } finally {
          fetchAc = null;
          setBusy(false);
        }
      };

      if (btnMd) btnMd.onclick = () => void doExport('md');
      if (btnJson) btnJson.onclick = () => void doExport('json');
      if (btnClose) btnClose.onclick = () => closeModal();
    },
  });
}

async function openBrowserFramesViewer(sid, actorUsername, actorLabel, presetLabel, instState, catalogTitleMap, sessionTitle = '') {
  const replayRoot = document.getElementById('ops-replay-root');
  if (!replayRoot) return;

  const [evRes, frRes] = await Promise.all([
    api(`/admin/audit?session_id=${encodeURIComponent(sid)}&order=asc&limit=200`),
    api(`/admin/audit/sessions/${encodeURIComponent(sid)}/frames?include_image=0`),
  ]);
  if (!evRes.ok) {
    toast(evRes.error || '加载会话关键帧记录失败', 'danger');
    return;
  }
  const events = (evRes.data && evRes.data.events) || [];
  const frames = (frRes.data && frRes.data.frames) || [];

  replayRoot.innerHTML = `
    <section class="ops-replay-screen" role="dialog" aria-modal="true" aria-label="受控网页红框关键帧回放" data-testid="ops-session-replay">
      <header class="ops-replay-head">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;flex-wrap:wrap;">
          <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="ops-replay-back">‹ 返回审计列表</button>
          <span class="q-sep">·</span>
          <span style="font-weight:600;" class="q-nowrap">网页关键帧 · ${esc(actorLabel)}</span>
          <span class="q-tag">${esc(presetLabel)}</span>
          <span class="q-subtle">共 ${frames.length} 帧受控浏览器红框画面 / ${events.length} 条动作记录</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ops-replay-export-trace">导出轨迹</button>
          <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ops-replay-open-native">新标签页打开原生轨迹巡检</button>
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ops-replay-close">关闭 (Esc)</button>
        </div>
      </header>
      <div class="ops-replay-body">
        <div class="ops-replay-grid">
          <div style="display:flex;flex-direction:column;gap:12px;">
            <div class="q-section-title">关联动作记录 (${events.length})</div>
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
  replayRoot.querySelector('#ops-replay-export-trace').onclick = () => {
    openTraceExportModal(actorUsername, sid, {
      actorLabel,
      title: sessionTitle,
      state: instState,
    });
  };
  replayRoot.querySelector('#ops-replay-open-native').onclick = () => {
    void openNativeTrajectoryInspector(actorUsername, sid, instState);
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
  const instanceStateMap = new Map();
  for (const it of (instRes.data && instRes.data.instances) || []) {
    if (!it || !it.username) continue;
    instanceStateMap.set(it.username, it.paused ? 'paused' : it.running ? 'running' : 'stopped');
  }
  for (const u of users) {
    if (u && u.username && !instanceStateMap.has(u.username) && u.running) {
      instanceStateMap.set(u.username, 'running');
    }
  }
  const userNameMap = new Map(
    users.map((u) => [u.username, u.real_name ? `${u.real_name} (${u.username})` : u.username]),
  );

  view.innerHTML = `
    <div class="ops-toolbar">
      <div class="q-seg" role="group">
        <button type="button" class="q-seg__item" aria-pressed="${subTab === 'sessions'}" id="aud-tab-sess">智能体会话轨迹与浏览器关键帧</button>
        <button type="button" class="q-seg__item" aria-pressed="${subTab === 'events'}" id="aud-tab-ev">平台治理与安全事件流水</button>
      </div>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="aud-export-csv">导出审计 CSV</button>
    </div>

    <form id="aud-filter-form" class="ops-toolbar">
      <div class="ops-filters" style="flex:1 1 auto;">
        <select class="q-input" name="action" id="aud-action-select" style="width:186px;${subTab === 'sessions' ? 'display:none;' : ''}">
          ${ACTION_FILTER_OPTIONS.map((opt) => `<option value="${esc(opt.value)}">${esc(opt.label)}</option>`).join('')}
        </select>
        <input class="q-input" name="actor" id="aud-actor-inp" placeholder="按成员账号筛选…" style="width:156px;" />
        <input class="q-input" name="q" id="aud-q-inp" placeholder="搜索姓名、单位、部门、提问摘要、网址或会话标识…" style="flex:1 1 280px;max-width:440px;" />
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
      if (k === 'action' && subTab === 'sessions') continue;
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
                <th style="width:168px;">成员</th>
                <th style="width:148px;">选用数字员工</th>
                <th style="min-width:168px;">会话摘要</th>
                <th style="width:200px;">交互规模</th>
                <th class="q-col-actions">巡检与导出</th>
              </tr>
            </thead>
            <tbody>
              ${
                sessions.length
                  ? sessions
                      .map((s) => {
                        const pid = s.preset_id || 'standard';
                        const pLabel = catalogTitleMap.get(pid) || '办公助手';
                        const actorDisp = auditActorLabel(s.actor, userNameMap);
                        const instState = instanceStateMap.get(s.actor) || 'stopped';
                        const fCnt = Number(s.frame_count || 0);
                        const sessTitle = s.title || '日常对话会话';
                        return `
                    <tr class="q-row">
                      <td class="q-subtle q-nowrap">${esc(fmtTime(s.last_at))}</td>
                      <td class="q-nowrap" style="font-weight:500;">${esc(actorDisp)}</td>
                      <td class="q-nowrap"><span class="q-tag">${esc(pLabel)}</span></td>
                      <td style="min-width:168px;">${esc(sessTitle)}</td>
                      <td class="q-muted q-nowrap">${Number(s.max_turn || 0)} 轮 · ${Number(s.tool_count || 0)} 次工具 · ${fCnt} 帧画面</td>
                      <td class="q-col-actions">
                        <div class="q-actions">
                          ${
                            fCnt > 0
                              ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-open-frames="${esc(s.session_id)}" data-raw-actor="${esc(s.actor)}" data-actor="${esc(actorDisp)}" data-preset="${esc(pLabel)}" data-title="${esc(sessTitle)}">红框关键帧 (${fCnt})</button>`
                              : ''
                          }
                          <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-export-trace="${esc(s.session_id)}" data-raw-actor="${esc(s.actor)}" data-actor="${esc(actorDisp)}" data-title="${esc(sessTitle)}" data-state="${esc(instState)}">导出轨迹</button>
                          <button type="button" class="q-btn q-btn--primary q-btn--sm" data-inspect-native="${esc(s.session_id)}" data-raw-actor="${esc(s.actor)}" data-state="${esc(instState)}">新标签页打开原生轨迹巡检</button>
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
            btn.getAttribute('data-state') || 'stopped',
          );
      });

      box.querySelectorAll('[data-export-trace]').forEach((btn) => {
        btn.onclick = () => {
          const rawActor = btn.getAttribute('data-raw-actor') || '';
          openTraceExportModal(rawActor, btn.getAttribute('data-export-trace'), {
            actorLabel: btn.getAttribute('data-actor') || rawActor,
            title: btn.getAttribute('data-title') || '',
            state: btn.getAttribute('data-state') || instanceStateMap.get(rawActor) || 'stopped',
          });
        };
      });

      box.querySelectorAll('[data-open-frames]').forEach((btn) => {
        btn.onclick = () => {
          const rawActor = btn.getAttribute('data-raw-actor') || '';
          void openBrowserFramesViewer(
            btn.getAttribute('data-open-frames'),
            rawActor,
            btn.getAttribute('data-actor'),
            btn.getAttribute('data-preset'),
            instanceStateMap.get(rawActor) || 'stopped',
            catalogTitleMap,
            btn.getAttribute('data-title') || '',
          );
        };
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

  const actionSel = view.querySelector('#aud-action-select');
  view.querySelector('#aud-tab-sess').onclick = () => {
    subTab = 'sessions';
    view.querySelector('#aud-tab-sess').setAttribute('aria-pressed', 'true');
    view.querySelector('#aud-tab-ev').setAttribute('aria-pressed', 'false');
    if (actionSel) actionSel.style.display = 'none';
    void runQuery();
  };
  view.querySelector('#aud-tab-ev').onclick = () => {
    subTab = 'events';
    view.querySelector('#aud-tab-ev').setAttribute('aria-pressed', 'true');
    view.querySelector('#aud-tab-sess').setAttribute('aria-pressed', 'false');
    if (actionSel) actionSel.style.display = '';
    void runQuery();
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    void runQuery();
  };
  bindLiveSearchInput(view.querySelector('#aud-actor-inp'), () => void runQuery(), { debounceMs: 220 });
  bindLiveSearchInput(view.querySelector('#aud-q-inp'), () => void runQuery(), { debounceMs: 220 });
  view.querySelector('#aud-reset-btn').onclick = () => setTimeout(runQuery, 0);
  view.querySelector('#aud-export-csv').onclick = () => {
    const p = buildParams();
    window.open(`${BASE}/api/admin/audit/export.csv?${p.toString()}`, '_blank', 'noopener');
  };

  await runQuery();
}
