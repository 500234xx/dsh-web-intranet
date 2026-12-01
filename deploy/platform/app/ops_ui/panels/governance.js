import { renderAudit } from './audit.js';
import { renderExternal } from './external.js';
import { renderModels } from './models.js';
import { renderSecurity } from './security.js';

let activeSubTab = 'models'; // 'models' | 'security' | 'external' | 'audit'

export async function renderGovernance(view, toolsEl, opts = {}) {
  if (opts.tab && ['models', 'security', 'external', 'audit'].includes(opts.tab)) {
    activeSubTab = opts.tab;
  }

  view.innerHTML = `
    <div class="q-tabs" role="tablist" id="gov-main-tabs">
      <button type="button" class="q-tab" role="tab" aria-selected="${activeSubTab === 'models'}" data-gtab="models">
        <span>大模型网关</span>
      </button>
      <button type="button" class="q-tab" role="tab" aria-selected="${activeSubTab === 'security'}" data-gtab="security">
        <span>联网访问控制</span>
      </button>
      <button type="button" class="q-tab" role="tab" aria-selected="${activeSubTab === 'external'}" data-gtab="external">
        <span>外部服务与数据迁移</span>
      </button>
      <button type="button" class="q-tab" role="tab" aria-selected="${activeSubTab === 'audit'}" data-gtab="audit">
        <span>安全审计回放</span>
      </button>
    </div>
    <div id="gov-subview" style="display:flex;flex-direction:column;gap:20px;"></div>
  `;

  const subView = view.querySelector('#gov-subview');

  const mountActive = async () => {
    view.querySelectorAll('[data-gtab]').forEach((b) => {
      b.setAttribute('aria-selected', b.getAttribute('data-gtab') === activeSubTab ? 'true' : 'false');
    });
    if (!subView) return;
    const subPanel = document.createElement('div');
    subPanel.style.display = 'contents';
    const subTools = document.createElement('div');
    subTools.style.display = 'contents';
    subView.replaceChildren(subPanel);
    if (toolsEl) toolsEl.replaceChildren(subTools);
    if (activeSubTab === 'models') {
      await renderModels(subPanel, subTools);
    } else if (activeSubTab === 'security') {
      await renderSecurity(subPanel, subTools);
    } else if (activeSubTab === 'external') {
      await renderExternal(subPanel, subTools);
    } else {
      await renderAudit(subPanel, subTools);
    }
  };

  view.querySelectorAll('[data-gtab]').forEach((b) => {
    b.onclick = () => {
      activeSubTab = b.getAttribute('data-gtab') || 'models';
      void mountActive();
    };
  });

  await mountActive();
}
