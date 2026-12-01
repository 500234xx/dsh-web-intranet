import { api, closeModal, confirmModal, esc, openModal, toast } from '../core.js';

function slugifyPoolId(modelName, existingIds) {
  let base = String(modelName || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 52);
  if (!base || !/^[a-z0-9]/.test(base)) base = 'model';
  if (!existingIds.has(base)) return base;
  for (let i = 2; i < 100; i += 1) {
    const candidate = `${base.slice(0, 56)}-${i}`;
    if (!existingIds.has(candidate)) return candidate;
  }
  return `${base.slice(0, 48)}-${Date.now() % 10000}`;
}

export async function renderModels(view, toolsEl) {
  let currentPrimaryId = 'dsh-default';
  let existingPoolIds = new Set();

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
              <label class="q-field__label">上游接口地址（可选，留空沿用默认网关上游）</label>
              <input class="q-input" name="base_url" placeholder="例如 http://10.185.66.98:11434/v1" />
            </div>
            <div class="q-field">
              <label class="q-field__label">调用密钥（可选，单向存储不回显）</label>
              <input class="q-input" type="password" name="api_key" autocomplete="new-password" placeholder="留空表示无鉴权或沿用默认密钥" />
            </div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-discover-models">探测上游模型列表</button>
              <span class="q-subtle" id="discover-hint">填写上方接口地址与密钥后，可一键拉取可用模型并自动填入</span>
            </div>
            <div id="discover-result-slot"></div>
            <div class="q-field">
              <label class="q-field__label">上游真实模型名</label>
              <input class="q-input" name="upstream" placeholder="可点击上方探测结果自动填入，或手动输入" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">展示名称</label>
              <input class="q-input" name="name" placeholder="例如 MiniMax 27（内网）" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">池内标识（小写字母、数字与连字符）</label>
              <input class="q-input" name="id" placeholder="例如 minimax27" required />
            </div>
            <label style="display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer;">
              <input type="checkbox" name="set_as_primary" value="1" />
              <span>保存后立即设为全员主用推理模型</span>
            </label>
            <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:6px;">
              <button type="button" class="q-btn q-btn--ghost q-btn--md" id="pool-cancel">取消</button>
              <button type="submit" class="q-btn q-btn--primary q-btn--md">保存候选模型</button>
            </div>
          </form>
        `,
        onMount: (el) => {
          const form = el.querySelector('#pool-add-form');
          const baseInput = form.querySelector('input[name="base_url"]');
          const keyInput = form.querySelector('input[name="api_key"]');
          const upstreamInput = form.querySelector('input[name="upstream"]');
          const nameInput = form.querySelector('input[name="name"]');
          const idInput = form.querySelector('input[name="id"]');
          const discoverBtn = form.querySelector('#btn-discover-models');
          const discoverSlot = form.querySelector('#discover-result-slot');

          let lastAutoName = '';
          let lastAutoId = '';

          const applySelectedModel = (modelId) => {
            const val = String(modelId || '').trim();
            if (!val) return;
            upstreamInput.value = val;
            if (!nameInput.value.trim() || nameInput.value.trim() === lastAutoName) {
              nameInput.value = val;
              lastAutoName = val;
            }
            if (!idInput.value.trim() || idInput.value.trim() === lastAutoId) {
              const slug = slugifyPoolId(val, existingPoolIds);
              idInput.value = slug;
              lastAutoId = slug;
            }
          };

          discoverBtn.onclick = async () => {
            const baseUrl = baseInput.value.trim();
            const apiKey = keyInput.value.trim();
            if (!baseUrl) {
              discoverSlot.innerHTML = `<div class="q-notice" data-tone="danger">请先填写上游接口地址（例如 http://10.185.66.98:11434/v1）</div>`;
              baseInput.focus();
              return;
            }
            discoverBtn.disabled = true;
            discoverBtn.textContent = '探测中…';
            discoverSlot.innerHTML = `<div class="q-notice">正在由服务端探测上游可用模型列表…</div>`;
            const r = await api('/admin/model-pool/discover', {
              method: 'POST',
              body: { base_url: baseUrl, api_key: apiKey },
            });
            discoverBtn.disabled = false;
            discoverBtn.textContent = '探测上游模型列表';

            if (!r.ok) {
              discoverSlot.innerHTML = `<div class="q-notice" data-tone="danger">${esc(r.error || '探测失败')}</div>`;
              return;
            }
            const data = r.data || {};
            const list = Array.isArray(data.models) ? data.models : [];
            if (data.normalized_base_url) {
              baseInput.value = data.normalized_base_url;
            }
            if (!list.length) {
              discoverSlot.innerHTML = `<div class="q-notice">已连通上游（耗时 ${esc(data.ms)} ms），但接口未返回模型条目，请手动填写模型名。</div>`;
              return;
            }
            discoverSlot.innerHTML = `
              <div class="q-field" style="gap:6px;">
                <label class="q-field__label">已探测到 ${list.length} 个可用模型（耗时 ${esc(data.ms)} ms），选择后自动填入下方</label>
                <select class="q-input" id="discovered-model-select">
                  ${list.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join('')}
                </select>
              </div>
            `;
            const sel = discoverSlot.querySelector('#discovered-model-select');
            applySelectedModel(list[0]);
            sel.onchange = () => applySelectedModel(sel.value);
          };

          el.querySelector('#pool-cancel').onclick = closeModal;
          form.onsubmit = async (ev) => {
            ev.preventDefault();
            const submitBtn = form.querySelector('button[type="submit"]');
            if (submitBtn) submitBtn.disabled = true;
            const fd = new FormData(form);
            const poolId = String(fd.get('id') || '').trim();
            const setPrimary = fd.get('set_as_primary') === '1';
            const r = await api('/admin/model-pool', {
              method: 'POST',
              body: {
                id: poolId,
                name: String(fd.get('name') || '').trim(),
                upstream: String(fd.get('upstream') || '').trim(),
                base_url: String(fd.get('base_url') || '').trim(),
                api_key: String(fd.get('api_key') || '').trim(),
              },
            });
            if (!r.ok) {
              if (submitBtn) submitBtn.disabled = false;
              toast(r.error || '登记失败', 'danger');
              return;
            }
            if (setPrimary) {
              const sw = await api('/admin/model-tiers', {
                method: 'POST',
                body: {
                  mapping: { [currentPrimaryId]: poolId },
                  primary_pool: poolId,
                },
              });
              closeModal();
              if (sw.ok) {
                toast(`已登记并切换全员主用模型为 ${r.data.model.name || r.data.model.id}`);
              } else {
                toast(`候选模型已保存，但切换主用失败：${sw.error || '请手动保存主备配置'}`, 'danger');
              }
            } else {
              closeModal();
              toast(`已登记候选模型 ${r.data.model.name || r.data.model.id}`);
            }
            void renderModels(view, toolsEl);
          };
        },
      });
    };
  }

  const mRes = await api('/admin/model-tiers');
  const md = mRes.data || {};
  const primaryId = md.primary_id || 'dsh-default';
  const pool = md.pool || [];
  currentPrimaryId = primaryId;
  existingPoolIds = new Set(pool.map((p) => p.id));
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
          <div class="q-subtle">员工工作台统一使用「渝电光明」标准模型入口，后台更换主用模型立即生效、无需重启任何工作台。</div>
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
