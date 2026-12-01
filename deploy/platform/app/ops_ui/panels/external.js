import {
  BASE,
  api,
  closeModal,
  confirmModal,
  esc,
  fmtDateTime,
  openModal,
  toast,
} from '../core.js';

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
  openModal({
    title: '外部自动化接入密钥已签发',
    size: 'm',
    dismissible: false,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-muted" style="line-height:1.6;">
          调用方 <b>${esc(item.name)}</b> 的接入密钥已完成签发。为保障安全，服务端仅保存单向哈希，<b>明文密钥仅在本次显示一次</b>，请立即复制妥善保管：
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
        void copyText(rawKey, '自动化接入密钥已复制至剪贴板');
      };
      el.querySelector('#btn-ack-auto-key').onclick = closeModal;
    },
  });
}

export async function renderExternal(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `
      <button type="button" class="q-btn q-btn--secondary q-btn--md" id="ext-refresh-btn">刷新</button>
      <button type="button" class="q-btn q-btn--primary q-btn--md" id="ext-issue-key-btn">+ 签发接入密钥</button>
    `;
  }

  view.innerHTML = `
    <section class="q-card" style="padding:20px 22px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;">
        <div style="display:flex;flex-direction:column;gap:4px;">
          <h3 style="margin:0;font-size:16px;font-weight:600;color:var(--q-text-1);">外部自动化唤醒与会话续跑（API 接入）</h3>
          <div class="q-subtle" style="line-height:1.6;">
            供外部定时调度器、工单系统或业务后端按员工账号自动唤醒个人容器并投递任务，支持首次返回 <code>session_id</code> 并在后续请求传入该标识续跑同一多轮对话。吊销单个接入密钥不影响平台内部服务通信。
          </div>
        </div>
      </div>
      <div id="ext-keys-wrap">
        <div class="q-subtle">正在加载接入密钥列表…</div>
      </div>
      <div id="ext-curl-wrap"></div>
    </section>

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
      <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:6px;">
        <div style="font-size:13px;font-weight:600;color:var(--q-text-1);">命令行整栈恢复与含持久卷全量迁移参考</div>
        <code style="font-family:var(--q-font-mono);font-size:12.5px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;"># 1. 导入本页下载的逻辑备份包（自动跳过未知废弃列、按主键幂等合并）：
cd deploy && ./dshctl.sh import --skip-volumes ./dsh-platform-backup-YYYYMMDD-HHMMSS.tar.gz

# 2. 宿主机含用户工作空间与软件源持久卷的全量导出 / 恢复：
cd deploy && ./dshctl.sh export ./backups/full-mig.tar.gz
cd deploy && ./dshctl.sh import ./backups/full-mig.tar.gz</code>
      </div>
    </section>
  `;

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
    const endpoint =
      res.data?.endpoint || `${location.origin}${BASE}/api/automation/trigger`;

    if (items.length === 0) {
      keysWrap.innerHTML = `
        <div style="padding:18px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div class="q-subtle">当前尚未签发外部自动化独立接入密钥。点击右上角「+ 签发接入密钥」即可为外部业务系统创建可独立吊销的调用凭据。</div>
        </div>
      `;
    } else {
      keysWrap.innerHTML = `
        <div class="q-table-wrap">
          <table class="q-table q-table--compact" data-testid="ops-automation-keys-table">
            <thead>
              <tr>
                <th>调用方名称</th>
                <th style="width:160px;">密钥前缀</th>
                <th style="width:120px;">创建人</th>
                <th style="width:168px;">签发时间</th>
                <th style="width:168px;">最近调用</th>
                <th style="width:96px;text-align:right;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${items
                .map(
                  (k) => `
                <tr class="q-row">
                  <td style="font-weight:600;color:var(--q-text-1);">${esc(k.name)}</td>
                  <td><code style="font-family:var(--q-font-mono);font-size:12.5px;">${esc(k.prefix)}</code></td>
                  <td class="q-subtle">${esc(k.created_by || '—')}</td>
                  <td class="q-subtle">${esc(fmtDateTime(k.created_at))}</td>
                  <td class="q-subtle">${k.last_used_at ? esc(fmtDateTime(k.last_used_at)) : '尚未使用'}</td>
                  <td style="text-align:right;">
                    <button type="button" class="q-btn q-btn--ghost q-btn--sm" style="color:var(--q-danger);" data-revoke-key="${esc(k.id)}" data-revoke-name="${esc(k.name)}">吊销</button>
                  </td>
                </tr>
              `,
                )
                .join('')}
            </tbody>
          </table>
        </div>
      `;

      keysWrap.querySelectorAll('[data-revoke-key]').forEach((btn) => {
        btn.onclick = async () => {
          const kid = btn.getAttribute('data-revoke-key') || '';
          const kname = btn.getAttribute('data-revoke-name') || '';
          const ok = await confirmModal({
            title: '吊销外部自动化接入密钥',
            body: `确认立即吊销「${kname}」的接入密钥吗？吊销后使用该密钥的外部定时任务将立即停止通过鉴权。`,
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

    const curlNewTask = `curl -X POST "${endpoint}" \\
  -H "Authorization: Bearer ak-<替换为签发的接入密钥>" \\
  -H "Content-Type: application/json" \\
  -d '{"username":"chengxiao","preset_id":"table-reconciler","prompt":"汇总今日巡检台账差异并生成报告","wait":true,"timeout_sec":180}'`;

    const curlResumeTask = `curl -X POST "${endpoint}" \\
  -H "Authorization: Bearer ak-<替换为签发的接入密钥>" \\
  -H "Content-Type: application/json" \\
  -d '{"username":"chengxiao","session_id":"<替换为上次返回的 session_id>","prompt":"继续按部门补充异常明细表","wait":true,"timeout_sec":180}'`;

    curlWrap.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;">
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">调用示例 1：唤醒实例并投递新任务（返回 session_id）</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-curl-new">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlNewTask)}</code>
        </div>
        <div style="padding:12px 14px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">调用示例 2：传入 session_id 恢复上下文继续执行</span>
            <button type="button" class="q-btn q-btn--ghost q-btn--sm" id="btn-copy-curl-resume">复制命令</button>
          </div>
          <code style="font-family:var(--q-font-mono);font-size:12px;color:var(--q-text-2);white-space:pre-wrap;word-break:break-all;">${esc(curlResumeTask)}</code>
        </div>
      </div>
    `;

    curlWrap.querySelector('#btn-copy-curl-new')?.addEventListener('click', () => {
      void copyText(curlNewTask, '新任务调用示例已复制');
    });
    curlWrap.querySelector('#btn-copy-curl-resume')?.addEventListener('click', () => {
      void copyText(curlResumeTask, '会话续跑调用示例已复制');
    });
  };

  const openIssueModal = async () => {
    const keyName = await confirmModal({
      title: '签发外部自动化接入密钥',
      body: '请填写外部调用系统或自动化任务的用途名称，便于审计追踪与按需独立吊销：',
      inputLabel: '调用方名称',
      inputPlaceholder: '例如：运检日报凌晨自动汇总服务',
      confirmText: '立即签发',
    });
    if (!keyName) return;
    const res = await api('/admin/automation-keys', {
      method: 'POST',
      body: { name: keyName },
    });
    if (!res.ok || !res.data?.api_key) {
      toast(res.error || '签发密钥失败', 'danger');
      return;
    }
    await loadKeys();
    openIssuedAutomationKeyModal(res.data.item, res.data.api_key);
  };

  toolsEl?.querySelector('#ext-refresh-btn')?.addEventListener('click', () => {
    void loadKeys();
  });
  toolsEl?.querySelector('#ext-issue-key-btn')?.addEventListener('click', () => {
    void openIssueModal();
  });

  const exportBtn = view.querySelector('#ext-export-backup-btn');
  if (exportBtn) {
    exportBtn.onclick = async () => {
      exportBtn.disabled = true;
      const origText = exportBtn.textContent;
      exportBtn.textContent = '正在打包导出…';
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
        exportBtn.disabled = false;
        exportBtn.textContent = origText;
      }
    };
  }

  await loadKeys();
}
