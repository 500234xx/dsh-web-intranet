import {
  BASE,
  api,
  closeModal,
  confirmModal,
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
  doc: '文档处理 (doc)',
  idp: '组织名录 (idp)',
  llm: '模型网关 (llm)',
  automation: '自动唤醒 (automation)',
  vision: '视觉识别 (vision)',
  speech: '语音服务 (speech)',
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

async function copyText(text, successMsg) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      toast(successMsg);
      return true;
    }
  } catch {}
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    toast(successMsg);
    return true;
  } catch {
    toast('请手动选中文本完成复制', 'warn');
    return false;
  } finally {
    ta.remove();
  }
}

function openIssuedAutomationKeyModal(item, rawKey) {
  const scopesText = (item.scopes || []).map(scopeLabel).join('、') || '默认范围';
  openModal({
    title: '开放服务分权接入密钥已签发',
    size: 'm',
    dismissible: false,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-muted" style="line-height:1.6;">
          调用方 <b>${esc(item.name)}</b>（已授权：<b>${esc(scopesText)}</b>）的接入密钥已完成签发。服务端仅保存单向哈希，<b>明文密钥仅在本次显示一次</b>，请立即复制妥善保管：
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
  let availableScopes = ['agent', 'doc', 'idp', 'automation', 'llm', 'vision', 'speech'];
  const hideBackup = Boolean(opts.hideBackupSection);

  if (toolsEl) {
    toolsEl.innerHTML = `
      <a class="q-btn q-btn--secondary q-btn--sm" href="api-docs" target="_blank" rel="noopener">打开服务中心（接口手册）</a>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-refresh-btn">刷新状态</button>
      <button type="button" class="q-btn q-btn--secondary q-btn--sm" id="ext-add-svc-btn">+ 登记透传服务池</button>
      <button type="button" class="q-btn q-btn--primary q-btn--sm" id="ext-issue-key-btn">+ 签发分权接入密钥</button>
    `;
  }

  view.innerHTML = `
    <section class="q-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <h3 style="margin:0;font-size:16px;font-weight:600;color:var(--q-text-1);">统一开放公共能力目录与纯透传服务池</h3>
          <div class="q-subtle" style="line-height:1.6;">
            所有公共能力（含智能体对话 <code>agent</code>、逻辑模型池 <code>llm</code>、文档处理 <code>doc</code> 及自定义 OCR/视觉/语音组件）统一挂载于 <code>/services/platform/api/open/v1/&lt;服务标识&gt;/*</code>，实时同步生成至<b>服务中心（OpenAPI 3.1 接口手册）</b>。网关按最少在途请求负载均衡并透明注入自定义鉴权请求头，不做私有响应封装。
          </div>
        </div>
        <a class="q-btn q-btn--secondary q-btn--sm" href="api-docs" target="_blank" rel="noopener">查看 OpenAPI 3.1 手册与在线调试</a>
      </div>
      <div id="ext-services-wrap">
        <div class="q-subtle">正在探测公共能力目录与节点状态…</div>
      </div>
    </section>

    <section class="q-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <h3 style="margin:0;font-size:16px;font-weight:600;color:var(--q-text-1);">外部业务后端与本地智能体分权接入密钥</h3>
          <div class="q-subtle" style="line-height:1.6;">
            个人工作台内部可通过内置 <code>dsh-open</code> 命令行免密钥直连公共服务；外部业务系统、手动脚本与员工办公电脑上的本地智能体使用下方 <code>ak-...</code> 独立密钥按授权范围调用，可随时调整服务权限或单把吊销。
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
            导出包含平台全部 19 张核心逻辑表（ISC 组织人员、准入范围、能力目录、个人工坊、软件源元数据、联网白名单与审计流水）及 SHA-256 完整性清单的 <code>.tar.gz</code> 归档包，可直接用于跨机器或新版本平滑恢复。
          </div>
        </div>
        <button type="button" class="q-btn q-btn--primary q-btn--md" id="ext-export-backup-btn">导出逻辑备份包 (.tar.gz)</button>
      </div>
    </section>
    `
    }
  `;

  const openServiceConfigModal = (svc = null) => {
    const isEditBuiltin = Boolean(svc && svc.builtin);
    const isEditCustom = Boolean(svc && !svc.builtin);
    const titleText = isEditBuiltin
      ? `配置后端节点池 · ${svc.title}`
      : isEditCustom
        ? `编辑扩展公共服务 · ${svc.title}`
        : '登记自定义扩展公共服务';
    const curUrls = Array.isArray(svc?.urls) ? svc.urls.join(', ') : '';

    openModal({
      title: titleText,
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${
            isEditBuiltin
              ? `<div class="q-subtle" style="line-height:1.6;">支持填入单台或多台无状态服务节点地址（英文逗号分隔），网关将按最少在途请求自动负载均衡并在单节点故障时平滑转移。清空保存将恢复环境变量默认地址。</div>`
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
                <label style="display:flex;flex-direction:column;gap:6px;">
                  <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">用途说明</span>
                  <input class="q-input" id="svc-desc-input" placeholder="简要说明该公共服务提供的核心接口能力" value="${esc(svc?.description || '')}" />
                </label>
              `
          }
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">后端节点池地址（多节点用英文逗号分隔）</span>
            <input class="q-input" id="svc-urls-input" placeholder="例如：http://doc-service:8090, http://10.20.30.12:8090" value="${esc(curUrls)}" />
          </label>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <label style="display:flex;flex-direction:column;gap:6px;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">健康检查路径</span>
              <input class="q-input" id="svc-health-input" value="${esc(svc?.health_path || '/healthz')}" ${isEditBuiltin ? 'disabled' : ''} />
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
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="q-btn q-btn--secondary q-btn--md" id="svc-cancel-btn">取消</button>
            <button type="button" class="q-btn q-btn--primary q-btn--md" id="svc-save-btn">保存节点配置</button>
          </div>
        </div>
      `,
      onMount: (el) => {
        el.querySelector('#svc-cancel-btn').onclick = closeModal;
        el.querySelector('#svc-save-btn').onclick = async () => {
          const sid = isEditBuiltin
            ? svc.id
            : (el.querySelector('#svc-id-input')?.value || '').trim().toLowerCase();
          const rawUrls = (el.querySelector('#svc-urls-input')?.value || '').trim();
          const rawTok = (el.querySelector('#svc-token-input')?.value || '').trim();
          const parsedHeaders = parseCustomHeadersText(el.querySelector('#svc-headers-input')?.value || '');
          if (isEditBuiltin && !rawUrls) {
            await api(`/admin/open-services/${encodeURIComponent(sid)}`, { method: 'DELETE' });
            closeModal();
            toast(`已恢复「${svc.title}」默认环境变量节点配置`);
            await loadAll();
            return;
          }
          const payload = {
            id: sid,
            urls: rawUrls
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean),
            headers: parsedHeaders,
          };
          if (!isEditBuiltin) {
            payload.title = (el.querySelector('#svc-title-input')?.value || '').trim();
            payload.description = (el.querySelector('#svc-desc-input')?.value || '').trim();
            payload.health_path = (el.querySelector('#svc-health-input')?.value || '/healthz').trim();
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
    const res = await api('/admin/open-services');
    if (!view.isConnected) return;
    const wrap = view.querySelector('#ext-services-wrap');
    if (!wrap) return;
    if (!res.ok) {
      wrap.innerHTML = `<div class="q-subtle" style="color:var(--q-danger);">${esc(res.error || '加载公共能力目录失败')}</div>`;
      return;
    }
    cachedServices = Array.isArray(res.data?.services) ? res.data.services : [];
    availableScopes = cachedServices.map((s) => s.id);

    wrap.innerHTML = `
      <div class="q-table-wrap">
        <table class="q-table q-table--compact" data-testid="ops-open-services-table">
          <thead>
            <tr>
              <th style="width:210px;">公共能力服务</th>
              <th style="width:132px;">运行状态</th>
              <th>能力说明与后端节点</th>
              <th style="width:290px;">统一调用入口（点击一键复制）</th>
              <th style="width:116px;text-align:right;">节点治理</th>
            </tr>
          </thead>
          <tbody>
            ${cachedServices
              .map((s) => {
                const tone =
                  s.status === 'online' ? 'ok' : s.status === 'unconfigured' ? 'idle' : 'danger';
                const stLabel =
                  s.status === 'online'
                    ? s.mode === 'native'
                      ? '平台原生就绪'
                      : `在线 (${s.healthy_nodes}/${s.total_nodes})`
                    : s.status === 'unconfigured'
                      ? '待挂载节点'
                      : `节点离线 (0/${s.total_nodes})`;
                const nodeBadges = Array.isArray(s.nodes) && s.nodes.length
                  ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${s.nodes
                      .map(
                        (n) =>
                          `<span style="font-size:12px;padding:2px 8px;border-radius:var(--q-r-sm);background:var(--q-surface-2);color:var(--q-text-2);font-family:var(--q-font-mono);">${esc(n.url)}${n.ok ? ` · ${n.ms}ms` : ' · 不可达'}</span>`,
                      )
                      .join('')}</div>`
                  : '';
                return `
                  <tr class="q-row">
                    <td>
                      <div style="font-weight:600;color:var(--q-text-1);">${esc(s.title)}</div>
                      <div class="q-subtle" style="font-family:var(--q-font-mono);font-size:12px;">${esc(s.id)} · ${esc(s.category || '')}</div>
                    </td>
                    <td>
                      <span class="q-status" data-tone="${tone}">
                        <i class="q-status__dot"></i>
                        <span>${esc(stLabel)}</span>
                      </span>
                    </td>
                    <td>
                      <div class="q-subtle" style="line-height:1.5;">${esc(s.description || '')}</div>
                      ${nodeBadges}
                    </td>
                    <td>
                      <div style="display:flex;gap:6px;flex-wrap:wrap;">
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-url="${esc(s.rest_base_url)}" data-copy-label="${esc(s.title)} HTTP 接口前缀">复制 HTTP 地址</button>
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-copy-url="${esc(s.mcp_url)}" data-copy-label="${esc(s.title)} 独立连接地址">复制智能体连接地址</button>
                      </div>
                    </td>
                    <td style="text-align:right;">
                      ${
                        s.mode === 'upstream_pool'
                          ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" data-cfg-svc="${esc(s.id)}">配置节点池</button>`
                          : `<span class="q-subtle" style="font-size:12px;">内置托管</span>`
                      }
                      ${
                        !s.builtin
                          ? `<button type="button" class="q-btn q-btn--ghost q-btn--sm" style="color:var(--q-danger);" data-del-svc="${esc(s.id)}" data-del-title="${esc(s.title)}">移除</button>`
                          : ''
                      }
                    </td>
                  </tr>
                `;
              })
              .join('')}
          </tbody>
        </table>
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
    const curScopes = new Set(existingKey?.scopes || ['doc', 'idp', 'automation']);
    const scopeChoices = availableScopes.length
      ? availableScopes
      : ['doc', 'idp', 'automation', 'llm', 'vision', 'speech'];

    openModal({
      title: isEdit ? `调整密钥服务权限 · ${existingKey.name}` : '签发开放服务分权接入密钥',
      size: 'm',
      html: `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <label style="display:flex;flex-direction:column;gap:6px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">调用方或场景名称</span>
            <input class="q-input" id="ak-name-input" placeholder="例如：票据核查服务 / 张三本地桌面智能体" value="${esc(existingKey?.name || '')}" />
          </label>
          <div style="display:flex;flex-direction:column;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">允许调用的公共服务范围（最小权限控制）</span>
            <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;padding:12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">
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
        el.querySelector('#ak-submit-btn').onclick = async () => {
          const name = (el.querySelector('#ak-name-input')?.value || '').trim();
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
          if (isEdit) {
            const r = await api(`/admin/automation-keys/${encodeURIComponent(existingKey.id)}`, {
              method: 'PUT',
              body: { name, scopes: picked },
            });
            if (!r.ok) {
              toast(r.error || '更新密钥权限失败', 'danger');
              return;
            }
            closeModal();
            toast(`已更新密钥「${name}」的服务权限`);
            await loadKeys();
            return;
          }
          const r = await api('/admin/automation-keys', {
            method: 'POST',
            body: { name, scopes: picked },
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
    const endpoint =
      res.data?.endpoint || `${location.origin}${BASE}/api/automation/trigger`;

    if (items.length === 0) {
      keysWrap.innerHTML = `
        <div style="padding:18px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div class="q-subtle">当前尚未签发外部接入密钥。点击右上角「+ 签发分权接入密钥」即可为外部业务系统或本地智能体创建受控凭据。</div>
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
                <th>已授权服务范围</th>
                <th style="width:120px;">累计调用</th>
                <th style="width:164px;">最近使用</th>
                <th style="width:138px;text-align:right;">操作</th>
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
                  const callStat = k.call_count
                    ? `${k.call_count} 次${k.last_service ? ` (${k.last_service})` : ''}`
                    : '0 次';
                  return `
                    <tr class="q-row">
                      <td style="font-weight:600;color:var(--q-text-1);">${esc(k.name)}</td>
                      <td><code style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(k.prefix)}</code></td>
                      <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${scBadges}</div></td>
                      <td class="q-subtle">${esc(callStat)}</td>
                      <td class="q-subtle">${k.last_used_at ? esc(fmtDateTime(k.last_used_at)) : '尚未使用'}</td>
                      <td style="text-align:right;">
                        <button type="button" class="q-btn q-btn--ghost q-btn--sm" data-edit-key="${esc(k.id)}">权限</button>
                        <button type="button" class="q-btn q-btn--ghost q-btn--sm" style="color:var(--q-danger);" data-revoke-key="${esc(k.id)}" data-revoke-name="${esc(k.name)}">吊销</button>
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

    const curlDocConvert = `# 1) 外部系统或脚本调用公共文档转换（.doc/.xls/.ppt -> PDF/Office/PNG）：
curl -X POST "${openBase}/doc/convert" \\
  -H "Authorization: Bearer ak-<替换为已授权 doc 的密钥>" \\
  -F "file=@./历史台账.doc" -F "target_format=pdf" -o 历史台账.pdf

# 2) 工作台容器内技能脚本免密钥直连：
dsh-open convert ./历史台账.doc --to pdf -o ./历史台账.pdf`;

    const mcpClientSnippet = `{
  "mcpServers": {
    "dsh-doc": {
      "type": "streamable-http",
      "url": "${openBase}/doc/mcp",
      "headers": {
        "Authorization": "Bearer ak-<替换为已授权 doc 的密钥>"
      }
    }
  }
}`;

    const curlAutoTrigger = `curl -X POST "${endpoint}" \\
  -H "Authorization: Bearer ak-<替换为已授权 automation 的密钥>" \\
  -H "Content-Type: application/json" \\
  -d '{"username":"chengxiao","preset_id":"table-reconciler","prompt":"汇总今日巡检台账差异并生成报告","wait":true,"timeout_sec":180}'`;

    curlWrap.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;">
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">示例 1：外部脚本与容器内调用文档转换</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-curl-doc">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlDocConvert)}</code>
        </div>
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">示例 2：本地桌面智能体挂载单域服务配置</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-mcp-cfg">复制配置</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(mcpClientSnippet)}</code>
        </div>
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">示例 3：唤醒个人工作台投递或续跑任务</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-curl-auto">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlAutoTrigger)}</code>
        </div>
      </div>
    `;

    curlWrap.querySelector('#btn-copy-curl-doc')?.addEventListener('click', () => {
      void copyText(curlDocConvert, '文档服务调用示例已复制');
    });
    curlWrap.querySelector('#btn-copy-mcp-cfg')?.addEventListener('click', () => {
      void copyText(mcpClientSnippet, '智能体连接配置已复制');
    });
    curlWrap.querySelector('#btn-copy-curl-auto')?.addEventListener('click', () => {
      void copyText(curlAutoTrigger, '自动唤醒调用示例已复制');
    });
  };

  const loadAll = async () => {
    await loadServices();
    await loadKeys();
  };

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
