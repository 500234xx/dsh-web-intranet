import { resolveActivePresetMeta } from '@dsh-web/ui';
import { resolveEmployeeChar } from '../defaults.js';
import { runtimeBus } from '../runtimeBus.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';

export function installSidebarEmployeeGrouping(ctx) {
  if (typeof document === 'undefined' || window.__dshEmpGroupInstalled) return;
  window.__dshEmpGroupInstalled = true;

  let groupMode = 'employee';
  try {
    if (typeof localStorage !== 'undefined') {
      groupMode = localStorage.getItem('dsh.sidebar.empGroupMode') || 'employee';
    }
  } catch {
    // ignore
  }

  const collapsedGroups = {};
  const firstSeenOrder = new Map();
  let seqCounter = 0;
  let lastAppliedSig = '';
  let isApplying = false;

  const startForEmployee = (presetId) => {
    void ensureBlankSessionWithPreset(
      {
        sessions: ctx.sessions,
        uiWorkspace: ctx.uiWorkspace,
        remote: ctx.remote,
        layout: ctx.layout,
      },
      presetId,
    );
  };

  const buildModeSwitch = (header) => {
    let modeSwitch = header.querySelector('[data-testid="sidebar-session-group-switch"]');
    if (!modeSwitch) {
      modeSwitch = document.createElement('div');
      modeSwitch.setAttribute('data-testid', 'sidebar-session-group-switch');
      modeSwitch.style.cssText = 'display:inline-flex;align-items:center;gap:6px;margin-right:auto;font-size:12px;';

      const btnEmp = document.createElement('button');
      btnEmp.type = 'button';
      btnEmp.setAttribute('data-m', 'employee');
      btnEmp.textContent = '按员工';
      btnEmp.onclick = (ev) => {
        ev.stopPropagation();
        if (groupMode === 'employee') return;
        groupMode = 'employee';
        try {
          localStorage.setItem('dsh.sidebar.empGroupMode', groupMode);
        } catch {
          // ignore
        }
        lastAppliedSig = '';
        syncGroupingDom(true);
      };

      const sep = document.createElement('span');
      sep.style.color = 'var(--q-line-strong)';
      sep.textContent = '|';

      const btnTime = document.createElement('button');
      btnTime.type = 'button';
      btnTime.setAttribute('data-m', 'time');
      btnTime.textContent = '按时间';
      btnTime.onclick = (ev) => {
        ev.stopPropagation();
        if (groupMode === 'time') return;
        groupMode = 'time';
        try {
          localStorage.setItem('dsh.sidebar.empGroupMode', groupMode);
        } catch {
          // ignore
        }
        lastAppliedSig = '';
        syncGroupingDom(true);
      };

      modeSwitch.appendChild(btnEmp);
      modeSwitch.appendChild(sep);
      modeSwitch.appendChild(btnTime);
      header.insertBefore(modeSwitch, header.firstChild);
    }

    modeSwitch.querySelectorAll('button[data-m]').forEach((b) => {
      const active = b.getAttribute('data-m') === groupMode;
      b.style.cssText = `border:0;background:transparent;cursor:pointer;padding:2px 4px;font-size:12px;font-family:var(--q-font-sans);font-weight:${
        active ? '600' : '400'
      };color:${active ? 'var(--q-brand)' : 'var(--q-text-3)'}`;
    });
    return modeSwitch;
  };

  const syncGroupingDom = (force = false) => {
    if (isApplying) return;
    const header = document.querySelector('[data-sidebar-workspace-header]');
    if (!header) return;
    const rail = header.closest('aside, nav') || header.parentElement;
    const isNarrow = Boolean(rail && rail.getBoundingClientRect().width < 125);

    const rows = Array.from(document.querySelectorAll('[data-row-key^="session:"]'));
    const byId =
      (ctx.sessions && ctx.sessions.list && ctx.sessions.list.getSnapshot && ctx.sessions.list.getSnapshot().byId) ||
      {};

    const presetTitleMap = {};
    const presetRankMap = {};
    runtimeBus.presets.forEach((p, idx) => {
      presetTitleMap[p.presetId] = p;
      presetRankMap[p.presetId] = idx;
    });

    const rowMetas = rows.map((rowEl) => {
      const key = rowEl.getAttribute('data-row-key') || '';
      if (!firstSeenOrder.has(key)) {
        firstSeenOrder.set(key, seqCounter++);
      }
      const sid = key.replace(/^session:/, '');
      const sObj = byId[sid];
      const rawPid = (sObj && sObj.projectionValues && sObj.projectionValues.agentPreset) || 'standard';
      const resolvedMeta = resolveActivePresetMeta(rawPid, runtimeBus.presets);
      const pid = resolvedMeta.presetId || 'standard';
      const ts = Number((sObj && (sObj.updatedAt || sObj.createdAt)) || 0);
      const isBlank = sObj ? Boolean(sObj.blank) : !rowEl.querySelector(':scope > span:nth-child(3)');
      return { rowEl, key, sid, pid, ts, isBlank, origIdx: firstSeenOrder.get(key) || 0 };
    });

    const collapsedSig = Object.keys(collapsedGroups)
      .filter((k) => collapsedGroups[k])
      .sort()
      .join(',');
    const rosterSig = runtimeBus.presets.map((p) => `${p.presetId}:${p.title}`).join(',');
    const rowsSig = rowMetas.map((m) => `${m.key}@${m.pid}:${m.isBlank ? 'B' : 'R'}`).join(',');
    const nonBlankCount = rowMetas.filter((m) => !m.isBlank).length;
    const sig = `${isNarrow ? 'N' : 'W'}|${groupMode}|${collapsedSig}|${rosterSig}|${rowsSig}`;
    const hasSwitch = Boolean(header.querySelector('[data-testid="sidebar-session-group-switch"]'));
    const existingHeaders = document.querySelectorAll('.dsh-emp-group-hd').length;

    if (
      !force &&
      sig === lastAppliedSig &&
      (isNarrow || hasSwitch) &&
      (groupMode !== 'employee' || nonBlankCount === 0 || existingHeaders > 0)
    ) {
      return;
    }

    isApplying = true;
    try {
      lastAppliedSig = sig;
      if (isNarrow) {
        const ms = header.querySelector('[data-testid="sidebar-session-group-switch"]');
        if (ms) ms.style.display = 'none';
        return;
      }
      const modeSwitch = buildModeSwitch(header);
      modeSwitch.style.display = 'inline-flex';

      document.querySelectorAll('.dsh-emp-group-hd').forEach((el) => el.remove());

      if (rows.length === 0) return;
      let listParent = null;
      if (rowMetas.length >= 2) {
        const ancestors = new Set();
        let cur = rowMetas[0].rowEl.parentElement;
        while (cur) {
          ancestors.add(cur);
          cur = cur.parentElement;
        }
        let cur2 = rowMetas[1].rowEl.parentElement;
        while (cur2) {
          if (ancestors.has(cur2)) {
            listParent = cur2;
            break;
          }
          cur2 = cur2.parentElement;
        }
      } else {
        const p0 = rowMetas[0].rowEl.parentElement;
        listParent = p0 && p0.tagName === 'SPAN' && p0.parentElement ? p0.parentElement : p0;
      }
      if (!listParent) return;

      for (const m of rowMetas) {
        let itemEl = m.rowEl;
        while (itemEl && itemEl.parentElement && itemEl.parentElement !== listParent) {
          itemEl = itemEl.parentElement;
        }
        m.itemEl = itemEl;
        m.rowEl.setAttribute('data-blank-session', m.isBlank ? 'true' : 'false');
        if (m.isBlank) {
          m.rowEl.style.display = 'none';
          if (m.itemEl) m.itemEl.style.display = 'none';
        }
      }

      const chronoSorted = rowMetas
        .filter((m) => !m.isBlank)
        .sort((a, b) => {
          if (a.ts && b.ts && a.ts !== b.ts) return b.ts - a.ts;
          return a.origIdx - b.origIdx;
        });

      if (chronoSorted.length === 0) return;

      if (groupMode !== 'employee') {
        for (const m of chronoSorted) {
          m.rowEl.style.display = '';
          if (m.itemEl) {
            m.itemEl.style.display = '';
            if (m.itemEl.parentElement === listParent) {
              listParent.appendChild(m.itemEl);
            }
          }
        }
        return;
      }

      const buckets = new Map();
      for (const m of chronoSorted) {
        if (!buckets.has(m.pid)) buckets.set(m.pid, []);
        buckets.get(m.pid).push(m);
      }
      const orderedPids = Array.from(buckets.keys()).sort((a, b) => {
        const ra = a in presetRankMap ? presetRankMap[a] : 500;
        const rb = b in presetRankMap ? presetRankMap[b] : 500;
        const adjust = (pid, r) => (pid === 'standard' ? 999 : r);
        return adjust(a, ra) - adjust(b, rb) || a.localeCompare(b);
      });

      for (const pid of orderedPids) {
        const groupRows = buckets.get(pid) || [];
        const isCollapsed = Boolean(collapsedGroups[pid]);
        const pMeta = presetTitleMap[pid] || resolveActivePresetMeta(pid, runtimeBus.presets);
        const canStartNew = Boolean(presetTitleMap[pid] || pid === 'standard');
        const glyph = resolveEmployeeChar(pMeta);

        const hd = document.createElement('div');
        hd.className = 'dsh-emp-group-hd';
        hd.setAttribute('data-emp-group', pid);

        const leftWrap = document.createElement('span');
        leftWrap.style.cssText = 'display:inline-flex;align-items:center;gap:6px;min-width:0';

        const arrow = document.createElement('span');
        arrow.style.cssText = 'font-size:10px;color:var(--q-text-3)';
        arrow.textContent = isCollapsed ? '▸' : '▾';

        const badge = document.createElement('span');
        badge.style.cssText =
          'width:18px;height:18px;border-radius:4px;background:var(--q-brand-subtle);color:var(--q-brand);font-size:10.5px;font-weight:600;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0';
        badge.textContent = glyph;

        const titleSpan = document.createElement('span');
        titleSpan.style.cssText = 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
        titleSpan.textContent = String(pMeta.title || '通用助手');

        leftWrap.appendChild(arrow);
        leftWrap.appendChild(badge);
        leftWrap.appendChild(titleSpan);

        hd.appendChild(leftWrap);
        if (canStartNew) {
          const plusBtn = document.createElement('button');
          plusBtn.type = 'button';
          plusBtn.className = 'dsh-emp-group-add';
          plusBtn.title = `以「${String(pMeta.title || '通用助手')}」发起新对话`;
          plusBtn.textContent = '+';
          plusBtn.onclick = (ev) => {
            ev.stopPropagation();
            startForEmployee(pid);
          };
          hd.appendChild(plusBtn);
        }
        hd.onclick = () => {
          collapsedGroups[pid] = !collapsedGroups[pid];
          lastAppliedSig = '';
          syncGroupingDom(true);
        };

        listParent.appendChild(hd);
        for (const m of groupRows) {
          m.rowEl.style.display = '';
          if (m.itemEl) {
            m.itemEl.style.display = isCollapsed ? 'none' : '';
            if (m.itemEl.parentElement === listParent) {
              listParent.appendChild(m.itemEl);
            }
          }
        }
      }
    } finally {
      isApplying = false;
    }
  };

  let scheduled = false;
  const scheduleSync = () => {
    if (scheduled || isApplying) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      syncGroupingDom(false);
    });
  };

  let observedRail = null;
  let railMo = null;
  let railRo = null;
  const attachObserver = () => {
    if (observedRail && !observedRail.isConnected) {
      if (railMo) {
        railMo.disconnect();
        railMo = null;
      }
      if (railRo) {
        railRo.disconnect();
        railRo = null;
      }
      observedRail = null;
      lastAppliedSig = '';
    }
    const header = document.querySelector('[data-sidebar-workspace-header]');
    const rail = header && (header.closest('aside, nav') || header.parentElement);
    if (rail && rail !== observedRail) {
      if (railMo) railMo.disconnect();
      if (railRo) railRo.disconnect();
      observedRail = rail;
      railMo = new MutationObserver(scheduleSync);
      railMo.observe(rail, { childList: true, subtree: true });
      if (typeof ResizeObserver !== 'undefined') {
        railRo = new ResizeObserver(scheduleSync);
        railRo.observe(rail);
      }
    }
  };

  ctx.effect(() => {
    const offBus = runtimeBus.subscribe(scheduleSync);
    const offSessions =
      ctx.sessions && ctx.sessions.list && ctx.sessions.list.subscribe
        ? ctx.sessions.list.subscribe(scheduleSync)
        : () => {};
    const poll = setInterval(() => {
      if (!observedRail || !observedRail.isConnected) {
        attachObserver();
        scheduleSync();
      }
    }, 3000);
    attachObserver();
    scheduleSync();
    return () => {
      offBus();
      if (typeof offSessions === 'function') offSessions();
      clearInterval(poll);
      if (railMo) railMo.disconnect();
      if (railRo) railRo.disconnect();
    };
  });
}
