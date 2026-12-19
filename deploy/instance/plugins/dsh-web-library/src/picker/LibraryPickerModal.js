import { detectHostTheme, ensureQinghengStyles, platformFetch } from '@dsh-web/ui';
import { extBadgeText, libraryFetch } from '../libraryStyles.js';

export function installGlobalPickerModal() {
  if (typeof window === 'undefined') return;

  window.__dshLibraryPickModal = (onPicked) => {
    ensureQinghengStyles();
    const prev = document.getElementById('q-lib-global-picker');
    if (prev) {
      prev.__dshClose?.();
      if (prev.isConnected) prev.remove();
    }

    const root = document.createElement('div');
    root.id = 'q-lib-global-picker';
    root.className = 'q-portal-root';
    const syncRootTheme = () => {
      const nextTheme = detectHostTheme();
      if (root.getAttribute('data-theme') !== nextTheme) {
        root.setAttribute('data-theme', nextTheme);
      }
    };
    syncRootTheme();
    let themeObs = null;
    if (typeof MutationObserver !== 'undefined') {
      themeObs = new MutationObserver(syncRootTheme);
      themeObs.observe(document.documentElement, { attributes: true });
      if (document.body) themeObs.observe(document.body, { attributes: true });
    }
    const mq =
      typeof window !== 'undefined' && window.matchMedia
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null;
    if (mq?.addEventListener) mq.addEventListener('change', syncRootTheme);

    const scrim = document.createElement('div');
    scrim.className = 'q-scrim q-scrim--modal';

    const wrap = document.createElement('div');
    wrap.className = 'q-modal-wrap';

    const modal = document.createElement('div');
    modal.className = 'q-modal q-modal--m';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('data-testid', 'library-picker-modal');

    let timer = null;
    let isComposing = false;
    let querySeq = 0;

    const close = () => {
      querySeq += 1;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      document.removeEventListener('keydown', onKey, true);
      if (themeObs) themeObs.disconnect();
      if (mq?.removeEventListener) mq.removeEventListener('change', syncRootTheme);
      root.remove();
    };
    root.__dshClose = close;
    const onKey = (ev) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        close();
      }
    };
    document.addEventListener('keydown', onKey, true);
    scrim.onclick = close;
    wrap.onclick = (e) => {
      if (e.target === wrap) close();
    };

    const head = document.createElement('div');
    head.className = 'q-modal__head';
    const title = document.createElement('h3');
    title.className = 'q-modal__title';
    title.textContent = '选择个人资料库问答范围';
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'q-icon-btn q-icon-btn--sm';
    closeBtn.setAttribute('aria-label', '关闭');
    closeBtn.innerHTML =
      '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>';
    closeBtn.onclick = close;
    head.appendChild(title);
    head.appendChild(closeBtn);

    const body = document.createElement('div');
    body.className = 'q-modal__body';
    body.style.cssText = 'display:flex;flex-direction:column;gap:12px;';

    // 1. 一键选择「全量个人资料库」
    const allLibBtn = document.createElement('button');
    allLibBtn.type = 'button';
    allLibBtn.setAttribute('data-testid', 'library-pick-all-btn');
    allLibBtn.style.cssText =
      'display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;padding:12px 14px;border-radius:var(--q-r-md);border:1px solid var(--q-brand);background:var(--q-brand-subtle);color:var(--q-brand-text,var(--q-brand));cursor:pointer;text-align:left;font-family:var(--q-font-sans);';

    const allLeft = document.createElement('span');
    allLeft.style.cssText = 'display:flex;flex-direction:column;gap:2px;min-width:0;';
    const allTitle = document.createElement('span');
    allTitle.style.cssText = 'font-size:14px;font-weight:600;';
    allTitle.textContent = '全量个人资料库（检索全部文件夹与文档）';
    const allDesc = document.createElement('span');
    allDesc.style.cssText = 'font-size:12px;color:var(--q-text-2);font-weight:400;';
    allDesc.textContent = '不确定文件在哪个目录时直接选此项，智能体将自动跨全库检索并附上原文出处';
    allLeft.appendChild(allTitle);
    allLeft.appendChild(allDesc);

    const allAct = document.createElement('span');
    allAct.style.cssText = 'font-size:12.5px;font-weight:600;flex-shrink:0;';
    allAct.textContent = '一键关联';
    allLibBtn.appendChild(allLeft);
    allLibBtn.appendChild(allAct);
    allLibBtn.onclick = () => {
      close();
      if (onPicked) {
        onPicked({
          id: '__library_all__',
          scope: 'all',
          title: '全量个人资料库',
        });
      }
    };

    // 2. 按文件夹选择范围
    const folderWrap = document.createElement('div');
    folderWrap.style.cssText = 'display:none;flex-direction:column;gap:6px;';
    const folderLabel = document.createElement('div');
    folderLabel.className = 'q-subtle';
    folderLabel.style.fontWeight = '600';
    folderLabel.textContent = '或按文件夹限定范围：';
    const folderChips = document.createElement('div');
    folderChips.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;max-height:92px;overflow-y:auto;';
    folderWrap.appendChild(folderLabel);
    folderWrap.appendChild(folderChips);

    // 2b. 公司既有公共知识空间（多选直连检索）
    const pubWrap = document.createElement('div');
    pubWrap.style.cssText = 'display:none;flex-direction:column;gap:6px;';
    const pubLabel = document.createElement('div');
    pubLabel.className = 'q-subtle';
    pubLabel.style.fontWeight = '600';
    pubLabel.textContent = '公司与专属知识库（可多选，直连制度规程检索）：';
    const pubChips = document.createElement('div');
    pubChips.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;max-height:92px;overflow-y:auto;';
    pubWrap.appendChild(pubLabel);
    pubWrap.appendChild(pubChips);

    // 3. 搜索并勾选单份或多份具体文件
    const fileLabel = document.createElement('div');
    fileLabel.className = 'q-subtle';
    fileLabel.style.fontWeight = '600';
    fileLabel.textContent = '或勾选具体文件（支持多选）：';

    const searchInput = document.createElement('input');
    searchInput.type = 'search';
    searchInput.className = 'q-input';
    searchInput.placeholder = '跨多级文件夹搜索文件名或正文关键词…';
    searchInput.setAttribute('data-testid', 'library-picker-search');

    const listEl = document.createElement('div');
    listEl.style.cssText = 'max-height:240px;overflow-y:auto;display:flex;flex-direction:column;';

    const selectedMap = new Map();
    let currentItems = [];

    const footer = document.createElement('div');
    footer.className = 'q-modal__foot';
    footer.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:10px;';

    const selHint = document.createElement('span');
    selHint.className = 'q-subtle';
    selHint.textContent = '未勾选文件（亦可双击单行直接选定）';

    const footActions = document.createElement('div');
    footActions.style.cssText = 'display:flex;align-items:center;gap:8px;';

    const cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'q-btn q-btn--ghost q-btn--sm';
    cancelBtn.textContent = '取消';
    cancelBtn.onclick = close;

    const confirmBtn = document.createElement('button');
    confirmBtn.type = 'button';
    confirmBtn.className = 'q-btn q-btn--primary q-btn--sm';
    confirmBtn.setAttribute('data-testid', 'library-picker-confirm-btn');
    confirmBtn.disabled = true;
    confirmBtn.textContent = '确认关联所选文件';
    confirmBtn.onclick = () => {
      if (selectedMap.size === 0) return;
      const chosen = [...selectedMap.values()];
      close();
      if (onPicked) {
        onPicked(chosen.length === 1 ? chosen[0] : chosen);
      }
    };

    const syncFooter = () => {
      const cnt = selectedMap.size;
      confirmBtn.disabled = cnt === 0;
      confirmBtn.textContent = cnt > 0 ? `确认关联 (${cnt})` : '确认关联所选文件';
      selHint.textContent = cnt > 0 ? `已勾选 ${cnt} 份文件` : '未勾选文件（亦可双击单行直接选定）';
    };

    footActions.appendChild(cancelBtn);
    footActions.appendChild(confirmBtn);
    footer.appendChild(selHint);
    footer.appendChild(footActions);

    const renderDocs = (items) => {
      currentItems = Array.isArray(items) ? items : [];
      listEl.replaceChildren();
      if (!currentItems.length) {
        const empty = document.createElement('div');
        empty.className = 'q-subtle';
        empty.style.cssText = 'padding:24px 12px;text-align:center;';
        empty.textContent = '未找到匹配的资料库文件';
        listEl.appendChild(empty);
        return;
      }
      for (const d of currentItems) {
        const relPath = d.rel_path || d.relPath || d.doc_id || '';
        if (!relPath) continue;
        const docMeta = {
          id: relPath,
          relPath,
          scope: 'file',
          title: d.title || relPath.split('/').pop(),
          ext: d.ext || '',
        };
        const checked = selectedMap.has(relPath);

        const row = document.createElement('button');
        row.type = 'button';
        row.setAttribute('data-testid', `library-pick-file-${relPath}`);
        row.style.cssText =
          `display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%;padding:9px 8px;border:0;border-bottom:1px solid var(--q-line);background:${checked ? 'var(--q-brand-subtle)' : 'transparent'};cursor:pointer;text-align:left;font-family:var(--q-font-sans);color:var(--q-text-1);border-radius:var(--q-r-sm);`;

        const left = document.createElement('span');
        left.style.cssText = 'display:inline-flex;align-items:center;gap:8px;min-width:0;flex:1;';

        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = checked;
        cb.tabIndex = -1;
        cb.style.cssText = 'accent-color:var(--q-brand);pointer-events:none;flex-shrink:0;';

        const badge = extBadgeText(d);
        const ext = document.createElement('span');
        ext.className = 'q-ext-badge';
        ext.setAttribute('data-ext', badge);
        ext.textContent = badge;

        const nm = document.createElement('span');
        nm.style.cssText =
          'font-size:13.5px;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
        nm.textContent = docMeta.title;

        left.appendChild(cb);
        left.appendChild(ext);
        left.appendChild(nm);

        const sp = document.createElement('span');
        sp.className = 'q-subtle';
        sp.style.flexShrink = '0';
        sp.textContent = d.parent_path || d.parentPath || '根目录';

        row.appendChild(left);
        row.appendChild(sp);

        row.onclick = () => {
          if (selectedMap.has(relPath)) {
            selectedMap.delete(relPath);
          } else {
            selectedMap.set(relPath, docMeta);
          }
          syncFooter();
          renderDocs(currentItems);
        };
        row.ondblclick = () => {
          close();
          if (onPicked) onPicked(docMeta);
        };
        listEl.appendChild(row);
      }
    };

    const loadFolders = async () => {
      try {
        const treeData = await libraryFetch('tree');
        const folders = Array.isArray(treeData && treeData.folders)
          ? treeData.folders.filter((f) => f && f.relPath)
          : [];
        if (!folders.length) return;
        let showAllFolders = false;
        let folderQuery = '';

        const headerRow = document.createElement('div');
        headerRow.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:8px;';
        headerRow.appendChild(folderLabel);

        let folderFilterInput = null;
        if (folders.length > 12) {
          folderFilterInput = document.createElement('input');
          folderFilterInput.type = 'search';
          folderFilterInput.className = 'q-input';
          folderFilterInput.placeholder = `筛选 ${folders.length} 个文件夹…`;
          folderFilterInput.style.cssText = 'width:180px;height:28px;font-size:12px;padding:2px 8px;';
          folderFilterInput.setAttribute('data-testid', 'library-picker-folder-filter');
          folderFilterInput.oninput = () => {
            folderQuery = String(folderFilterInput.value || '').trim().toLowerCase();
            renderFolderChips();
          };
          headerRow.appendChild(folderFilterInput);
        }

        const renderFolderChips = () => {
          folderChips.replaceChildren();
          const matched = folderQuery
            ? folders.filter((f) => String(f.relPath || '').toLowerCase().includes(folderQuery))
            : folders;
          const visible = showAllFolders || folderQuery ? matched : matched.slice(0, 16);
          if (!visible.length) {
            const emptyHint = document.createElement('span');
            emptyHint.className = 'q-subtle';
            emptyHint.style.fontSize = '12px';
            emptyHint.textContent = '未找到匹配的文件夹';
            folderChips.appendChild(emptyHint);
            return;
          }
          for (const f of visible) {
            const chip = document.createElement('button');
            chip.type = 'button';
            chip.setAttribute('data-testid', `library-pick-folder-${f.relPath}`);
            chip.style.cssText =
              'display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:var(--q-r-pill);border:1px solid var(--q-line-strong);background:var(--q-surface-1);color:var(--q-text-1);font-family:var(--q-font-sans);font-size:12.5px;font-weight:500;cursor:pointer;';
            chip.textContent = `${f.relPath} (${f.fileCount || 0})`;
            chip.onclick = () => {
              close();
              if (onPicked) {
                onPicked({
                  id: `__folder__:${f.relPath}`,
                  scope: 'folder',
                  relPath: f.relPath,
                  title: `文件夹：${f.relPath}`,
                });
              }
            };
            folderChips.appendChild(chip);
          }
          if (!folderQuery && matched.length > 16) {
            const moreBtn = document.createElement('button');
            moreBtn.type = 'button';
            moreBtn.setAttribute('data-testid', 'library-picker-folder-expand');
            moreBtn.style.cssText =
              'display:inline-flex;align-items:center;gap:4px;padding:5px 10px;border-radius:var(--q-r-pill);border:1px solid var(--q-brand);background:var(--q-brand-subtle);color:var(--q-brand-text,var(--q-brand));font-family:var(--q-font-sans);font-size:12px;font-weight:600;cursor:pointer;';
            moreBtn.textContent = showAllFolders ? '收起文件夹' : `展开全部（共 ${matched.length} 个）`;
            moreBtn.onclick = () => {
              showAllFolders = !showAllFolders;
              folderChips.style.maxHeight = showAllFolders ? '168px' : '92px';
              renderFolderChips();
            };
            folderChips.appendChild(moreBtn);
          }
        };

        folderWrap.replaceChildren(headerRow, folderChips);
        renderFolderChips();
        folderWrap.style.display = 'flex';
      } catch {
        // ignore folder load failure
      }
    };

    const loadPublicSpaces = async () => {
      try {
        const data = await platformFetch('/services/platform', '/api/library/public-spaces');
        const spaces = Array.isArray(data && data.spaces) ? data.spaces : [];
        if (!spaces.length) return;
        const paintPubChips = () => {
          pubChips.replaceChildren();
          for (const sp of spaces) {
            const key = `__public_kb__:${sp.space_id}`;
            const active = selectedMap.has(key);
            const chip = document.createElement('button');
            chip.type = 'button';
            chip.setAttribute('data-testid', `library-pick-pubkb-${sp.space_id}`);
            chip.style.cssText = active
              ? 'display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:var(--q-r-pill);border:1px solid var(--q-brand);background:var(--q-brand-subtle);color:var(--q-brand-text,var(--q-brand));font-family:var(--q-font-sans);font-size:12.5px;font-weight:600;cursor:pointer;'
              : 'display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:var(--q-r-pill);border:1px solid var(--q-line-strong);background:var(--q-surface-1);color:var(--q-text-1);font-family:var(--q-font-sans);font-size:12.5px;font-weight:500;cursor:pointer;';
            const isPersonal = sp.source === 'personal';
            const prefixTag = isPersonal ? `[专属·${sp.token_label || '专属 Token'}] ` : '';
            chip.textContent = `${active ? '已选 · ' : ''}${prefixTag}${sp.name}${sp.doc_num ? ` (${sp.doc_num})` : ''}`;
            chip.onclick = () => {
              if (selectedMap.has(key)) {
                selectedMap.delete(key);
              } else {
                selectedMap.set(key, {
                  id: key,
                  scope: 'public_kb',
                  spaceId: sp.space_id,
                  title: `${isPersonal ? '专属知识库' : '公司知识库'}：${sp.name}`,
                });
              }
              syncFooter();
              paintPubChips();
            };
            pubChips.appendChild(chip);
          }
        };
        paintPubChips();
        pubWrap.style.display = 'flex';
      } catch {
        // ignore if public KB unconfigured
      }
    };

    const queryDocs = async (q) => {
      const seq = ++querySeq;
      try {
        const data = await libraryFetch(`search?q=${encodeURIComponent(q || '')}&limit=24`);
        if (seq !== querySeq || !root.isConnected) return;
        renderDocs(data.items || []);
      } catch {
        if (seq !== querySeq || !root.isConnected) return;
        renderDocs([]);
      }
    };

    const scheduleQuery = () => {
      clearTimeout(timer);
      timer = setTimeout(() => void queryDocs(searchInput.value.trim()), 180);
    };

    searchInput.addEventListener('compositionstart', () => {
      isComposing = true;
    });
    searchInput.addEventListener('compositionend', () => {
      isComposing = false;
      scheduleQuery();
    });
    searchInput.oninput = (ev) => {
      if (isComposing || (ev && ev.isComposing)) return;
      scheduleQuery();
    };

    body.appendChild(allLibBtn);
    body.appendChild(folderWrap);
    body.appendChild(pubWrap);
    body.appendChild(fileLabel);
    body.appendChild(searchInput);
    body.appendChild(listEl);
    modal.appendChild(head);
    modal.appendChild(body);
    modal.appendChild(footer);
    wrap.appendChild(modal);
    root.appendChild(scrim);
    root.appendChild(wrap);
    document.body.appendChild(root);

    setTimeout(() => searchInput.focus(), 30);
    void loadFolders();
    void loadPublicSpaces();
    void queryDocs('');
  };
}
