import { buildPanelSkeletonHtml, syncSubTabHash } from '../core.js';
import { renderCatalog } from './catalog.js';
import { triggerPlatformBackupExport } from './external.js';
import { renderUsers } from './users.js';

let activeSection = 'users'; // 'users' | 'mirrors'

export async function renderFoundation(view, toolsEl, opts = {}) {
  if (opts.section && ['users', 'mirrors'].includes(opts.section)) {
    activeSection = opts.section;
  }

  const fndGuides = {
    users: '按人员直接管理平台登录准入与可用业务应用/插件授权，支持 Excel 模板先预检校验再一键批量赋权。',
    mirrors: '维护内网离线 Python / Node / 驱动软件源清单，并一键导出含完整性校验的全量逻辑备份归档包。',
  };

  view.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
      <div class="q-seg" role="group" aria-label="基础管控分栏" id="ops-foundation-seg">
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'users'}" data-fnd-sec="users">
          用户与权限及实例配额
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'mirrors'}" data-fnd-sec="mirrors">
          离线软件源与数据备份
        </button>
      </div>
      <span class="q-subtle" id="ops-foundation-guide">${fndGuides[activeSection] || ''}</span>
    </div>
    <div id="ops-foundation-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#ops-foundation-subview');
  const guideEl = view.querySelector('#ops-foundation-guide');

  const mountActive = async (forwardOpts = {}) => {
    view.querySelectorAll('[data-fnd-sec]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-fnd-sec') === activeSection ? 'true' : 'false');
    });
    if (guideEl) guideEl.textContent = fndGuides[activeSection] || '';
    if (!subView) return;
    const subPanel = document.createElement('div');
    subPanel.style.display = 'contents';
    const subTools = document.createElement('div');
    subTools.style.display = 'contents';
    if (activeSection === 'users') {
      subPanel.innerHTML = buildPanelSkeletonHtml();
    }
    subView.replaceChildren(subPanel);
    if (toolsEl) toolsEl.replaceChildren(subTools);

    if (activeSection === 'users') {
      await renderUsers(subPanel, subTools, forwardOpts);
    } else {
      const mirrorWrap = document.createElement('div');
      mirrorWrap.style.display = 'flex';
      mirrorWrap.style.flexDirection = 'column';
      mirrorWrap.style.gap = '20px';

      const catSlot = document.createElement('div');
      catSlot.style.display = 'contents';
      catSlot.innerHTML = buildPanelSkeletonHtml();
      const backupCard = document.createElement('section');
      backupCard.className = 'ops-card';
      backupCard.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;">
          <div style="display:flex;flex-direction:column;gap:4px;">
            <span class="q-section-title">平台逻辑数据一键备份与跨版本无损恢复</span>
            <div class="q-subtle" style="line-height:1.6;">
              导出包含平台全部 26 张核心逻辑表（用户与权限、能力目录、开放服务分类、接入密钥、反馈工单、日活跃统计与审计流水，在线导出默认跳过展陈媒体大文件卷）及 SHA-256 完整性清单的 <code>.tar.gz</code> 归档包。
            </div>
          </div>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="fnd-export-backup-btn">导出逻辑备份包 (.tar.gz)</button>
        </div>
      `;
      mirrorWrap.appendChild(catSlot);
      mirrorWrap.appendChild(backupCard);
      subPanel.appendChild(mirrorWrap);

      const exportBtn = backupCard.querySelector('#fnd-export-backup-btn');
      if (exportBtn) {
        exportBtn.onclick = () => {
          void triggerPlatformBackupExport(exportBtn);
        };
      }
      await renderCatalog(catSlot, subTools, {
        ...forwardOpts,
        tab: 'mirrors',
        mirrorsOnly: true,
      });
    }
  };

  const initialSlug =
    activeSection === 'mirrors'
      ? 'mirrors'
      : opts.tab === 'quotas'
        ? 'quotas'
        : 'users';
  syncSubTabHash(`foundation/${initialSlug}`, { push: false });

  view.querySelectorAll('[data-fnd-sec]').forEach((b) => {
    b.onclick = () => {
      activeSection = b.getAttribute('data-fnd-sec') || 'users';
      syncSubTabHash(`foundation/${activeSection}`, { push: true });
      void mountActive(activeSection === 'users' ? { tab: 'list' } : {});
    };
  });

  await mountActive(opts);
}
