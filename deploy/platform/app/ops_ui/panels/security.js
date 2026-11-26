import { api, confirmModal, esc, fmtTime, toast } from '../core.js';

let subTab = 'egress'; // 'egress' | 'workshop'

export async function renderSecurity(view, toolsEl) {
  if (toolsEl) {
    toolsEl.innerHTML = `<button type="button" class="q-btn q-btn--secondary q-btn--sm" id="btn-sec-refresh">刷新</button>`;
    toolsEl.querySelector('#btn-sec-refresh').onclick = () => renderSecurity(view, toolsEl);
  }

  const [wlRes, wsRes] = await Promise.all([
    api('/admin/egress-whitelist'),
    api('/admin/workshop-items'),
  ]);
  const rules = (wlRes.data && wlRes.data.rules) || [];
  const wsItems = (wsRes.data && wsRes.data.items) || [];

  const paint = () => {
    view.innerHTML = `
      <div class="q-tabs" role="tablist">
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'egress'}" data-stab="egress">
          <span>容器出站白名单</span>
          <span class="q-count">${rules.length}</span>
        </button>
        <button type="button" class="q-tab" role="tab" aria-selected="${subTab === 'workshop'}" data-stab="workshop">
          <span>个人工坊合规巡检</span>
          <span class="q-count">${wsItems.length}</span>
        </button>
      </div>

      ${
        subTab === 'egress'
          ? `
        <div class="q-notice">
          <div>
            <div class="q-notice__title">出站默认拒绝策略（Default Deny）</div>
            <div class="q-notice__body">仅放行具体 IPv4、CIDR 网段或精确域名（不支持通配符域名）。变更后网页操作与工坊远程连接器自动同步，运行中容器在下次重启后加载最新防火墙链。</div>
          </div>
        </div>

        <form id="egress-add-form" class="ops-card ops-card--subtle">
          <div class="ops-form-grid">
            <div class="q-field">
              <label class="q-field__label">放行目标（IP / CIDR / 精确域名）</label>
              <input class="q-input" name="target" placeholder="例如 10.88.99.0/24 或 oa.internal.local" required />
            </div>
            <div class="q-field" style="max-width:160px;">
              <label class="q-field__label">端口（可选）</label>
              <input class="q-input" type="number" min="1" max="65535" name="port" placeholder="如 8080" />
            </div>
            <div class="q-field">
              <label class="q-field__label">业务系统用途说明</label>
              <input class="q-input" name="description" placeholder="例如 设备台账查询服务" required />
            </div>
            <div>
              <button type="submit" class="q-btn q-btn--primary q-btn--md">添加放行规则</button>
            </div>
          </div>
        </form>

        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>放行目标</th>
                <th style="width:90px;">协议</th>
                <th>用途说明</th>
                <th style="width:110px;">状态</th>
                <th style="width:180px;">创建人 / 时间</th>
                <th class="q-col-actions" style="width:140px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                rules.length
                  ? rules
                      .map(
                        (r) => `
                  <tr class="q-row">
                    <td><code>${esc(r.target)}</code></td>
                    <td class="q-subtle">${esc(String(r.protocol || 'tcp').toUpperCase())}</td>
                    <td class="q-muted">${esc(r.description || '—')}</td>
                    <td>
                      <span class="q-status" data-tone="${r.enabled ? 'ok' : 'idle'}">
                        <i class="q-status__dot"></i>
                        <span>${r.enabled ? '生效中' : '已停用'}</span>
                      </span>
                    </td>
                    <td class="q-subtle q-nowrap">${esc(r.created_by || 'admin')} · ${esc(fmtTime(r.created_at))}</td>
                    <td class="q-col-actions">
                      <div style="display:inline-flex;gap:6px;">
                        <button type="button" class="q-btn q-btn--secondary q-btn--sm" data-toggle-wl="${r.id}" data-next="${r.enabled ? '0' : '1'}">
                          ${r.enabled ? '停用' : '启用'}
                        </button>
                        <button type="button" class="q-btn q-btn--danger q-btn--sm" data-del-wl="${r.id}" data-target="${esc(r.target)}">移除</button>
                      </div>
                    </td>
                  </tr>
                `,
                      )
                      .join('')
                  : `<tr><td colspan="6" class="q-subtle" style="padding:28px;text-align:center;">暂未登记额外出站白名单规则</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `
          : `
        <div class="q-table-wrap">
          <table class="q-table">
            <thead>
              <tr>
                <th>能力名称</th>
                <th style="width:100px;">分类</th>
                <th>创建人 / 部门</th>
                <th>简介或连接地址</th>
                <th style="width:120px;">状态</th>
                <th style="width:136px;">更新时间</th>
                <th class="q-col-actions" style="width:120px;">操作</th>
              </tr>
            </thead>
            <tbody>
              ${
                wsItems.length
                  ? wsItems
                      .map((w) => {
                        const banned = w.status === 'banned';
                        const catText =
                          w.category === 'preset' ? '数字员工' : w.category === 'skill' ? '技能' : '连接器';
                        const summary =
                          w.category === 'mcp' && w.spec && w.spec.url
                            ? w.spec.url
                            : w.description || w.slug;
                        return `
                    <tr class="q-row">
                      <td style="font-weight:500;">${esc(w.title)}</td>
                      <td><span class="q-tag">${esc(catText)}</span></td>
                      <td class="q-nowrap" title="${esc(w.username)}">
                        <span>${esc(w.real_name || w.username)}</span>
                        ${w.dept_path ? `<div class="q-subtle">${esc(w.dept_path)}</div>` : ''}
                      </td>
                      <td class="q-muted">${esc(summary)}</td>
                      <td>
                        <span class="q-status" data-tone="${banned ? 'danger' : 'ok'}">
                          <i class="q-status__dot"></i>
                          <span>${banned ? '已封禁' : '正常'}</span>
                        </span>
                      </td>
                      <td class="q-subtle q-nowrap">${esc(fmtTime(w.updated_at))}</td>
                      <td class="q-col-actions">
                        ${
                          banned
                            ? `<button type="button" class="q-btn q-btn--secondary q-btn--sm" data-unban-ws="${w.id}">解封</button>`
                            : `<button type="button" class="q-btn q-btn--danger q-btn--sm" data-ban-ws="${w.id}">封禁</button>`
                        }
                      </td>
                    </tr>
                  `;
                      })
                      .join('')
                  : `<tr><td colspan="7" class="q-subtle" style="padding:28px;text-align:center;">暂无个人工坊自建条目</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `
      }
    `;

    view.querySelectorAll('[data-stab]').forEach((b) => {
      b.onclick = () => {
        subTab = b.dataset.stab;
        paint();
      };
    });

    view.querySelector('#egress-add-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      const portRaw = String(fd.get('port') || '').trim();
      const r = await api('/admin/egress-whitelist', {
        method: 'POST',
        body: {
          target: String(fd.get('target') || '').trim(),
          port: portRaw ? Number(portRaw) : null,
          description: String(fd.get('description') || '').trim(),
        },
      });
      if (r.ok) {
        toast(`已添加白名单规则：${r.data.rule.target}`);
        void renderSecurity(view, toolsEl);
      } else {
        toast(r.error || '添加白名单失败', 'danger');
      }
    });

    view.querySelectorAll('[data-toggle-wl]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-toggle-wl');
        const enabled = btn.getAttribute('data-next') === '1';
        const r = await api(`/admin/egress-whitelist/${id}`, {
          method: 'PATCH',
          body: { enabled },
        });
        if (r.ok) {
          toast(enabled ? '规则已启用' : '规则已停用');
          void renderSecurity(view, toolsEl);
        } else {
          toast(r.error || '更新失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-del-wl]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-del-wl');
        const target = btn.getAttribute('data-target');
        const ok = await confirmModal({
          title: `移除出站白名单「${target}」？`,
          body: '移除后，容器与网页自动操作将不再允许连接该地址。',
          confirmText: '确认移除',
          tone: 'danger',
        });
        if (!ok) return;
        const r = await api(`/admin/egress-whitelist/${id}`, { method: 'DELETE' });
        if (r.ok) {
          toast(`已移除规则 ${target}`);
          void renderSecurity(view, toolsEl);
        } else {
          toast(r.error || '移除失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-ban-ws]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-ban-ws');
        const reason = await confirmModal({
          title: '封禁该个人工坊能力',
          body: '封禁后该条目将从用户实例卸载，若已上架也会同步撤下。',
          confirmText: '确认封禁',
          tone: 'danger',
          inputLabel: '合规封禁原因',
          inputPlaceholder: '请输入封禁说明…',
        });
        if (!reason) return;
        const r = await api(`/admin/workshop-items/${id}/ban`, {
          method: 'POST',
          body: { reason },
        });
        if (r.ok) {
          toast('已执行合规封禁');
          void renderSecurity(view, toolsEl);
        } else {
          toast(r.error || '封禁失败', 'danger');
        }
      };
    });

    view.querySelectorAll('[data-unban-ws]').forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.getAttribute('data-unban-ws');
        const r = await api(`/admin/workshop-items/${id}/unban`, {
          method: 'POST',
          body: {},
        });
        if (r.ok) {
          toast('已解除封禁');
          void renderSecurity(view, toolsEl);
        } else {
          toast(r.error || '解封失败', 'danger');
        }
      };
    });
  };

  paint();
}
