import { buildPanelSkeletonHtml } from '../core.js';
import { renderCatalog } from './catalog.js';
import { renderExternal } from './external.js';
import { renderModels } from './models.js';

let activeSection = 'catalog'; // 'catalog' | 'services' | 'models'

export async function renderOperations(view, toolsEl, opts = {}) {
  if (opts.section && ['catalog', 'services', 'models'].includes(opts.section)) {
    activeSection = opts.section;
  }

  view.innerHTML = `
    <div class="q-seg" role="group" aria-label="运营管控分栏" id="ops-operations-seg" style="align-self:flex-start;">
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
    <div id="ops-operations-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#ops-operations-subview');

  const mountActive = async (forwardOpts = {}) => {
    view.querySelectorAll('[data-op-sec]').forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-op-sec') === activeSection ? 'true' : 'false');
    });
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

  view.querySelectorAll('[data-op-sec]').forEach((b) => {
    b.onclick = () => {
      activeSection = b.getAttribute('data-op-sec') || 'catalog';
      void mountActive({});
    };
  });

  await mountActive(opts);
}
