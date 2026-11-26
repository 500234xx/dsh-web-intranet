import { detectHostTheme, ensureQinghengStyles, platformFetch } from '@dsh-web/ui';
import { PBASE, extBadgeText } from '../libraryStyles.js';

export function installGlobalPickerModal() {
  if (typeof window === 'undefined' || window.__dshLibraryPickModal) return;

  window.__dshLibraryPickModal = (onPicked) => {
    ensureQinghengStyles();
    const prev = document.getElementById('q-lib-global-picker');
    if (prev) prev.remove();

    const root = document.createElement('div');
    root.id = 'q-lib-global-picker';
    root.className = 'q-portal-root';
    root.setAttribute('data-theme', detectHostTheme());

    const scrim = document.createElement('div');
    scrim.className = 'q-scrim';

    const wrap = document.createElement('div');
    wrap.className = 'q-modal-wrap';

    const modal = document.createElement('div');
    modal.className = 'q-modal q-modal--m';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('data-testid', 'library-picker-modal');

    const close = () => {
      document.removeEventListener('keydown', onKey);
      root.remove();
    };
    const onKey = (ev) => {
      if (ev.key === 'Escape') close();
    };
    document.addEventListener('keydown', onKey);
    scrim.onclick = close;
    wrap.onclick = (e) => {
      if (e.target === wrap) close();
    };

    const head = document.createElement('div');
    head.className = 'q-modal__head';
    const title = document.createElement('h3');
    title.className = 'q-modal__title';
    title.textContent = '选择资料库文档或母版';
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'q-icon-btn q-icon-btn--sm';
    closeBtn.setAttribute('aria-label', '关闭');
    closeBtn.textContent = '×';
    closeBtn.onclick = close;
    head.appendChild(title);
    head.appendChild(closeBtn);

    const body = document.createElement('div');
    body.className = 'q-modal__body';
    body.style.cssText = 'display:flex;flex-direction:column;gap:12px;';

    const searchInput = document.createElement('input');
    searchInput.type = 'search';
    searchInput.className = 'q-input';
    searchInput.placeholder = '搜索文档标题或母版名称…';

    const listEl = document.createElement('div');
    listEl.style.cssText = 'max-height:340px;overflow-y:auto;display:flex;flex-direction:column;';

    const renderDocs = (docs) => {
      listEl.replaceChildren();
      const files = (docs || []).filter((d) => !d.is_folder);
      if (!files.length) {
        const empty = document.createElement('div');
        empty.className = 'q-subtle';
        empty.style.cssText = 'padding:28px 12px;text-align:center;';
        empty.textContent = '未找到匹配的文档';
        listEl.appendChild(empty);
        return;
      }
      for (const d of files) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.style.cssText =
          'display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%;padding:10px 8px;border:0;border-bottom:1px solid var(--q-line);background:transparent;cursor:pointer;text-align:left;font-family:var(--q-font-sans);color:var(--q-text-1);';

        const left = document.createElement('span');
        left.style.cssText = 'display:inline-flex;align-items:center;gap:8px;min-width:0;flex:1;';

        const ext = document.createElement('span');
        ext.className = 'q-ext-badge';
        ext.textContent = extBadgeText(d);

        const nm = document.createElement('span');
        nm.style.cssText = 'font-size:13.5px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
        nm.textContent = d.title;

        left.appendChild(ext);
        left.appendChild(nm);

        const sp = document.createElement('span');
        sp.className = 'q-subtle';
        sp.style.flexShrink = '0';
        sp.textContent = d.space_name || '';

        btn.appendChild(left);
        btn.appendChild(sp);
        btn.onclick = () => {
          close();
          if (onPicked) onPicked({ id: d.id, title: d.title, ext: d.ext || '' });
        };
        listEl.appendChild(btn);
      }
    };

    let timer = null;
    const queryDocs = async (q) => {
      try {
        const data = await platformFetch(
          PBASE,
          `/api/library/docs?view=recent&q=${encodeURIComponent(q || '')}`,
        );
        renderDocs(data.docs || []);
      } catch {
        renderDocs([]);
      }
    };

    searchInput.oninput = () => {
      clearTimeout(timer);
      timer = setTimeout(() => void queryDocs(searchInput.value.trim()), 200);
    };

    body.appendChild(searchInput);
    body.appendChild(listEl);
    modal.appendChild(head);
    modal.appendChild(body);
    wrap.appendChild(modal);
    root.appendChild(scrim);
    root.appendChild(wrap);
    document.body.appendChild(root);

    setTimeout(() => searchInput.focus(), 30);
    void queryDocs('');
  };
}
