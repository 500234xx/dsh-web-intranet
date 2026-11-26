import { api, closeModal, confirmModal, esc, fmtTime, openModal, toast } from '../core.js';

export async function renderModels(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="btn-add-pool-model">新增上游模型</button>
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
              <label class="q-field__label">池内标识 ID（小写字母、数字与连字符）</label>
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
              <label class="q-field__label">专属调用密钥（可选，单向写入不回显）</label>
              <input class="q-input" type="password" name="api_key" autocomplete="new-password" placeholder="留空沿用默认密钥" />
            </div>
            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" id="pool-cancel">取消</button>
              <button type="submit" class="q-btn q-btn--primary q-btn--md">保存模型</button>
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
              toast(`已登记候选模型 ${r.data.model.id}`);
              void renderModels(view, toolsEl);
            } else {
              toast(r.error || '登记失败', 'danger');
            }
          };
        },
      });
    };
  }

  const [mRes, uRes] = await Promise.all([api('/admin/model-tiers'), api('/admin/ai-usage')]);
  const md = mRes.data || {};
  const usage = uRes.data || {};
  const primaryId = md.primary_id || 'dsh-default';
  const pool = md.pool || [];
  const mapping = md.mapping || {};
  const curPrimaryPool = mapping[primaryId] || (pool[0] && pool[0].id) || '';
  const curBackupPool = md.backup_pool || '';

  const userRank = Object.entries(usage.by_user || {}).sort((a, b) => b[1] - a[1]);

  view.innerHTML = `
    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">唯一逻辑模型（${esc(primaryId)}）主备映射与热切换</span>
        <div style="display:flex;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-probe-primary">在线拨测</button>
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
            <span class="q-status" data-tone="ok"><i class="q-status__dot"></i><span>当前承接全员流量</span></span>
          </div>
          <div class="q-field">
            <label class="q-field__label">指向模型池条目</label>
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
          <div class="q-subtle">员工工作台统一通过网关逻辑模型调用，更换主用模型无需重启任何用户容器。</div>
        </div>

        <div class="ops-card ops-card--subtle">
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-weight:600;font-size:15px;">热备灾备模型</span>
            <span class="q-status" data-tone="${curBackupPool ? 'ok' : 'idle'}">
              <i class="q-status__dot"></i>
              <span>${curBackupPool ? '随时可切换' : '未配置热备'}</span>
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
        <span class="q-section-title">上游模型池 (${pool.length})</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th>池内 ID</th>
              <th>名称</th>
              <th>真实上游模型</th>
              <th>接口地址</th>
              <th style="width:100px;">来源</th>
              <th class="q-col-actions" style="width:100px;">操作</th>
            </tr>
          </thead>
          <tbody>
            ${pool
              .map(
                (p) => `
              <tr class="q-row">
                <td><code>${esc(p.id)}</code></td>
                <td style="font-weight:500;">${esc(p.name)}</td>
                <td><code>${esc(p.upstream)}</code></td>
                <td class="q-subtle">${esc(p.base_url || '默认网关上游')}</td>
                <td><span class="q-tag">${p.source === 'env' ? '部署预置' : '管理台添加'}</span></td>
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

    <section class="ops-section">
      <div class="q-section-head">
        <span class="q-section-title">网关 Token 用量统计</span>
      </div>
      <div class="q-table-wrap">
        <table class="q-table q-table--compact">
          <thead>
            <tr>
              <th>登录账号</th>
              <th>累计消耗 Tokens</th>
            </tr>
          </thead>
          <tbody>
            ${
              userRank.length
                ? userRank
                    .map(
                      ([u, tok]) => `
                  <tr class="q-row">
                    <td style="font-weight:500;">${esc(u)}</td>
                    <td class="q-muted">${Number(tok || 0).toLocaleString()}</td>
                  </tr>
                `,
                    )
                    .join('')
                : `<tr><td colspan="2" class="q-subtle" style="padding:20px;text-align:center;">暂无模型调用计量流水</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </section>
  `;

  view.querySelector('#model-map-form')?.addEventListener('submit', async (ev) => {
    ev.preventDefault();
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
    if (r.ok) {
      toast('主备模型配置已保存并同步网关');
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '保存模型配置失败', 'danger');
    }
  });

  view.querySelector('#btn-swap-backup')?.addEventListener('click', async () => {
    const ok = await confirmModal({
      title: '执行主备模型热切换？',
      body: `将立即把主用流量从「${curPrimaryPool}」切换至热备模型「${curBackupPool}」，员工会话无感衔接。`,
      confirmText: '确认热切换',
    });
    if (!ok) return;
    const r = await api('/admin/model-swap', { method: 'POST', body: {} });
    if (r.ok) {
      toast(`已完成热切换：当前主用为 ${r.data.primary_pool}`);
      void renderModels(view, toolsEl);
    } else {
      toast(r.error || '主备热切换失败', 'danger');
    }
  });

  view.querySelector('#btn-probe-primary')?.addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    const slot = view.querySelector('#probe-result-slot');
    slot.innerHTML = `<div class="q-notice">正在向网关发送在线拨测请求…</div>`;
    const r = await api(`/admin/model-test/${encodeURIComponent(primaryId)}`);
    btn.disabled = false;
    const d = r.data || {};
    if (r.ok && d.ok) {
      slot.innerHTML = `<div class="q-notice">拨测正常（耗时 ${esc(d.ms)} ms · 上游 ${esc(d.upstream)}）：${esc(d.snippet || 'ok')}</div>`;
    } else {
      slot.innerHTML = `<div class="q-notice" data-tone="danger">拨测异常：${esc(d.error || r.error || '上游无响应')}</div>`;
    }
  });

  view.querySelectorAll('[data-del-pool]').forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.getAttribute('data-del-pool');
      const ok = await confirmModal({
        title: `移除模型池条目「${id}」？`,
        confirmText: '确认移除',
        tone: 'danger',
      });
      if (!ok) return;
      const r = await api(`/admin/model-pool/${encodeURIComponent(id)}`, { method: 'DELETE' });
      if (r.ok) {
        toast(`已移除模型 ${id}`);
        void renderModels(view, toolsEl);
      } else {
        toast(r.error || '移除失败', 'danger');
      }
    };
  });
}
