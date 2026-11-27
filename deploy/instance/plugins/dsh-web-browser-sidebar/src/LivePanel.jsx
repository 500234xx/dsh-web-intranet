import React, { useCallback, useEffect, useState } from 'react';
import { Button, EmptyState, Modal, QinghengRoot, StatusDot, Tag, fmtTime } from '@dsh-web/ui';

const PBASE = '/services/platform';

function frameSrc(step) {
  if (!step) return '';
  if (step.local_file) {
    return `api/dsh-web-browser/frame?file=${encodeURIComponent(step.local_file)}`;
  }
  if (step.frame_id) {
    return `${PBASE}/api/me/browser-frames/${step.frame_id}.png`;
  }
  return '';
}

export function LivePanel({ sessionId, useStore, actions }) {
  const selectedStep = useStore((s) => s.selectedStep);
  const [live, setLive] = useState({
    chromiumRunning: false,
    steps: [],
    loading: true,
  });
  const [zoomStep, setZoomStep] = useState(null);

  const fetchLive = useCallback(async () => {
    if (typeof document !== 'undefined' && document.hidden) return;
    try {
      const q = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : '';
      const r = await fetch(`api/dsh-web-browser/live${q}`, {
        credentials: 'same-origin',
      });
      if (r.ok) {
        const data = await r.json();
        setLive({
          chromiumRunning: Boolean(data.chromiumRunning),
          steps: Array.isArray(data.steps) ? data.steps : [],
          loading: false,
        });
        return;
      }
    } catch {
      // ignore transient poll failure
    }
    setLive((prev) => ({ ...prev, loading: false }));
  }, [sessionId]);

  useEffect(() => {
    if (sessionId) {
      fetch('api/dsh-web-browser/active-session', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId }),
      }).catch(() => {});
    }
    void fetchLive();
  }, [sessionId, fetchLive]);

  useEffect(() => {
    const intervalMs = live.chromiumRunning ? 2500 : 10000;
    const timer = setInterval(() => {
      if (typeof document === 'undefined' || !document.hidden) {
        void fetchLive();
      }
    }, intervalMs);

    const onVisibility = () => {
      if (!document.hidden) {
        void fetchLive();
      }
    };
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibility);
    }
    return () => {
      clearInterval(timer);
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', onVisibility);
      }
    };
  }, [live.chromiumRunning, fetchLive]);

  const steps = live.steps;
  const current =
    (selectedStep != null && steps.find((s) => s.step === selectedStep)) ||
    (steps.length ? steps[steps.length - 1] : null);
  const curImg = frameSrc(current);

  const handleStepKeyDown = (e, idx, orderedSteps) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      const next = orderedSteps[idx + 1];
      if (next) actions.selectStep(next.step);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prev = orderedSteps[idx - 1];
      if (prev) actions.selectStep(prev.step);
    }
  };

  const orderedSteps = steps.slice().reverse();

  return (
    <QinghengRoot style={{ height: '100%' }}>
      <div
        data-testid="controlled-browser-live-panel"
        style={{
          display: 'flex',
          flexDirection: 'column',
          height: '100%',
          background: 'var(--q-surface-0)',
          color: 'var(--q-text-1)',
          fontSize: 13,
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            padding: '10px 14px',
            background: 'var(--q-surface-1)',
            borderBottom: '1px solid var(--q-line)',
          }}
        >
          <StatusDot
            tone={live.chromiumRunning ? 'ok' : 'idle'}
            label={
              live.chromiumRunning
                ? steps.length > 0
                  ? '网页操作就绪 · 实时同步'
                  : '网页操作环境已就绪'
                : '网页操作待命中'
            }
          />
          <Button size="sm" variant="secondary" icon="refresh" onClick={fetchLive}>
            刷新
          </Button>
        </div>

        {current ? (
          <>
            <div
              style={{
                padding: '10px 14px',
                borderBottom: '1px solid var(--q-line)',
                background: 'var(--q-surface-0)',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <Tag>{`步骤 #${current.step}`}</Tag>
                {current.autofilled ? <Tag icon="lock">统一认证已代填</Tag> : null}
                {current.blocked ? <Tag icon="alert">访问范围已拦截</Tag> : null}
                <span style={{ fontWeight: 600, color: 'var(--q-text-1)' }}>
                  {current.step_summary || current.action_type}
                </span>
              </div>
              {current.target_url ? (
                <div
                  className="q-subtle"
                  style={{
                    fontFamily: 'var(--q-font-mono)',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                  title={current.target_url}
                >
                  {current.target_url}
                </div>
              ) : null}
            </div>

            <div
              style={{
                padding: 12,
                background: 'var(--q-surface-2)',
                borderBottom: '1px solid var(--q-line)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                minHeight: 196,
                maxHeight: '50%',
                overflow: 'hidden',
              }}
            >
              {curImg ? (
                <img
                  src={curImg}
                  alt={current.step_summary || '网页步骤画面'}
                  onClick={() => setZoomStep(current)}
                  style={{
                    maxWidth: '100%',
                    maxHeight: '100%',
                    objectFit: 'contain',
                    borderRadius: 'var(--q-r-md)',
                    border: '1px solid var(--q-line)',
                    cursor: 'zoom-in',
                  }}
                />
              ) : (
                <div className="q-muted" style={{ textAlign: 'center', padding: 16 }}>
                  {current.blocked ? current.step_summary : '当前步骤暂无截图'}
                </div>
              )}
            </div>

            <div style={{ flex: 1, overflowY: 'auto', padding: '10px 12px 16px' }}>
              <div className="q-subtle" style={{ fontWeight: 500, padding: '2px 4px 8px' }}>
                {`操作时间线 · 共 ${steps.length} 步`}
              </div>
              <div role="listbox" aria-label="网页操作步骤时间线" style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {orderedSteps.map((st, idx) => {
                  const isSel = current && current.step === st.step;
                  return (
                    <button
                      key={st.step}
                      type="button"
                      role="option"
                      aria-selected={isSel ? 'true' : 'false'}
                      onClick={() => actions.selectStep(st.step)}
                      onKeyDown={(e) => handleStepKeyDown(e, idx, orderedSteps)}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 8,
                        width: '100%',
                        padding: '8px 10px',
                        border: 0,
                        borderRadius: 'var(--q-r-md)',
                        cursor: 'pointer',
                        textAlign: 'left',
                        fontFamily: 'var(--q-font-sans)',
                        background: isSel ? 'var(--q-brand-subtle)' : 'transparent',
                        color: st.blocked ? 'var(--q-danger)' : 'var(--q-text-1)',
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div
                          style={{
                            fontSize: 13,
                            fontWeight: isSel ? 600 : 500,
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                          }}
                        >
                          {`#${st.step} ${st.step_summary || st.action_type}`}
                        </div>
                        {st.target_url ? (
                          <div
                            className="q-subtle"
                            style={{
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {st.target_url}
                          </div>
                        ) : null}
                      </div>
                      <span className="q-subtle" style={{ flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>
                        {st.created_at ? fmtTime(st.created_at) : ''}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </>
        ) : (
          <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
            <EmptyState
              icon="globe"
              title="等待网页操作指令"
              desc="在左侧对话框输入如“打开百度帮我搜索……”后，此处将实时展示每一步网页画面与操作标记。"
            />
          </div>
        )}

        <Modal
          open={Boolean(zoomStep)}
          size="l"
          title={zoomStep ? `步骤 #${zoomStep.step} · ${zoomStep.step_summary || zoomStep.action_type || '画面检视'}` : '画面检视'}
          dismissible
          onClose={() => setZoomStep(null)}
        >
          {zoomStep && frameSrc(zoomStep) ? (
            <div style={{ display: 'flex', justifyContent: 'center' }}>
              <img
                src={frameSrc(zoomStep)}
                alt={zoomStep.step_summary || '网页步骤画面'}
                style={{
                  maxWidth: '100%',
                  maxHeight: '76vh',
                  objectFit: 'contain',
                  borderRadius: 'var(--q-r-md)',
                  border: '1px solid var(--q-line)',
                }}
              />
            </div>
          ) : null}
        </Modal>
      </div>
    </QinghengRoot>
  );
}
