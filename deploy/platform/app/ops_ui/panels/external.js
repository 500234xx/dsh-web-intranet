import {
  BASE,
  api,
  closeModal,
  confirmModal,
  copyText,
  esc,
  fmtDateTime,
  formatCustomHeadersText,
  openModal,
  parseCustomHeadersText,
  toast,
} from '../core.js';

const SCOPE_LABELS = {
  '*': '全部服务',
  agent: '智能体对话 (agent)',
  decision: '快速决策 (decision)',
  doc: '文档与OFD处理 (doc)',
  library: '个人资料库 (library)',
  directory: '能力目录名录 (directory)',
  idp: '人员名录 (idp)',
  llm: '模型网关 (llm)',
  automation: '自动唤醒 (automation)',
  vision: '视觉与OCR (vision)',
  speech: '语音与声纹分离 (speech)',
  image: '图像生成 (image)',
  embedding: '向量重排 (embedding)',
};

export async function triggerPlatformBackupExport(btn) {
  if (btn) btn.disabled = true;
  const origText = btn ? btn.textContent : '';
  if (btn) btn.textContent = '正在打包导出…';
  try {
    const resp = await fetch(`${BASE}/api/admin/backup/export`, {
      credentials: 'same-origin',
    });
    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}));
      throw new Error(errData.error || `导出失败（HTTP ${resp.status}）`);
    }
    const blob = await resp.blob();
    const disp = resp.headers.get('content-disposition') || '';
    const m = disp.match(/filename="([^"]+)"/);
    const filename = (m && m[1]) || 'dsh-platform-backup.tar.gz';
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    toast(`逻辑备份包 ${filename} 已生成并开始下载`);
  } catch (err) {
    toast((err && err.message) || '导出逻辑备份失败', 'danger');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }
}

function scopeLabel(code) {
  return SCOPE_LABELS[code] || code;
}

function openIssuedAutomationKeyModal(item, rawKey) {
  const scopesText = (item.scopes || []).map(scopeLabel).join('、') || '默认范围';
  const subjText = (item.subjects || ['*']).join(', ');
  openModal({
    title: '开放服务分权接入密钥已签发',
    size: 'm',
    dismissible: false,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-muted" style="line-height:1.6;">
          调用方 <b>${esc(item.name)}</b>（服务范围：<b>${esc(scopesText)}</b> · 允许人员边界：<code>${esc(subjText)}</code>）的接入密钥已签发。服务端仅保存单向哈希，<b>明文密钥仅显示一次</b>，请立即复制妥善保管：
        </div>
        <div class="ops-token-box" id="issued-automation-key">${esc(rawKey)}</div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--md" id="btn-copy-auto-key">复制密钥</button>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="btn-ack-auto-key">我已复制保存，关闭窗口</button>
        </div>
      </div>
    `,
    onMount: (el) => {
      el.querySelector('#btn-copy-auto-key').onclick = () => {
        void copyText(rawKey, '接入密钥已复制至剪贴板');
      };
      el.querySelector('#btn-ack-auto-key').onclick = closeModal;
    },
  });
}

export async function renderExternal(view, toolsEl, opts = {}) {
  let cachedServices = [];
  let cachedCategories = [];
  let availableScopes = ['agent', 'decision', 'doc', 'library', 'directory', 'idp', 'automation', 'llm', 'vision', 'speech'];
  const hideBackup = Boolean(opts.hideBackupSection);

  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-cats-btn">服务分类管理</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-refresh-btn">刷新状态</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-add-svc-btn">+ 登记透传服务池</button>
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ext-issue-key-btn">+ 签发分权接入密钥</button>
    `;
  }

  view.innerHTML = `
    <section class="q-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <h3 style="margin:0;font-size:16px;font-weight:600;color:var(--q-text-1);">公共能力服务目录（内置就绪能力 + 外部算力挂载池）</h3>
          <div class="q-subtle" style="line-height:1.6;">
            下方已按<b>「免配置直接可用」</b>与<b>「需按需挂载内网算力地址」</b>分表展示，所有服务统一汇总于<b>服务中心（接口手册）</b>对外提供标准调用。
          </div>
        </div>
        <a class="q-btn q-btn--secondary q-btn--sm" href="api-docs" target="_blank" rel="noopener">查看 OpenAPI 3.1 手册与在线调试</a>
      </div>
      <div id="ext-services-wrap">
        <div class="q-subtle">正在读取后台内存健康快照…</div>
      </div>
    </section>

    <section class="q-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <h3 style="margin:0;font-size:16px;font-weight:600;color:var(--q-text-1);">外部业务后端与本地智能体分权接入密钥（支持人员代理边界）</h3>
          <div class="q-subtle" style="line-height:1.6;">
            个人工作台内部可通过内置 <code>dsh-open</code> 命令行免密钥直连公共服务；外部业务系统与办公桌面智能体使用下方 <code>ak-...</code> 独立密钥按授权服务范围（<code>scopes</code>）与允许代理的用户账号边界（<code>subjects</code>）受控调用。
          </div>
        </div>
      </div>
      <div id="ext-keys-wrap">
        <div class="q-subtle">正在加载接入密钥列表…</div>
      </div>
      <div id="ext-curl-wrap"></div>
    </section>

    ${
      hideBackup
        ? ''
        : `
    <section class="q-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:14px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <h3 style="margin:0;font-size:16px;font-weight:600;color:var(--q-text-1);">平台逻辑数据一键备份与跨版本平滑迁移</h3>
          <div class="q-subtle" style="line-height:1.6;">
            导出包含平台全部 26 张核心逻辑表（在线导出默认跳过展陈媒体大文件卷）及 SHA-256 完整性清单的 <code>.tar.gz</code> 归档包，可直接用于跨机器或新版本平滑恢复。
          </div>
        </div>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="ext-export-backup-btn">导出逻辑备份包 (.tar.gz)</button>
      </div>
    </section>
    `
    }
  `;

  const openCategoriesModal = () => {
    const renderCatList = (hostEl) => {
      hostEl.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div class="q-subtle">有序分类直接决定服务中心（OpenAPI 3.1）分组顺序；下属仍挂载有服务的非空分类受保护禁止删除。</div>
          <div class="q-table-wrap" style="max-height:260px;overflow:auto;">
            <table class="q-table q-table--compact">
              <thead>
                <tr>
                  <th style="width:128px;">分类标识</th>
                  <th>分类显示名称</th>
                  <th class="q-col-num" style="width:96px;">排序权重</th>
                  <th class="q-col-actions">操作</th>
                </tr>
              </thead>
              <tbody>
                ${cachedCategories
                  .map(
                    (c) => `
                  <tr class="q-row">
                    <td class="q-nowrap"><code>${esc(c.category_id)}</code></td>
                    <td><input class="q-input q-input--sm" data-cat-title="${esc(c.category_id)}" value="${esc(c.title)}" /></td>
                    <td class="q-col-num"><input class="q-input q-input--sm" style="text-align:right;" type="number" data-cat-sort="${esc(c.category_id)}" value="${esc(c.sort_order ?? 100)}" /></td>
                    <td class="q-col-actions">
                      <div class="q-actions">
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-save-cat="${esc(c.category_id)}">保存</button>
                        <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-cat="${esc(c.category_id)}">删除</button>
                      </div>
                    </td>
                  </tr>
                `,
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
          <form id="new-open-cat-form" style="display:grid;grid-template-columns:140px 1fr 100px auto;gap:8px;align-items:end;padding-top:8px;border-top:1px solid var(--q-line);">
            <div class="q-field">
              <label class="q-field__label">新分类标识</label>
              <input class="q-input q-input--sm" name="category_id" placeholder="如 grid-ai" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">分类名称</label>
              <input class="q-input q-input--sm" name="title" placeholder="如 电网专业算法" required />
            </div>
            <div class="q-field">
              <label class="q-field__label">排序号</label>
              <input class="q-input q-input--sm" type="number" name="sort_order" value="60" required />
            </div>
            <button type="submit" class="q-btn q-btn--primary q-btn--sm">新增分类</button>
          </form>
        </div>
      `;

      hostEl.querySelectorAll('[data-save-cat]').forEach((btn) => {
        btn.onclick = async () => {
          const cid = btn.getAttribute('data-save-cat');
          const titleVal = hostEl.querySelector(`[data-cat-title="${cid}"]`)?.value || '';
          const sortVal = Number(hostEl.querySelector(`[data-cat-sort="${cid}"]`)?.value || 100);
          const r = await api(`/admin/open-categories/${encodeURIComponent(cid)}`, {
            method: 'PUT',
            body: { title: titleVal.trim(), sort_order: sortVal },
          });
          if (!r.ok) {
            toast(r.error || '更新分类失败', 'danger');
            return;
          }
          toast('服务分类已更新');
          await loadAll();
          renderCatList(hostEl);
        };
      });

      hostEl.querySelectorAll('[data-del-cat]').forEach((btn) => {
        btn.onclick = async () => {
          const cid = btn.getAttribute('data-del-cat');
          const r = await api(`/admin/open-categories/${encodeURIComponent(cid)}`, { method: 'DELETE' });
          if (!r.ok) {
            toast(r.error || '删除分类失败（非空分类禁止删除）', 'danger');
            return;
          }
          toast(`已删除分类 ${cid}`);
          await loadAll();
          renderCatList(hostEl);
        };
      });

      hostEl.querySelector('#new-open-cat-form').onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.target);
        const r = await api('/admin/open-categories', {
          method: 'POST',
          body: {
            category_id: String(fd.get('category_id') || '').trim(),
            title: String(fd.get('title') || '').trim(),
            sort_order: Number(fd.get('sort_order') || 100),
          },
        });
        if (!r.ok) {
          toast(r.error || '新增分类失败', 'danger');
          return;
        }
        toast('已新增开放服务分类');
        await loadAll();
        renderCatList(hostEl);
      };
    };

    openModal({
      title: '开放能力服务中心有序分类管理',
      size: 'm',
      html: `<div id="open-cats-modal-slot"></div>`,
      onMount: (el) => {
        const slot = el.querySelector('#open-cats-modal-slot');
        if (slot) renderCatList(slot);
      },
    });
  };

  const openServiceConfigModal = (svc = null) => {
    const isEditBuiltin = Boolean(svc && svc.builtin);
    const isEditCustom = Boolean(svc && !svc.builtin);
    const titleText = isEditBuiltin
      ? `配置后端节点池 · ${svc.title}`
      : isEditCustom
        ? `编辑扩展公共服务 · ${svc.title}`
        : '登记自定义扩展公共服务';
    const curUrls = Array.isArray(svc?.urls) ? svc.urls.join(', ') : '';
    const curCatId = svc?.category_id || (cachedCategories[0] && cachedCategories[0].category_id) || 'multimodal';
    const showAdapter = (svc && svc.id === 'decision') || Boolean(svc?.adapter);
    const curAdapter = svc?.adapter || 'system_one';

    openModal({
      title: titleText,
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${
            isEditBuiltin
              ? `<div class="q-subtle" style="line-height:1.6;">支持填入单台或多台服务节点地址（英文逗号分隔），网关按最少在途请求负载均衡并执行双向流式透传。留空保存则显式置为待接入空置（返回清晰 503，绝不静默假兜底）。</div>`
              : `
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">服务英文标识</span>
                    <input class="q-input" id="svc-id-input" placeholder="例如：seal-verify" value="${esc(svc?.id || '')}" ${isEditCustom ? 'disabled' : ''} />
                  </label>
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">服务中文名称</span>
                    <input class="q-input" id="svc-title-input" placeholder="例如：电子签章验真服务" value="${esc(svc?.title || '')}" />
                  </label>
                </div>
                <div style="display:grid;grid-template-columns:180px 1fr;gap:12px;">
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">所属服务分类</span>
                    <select class="q-input" id="svc-cat-select">
                      ${cachedCategories
                        .map(
                          (c) =>
                            `<option value="${esc(c.category_id)}" ${c.category_id === curCatId ? 'selected' : ''}>${esc(c.title)}</option>`,
                        )
                        .join('')}
                    </select>
                  </label>
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">用途说明</span>
                    <input class="q-input" id="svc-desc-input" placeholder="简要说明该公共服务提供的核心接口能力" value="${esc(svc?.description || '')}" />
                  </label>
                </div>
                <div style="display:grid;grid-template-columns:180px 1fr;gap:12px;">
                  <label style="display:flex;flex-direction:column;gap:6px;">
                    <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">调用权限范围</span>
                    <select class="q-input" id="svc-vmode-select">
                      <option value="public" ${(svc?.visibility_mode || 'public') === 'public' ? 'selected' : ''}>全员公开</option>
                      <option value="assigned" ${svc?.visibility_mode === 'assigned' ? 'selected' : ''}>指定人员可用</option>
                    </select>
                  </label>
                  <label id="svc-allowed-users-wrap" style="display:${svc?.visibility_mode === 'assigned' ? 'flex' : 'none'};flex-direction:column;gap:6px;">
                    <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">获权调用账号（支持中英文逗号、分号或换行分隔，平台管理员默认可用）</span>
                    <textarea class="q-input" id="svc-allowed-users-input" rows="2" placeholder="例如：zhangsan，lisi 或每行一个账号">${esc(Array.isArray(svc?.allowed_users) ? svc.allowed_users.join(', ') : '')}</textarea>
                  </label>
                </div>
              `
          }
          ${
            showAdapter
              ? `
              <label style="display:flex;flex-direction:column;gap:6px;">
                <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">协议适配器（decision 快速决策后端形态）</span>
                <select class="q-input" id="svc-adapter-select">
                  <option value="system_one" ${curAdapter === 'system_one' ? 'selected' : ''}>System-One 原生服务（Strands Decider / Von 同构直连）</option>
                  <option value="openai_structured" ${curAdapter === 'openai_structured' ? 'selected' : ''}>OpenAI Structured Outputs 兼容小模型（自动编译严格 JSON Schema）</option>
                </select>
              </label>
            `
              : ''
          }
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">后端节点池地址（多节点用英文逗号分隔）</span>
            <input class="q-input" id="svc-urls-input" placeholder="例如：http://10.20.30.12:8090" value="${esc(curUrls)}" />
          </label>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">健康检查路径（仅 2xx/3xx 判健康）</span>
              <input class="q-input" id="svc-health-input" value="${esc(svc?.health_path || '/healthz')}" />
            </label>
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">后端内部鉴权令牌（可选）</span>
              <input class="q-input" type="password" id="svc-token-input" placeholder="${svc?.has_auth_token ? '已配置，留空保持不变' : '可选 Bearer 令牌'}" value="" />
            </label>
          </div>
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">自定义上游鉴权请求头（可选，每行一条 Key: Value，****** 表示保留原服务端密钥）</span>
            <textarea class="q-input" id="svc-headers-input" rows="3" placeholder="例如：&#10;X-App-Key: your-key&#10;api-key: your-secret" style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(formatCustomHeadersText(svc?.headers))}</textarea>
          </label>
          <div id="svc-probe-slot"></div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:4px;flex-wrap:wrap;">
            <div style="display:flex;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-probe-btn">保存前一键拨测</button>
              ${
                isEditBuiltin
                  ? `<button type="button" class="q-btn q-btn--ghost q-btn--md" id="svc-reset-env-btn">恢复默认环境变量</button>`
                  : ''
              }
            </div>
            <div style="display:flex;gap:8px;">
              <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-cancel-btn">取消</button>
              <button type="button" class="q-btn q-btn--primary q-btn--md" id="svc-save-btn">保存节点配置</button>
            </div>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#svc-cancel-btn').onclick = closeModal;
        const probeSlot = el.querySelector('#svc-probe-slot');
        const vmodeSel = el.querySelector('#svc-vmode-select');
        const allowedWrap = el.querySelector('#svc-allowed-users-wrap');
        if (vmodeSel && allowedWrap) {
          vmodeSel.onchange = () => {
            allowedWrap.style.display = vmodeSel.value === 'assigned' ? 'flex' : 'none';
          };
        }
        const adapterSel = el.querySelector('#svc-adapter-select');
        const healthInp = el.querySelector('#svc-health-input');
        if (adapterSel && healthInp) {
          adapterSel.onchange = () => {
            const curHp = (healthInp.value || '').trim();
            if (adapterSel.value === 'openai_structured' && (curHp === '' || curHp === '/healthz' || curHp === '/health/liveliness')) {
              healthInp.value = '/models';
            } else if (adapterSel.value === 'system_one' && curHp === '/models') {
              healthInp.value = '/healthz';
            }
          };
        }

        el.querySelector('#svc-probe-btn').onclick = async (ev) => {
          const rawUrls = (el.querySelector('#svc-urls-input')?.value || '')
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean);
          if (!rawUrls.length) {
            toast('请先填写至少 1 个待拨测的节点 URL', 'warn');
            return;
          }
          const btn = ev.currentTarget;
          btn.disabled = true;
          btn.textContent = '正在拨测…';
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const r = await api('/admin/open-services/probe', {
            method: 'POST',
            body: {
              id: svc?.id || '',
              url: rawUrls[0],
              adapter: el.querySelector('#svc-adapter-select')?.value || svc?.adapter || '',
              health_path: (el.querySelector('#svc-health-input')?.value || '/healthz').trim(),
              auth_token: rawTok || (svc?.has_auth_token ? '******' : ''),
              headers: parseCustomHeadersText(el.querySelector('#svc-headers-input')?.value || ''),
            },
          });
          btn.disabled = false;
          btn.textContent = '保存前一键拨测';
          const d = r.data || {};
          if (r.ok && d.ok) {
            probeSlot.innerHTML = `<div class="q-notice"><div>拨测通过：HTTP ${esc(d.status_code)} · 耗时 ${esc(d.ms)} ms · ${esc(d.diagnosis_zh || '节点健康')}</div></div>`;
          } else {
            probeSlot.innerHTML = `<div class="q-notice" data-tone="danger"><div>拨测未通过：${esc(d.diagnosis_zh || r.error || '节点不可达')}</div></div>`;
          }
        };

        el.querySelector('#svc-reset-env-btn')?.addEventListener('click', async () => {
          await api(`/admin/open-services/${encodeURIComponent(svc.id)}`, { method: 'DELETE' });
          closeModal();
          toast(`已恢复「${svc.title}」默认环境变量节点配置`);
          await loadAll();
        });

        el.querySelector('#svc-save-btn').onclick = async () => {
          const sid = isEditBuiltin
            ? svc.id
            : (el.querySelector('#svc-id-input')?.value || '').trim().toLowerCase();
          const rawUrls = (el.querySelector('#svc-urls-input')?.value || '').trim();
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const parsedHeaders = parseCustomHeadersText(el.querySelector('#svc-headers-input')?.value || '');
          const payload = {
            id: sid,
            urls: rawUrls
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean),
            health_path: (el.querySelector('#svc-health-input')?.value || '/healthz').trim(),
            headers: parsedHeaders,
          };
          const adapterEl = el.querySelector('#svc-adapter-select');
          if (adapterEl) payload.adapter = adapterEl.value;
          if (!isEditBuiltin) {
            payload.title = (el.querySelector('#svc-title-input')?.value || '').trim();
            payload.description = (el.querySelector('#svc-desc-input')?.value || '').trim();
            payload.category_id = (el.querySelector('#svc-cat-select')?.value || 'multimodal').trim();
            const vmodeVal = (el.querySelector('#svc-vmode-select')?.value || 'public').trim();
            payload.visibility_mode = vmodeVal;
            payload.allowed_users =
              vmodeVal === 'assigned'
                ? Array.from(
                    new Set(
                      (el.querySelector('#svc-allowed-users-input')?.value || '')
                        .split(/[,，;；\s]+/)
                        .map((s) => s.trim())
                        .filter(Boolean),
                    ),
                  )
                : [];
          }
          if (rawTok) {
            payload.auth_token = rawTok;
          } else if (svc?.has_auth_token) {
            payload.auth_token = '******';
          }
          const r = await api('/admin/open-services', { method: 'POST', body: payload });
          if (!r.ok) {
            toast(r.error || '保存公共服务配置失败', 'danger');
            return;
          }
          closeModal();
          toast('公共服务节点配置已生效');
          await loadAll();
        };
      },
    });
  };

  const loadServices = async () => {
    const [res, catRes] = await Promise.all([
      api('/admin/open-services'),
      api('/admin/open-categories'),
    ]);
    if (!view.isConnected) return;
    const wrap = view.querySelector('#ext-services-wrap');
    if (!wrap) return;
    if (!res.ok) {
      wrap.innerHTML = `<div class="q-subtle" style="color:var(--q-danger);">${esc(res.error || '加载公共能力目录失败')}</div>`;
      return;
    }
    cachedCategories = Array.isArray(catRes.data?.categories) ? catRes.data.categories : [];
    cachedServices = Array.isArray(res.data?.services) ? res.data.services : [];
    availableScopes = cachedServices.map((s) => s.id);

    const mountableServices = cachedServices.filter((s) => s.mode === 'upstream_pool');
    const nativeServices = cachedServices.filter((s) => s.mode !== 'upstream_pool');

    const renderSvcRows = (rows) =>
      rows
        .map((s) => {
          const tone =
            s.status === 'online' ? 'ok' : s.status === 'unconfigured' ? 'idle' : 'danger';
          const stLabel =
            s.status === 'online'
              ? s.mode === 'native'
                ? '平台内置就绪'
                : `在线 (${s.healthy_nodes}/${s.total_nodes})`
              : s.status === 'unconfigured'
                ? '待配置地址'
                : `节点离线 (0/${s.total_nodes})`;
          const nodeBadges =
            Array.isArray(s.nodes) && s.nodes.length
              ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${s.nodes
                  .map(
                    (n) =>
                      `<span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-surface-2);color:var(--q-text-2);font-family:var(--q-font-mono);">${esc(n.url)}${n.ok ? ` · ${n.ms}ms` : ` · ${n.diagnosis_zh || '不可达'}`}</span>`,
                  )
                  .join('')}</div>`
              : '';
          return `
            <tr class="q-row">
              <td style="min-width:252px;">
                <div style="font-weight:600;color:var(--q-text-1);">${esc(s.title)}</div>
                <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(s.id)} · ${esc(s.category || '')}${s.adapter ? ` · ${esc(s.adapter)}` : ''}${!s.builtin && s.visibility_mode === 'assigned' ? ` · 指定人员 (${Number(s.allowed_user_count || 0)}人)` : ''}</div>
              </td>
              <td class="q-nowrap">
                <span class="q-status" data-tone="${tone}">
                  <i class="q-status__dot"></i>
                  <span>${esc(stLabel)}</span>
                </span>
              </td>
              <td>
                <div class="q-subtle" style="line-height:1.5;">${esc(s.description || '')}</div>
                ${nodeBadges}
              </td>
              <td class="q-nowrap">
                <div style="display:inline-flex;gap:6px;align-items:center;flex-wrap:nowrap;">
                  <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-url="${esc(s.rest_base_url)}" data-copy-label="${esc(s.title)} HTTP 接口前缀">复制 HTTP 地址</button>
                  ${
                    s.mcp_url
                      ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-url="${esc(s.mcp_url)}" data-copy-label="${esc(s.title)} 独立连接地址">复制智能体连接地址</button>`
                      : ''
                  }
                </div>
              </td>
              <td class="q-col-actions">
                <div class="q-actions">
                  ${
                    s.mode === 'upstream_pool'
                      ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-cfg-svc="${esc(s.id)}">配置节点池</button>`
                      : `<span class="q-subtle" style="font-size:12px;">免配置就绪</span>`
                  }
                  ${
                    !s.builtin
                      ? `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-svc="${esc(s.id)}" data-del-title="${esc(s.title)}">移除</button>`
                      : ''
                  }
                </div>
              </td>
            </tr>
          `;
        })
        .join('');

    wrap.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:18px;">
        <div style="display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span style="font-size:14px;font-weight:600;color:var(--q-text-1);">一、外部算力挂载池（按需配置内网多节点负载均衡地址 · 共 ${mountableServices.length} 项）</span>
            <span class="q-subtle">语音转写、视觉 OCR、文生图、快速决策及自定义外部服务在此填写内网算力节点 IP</span>
          </div>
          <div class="q-table-wrap">
            <table class="q-table q-table--compact" data-testid="ops-open-services-table">
              <thead>
                <tr>
                  <th style="width:264px;min-width:252px;">公共能力服务</th>
                  <th style="width:136px;">运行状态</th>
                  <th style="min-width:200px;">能力说明与后端节点</th>
                  <th style="width:284px;">统一调用入口（点击一键复制）</th>
                  <th class="q-col-actions">节点治理</th>
                </tr>
              </thead>
              <tbody>
                ${renderSvcRows(mountableServices)}
              </tbody>
            </table>
          </div>
        </div>

        <div style="display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span style="font-size:14px;font-weight:600;color:var(--q-text-1);">二、平台内置就绪能力（随底座开箱可用，免额外配置 · 共 ${nativeServices.length} 项）</span>
            <span class="q-subtle">智能体对话、个人资料库、身份目录与模型路由由平台内核直接提供</span>
          </div>
          <div class="q-table-wrap">
            <table class="q-table q-table--compact" data-testid="ops-native-services-table">
              <thead>
                <tr>
                  <th style="width:264px;min-width:252px;">公共能力服务</th>
                  <th style="width:136px;">运行状态</th>
                  <th style="min-width:200px;">能力说明</th>
                  <th style="width:284px;">统一调用入口（点击一键复制）</th>
                  <th class="q-col-actions">节点治理</th>
                </tr>
              </thead>
              <tbody>
                ${renderSvcRows(nativeServices)}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    wrap.querySelectorAll('[data-copy-url]').forEach((btn) => {
      btn.onclick = () => {
        const u = btn.getAttribute('data-copy-url') || '';
        const lbl = btn.getAttribute('data-copy-label') || '服务地址';
        void copyText(u, `${lbl}已复制`);
      };
    });
    wrap.querySelectorAll('[data-cfg-svc]').forEach((btn) => {
      btn.onclick = () => {
        const sid = btn.getAttribute('data-cfg-svc');
        const found = cachedServices.find((x) => x.id === sid);
        if (found) openServiceConfigModal(found);
      };
    });
    wrap.querySelectorAll('[data-del-svc]').forEach((btn) => {
      btn.onclick = async () => {
        const sid = btn.getAttribute('data-del-svc') || '';
        const stitle = btn.getAttribute('data-del-title') || sid;
        const ok = await confirmModal({
          title: '移除自定义公共服务',
          body: `确认移除公共能力服务「${stitle}」吗？`,
          confirmText: '确认移除',
          tone: 'danger',
        });
        if (!ok) return;
        const r = await api(`/admin/open-services/${encodeURIComponent(sid)}`, { method: 'DELETE' });
        if (!r.ok) {
          toast(r.error || '移除失败', 'danger');
          return;
        }
        toast(`已移除公共服务「${stitle}」`);
        await loadAll();
      };
    });
  };

  const openKeyModal = (existingKey = null) => {
    const isEdit = Boolean(existingKey);
    const curScopes = new Set(existingKey?.scopes || ['doc', 'decision', 'idp']);
    const curSubjects = Array.isArray(existingKey?.subjects) && existingKey.subjects.length
      ? existingKey.subjects.join(', ')
      : '*';
    const scopeChoices = availableScopes.length
      ? availableScopes
      : ['agent', 'decision', 'doc', 'library', 'directory', 'idp', 'automation', 'llm', 'vision', 'speech'];

    openModal({
      title: isEdit ? `调整密钥服务与人员边界 · ${existingKey.name}` : '签发开放服务分权接入密钥',
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">调用方或系统名称</span>
            <input class="q-input" id="ak-name-input" placeholder="例如：业务系统后端 / 张三本地桌面智能体" value="${esc(existingKey?.name || '')}" />
          </label>
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">允许代理的用户账号边界（subjects · 填 * 表示不限人员，多账号用逗号分隔）</span>
            <input class="q-input" id="ak-subjects-input" placeholder="例如：* 或 zhangsan, lisi" value="${esc(curSubjects)}" />
            <span class="q-subtle">个人桌面智能体建议绑定本人账号（如 <code>zhangsan</code>），调用 <code>agent/chat</code> 与 <code>library/*</code> 时将严格限制在该名单内。</span>
          </label>
          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">允许调用的公共服务范围（最小权限控制）</span>
              <div style="display:flex;gap:6px;flex-wrap:wrap;" data-testid="ak-scope-presets">
                <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-ak-preset="all">全能力调用</button>
                <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-ak-preset="llm">仅模型与多模态</button>
                <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-ak-preset="doc">仅文档与资料库</button>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;padding:12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);max-height:220px;overflow:auto;">
              ${scopeChoices
                .map(
                  (sc) => `
                  <label style="display:flex;align-items:center;gap:8px;font-size:13px;color:var(--q-text-1);cursor:pointer;">
                    <input type="checkbox" data-ak-scope="${esc(sc)}" ${curScopes.has('*') || curScopes.has(sc) ? 'checked' : ''} />
                    <span>${esc(scopeLabel(sc))}</span>
                  </label>
                `,
                )
                .join('')}
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="ak-cancel-btn">取消</button>
            <button type="button" class="q-btn q-btn--primary q-btn--md" id="ak-submit-btn">${isEdit ? '保存权限变更' : '立即签发密钥'}</button>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#ak-cancel-btn').onclick = closeModal;
        el.querySelectorAll('[data-ak-preset]').forEach((pBtn) => {
          pBtn.onclick = () => {
            const kind = pBtn.getAttribute('data-ak-preset');
            const llmSet = new Set(['llm', 'decision', 'vision', 'speech', 'image', 'embedding']);
            const docSet = new Set(['doc', 'library', 'idp', 'directory']);
            el.querySelectorAll('[data-ak-scope]').forEach((cb) => {
              const sc = cb.getAttribute('data-ak-scope') || '';
              if (kind === 'all') cb.checked = true;
              else if (kind === 'llm') cb.checked = llmSet.has(sc);
              else if (kind === 'doc') cb.checked = docSet.has(sc);
            });
          };
        });
        el.querySelector('#ak-submit-btn').onclick = async () => {
          const name = (el.querySelector('#ak-name-input')?.value || '').trim();
          const rawSubj = (el.querySelector('#ak-subjects-input')?.value || '*').trim();
          const subjects = rawSubj
            .split(/[,\s，]+/)
            .map((s) => s.trim())
            .filter(Boolean);
          const picked = [...el.querySelectorAll('[data-ak-scope]:checked')].map((cb) =>
            cb.getAttribute('data-ak-scope'),
          );
          if (!name) {
            toast('请填写调用方名称', 'warn');
            return;
          }
          if (!picked.length) {
            toast('请至少勾选 1 项允许调用的服务范围', 'warn');
            return;
          }
          const finalSubjects = subjects.length ? subjects : ['*'];
          if (isEdit) {
            const r = await api(`/admin/automation-keys/${encodeURIComponent(existingKey.id)}`, {
              method: 'PUT',
              body: { name, scopes: picked, subjects: finalSubjects },
            });
            if (!r.ok) {
              toast(r.error || '更新密钥权限失败', 'danger');
              return;
            }
            closeModal();
            toast(`已更新密钥「${name}」的服务与人员边界`);
            await loadKeys();
            return;
          }
          const r = await api('/admin/automation-keys', {
            method: 'POST',
            body: { name, scopes: picked, subjects: finalSubjects },
          });
          if (!r.ok || !r.data?.api_key) {
            toast(r.error || '签发密钥失败', 'danger');
            return;
          }
          closeModal();
          await loadKeys();
          openIssuedAutomationKeyModal(r.data.item, r.data.api_key);
        };
      },
    });
  };

  const loadKeys = async () => {
    const res = await api('/admin/automation-keys');
    if (!view.isConnected) return;
    const keysWrap = view.querySelector('#ext-keys-wrap');
    const curlWrap = view.querySelector('#ext-curl-wrap');
    if (!keysWrap || !curlWrap) return;

    if (!res.ok) {
      keysWrap.innerHTML = `<div class="q-subtle" style="color:var(--q-danger);">${esc(res.error || '加载密钥列表失败')}</div>`;
      return;
    }

    const items = Array.isArray(res.data?.items) ? res.data.items : [];
    const openBase =
      res.data?.open_gateway_base || `${location.origin}${BASE}/api/open/v1`;

    if (items.length === 0) {
      keysWrap.innerHTML = `
        <div style="padding:18px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div class="q-subtle">当前尚未签发外部接入密钥。点击右上角「+ 签发分权接入密钥」即可创建受控凭据。</div>
        </div>
      `;
    } else {
      keysWrap.innerHTML = `
        <div class="q-table-wrap">
          <table class="q-table q-table--compact" data-testid="ops-automation-keys-table">
            <thead>
              <tr>
                <th>调用方名称</th>
                <th style="width:136px;">密钥前缀</th>
                <th style="width:140px;">人员边界</th>
                <th>已授权服务范围</th>
                <th style="width:110px;">累计调用</th>
                <th style="width:154px;">最近使用</th>
                <th class="q-col-actions">操作</th>
              </tr>
            </thead>
            <tbody>
              ${items
                .map((k) => {
                  const scBadges = (k.scopes || [])
                    .map(
                      (s) =>
                        `<span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-brand-subtle);color:var(--q-brand-text);">${esc(scopeLabel(s))}</span>`,
                    )
                    .join(' ');
                  const subjArr = Array.isArray(k.subjects) && k.subjects.length ? k.subjects : ['*'];
                  const subjLabel = subjArr.includes('*') ? '全部人员 (*)' : subjArr.join(', ');
                  const callStat = k.call_count
                    ? `${k.call_count} 次${k.last_service ? ` (${k.last_service})` : ''}`
                    : '0 次';
                  return `
                    <tr class="q-row">
                      <td style="font-weight:600;color:var(--q-text-1);">${esc(k.name)}</td>
                      <td class="q-nowrap"><code style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(k.prefix)}</code></td>
                      <td><code style="font-size:12px;">${esc(subjLabel)}</code></td>
                      <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${scBadges}</div></td>
                      <td class="q-subtle q-nowrap">${esc(callStat)}</td>
                      <td class="q-subtle q-nowrap">${k.last_used_at ? esc(fmtDateTime(k.last_used_at)) : '尚未使用'}</td>
                      <td class="q-col-actions">
                        <div class="q-actions">
                          <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-edit-key="${esc(k.id)}">权限</button>
                          <button type="button" class="q-btn q-btn--danger q-btn--sm" data-revoke-key="${esc(k.id)}" data-revoke-name="${esc(k.name)}">吊销</button>
                        </div>
                      </td>
                    </tr>
                  `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      `;

      keysWrap.querySelectorAll('[data-edit-key]').forEach((btn) => {
        btn.onclick = () => {
          const kid = btn.getAttribute('data-edit-key');
          const found = items.find((x) => x.id === kid);
          if (found) openKeyModal(found);
        };
      });

      keysWrap.querySelectorAll('[data-revoke-key]').forEach((btn) => {
        btn.onclick = async () => {
          const kid = btn.getAttribute('data-revoke-key') || '';
          const kname = btn.getAttribute('data-revoke-name') || '';
          const ok = await confirmModal({
            title: '吊销开放服务接入密钥',
            body: `确认立即吊销「${kname}」的接入密钥吗？吊销后使用该密钥的外部调用方将立即停止通过鉴权。`,
            confirmText: '确认吊销',
            tone: 'danger',
          });
          if (!ok) return;
          const delRes = await api(`/admin/automation-keys/${encodeURIComponent(kid)}`, {
            method: 'DELETE',
          });
          if (!delRes.ok) {
            toast(delRes.error || '吊销失败', 'danger');
            return;
          }
          toast(`已吊销密钥「${kname}」`);
          await loadKeys();
        };
      });
    }

    const curlDocConvert = `# 1) 外部系统调用国标 .ofd / 旧版 Office 转可检索 PDF：
curl -X POST "${openBase}/doc/convert" \\
  -H "Authorization: Bearer ak-<替换为已授权 doc 的密钥>" \\
  -F "file=@./红头通知.ofd" -F "target_format=pdf" -o 红头通知.pdf

# 2) 工作台容器内技能脚本免密钥直连：
dsh-open convert ./红头通知.ofd --to pdf -o ./红头通知.pdf`;

    const curlDecision = `curl -X POST "${openBase}/decision/evaluate" \\
  -H "Authorization: Bearer ak-<替换为已授权 decision 的密钥>" \\
  -H "Content-Type: application/json" \\
  -d '{"state":{"text":"申请紧急抢修消缺"},"questions":{"urgent":{"type":"noul","instructions":"是否属于紧急消缺工单"}}}'`;

    const curlAsyncAgent = `curl -X POST "${openBase}/agent/chat" \\
  -H "Authorization: Bearer ak-<替换为已授权 agent 的密钥>" \\
  -H "Content-Type: application/json" \\
  -d '{"username":"wangrui","preset_id":"standard","message":"完成月度预算对账并生成差异表","async":true}'`;

    curlWrap.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;">
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">示例 1：国标 OFD / 文档含章转换</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-curl-doc">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlDocConvert)}</code>
        </div>
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">示例 2：System-One 毫秒级快速决策</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-mcp-cfg">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlDecision)}</code>
        </div>
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">示例 3：无损异步智能体任务投递 (202)</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-curl-auto">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlAsyncAgent)}</code>
        </div>
      </div>
    `;

    curlWrap.querySelector('#btn-copy-curl-doc')?.addEventListener('click', () => {
      void copyText(curlDocConvert, 'OFD/文档转换示例已复制');
    });
    curlWrap.querySelector('#btn-copy-mcp-cfg')?.addEventListener('click', () => {
      void copyText(curlDecision, 'System-One 快速决策示例已复制');
    });
    curlWrap.querySelector('#btn-copy-curl-auto')?.addEventListener('click', () => {
      void copyText(curlAsyncAgent, '异步智能体调用示例已复制');
    });
  };

  const loadAll = async () => {
    await loadServices();
    await loadKeys();
  };

  toolsEl?.querySelector('#ext-cats-btn')?.addEventListener('click', () => {
    openCategoriesModal();
  });
  toolsEl?.querySelector('#ext-refresh-btn')?.addEventListener('click', () => {
    void loadAll();
  });
  toolsEl?.querySelector('#ext-add-svc-btn')?.addEventListener('click', () => {
    openServiceConfigModal(null);
  });
  toolsEl?.querySelector('#ext-issue-key-btn')?.addEventListener('click', () => {
    openKeyModal(null);
  });

  const exportBtn = view.querySelector('#ext-export-backup-btn');
  if (exportBtn) {
    exportBtn.onclick = () => {
      void triggerPlatformBackupExport(exportBtn);
    };
  }

  await loadAll();
}
