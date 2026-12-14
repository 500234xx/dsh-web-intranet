import React, { useEffect, useState } from 'react';
import { Button, Icon, Modal, ensureQinghengStyles, instanceApiUrl, useHostTheme } from '@dsh-web/ui';
import { clearSessionEquipment } from '../composer/citationBus.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';

let pendingDeleteTarget = null;
const modalListeners = new Set();

function setPendingDeleteTarget(target) {
  pendingDeleteTarget = target;
  for (const fn of modalListeners) {
    try {
      fn(pendingDeleteTarget);
    } catch {
      // ignore listener error
    }
  }
}

function requestSessionDelete(sessionId, displayTitle) {
  if (!sessionId) return;
  setPendingDeleteTarget({
    sessionId: String(sessionId),
    displayTitle: String(displayTitle || '未命名会话').trim() || '未命名会话',
  });
}

function isSessionCurrentlyOpen(ctx, sessionId) {
  if (!sessionId) return false;
  try {
    const retainSnap =
      ctx.sessions &&
      typeof ctx.sessions.retainInfo === 'function' &&
      ctx.sessions.retainInfo(sessionId) &&
      typeof ctx.sessions.retainInfo(sessionId).getSnapshot === 'function'
        ? ctx.sessions.retainInfo(sessionId).getSnapshot()
        : null;
    if (retainSnap && retainSnap.retainedBy && retainSnap.retainedBy.mainView > 0) {
      return true;
    }
  } catch {
    // ignore
  }
  if (typeof document !== 'undefined') {
    const escaped = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(sessionId) : sessionId;
    if (document.querySelector(`[data-conversation-session="${escaped}"]`)) return true;
    if (document.querySelector(`[data-row-key="session:${escaped}"][aria-selected="true"]`)) {
      return true;
    }
  }
  return false;
}

const useFallbackMenuOpenState = () => null;

function SessionMenuDeleteItem({ sessionId, displayTitle, useMenuOpenState }) {
  const useMenuOpenHook =
    typeof useMenuOpenState === 'function' ? useMenuOpenState : useFallbackMenuOpenState;
  const menuState = useMenuOpenHook();
  const setMenuOpen = Array.isArray(menuState) ? menuState[1] : null;
  if (!sessionId) return null;

  return (
    <button
      type="button"
      role="menuitem"
      className="q-session-menu-del"
      data-testid="session-menu-delete-btn"
      onClick={(ev) => {
        ev.stopPropagation();
        if (typeof setMenuOpen === 'function') setMenuOpen(false);
        requestSessionDelete(sessionId, displayTitle);
      }}
    >
      <Icon name="trash" size={14} />
      <span>删除会话</span>
    </button>
  );
}

function SessionRowDeleteButton({ sessionId, displayTitle }) {
  if (!sessionId) return null;
  return (
    <button
      type="button"
      className="q-session-row-del"
      aria-label="删除会话"
      title="删除会话"
      data-testid="session-row-delete-btn"
      onClick={(ev) => {
        ev.stopPropagation();
        requestSessionDelete(sessionId, displayTitle);
      }}
    >
      <Icon name="trash" size={14} />
    </button>
  );
}

function SessionDeleteConfirmOverlay({ ctx }) {
  ensureQinghengStyles();
  const hostTheme = useHostTheme();
  const [target, setTarget] = useState(() => pendingDeleteTarget);
  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState('');

  useEffect(() => {
    const onChange = (next) => {
      setTarget(next);
      setBusy(false);
      setErrMsg('');
    };
    modalListeners.add(onChange);
    return () => modalListeners.delete(onChange);
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const host = document.getElementById('q-portal-host');
    if (host) host.setAttribute('data-theme', hostTheme);
  }, [hostTheme, target]);

  if (!target) return null;

  const close = () => {
    if (busy) return;
    setPendingDeleteTarget(null);
  };

  const confirmDelete = async () => {
    if (busy || !target) return;
    setBusy(true);
    setErrMsg('');
    const sid = target.sessionId;
    const wasOpen = isSessionCurrentlyOpen(ctx, sid);

    try {
      if (ctx.uiWorkspace && typeof ctx.uiWorkspace.archiveSession === 'function') {
        await ctx.uiWorkspace.archiveSession(sid, { stopActivity: true });
      } else if (ctx.remote && ctx.remote.workspace && typeof ctx.remote.workspace.archiveSession === 'function') {
        const res = await ctx.remote.workspace.archiveSession({ sessionId: sid, stopActivity: true });
        if (res && res.ok === false) {
          throw new Error((res.error && res.error.message) || '删除会话失败');
        }
      } else {
        throw new Error('会话管理服务暂未就绪，请稍后重试');
      }

      clearSessionEquipment(sid);
      fetch(instanceApiUrl('api/dsh-web-workspace/delete-session'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId: sid, title: target.displayTitle }),
      }).catch(() => {});

      setPendingDeleteTarget(null);

      if (wasOpen) {
        if (ctx.uiWorkspace && typeof ctx.uiWorkspace.startSession === 'function') {
          ctx.uiWorkspace.startSession();
        } else {
          void ensureBlankSessionWithPreset(
            {
              sessions: ctx.sessions,
              uiWorkspace: ctx.uiWorkspace,
              remote: ctx.remote,
              layout: ctx.layout,
            },
            'standard',
          );
        }
      }
    } catch (err) {
      setBusy(false);
      setErrMsg(String((err && err.message) || err || '删除会话失败，请重试'));
    }
  };

  return (
    <Modal
      open
      size="s"
      title="确认删除会话"
      onClose={close}
      testId="session-delete-confirm-modal"
      footer={
        <>
          <Button variant="secondary" disabled={busy} onClick={close}>
            取消
          </Button>
          <Button
            variant="danger"
            busy={busy}
            onClick={confirmDelete}
            data-testid="session-delete-confirm-btn"
          >
            删除会话
          </Button>
        </>
      }
    >
      <div style={{ fontSize: 'var(--q-fs-body)', color: 'var(--q-text-2)', lineHeight: '22px' }}>
        确定要删除会话「<strong style={{ color: 'var(--q-text-1)' }}>{target.displayTitle}</strong>」吗？删除后该对话记录将从左侧列表移除，对话中已保存至个人「资料库」的文件不受影响。
      </div>
      {errMsg ? (
        <div
          role="alert"
          style={{
            marginTop: 10,
            padding: '8px 10px',
            borderRadius: 'var(--q-r-sm)',
            background: 'var(--q-danger-subtle)',
            color: 'var(--q-danger)',
            fontSize: 'var(--q-fs-body-sm)',
          }}
        >
          {errMsg}
        </div>
      ) : null}
    </Modal>
  );
}

export function installSessionDeleteActions(ctx) {
  ctx.slots.inject('sidebar.workspaces.session.menu.item', () =>
    ctx.slots.register(
      {
        name: 'sidebar.workspaces.session.menu.item',
        id: 'dsh-delete-session',
        order: 650,
      },
      SessionMenuDeleteItem,
    ),
  );

  ctx.slots.inject('sidebar.workspaces.session.row.action', () =>
    ctx.slots.register(
      {
        name: 'sidebar.workspaces.session.row.action',
        id: 'dsh-delete-session-hover',
        order: 300,
      },
      SessionRowDeleteButton,
    ),
  );

  const BoundOverlay = () => <SessionDeleteConfirmOverlay ctx={ctx} />;
  ctx.slots.inject('shell.overlay', () =>
    ctx.slots.register(
      {
        name: 'shell.overlay',
        id: 'dsh-session-delete-modal',
      },
      BoundOverlay,
    ),
  );
}
