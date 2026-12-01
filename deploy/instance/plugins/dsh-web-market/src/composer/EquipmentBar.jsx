import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Icon, instanceApiUrl } from '@dsh-web/ui';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  attachCitationToSession,
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

function cleanToolTitle(m) {
  if (!m) return '扩展工具连接器';
  if (m.id === 'browser') return '网页操作';
  if (m.id === 'platform') return '个人资料库检索';
  return String(m.title || m.id).trim();
}

export function EquipmentBar({ sessionId }) {
  const { skills, mcps } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const [menuOpen, setMenuOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [menuPos, setMenuPos] = useState({ top: 0, left: 0, openUp: false });

  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);
  const uploadInputRef = useRef(null);
  const toolsBtnRef = useRef(null);
  const menuRef = useRef(null);

  useEffect(() => {
    setActiveEquipmentSession(sessionKey);
    const migrated = migrateDraftEquipmentIfNeeded(prevKeyRef.current, sessionKey);
    prevKeyRef.current = sessionKey;
    setEquip(migrated || getSessionEquipment(sessionKey));

    if (sessionId) {
      fetch(instanceApiUrl('api/dsh-web-market/session-equip'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId, activeOnly: true }),
      }).catch(() => {});
      fetch(instanceApiUrl('api/dsh-web-browser/active-session'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId }),
      }).catch(() => {});
    }

    return subscribeSessionEquipment(sessionKey, (next) => {
      setEquip(next);
    });
  }, [sessionKey, sessionId]);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onDocDown = (e) => {
      if (
        menuRef.current &&
        !menuRef.current.contains(e.target) &&
        toolsBtnRef.current &&
        !toolsBtnRef.current.contains(e.target)
      ) {
        setMenuOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  const toggleSkill = (id) => {
    const cur = getSessionEquipment(sessionKey);
    const nextSkills = cur.skills.includes(id)
      ? cur.skills.filter((x) => x !== id)
      : [...cur.skills, id];
    syncEquipmentToHost(sessionKey, { ...cur, skills: nextSkills });
  };

  const toggleConnector = (id) => {
    const cur = getSessionEquipment(sessionKey);
    const wasArmed = cur.mcps.includes(id);
    const nextMcps = wasArmed ? cur.mcps.filter((x) => x !== id) : [...cur.mcps, id];
    syncEquipmentToHost(sessionKey, { ...cur, mcps: nextMcps });
  };

  const handleToggleBrowser = () => {
    toggleConnector('browser');
  };

  const handleUploadFiles = async (e) => {
    const files = Array.from((e.target && e.target.files) || []);
    if (e.target) e.target.value = '';
    if (!files.length || uploading) return;
    setUploading(true);
    try {
      const uploadedItems = [];
      for (const f of files) {
        const buf = await f.arrayBuffer();
        const qs = new URLSearchParams({
          parentPath: '',
          filename: f.name,
        });
        const resp = await fetch(instanceApiUrl(`api/dsh-web-library/upload?${qs.toString()}`), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': f.type || 'application/octet-stream' },
          body: buf,
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data && data.file && data.file.relPath) {
          uploadedItems.push({
            id: data.file.relPath,
            relPath: data.file.relPath,
            scope: 'file',
            title: data.file.title || f.name,
            ext: data.file.ext || '',
          });
        }
      }
      if (uploadedItems.length > 0) {
        attachCitationToSession(uploadedItems, sessionKey);
      }
    } catch {
      // ignore transient upload error
    } finally {
      setUploading(false);
    }
  };

  const openLibraryPicker = () => {
    if (typeof window.__dshLibraryPickModal === 'function') {
      window.__dshLibraryPickModal((picked) => {
        attachCitationToSession(picked, sessionKey);
      });
    }
  };

  const openToolsMenu = () => {
    if (menuOpen) {
      setMenuOpen(false);
      return;
    }
    if (toolsBtnRef.current) {
      const rect = toolsBtnRef.current.getBoundingClientRect();
      const openUp = rect.bottom + 300 > window.innerHeight && rect.top > 240;
      setMenuPos({
        left: Math.max(8, Math.min(rect.left, window.innerWidth - 270)),
        top: openUp ? rect.top - 6 : rect.bottom + 6,
        openUp,
      });
    }
    setMenuOpen(true);
  };

  const selectableSkills = useMemo(
    () => (skills || []).filter((s) => s && (s.enabled !== false || equip.skills.includes(s.id))),
    [skills, equip.skills],
  );

  const nonBrowserTools = useMemo(
    () =>
      (mcps || []).filter(
        (m) =>
          m &&
          m.id !== 'platform' &&
          m.id !== 'browser' &&
          (m.enabled !== false || equip.mcps.includes(m.id)),
      ),
    [mcps, equip.mcps],
  );

  const browserArmed = equip.mcps.includes('browser');
  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const activeToolsCount = equip.skills.length + activeNonBrowserMcps.length;
  const citeCount = equip.citations.length;
  const hasAllScope = equip.citations.some((c) => c.scope === 'all' || c.id === '__library_all__');
  const hasToolsDropdown = selectableSkills.length > 0 || nonBrowserTools.length > 0;

  return (
    <>
      <input
        ref={uploadInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadFiles}
      />

      <div ref={barRef} className="q-equip-bar" data-testid="composer-equipment-bar">
        <button
          type="button"
          className="q-equip-btn"
          disabled={uploading}
          data-testid="composer-upload-file-btn"
          title="从本地电脑上传参考文档或表格（自动存入资料库「个人上传与笔记」并关联至本轮对话）"
          onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
        >
          <Icon name="upload" size={15} />
          <span>{uploading ? '上传中…' : '上传文件'}</span>
        </button>

        <button
          type="button"
          className={`q-equip-btn${citeCount > 0 ? ' q-equip-btn--active' : ''}`}
          data-testid="composer-cite-library-btn"
          title="关联全量个人资料库、指定文件夹或多份参考文件"
          onClick={openLibraryPicker}
        >
          <Icon name="book" size={15} />
          <span>资料库</span>
          {citeCount > 0 ? (
            <span className="q-equip-count">{hasAllScope ? '全库' : citeCount}</span>
          ) : null}
        </button>

        <button
          type="button"
          className={`q-equip-btn${browserArmed ? ' q-equip-btn--active' : ''}`}
          aria-pressed={browserArmed ? 'true' : 'false'}
          data-testid="composer-browser-toggle-btn"
          title="开启后可自动打开网页采集信息，遇到登录页自动弹出右侧面板供人工登录接管"
          onClick={handleToggleBrowser}
        >
          <Icon name="globe" size={15} />
          <span>网页操作</span>
        </button>

        {hasToolsDropdown ? (
          <button
            ref={toolsBtnRef}
            type="button"
            className={`q-equip-btn${activeToolsCount > 0 ? ' q-equip-btn--active' : ''}`}
            aria-expanded={menuOpen ? 'true' : 'false'}
            data-testid="composer-tools-btn"
            title="按需勾选专业办公技能与扩展工具连接器"
            onClick={openToolsMenu}
          >
            <Icon name="layers" size={15} />
            <span>技能与工具</span>
            {activeToolsCount > 0 ? <span className="q-equip-count">{activeToolsCount}</span> : null}
          </button>
        ) : null}
      </div>

      {menuOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={menuRef}
              role="menu"
              aria-label="选择技能与工具"
              data-testid="composer-tools-menu"
              className="q-pop q-portal-root"
              style={{
                position: 'fixed',
                left: menuPos.left,
                top: menuPos.openUp ? 'auto' : menuPos.top,
                bottom: menuPos.openUp ? window.innerHeight - menuPos.top : 'auto',
                minWidth: 256,
                maxWidth: 320,
              }}
            >
              {selectableSkills.length > 0 ? (
                <>
                  <div className="q-combo__group">办公专业技能</div>
                  {selectableSkills.map((s) => {
                    const armed = equip.skills.includes(s.id);
                    return (
                      <button
                        key={s.id}
                        type="button"
                        role="menuitemcheckbox"
                        aria-checked={armed ? 'true' : 'false'}
                        className="q-menu-item"
                        onClick={() => toggleSkill(s.id)}
                      >
                        <Icon name={armed ? 'check' : 'layers'} size={14} />
                        <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {s.title || s.id}
                        </span>
                      </button>
                    );
                  })}
                </>
              ) : null}

              {selectableSkills.length > 0 && nonBrowserTools.length > 0 ? (
                <div className="q-menu-sep" />
              ) : null}

              {nonBrowserTools.length > 0 ? (
                <>
                  <div className="q-combo__group">扩展工具连接器</div>
                  {nonBrowserTools.map((m) => {
                    const armed = equip.mcps.includes(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        role="menuitemcheckbox"
                        aria-checked={armed ? 'true' : 'false'}
                        className="q-menu-item"
                        onClick={() => toggleConnector(m.id)}
                      >
                        <Icon name={armed ? 'check' : 'plug'} size={14} />
                        <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {cleanToolTitle(m)}
                        </span>
                      </button>
                    );
                  })}
                </>
              ) : null}
            </div>,
            document.getElementById('q-portal-host') || document.body,
          )
        : null}
    </>
  );
}
