import { buildPanelSkeletonHtml, syncSubTabHash } from '../core.js';
import { renderCatalog } from './catalog.js';
import { renderExternal } from './external.js';
import { renderModels } from './models.js';

let activeSection = 'catalog'; // 'catalog' | 'services' | 'models'

export async function renderOperations(view, toolsEl, opts = {}) {
  if (opts.section && ['catalog', 'services', 'models'].includes(opts.section)) {
    activeSection = opts.section;
  }

  const opGuides = {
    catalog: '统一上架业务应用、数字员工、技能与工作台插件，维护演示视频与操作手册，并审批员工个人工坊共享申请。',
    services: '集中管理外部多模态/决策算力节点池与平台内置开放接口，并为第三方业务系统签发分权调用密钥。',
    models: '按「算力节点库 → 三大对话池分流 → 并发加速与决策升档」三步可视化配置全站大模型路由。',
  };

  view.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
      <div class="q-seg" role="group" aria-label="运营管控分栏" id="ops-operations-seg">
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'catalog'}" data-op-sec="catalog">
          能力目录与上架审批
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'services'}" data-op-sec="services">
          公共能力与接入密钥
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'models'}" data-op-sec="models">
          模型路由配置
        </button>
      </div>
      <span class="q-subtle" id="ops-operations-guide">${opGuides[activeSection] || ''}</span>
    </div>
    <div id="ops-operations-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#ops-operations-subview');
  const guideEl = view.querySelector('#ops-operations-guide');

  const mountActive = async (forwardOpts = {}) => {
    view.querySelectorAll('[data-op-sec]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-op-sec') === activeSection ? 'true' : 'false');
    });
    if (guideEl) guideEl.textContent = opGuides[activeSection] || '';
    if (!subView) return;
    const subPanel = document.createElement('div');
    subPanel.style.display = 'contents';
    subPanel.innerHTML = buildPanelSkeletonHtml();
    const subTools = document.createElement('div');
    subTools.style.display = 'contents';
    subView.replaceChildren(subPanel);
    if (toolsEl) toolsEl.replaceChildren(subTools);

    if (activeSection === 'catalog') {
      await renderCatalog(subPanel, subTools, { ...forwardOpts, excludeMirrors: true });
    } else if (activeSection === 'services') {
      await renderExternal(subPanel, subTools, { hideBackupSection: true });
    } else {
      await renderModels(subPanel, subTools);
    }
  };

  const syncOpHash = (push = false) => {
    const slug = activeSection === 'services' ? 'external' : activeSection;
    syncSubTabHash(`operations/${slug}`, { push });
  };
  syncOpHash(false);

  view.querySelectorAll('[data-op-sec]').forEach((b) => {
    b.onclick = () => {
      activeSection = b.getAttribute('data-op-sec') || 'catalog';
      syncOpHash(true);
      void mountActive({});
    };
  });

  await mountActive(opts);
}
