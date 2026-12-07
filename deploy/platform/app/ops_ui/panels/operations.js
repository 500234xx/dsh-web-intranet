import { buildPanelSkeletonHtml, esc, helpTip, syncSubTabHash } from '../core.js';
import { renderCatalog } from './catalog.js';
import { renderExternal } from './external.js';
import { renderModels } from './models.js';

let activeSection = 'catalog'; // 'catalog' | 'services' | 'models'

export async function renderOperations(view, toolsEl, opts = {}) {
  if (opts.section && ['catalog', 'services', 'models'].includes(opts.section)) {
    activeSection = opts.section;
  }

  const opGuides = {
    catalog: '管理业务应用、数字员工（含通用助手）、技能与工作台插件，维护展陈媒体并审批工坊上架申请。',
    services: '统一接入外部接口与算力服务（支持导入 OpenAPI/cURL/Postman 与在线调试），绑定平台能力槽并签发接入密钥。',
    models: '按「候选算力节点池 → 动态逻辑模型档位 → 前置意图路由」三层全动态编排大模型网关。',
  };

  view.innerHTML = `
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
      <div class="q-seg" role="group" aria-label="运营管控分栏" id="ops-operations-seg">
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'catalog'}" data-op-sec="catalog">
          能力目录
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'services'}" data-op-sec="services">
          外部服务与密钥
        </button>
        <button type="button" class="q-seg__item" aria-pressed="${activeSection === 'models'}" data-op-sec="models">
          模型与路由
        </button>
      </div>
      <span id="ops-operations-guide">${helpTip(opGuides[activeSection] || '')}</span>
    </div>
    <div id="ops-operations-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#ops-operations-subview');
  const guideEl = view.querySelector('#ops-operations-guide');

  const mountActive = async (forwardOpts = {}) => {
    view.querySelectorAll('[data-op-sec]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-op-sec') === activeSection ? 'true' : 'false');
    });
    if (guideEl) guideEl.innerHTML = helpTip(opGuides[activeSection] || '');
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
