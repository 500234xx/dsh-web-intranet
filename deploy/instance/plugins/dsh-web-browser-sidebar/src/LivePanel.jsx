import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, EmptyState, Modal, QinghengRoot, StatusDot, Tag, fmtTime } from '@dsh-web/ui';

const PBASE = '/services/platform';

const STEP_TOOL_LABELS = {
  browser_navigate: '打开网页',
  browser_navigate_back: '返回上一页',
  browser_navigate_forward: '前进下一页',
  browser_snapshot: '读取页面',
  browser_evaluate: '提取页面数据',
  browser_run_code: '执行页面操作',
  browser_click: '点击元素',
  browser_hover: '悬停元素',
  browser_drag: '拖拽元素',
  browser_type: '输入内容',
  browser_fill_form: '填写表单',
  browser_select_option: '选择下拉项',
  browser_press_key: '按键操作',
  browser_wait_for: '等待页面响应',
  browser_take_screenshot: '截取当前画面',
  browser_tabs: '切换网页标签',
  browser_tab_list: '查看网页标签',
  browser_tab_new: '新建网页标签',
  browser_tab_select: '切换网页标签',
  browser_tab_close: '关闭网页标签',
  browser_file_upload: '上传页面文件',
  browser_handle_dialog: '处理页面弹窗',
  browser_close: '关闭网页',
  browser_resize: '调整页面视口',
  browser_console_messages: '读取页面日志',
  browser_network_requests: '读取页面请求',
  browser_guard: '安全访问拦截',
};

function localizeStepLabel(step) {
  if (!step) return '网页操作';
  const raw = String(step.step_summary || step.action_type || '').trim();
  if (!raw) return '网页操作';

  const stripped = raw
    .replace(/^#\d+\s*/, '')
    .replace(/\bmcp__browser__/gi, '')
    .replace(/\s*\[ref=[^\]]+\]/gi, '')
    .replace(/\s*\(ref=[^)]+\)/gi, '');

  const lower = stripped.toLowerCase();
  if (STEP_TOOL_LABELS[lower]) {
    return STEP_TOOL_LABELS[lower];
  }

  const replaced = stripped.replace(/\bbrowser_[a-z0-9_]+\b/gi, (match) => {
    const key = match.toLowerCase();
    return STEP_TOOL_LABELS[key] || '网页操作';
  });

  return replaced.trim() || '网页操作';
}

function extractStepHostname(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s || s === 'about:blank') return '';
  try {
    const u = new URL(s);
    if (u.protocol === 'http:' || u.protocol === 'https:') {
      return u.hostname.toLowerCase();
    }
  } catch {
    // ignore malformed url
  }
  return '';
}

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
    const intervalMs = live.chromiumRunning ? 1500 : 8000;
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

  // 计算相邻两步之间的站点域名（hostname）切换，供当前步抬头与时间线高亮提示
  const switchedHostByStep = useMemo(() => {
    const map = new Map();
    let prevHost = '';
    for (const st of steps) {
      const host = extractStepHostname(st && st.target_url);
      if (!host) continue;
      if (prevHost && host !== prevHost) {
        map.set(st.step, host);
      }
      prevHost = host;
    }
    return map;
  }, [steps]);

  const current =
    (selectedStep != null && steps.find((s) => s.step === selectedStep)) ||
    (steps.length ? steps[steps.length - 1] : null);
  const curImg = frameSrc(current);
  const currentLabel = current ? localizeStepLabel(current) : '';
  const currentSwitchedHost = current ? switchedHostByStep.get(current.step) || '' : '';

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
                {current.autofilled ? <Tag icon="lock">自动登录已代填</Tag> : null}
                {current.blocked ? <Tag icon="alert">访问范围已拦截</Tag> : null}
                {currentSwitchedHost ? (
                  <Tag icon="globe">{`已切换至 ${currentSwitchedHost}`}</Tag>
                ) : null}
                <span style={{ fontWeight: 600, color: 'var(--q-text-1)' }}>{currentLabel}</span>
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
                  alt={currentLabel || '网页步骤画面'}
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
                  {current.blocked ? currentLabel : '当前步骤暂无截图'}
                </div>
              )}
            </div>

            <div style={{ flex: 1, overflowY: 'auto', padding: '10px 12px 16px' }}>
              <div className="q-subtle" style={{ fontWeight: 500, padding: '2px 4px 8px' }}>
                {`操作时间线 · 共 ${steps.length} 步`}
              </div>
              <div
                role="listbox"
                aria-label="网页操作步骤时间线"
                style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
              >
                {orderedSteps.map((st, idx) => {
                  const isSel = current && current.step === st.step;
                  const stepLabel = localizeStepLabel(st);
                  const switchedHost = switchedHostByStep.get(st.step) || '';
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
                      <div style={{ minWidth: 0, flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <span
                            style={{
                              fontSize: 13,
                              fontWeight: isSel ? 600 : 500,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {`#${st.step} ${stepLabel}`}
                          </span>
                          {switchedHost ? (
                            <Tag icon="globe">{`已切换至 ${switchedHost}`}</Tag>
                          ) : null}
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
          title={zoomStep ? `步骤 #${zoomStep.step} · ${localizeStepLabel(zoomStep)}` : '画面检视'}
          dismissible
          onClose={() => setZoomStep(null)}
        >
          {zoomStep && frameSrc(zoomStep) ? (
            <div style={{ display: 'flex', justifyContent: 'center' }}>
              <img
                src={frameSrc(zoomStep)}
                alt={localizeStepLabel(zoomStep)}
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
