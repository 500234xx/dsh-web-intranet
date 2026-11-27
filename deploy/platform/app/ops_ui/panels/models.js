import { api, closeModal, confirmModal, esc, openModal, toast } from '../core.js';

export async function renderModels(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-add-pool-model">+ 新增候选模型</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-models-refresh">刷新</button>
    `;
    toolsEl.querySelector('#btn-models-refresh').onclick = () => renderModels(view, toolsEl);
    toolsEl.querySelector('#btn-add-pool-model').onclick = () => {
      openModal({
        title: '登记上游候选模型',
        size: 'm',
        html: `
          <form id="pool-add-form" style="display:flex;flex-direction:column;gap:14px;">
            <div class="q-field">
              <label class="q-field__label">池内标识（小写字母、数字与连字符）</label>
              <input class="q-input" name="id" placeholder="例如 qwen3-72b-backup" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">展示名称</label>
              <input class="q-input" name="name" placeholder="例如 千问 72B 灾备集群" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">上游真实模型名</label>
              <input class="q-input" name="upstream" placeholder="例如 Qwen3-72B-Instruct" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">专属接口地址（可选，留空沿用默认网关上游）</label>
              <input class="q-input" name="base_url" placeholder="http://10.10.20.5:8000/v1" />
            </div>
            <div class="q-field">
              <label class="q-field__label">专属调用密钥（可选，单向加密存储不回显）</label>
              <input class="q-input" type="password" name="api_key" autocomplete="new-password" placeholder="留空沿用默认密钥" />
            </div>
            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" id="pool-cancel">取消</button>
              <button type="submit" class="q-btn q-btn--primary q-btn--md">保存候选模型</button>
            </div>
          </form>
        `,
        onMount: (el) => {
          el.querySelector('#pool-cancel').onclick = closeModal;
          el.querySelector('#pool-add-form').onsubmit = async (ev) => {
            ev.preventDefault();
            const fd = new FormData(ev.target);
            const r = await api('/admin/model-pool', {
              method: 'POST',
              body: {
                id: String(fd.get('id') || '').trim(),
                name: String(fd.get('name') || '').trim(),
                upstream: String(fd.get('upstream') || '').trim(),
                base_url: String(fd.get('base_url') || '').trim(),
                api_key: String(fd.get('api_key') || '').trim(),
              },
            });
            if (r.ok) {
              closeModal();
              toast(`已登记候选模型 ${r.data.model.name || r.data.model.id}`);
              void renderModels(view, toolsEl);
            } else {
              toast(r.error || '登记失败', 'danger');
            }
          };
        },
      });
    };
  }

  const mRes = await api('/admin/model-tiers');
  const md = mRes.data || {};
  const primaryId = md.primary_id || 'dsh-default';
  const pool = md.pool || [];
  const mapping = md.mapping || {};
  const curPrimaryPool = mapping[primaryId] || (pool[0] && pool[0].id) || '';
  const curBackupPool = md.backup_pool || '';

  view.innerHTML = `
    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">全员统一模型通道主备配置与无感热切换</span>
        <div style="display:flex;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-probe-primary">一键在线拨测</button>
          <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-swap-backup" ${!curBackupPool || curBackupPool === curPrimaryPool ? 'disabled' : ''}>
            一键主备热切换
          </button>
        </div>
      </div>

      <div id="probe-result-slot"></div>

      <form id="model-map-form" class="ops-card-pair">
        <div class="ops-card">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-weight:600;font-size:15px;">主用推理模型</span>
            <span class="q-status" data-tone="ok"><i class="q-status__dot"></i><span>当前承接全员对话</span></span>
          </div>
          <div class="q-field">
            <label class="q-field__label">指向候选模型池条目</label>
            <select class="q-input" name="primary_pool">
              ${pool
                .map(
                  (p) => `
                <option value="${esc(p.id)}" ${p.id === curPrimaryPool ? 'selected' : ''}>
                  ${esc(p.name)} (${esc(p.upstream)})
                </option>
              `,
                )
                .join('')}
            </select>
          </div>
          <div class="q-subtle">员工工作台统一使用「信通千问」标准模型入口，后台更换主用模型立即生效、无需重启任何工作台。</div>
        </div>

        <div class="ops-card ops-card--subtle">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-weight:600;font-size:15px;">热备灾备模型</span>
            <span class="q-status" data-tone="${curBackupPool ? 'ok' : 'idle'}">
              <i class="q-status__dot"></i>
              <span>${curBackupPool ? '随时可一键接管' : '未指定热备模型'}</span>
            </span>
          </div>
          <div class="q-field">
            <label class="q-field__label">指向热备候选模型</label>
            <select class="q-input" name="backup_pool">
              <option value="">— 暂不指定热备模型 —</option>
              ${pool
                .map(
                  (p) => `
                <option value="${esc(p.id)}" ${p.id === curBackupPool ? 'selected' : ''}>
                  ${esc(p.name)} (${esc(p.upstream)})
                </option>
              `,
                )
                .join('')}
            </select>
          </div>
          <div style="display:flex;justify-content:flex-end;margin-top:auto;">
            <button type="submit" class="q-btn q-btn--primary q-btn--md">保存主备配置</button>
          </div>
        </div>
      </form>
    </section>

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">候选推理模型池 (${pool.length})</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th>展示名称</th>
              <th>池内标识</th>
              <th>真实上游模型名</th>
              <th>接口地址</th>
              <th style="width:104px;">来源</th>
              <th class="q-col-actions" style="width:100px;">操作</th>
            </tr>
          </thead>
          <tbody>
            ${pool
              .map(
                (p) => `
              <tr class="q-row">
                <td style="font-weight:500;">${esc(p.name)}</td>
                <td><code>${esc(p.id)}</code></td>
                <td><code>${esc(p.upstream)}</code></td>
                <td class="q-subtle">${esc(p.base_url || '默认网关上游')}</td>
                <td><span class="q-tag">${p.source === 'env' ? '系统预置' : '管理台添加'}</span></td>
                <td class="q-col-actions">
                  ${
                    p.source !== 'env'
                      ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-pool="${esc(p.id)}">移除</button>`
                      : ''
                  }
                </td>
              </tr>
            `,
              )
              .join('')}
          </tbody>
        </table>
      </div>
    </section>
  `;

  const poolMap = new Map(pool.map((p) => [p.id, p]));
  const primaryDisplay = poolMap.get(curPrimaryPool)?.name || curPrimaryPool;
  const backupDisplay = poolMap.get(curBackupPool)?.name || curBackupPool;

  view.querySelector('#model-map-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const subBtn = ev.target.querySelector('button[type="submit"]');
    if (subBtn) subBtn.disabled = true;
    const fd = new FormData(ev.target);
    const nextPrimary = String(fd.get('primary_pool') || '').trim();
    const nextBackup = String(fd.get('backup_pool') || '').trim();
    const r = await api('/admin/model-tiers', {
      method: 'POST',
      body: {
        mapping: { [primaryId]: nextPrimary },
        primary_pool: nextPrimary,
        backup_pool: nextBackup,
      },
    });
    if (subBtn) subBtn.disabled = false;
    if (r.ok) {
      toast('主备模型配置已保存并即时同步至网关');
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '保存模型配置失败', 'danger');
    }
  });

  view.querySelector('#btn-swap-backup')?.addEventListener('click', async () => {
    const ok = await confirmModal({
      title: '执行一键主备热切换？',
      body: `将立即把全员对话流量从「${primaryDisplay}」切换至热备模型「${backupDisplay}」，在线员工无感知无缝衔接。`,
      confirmText: '确认热切换',
    });
    if (!ok) return;
    const r = await api('/admin/model-swap', { method: 'POST', body: {} });
    if (r.ok) {
      const nextName = poolMap.get(r.data.primary_pool)?.name || r.data.primary_pool;
      toast(`已完成热切换：当前主用为「${nextName}」`);
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '主备热切换失败', 'danger');
    }
  });

  view.querySelector('#btn-probe-primary')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const slot = view.querySelector('#probe-result-slot');
    slot.innerHTML = `<div class="q-notice">正在向大模型网关发送真实对话拨测请求…</div>`;
    const r = await api(`/admin/model-test/${encodeURIComponent(primaryId)}`);
    btn.disabled = false;
    const d = r.data || {};
    if (r.ok && d.ok) {
      slot.innerHTML = `<div class="q-notice">在线拨测通过（耗时 ${esc(d.ms)} ms · 实际上游 ${esc(d.upstream)}）：${esc(d.snippet || 'ok')}</div>`;
    } else {
      slot.innerHTML = `<div class="q-notice" data-tone="danger">在线拨测异常：${esc(d.error || r.error || '上游无响应')}</div>`;
    }
  });

  view.querySelectorAll('[data-del-pool]').forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.getAttribute('data-del-pool');
      const ok = await confirmModal({
        title: `移除候选模型「${id}」？`,
        confirmText: '确认移除',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/model-pool/${encodeURIComponent(id)}`, { method: 'DELETE' });
      if (r.ok) {
        toast(`已移除候选模型 ${id}`);
        void renderModels(view, toolsEl);
      } else {
        toast(r.error || '移除失败', 'danger');
      }
    };
  });
}
