import React from 'react';
import { createPortal } from 'react-dom';
import { Icon, instanceApiUrl } from '@dsh-web/ui';
import { useIdentity } from './identity.js';

function resolveCurrentSessionId(explicitSessionId, sessions) {
  if (explicitSessionId && String(explicitSessionId).trim()) {
    return String(explicitSessionId).trim();
  }
  try {
    const snap =
      sessions && sessions.list && typeof sessions.list.getSnapshot === 'function'
        ? sessions.list.getSnapshot()
        : null;
    if (snap && snap.byId && typeof snap.byId === 'object') {
      const mainActive = Object.values(snap.byId).find(
        (s) => s && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0,
      );
      if (mainActive && mainActive.id) return String(mainActive.id);
    }
    if (snap && snap.activeId) return String(snap.activeId);
  } catch {
    // ignore
  }
  if (typeof window !== 'undefined') {
    const hash = String(window.location.hash || '');
    const hm = hash.match(/inspect_session=([^&]+)/);
    if (hm && hm[1]) return decodeURIComponent(hm[1]);
    const search = new URLSearchParams(String(window.location.search || ''));
    const qsSid = search.get('session_id') || search.get('inspect_session');
    if (qsSid && qsSid.trim()) return qsSid.trim();
    const pm = String(window.location.pathname || '').match(/\/sessions?\/([^/?#]+)/);
    if (pm && pm[1]) return decodeURIComponent(pm[1]);
  }
  return '';
}

export function TraceExportAction({ sessionId: propSessionId, sessions }) {
  const { me, publicConfig, inspectCtx } = useIdentity();
  const [open, setOpen] = React.useState(false);
  const [busyFmt, setBusyFmt] = React.useState('');
  const [errMsg, setErrMsg] = React.useState('');
  const [menuPos, setMenuPos] = React.useState(null);
  const [, setListRev] = React.useState(0);
  const btnRef = React.useRef(null);
  const menuRef = React.useRef(null);

  const isInspectSession = Boolean(inspectCtx && inspectCtx.active);
  const isAdmin = Boolean(
    isInspectSession ||
      (me && (me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin')))) ||
      (publicConfig && publicConfig.is_admin),
  );

  React.useEffect(() => {
    if (!sessions || !sessions.list || typeof sessions.list.subscribe !== 'function') {
      return undefined;
    }
    return sessions.list.subscribe(() => setListRev((v) => v + 1));
  }, [sessions]);

  const sid = resolveCurrentSessionId(propSessionId, sessions);

  React.useEffect(() => {
    setOpen(false);
    setErrMsg('');
  }, [sid]);

  React.useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (btnRef.current && btnRef.current.contains(e.target)) return;
      if (menuRef.current && menuRef.current.contains(e.target)) return;
      setOpen(false);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  // 日常对话页头零露出：会话诊断轨迹导出统一收纳在 /ops#audit 操作审计表，
  // 仅在管理员跨实例只读轨迹巡检模式下于顶栏保留快捷导出按钮。
  if (!isAdmin || !isInspectSession || !sid) return null;

  const toggleMenu = () => {
    setErrMsg('');
    if (open) {
      setOpen(false);
      return;
    }
    if (btnRef.current && typeof btnRef.current.getBoundingClientRect === 'function') {
      const rect = btnRef.current.getBoundingClientRect();
      const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
      const right = Math.max(12, vw - rect.right);
      setMenuPos({ top: rect.bottom + 6, right });
    }
    setOpen(true);
  };

  const handleDownload = async (fmt) => {
    if (busyFmt) return;
    setBusyFmt(fmt);
    setErrMsg('');
    try {
      const url = instanceApiUrl(
        `api/dsh-web-nav/session-trace/export?session_id=${encodeURIComponent(sid)}&format=${encodeURIComponent(fmt)}`,
      );
      const r = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        setErrMsg((d && d.error) || `导出失败（HTTP ${r.status}）`);
        return;
      }
      const blob = await r.blob();
      const disp = r.headers.get('content-disposition') || '';
      const fnMatch = disp.match(/filename\*?=(?:UTF-8''|")?([^";\r\n"]+)/i);
      const filename = fnMatch && fnMatch[1]
        ? decodeURIComponent(fnMatch[1].replace(/"/g, ''))
        : `trace-${sid.slice(0, 8)}.${fmt === 'json' ? 'json' : 'md'}`;
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
      setOpen(false);
    } catch (err) {
      setErrMsg(`导出失败：${err && err.message ? err.message : String(err)}`);
    } finally {
      setBusyFmt('');
    }
  };

  const portalHost =
    typeof document !== 'undefined'
      ? document.getElementById('q-portal-host') || document.body
      : null;

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        data-testid="session-export-trace-btn"
        title="导出当前会话脱敏诊断轨迹（自动抹除口令、Cookie 与密钥，便于排查问题）"
        aria-label="导出轨迹"
        aria-expanded={open}
        onClick={toggleMenu}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '5px',
          height: '28px',
          padding: '0 9px',
          borderRadius: 'var(--q-radius-sm)',
          border: '1px solid var(--q-line)',
          background: open ? 'var(--q-surface-2)' : 'transparent',
          color: 'var(--q-text-2)',
          fontSize: '12px',
          fontWeight: 500,
          cursor: 'pointer',
          whiteSpace: 'nowrap',
          flexShrink: 0,
        }}
      >
        <Icon name="download" size={13} />
        <span>导出轨迹</span>
      </button>
      {open && menuPos && portalHost
        ? createPortal(
            <div
              ref={menuRef}
              role="menu"
              data-testid="session-export-trace-menu"
              style={{
                position: 'fixed',
                top: `${menuPos.top}px`,
                right: `${menuPos.right}px`,
                zIndex: 9998,
                width: '256px',
                background: 'var(--q-overlay, var(--q-bg))',
                color: 'var(--q-text-1)',
                border: '1px solid var(--q-line)',
                borderRadius: 'var(--q-radius-md)',
                boxShadow: 'var(--q-shadow-pop)',
                padding: '6px',
                fontFamily: 'var(--q-font)',
              }}
            >
              <button
                type="button"
                role="menuitem"
                data-testid="session-export-trace-md"
                disabled={Boolean(busyFmt)}
                onClick={() => handleDownload('md')}
                style={{
                  width: '100%',
                  textAlign: 'left',
                  padding: '8px 10px',
                  border: 'none',
                  borderRadius: 'var(--q-radius-sm, 6px)',
                  background: 'transparent',
                  color: 'var(--q-text-1)',
                  cursor: busyFmt ? 'not-allowed' : 'pointer',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '2px',
                }}
              >
                <span style={{ fontSize: '13px', fontWeight: 500 }}>
                  {busyFmt === 'md' ? '正在生成诊断报告…' : '导出诊断报告 (.md)'}
                </span>
                <span style={{ fontSize: '11.5px', color: 'var(--q-text-3)' }}>
                  含性能体检摘要、报错速览与执行时间线（推荐）
                </span>
              </button>
              <button
                type="button"
                role="menuitem"
                data-testid="session-export-trace-json"
                disabled={Boolean(busyFmt)}
                onClick={() => handleDownload('json')}
                style={{
                  width: '100%',
                  textAlign: 'left',
                  padding: '8px 10px',
                  border: 'none',
                  borderRadius: 'var(--q-radius-sm, 6px)',
                  background: 'transparent',
                  color: 'var(--q-text-1)',
                  cursor: busyFmt ? 'not-allowed' : 'pointer',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '2px',
                }}
              >
                <span style={{ fontSize: '13px', fontWeight: 500 }}>
                  {busyFmt === 'json' ? '正在打包事件数据…' : '导出原始事件 (.json)'}
                </span>
                <span style={{ fontSize: '11.5px', color: 'var(--q-text-3)' }}>
                  完整结构化事件流，便于深度回放排障
                </span>
              </button>
              {errMsg ? (
                <div
                  role="alert"
                  style={{
                    marginTop: '4px',
                    padding: '6px 8px',
                    borderRadius: 'var(--q-radius-sm, 6px)',
                    background: 'var(--q-danger-subtle)',
                    color: 'var(--q-danger)',
                    fontSize: '12px',
                    lineHeight: 1.45,
                  }}
                >
                  {errMsg}
                </div>
              ) : null}
              <div
                style={{
                  marginTop: '6px',
                  padding: '6px 8px 4px',
                  borderTop: '1px solid var(--q-line)',
                  fontSize: '11px',
                  lineHeight: 1.45,
                  color: 'var(--q-text-3)',
                }}
              >
                导出时已自动抹除密码、Cookie、TGC、API 密钥与大体积图片载荷。
              </div>
            </div>,
            portalHost,
          )
        : null}
    </>
  );
}
