import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Avatar,
  Icon,
  QinghengRoot,
  getInspectContext,
} from '@dsh-web/ui';
import { NS, resolveEmployeeChar } from '../defaults.js';
import { resolvePresetTierRank, useRuntimeRoster } from '../runtimeBus.js';
import { ensureBlankSessionWithPreset, focusComposerInput } from '../session/startPresetSession.js';

function isInspectModeActive() {
  const inspectCtx = getInspectContext();
  return Boolean(
    (inspectCtx && inspectCtx.active) ||
      (typeof window !== 'undefined' && /[#&?]inspect_session=/.test(String(window.location.hash || ''))),
  );
}

function computeAnchorStyle(anchorRect) {
  if (typeof window === 'undefined' || !anchorRect) {
    return { top: 68, left: 24 };
  }
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;
  const menuW = 280;
  const maxH = Math.min(460, vh - 32);

  let left = anchorRect.right + 10;
  if (left + menuW > vw - 16) {
    left = Math.max(16, Math.min(anchorRect.left, vw - menuW - 16));
  }
  let top = anchorRect.top;
  if (top + maxH > vh - 16) {
    top = Math.max(16, vh - maxH - 16);
  }
  return { top: Math.round(top), left: Math.round(left) };
}

function NewSessionPickerOverlay({ ctx }) {
  const { presets } = useRuntimeRoster();
  const [openState, setOpenState] = useState(null); // { top, left } | null
  const [busyId, setBusyId] = useState('');
  const panelRef = useRef(null);

  useEffect(() => {
    if (typeof document === 'undefined' || typeof window === 'undefined') return undefined;

    const onCaptureClick = (ev) => {
      if (ev.defaultPrevented || ev.button !== 0) return;
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      if (isInspectModeActive()) return;
      const target = ev.target;
      if (!target || typeof target.closest !== 'function') return;
      if (panelRef.current && panelRef.current.contains(target)) return;

      const btn = target.closest('button[class*="_newSession"]');
      if (!btn) return;
      if (btn.closest('[data-testid="new-session-employee-picker"]')) return;

      ev.preventDefault();
      ev.stopPropagation();
      if (typeof ev.stopImmediatePropagation === 'function') {
        ev.stopImmediatePropagation();
      }
      const rect = btn.getBoundingClientRect();
      setOpenState((prev) => (prev ? null : computeAnchorStyle(rect)));
    };

    const onCustomOpen = (ev) => {
      if (isInspectModeActive()) return;
      const rect = ev && ev.detail && ev.detail.rect ? ev.detail.rect : null;
      setOpenState(computeAnchorStyle(rect));
    };

    document.addEventListener('click', onCaptureClick, true);
    window.addEventListener('dsh:open-new-session-picker', onCustomOpen);
    return () => {
      document.removeEventListener('click', onCaptureClick, true);
      window.removeEventListener('dsh:open-new-session-picker', onCustomOpen);
    };
  }, []);

  useEffect(() => {
    if (!openState || typeof document === 'undefined') return undefined;
    const onKeyDown = (ev) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        setOpenState(null);
      }
    };
    const onMouseDown = (ev) => {
      if (panelRef.current && panelRef.current.contains(ev.target)) return;
      if (ev.target && typeof ev.target.closest === 'function' && ev.target.closest('button[class*="_newSession"]')) {
        return;
      }
      setOpenState(null);
    };
    const onResize = () => setOpenState(null);
    document.addEventListener('keydown', onKeyDown, true);
    document.addEventListener('mousedown', onMouseDown, true);
    window.addEventListener('resize', onResize);
    return () => {
      document.removeEventListener('keydown', onKeyDown, true);
      document.removeEventListener('mousedown', onMouseDown, true);
      window.removeEventListener('resize', onResize);
    };
  }, [openState]);

  const { generalPresets, extendedPresets } = useMemo(() => {
    const general = [];
    const extended = [];
    for (const p of presets || []) {
      if (!p || !p.presetId) continue;
      if (resolvePresetTierRank(p) <= 1) general.push(p);
      else extended.push(p);
    }
    return { generalPresets: general, extendedPresets: extended };
  }, [presets]);

  if (!openState || typeof document === 'undefined' || !document.body) {
    return null;
  }

  const handleChoose = async (presetId) => {
    if (!presetId || busyId) return;
    setBusyId(presetId);
    setOpenState(null);
    try {
      await ensureBlankSessionWithPreset(
        {
          sessions: ctx.sessions,
          uiWorkspace: ctx.uiWorkspace,
          remote: ctx.remote,
          layout: ctx.layout,
        },
        presetId,
      );
      setTimeout(() => {
        try {
          focusComposerInput();
        } catch {
          // ignore
        }
      }, 60);
    } finally {
      setBusyId('');
    }
  };

  const renderEmployeeRow = (p) => {
    const char = resolveEmployeeChar(p);
    return (
      <button
        key={p.presetId}
        type="button"
        className="q-nsp__item"
        data-testid={`new-session-preset-${p.presetId}`}
        onClick={() => handleChoose(p.presetId)}
      >
        <Avatar kind="employee" char={char} seed={p.presetId} size="sm" />
        <span className="q-nsp__name">{p.title}</span>
        <span className="q-nsp__arrow" aria-hidden="true">
          <Icon name="arrowRight" size={13} />
        </span>
      </button>
    );
  };

  return createPortal(
    <QinghengRoot overlay>
      <div
        ref={panelRef}
        className="q-nsp"
        style={{ top: openState.top, left: openState.left }}
        role="dialog"
        aria-label="选择数字员工开始新会话"
        data-testid="new-session-employee-picker"
      >
        <div className="q-nsp__head">
          <span className="q-nsp__title">选择数字员工</span>
          <button
            type="button"
            className="q-nsp__close"
            aria-label="关闭"
            onClick={() => setOpenState(null)}
          >
            <Icon name="x" size={14} />
          </button>
        </div>
        <div className="q-nsp__list">
          {generalPresets.map(renderEmployeeRow)}
          {extendedPresets.length > 0 && generalPresets.length > 0 ? (
            <div className="q-nsp__divider" role="separator" />
          ) : null}
          {extendedPresets.map(renderEmployeeRow)}
        </div>
      </div>
    </QinghengRoot>,
    document.body,
  );
}

export function installNewSessionPicker(ctx) {
  if (!ctx || !ctx.slots) return;
  ctx.slots.inject('shell.overlay', () =>
    ctx.slots.register(
      {
        name: 'shell.overlay',
        id: 'dsh-new-session-picker',
        locale: NS,
      },
      () => <NewSessionPickerOverlay ctx={ctx} />,
    ),
  );
}
