import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  EmptyState,
  Icon,
  Modal,
  QinghengRoot,
  StatusDot,
  Tag,
  fmtTime,
  instanceApiUrl,
  submitComposerInput,
  useToast,
} from '@dsh-web/ui';

const PBASE = '/services/platform';
const DEFAULT_VIEWPORT = { width: 1280, height: 800 };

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
  waiting_user_login: '等待人工登录',
  user_login_resumed: '已完成人工登录，继续任务',
};

const SPECIAL_NAV_KEYS = new Set([
  'Enter',
  'Tab',
  'Backspace',
  'Delete',
  'Escape',
  'ArrowLeft',
  'ArrowRight',
  'ArrowUp',
  'ArrowDown',
  'Home',
  'End',
  'PageUp',
  'PageDown',
]);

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
    return instanceApiUrl(`api/dsh-web-browser/frame?file=${encodeURIComponent(step.local_file)}`);
  }
  if (step.frame_id) {
    return `${PBASE}/api/me/browser-frames/${step.frame_id}.png`;
  }
  return '';
}

function InteractiveLoginView({ loginPause, onResumed }) {
  const toast = useToast();
  const [frame, setFrame] = useState({
    imageSrc: '',
    url: loginPause?.url || '',
    title: loginPause?.title || '',
    viewport: loginPause?.viewport || DEFAULT_VIEWPORT,
  });
  const [canvasFocused, setCanvasFocused] = useState(false);
  const [resuming, setResuming] = useState(false);

  const imgRef = useRef(null);
  const inputBridgeRef = useRef(null);
  const frameInflightRef = useRef(false);
  const composingRef = useRef(false);
  const lastMoveAtRef = useRef(0);
  const lastWheelAtRef = useRef(0);

  const pullInteractFrame = useCallback(async () => {
    if (frameInflightRef.current) return;
    if (typeof document !== 'undefined' && document.hidden) return;
    frameInflightRef.current = true;
    try {
      const r = await fetch(instanceApiUrl('api/dsh-web-browser/interact/frame'), {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (!r.ok) return;
      const data = await r.json();
      if (data && data.image_b64) {
        const mime = data.mime || 'image/jpeg';
        setFrame((prev) => ({
          imageSrc: `data:${mime};base64,${data.image_b64}`,
          url: data.url || prev.url,
          title: data.title || prev.title,
          viewport:
            data.viewport && data.viewport.width && data.viewport.height
              ? data.viewport
              : prev.viewport,
        }));
      }
    } catch {
      // ignore transient frame error
    } finally {
      frameInflightRef.current = false;
    }
  }, []);

  useEffect(() => {
    void pullInteractFrame();
    const timer = setInterval(() => {
      void pullInteractFrame();
    }, 250);
    return () => {
      clearInterval(timer);
    };
  }, [pullInteractFrame]);

  // 发送本机交互事件（严守零按键日志死命令：不在前端状态、属性或控制台记录任何按键与文本！）
  const postInteractEvent = useCallback(
    async (payload, refreshSoon = false) => {
      try {
        await fetch(instanceApiUrl('api/dsh-web-browser/interact/event'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify(payload),
        });
        if (refreshSoon) {
          setTimeout(() => {
            void pullInteractFrame();
          }, 80);
        }
      } catch {
        // ignore transient input error without logging payload
      }
    },
    [pullInteractFrame],
  );

  const mapPointerToViewport = useCallback(
    (clientX, clientY) => {
      const imgEl = imgRef.current;
      const vp = frame.viewport || DEFAULT_VIEWPORT;
      if (!imgEl) return { x: 0, y: 0 };
      const rect = imgEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return { x: 0, y: 0 };
      const scaleX = vp.width / rect.width;
      const scaleY = vp.height / rect.height;
      const x = Math.max(0, Math.min(vp.width - 1, Math.round((clientX - rect.left) * scaleX)));
      const y = Math.max(0, Math.min(vp.height - 1, Math.round((clientY - rect.top) * scaleY)));
      return { x, y };
    },
    [frame.viewport],
  );

  const focusInputBridge = () => {
    if (inputBridgeRef.current) {
      inputBridgeRef.current.focus({ preventScroll: true });
    }
  };

  const handleCanvasClick = (e) => {
    e.preventDefault();
    focusInputBridge();
    const pt = mapPointerToViewport(e.clientX, e.clientY);
    void postInteractEvent(
      {
        kind: e.detail >= 2 ? 'dblclick' : 'click',
        x: pt.x,
        y: pt.y,
        button: 'left',
        shiftKey: e.shiftKey,
        altKey: e.altKey,
        ctrlKey: e.ctrlKey,
        metaKey: e.metaKey,
      },
      true,
    );
  };

  const handleCanvasContextMenu = (e) => {
    e.preventDefault();
    focusInputBridge();
    const pt = mapPointerToViewport(e.clientX, e.clientY);
    void postInteractEvent(
      {
        kind: 'click',
        x: pt.x,
        y: pt.y,
        button: 'right',
        shiftKey: e.shiftKey,
        altKey: e.altKey,
        ctrlKey: e.ctrlKey,
        metaKey: e.metaKey,
      },
      true,
    );
  };

  const handleCanvasMouseMove = (e) => {
    const now = Date.now();
    if (now - lastMoveAtRef.current < 120) return;
    lastMoveAtRef.current = now;
    const pt = mapPointerToViewport(e.clientX, e.clientY);
    void postInteractEvent({
      kind: 'mousemove',
      x: pt.x,
      y: pt.y,
    });
  };

  const handleCanvasWheel = (e) => {
    const now = Date.now();
    if (now - lastWheelAtRef.current < 45) return;
    lastWheelAtRef.current = now;
    const pt = mapPointerToViewport(e.clientX, e.clientY);
    void postInteractEvent(
      {
        kind: 'wheel',
        x: pt.x,
        y: pt.y,
        deltaX: Math.round(e.deltaX),
        deltaY: Math.round(e.deltaY),
      },
      true,
    );
  };

  const handleBridgeKeyDown = (e) => {
    if (e.nativeEvent?.isComposing || composingRef.current || e.keyCode === 229) {
      return;
    }

    const lowerKey = String(e.key || '').toLowerCase();
    if ((e.ctrlKey || e.metaKey) && lowerKey === 'v') {
      return;
    }
    if ((e.ctrlKey || e.metaKey) && lowerKey === 'a') {
      e.preventDefault();
      e.stopPropagation();
      if (inputBridgeRef.current) inputBridgeRef.current.value = '';
      void postInteractEvent({ kind: 'key', key: 'a', selectAll: true }, true);
      return;
    }

    if (SPECIAL_NAV_KEYS.has(e.key)) {
      e.preventDefault();
      e.stopPropagation();
      if (inputBridgeRef.current) inputBridgeRef.current.value = '';
      void postInteractEvent(
        {
          kind: 'key',
          key: e.key,
          code: e.code || '',
          shiftKey: e.shiftKey,
          altKey: e.altKey,
          ctrlKey: e.ctrlKey,
          metaKey: e.metaKey,
        },
        true,
      );
      return;
    }

    if (e.key && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      e.stopPropagation();
      if (inputBridgeRef.current) inputBridgeRef.current.value = '';
      void postInteractEvent(
        {
          kind: 'key',
          key: e.key,
          code: e.code || '',
          shiftKey: e.shiftKey,
        },
        true,
      );
    }
  };

  const handleCompositionStart = () => {
    composingRef.current = true;
  };

  const handleCompositionEnd = (e) => {
    composingRef.current = false;
    const committed = e.data || (inputBridgeRef.current ? inputBridgeRef.current.value : '');
    if (inputBridgeRef.current) inputBridgeRef.current.value = '';
    if (committed) {
      void postInteractEvent({ kind: 'text', text: committed }, true);
    }
  };

  const handlePaste = (e) => {
    e.preventDefault();
    e.stopPropagation();
    const pasted = e.clipboardData ? e.clipboardData.getData('text/plain') : '';
    if (inputBridgeRef.current) inputBridgeRef.current.value = '';
    if (pasted) {
      void postInteractEvent({ kind: 'text', text: pasted }, true);
    }
  };

  const handleBridgeChange = (e) => {
    if (composingRef.current) return;
    const raw = e.target.value;
    e.target.value = '';
    if (raw) {
      void postInteractEvent({ kind: 'text', text: raw }, true);
    }
  };

  const handleResumeClick = async () => {
    setResuming(true);
    try {
      const r = await fetch(instanceApiUrl('api/dsh-web-browser/interact/resume'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: '{}',
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (toast) toast((data && data.error) || '恢复任务失败，请重试', 'danger');
        setResuming(false);
        return;
      }
      setFrame((prev) => ({ ...prev, imageSrc: '' }));
      const turnRunning =
        typeof document !== 'undefined' && Boolean(document.querySelector('[data-chat-running]'));
      const autoSent = !turnRunning
        ? submitComposerInput('我已完成页面登录，请继续执行刚才的网页任务。', { onlyIfEmpty: true })
        : false;
      if (toast) {
        toast(
          autoSent
            ? '已完成登录接管，正在自动继续执行网页任务'
            : '已恢复自动操作，智能体将继续执行任务',
        );
      }
      onResumed(data);
    } catch {
      if (toast) toast('恢复任务请求异常，请稍后重试', 'danger');
      setResuming(false);
    }
  };

  const displayUrl = frame.url || loginPause?.url || '';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      <div
        data-testid="browser-login-pause-banner"
        style={{
          padding: '12px 14px',
          background: 'var(--q-warning-subtle)',
          borderBottom: '1px solid var(--q-line-strong)',
          display: 'flex',
          flexDirection: 'column',
          gap: 10,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
          <Icon
            name="alert"
            size={16}
            style={{ color: 'var(--q-warning)', marginTop: 2, flexShrink: 0 }}
          />
          <div style={{ minWidth: 0, flex: 1, display: 'flex', flexDirection: 'column', gap: 4 }}>
            <div style={{ fontWeight: 600, color: 'var(--q-text-1)', lineHeight: '20px' }}>
              检测到登录页，请直接在下方画面点击输入账号密码或扫码登录
            </div>
            {displayUrl ? (
              <div
                className="q-subtle"
                style={{
                  fontFamily: 'var(--q-font-mono)',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
                title={displayUrl}
              >
                {displayUrl}
              </div>
            ) : null}
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
          <span className="q-subtle">
            {canvasFocused ? '画布已激活，支持键盘输入、中文输入法与粘贴' : '点击下方网页输入框即可直接输入'}
          </span>
          <Button
            variant="primary"
            size="sm"
            icon="check"
            busy={resuming}
            data-testid="browser-login-resume-btn"
            onClick={handleResumeClick}
          >
            我已登录，继续任务
          </Button>
        </div>
      </div>

      <div
        style={{
          flex: 1,
          minHeight: 0,
          overflowY: 'auto',
          overscrollBehavior: 'contain',
          padding: 12,
          background: 'var(--q-surface-2)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 8,
        }}
      >
        <div
          data-testid="browser-interact-canvas"
          role="application"
          aria-label="登录页实时交互画布"
          onClick={handleCanvasClick}
          onContextMenu={handleCanvasContextMenu}
          onMouseMove={handleCanvasMouseMove}
          onWheel={handleCanvasWheel}
          style={{
            position: 'relative',
            width: '100%',
            borderRadius: 'var(--q-r-md)',
            overflow: 'hidden',
            border: canvasFocused ? '1.5px solid var(--q-brand)' : '1px solid var(--q-line-strong)',
            boxShadow: canvasFocused ? 'var(--q-focus)' : 'var(--q-shadow-pop)',
            background: 'var(--q-surface-0)',
            cursor: 'pointer',
          }}
        >
          <input
            ref={inputBridgeRef}
            type="text"
            aria-label="登录页实时键盘输入通道"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="off"
            spellCheck={false}
            onFocus={() => setCanvasFocused(true)}
            onBlur={() => setCanvasFocused(false)}
            onKeyDown={handleBridgeKeyDown}
            onCompositionStart={handleCompositionStart}
            onCompositionEnd={handleCompositionEnd}
            onPaste={handlePaste}
            onChange={handleBridgeChange}
            style={{
              position: 'absolute',
              left: 0,
              top: 0,
              width: 1,
              height: 1,
              opacity: 0,
              border: 0,
              padding: 0,
              margin: 0,
              pointerEvents: 'none',
            }}
          />
          {frame.imageSrc ? (
            <img
              ref={imgRef}
              src={frame.imageSrc}
              alt={frame.title || '登录页实时画面'}
              draggable={false}
              style={{
                width: '100%',
                height: 'auto',
                display: 'block',
                userSelect: 'none',
              }}
            />
          ) : (
            <div
              className="q-muted"
              style={{
                minHeight: 220,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                padding: 24,
              }}
            >
              正在连接本机登录画面…
            </div>
          )}
        </div>
        <div className="q-subtle" style={{ textAlign: 'center', padding: '2px 8px' }}>
          登录操作仅在您的浏览器与个人隔离容器间实时传输，平台绝不保存或记录任何账号密码。
        </div>
      </div>
    </div>
  );
}

export function LivePanel({ sessionId, useStore, actions }) {
  const selectedStep = useStore((s) => s.selectedStep);
  const [live, setLive] = useState({
    status: 'idle',
    chromiumRunning: false,
    steps: [],
    loginPause: {
      active: false,
      url: '',
      title: '',
      viewport: DEFAULT_VIEWPORT,
    },
    loading: true,
  });
  const [zoomStep, setZoomStep] = useState(null);

  const applyStatusData = useCallback((data) => {
    const lp = (data && data.login_pause) || {};
    setLive({
      status: String((data && data.status) || 'idle'),
      chromiumRunning: Boolean(data && data.chromiumRunning),
      steps: Array.isArray(data && data.steps) ? data.steps : [],
      loginPause: {
        active: Boolean(lp.active),
        url: String(lp.url || ''),
        title: String(lp.title || ''),
        viewport:
          lp.viewport && lp.viewport.width && lp.viewport.height
            ? lp.viewport
            : DEFAULT_VIEWPORT,
      },
      loading: false,
    });
  }, []);

  const fetchStatus = useCallback(async () => {
    if (typeof document !== 'undefined' && document.hidden) return;
    try {
      const q = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : '';
      const r = await fetch(instanceApiUrl(`api/dsh-web-browser/status${q}`), {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (r.ok) {
        const data = await r.json();
        applyStatusData(data);
        return;
      }
    } catch {
      // ignore transient poll failure
    }
    setLive((prev) => ({ ...prev, loading: false }));
  }, [sessionId, applyStatusData]);

  useEffect(() => {
    if (sessionId) {
      fetch(instanceApiUrl('api/dsh-web-browser/active-session'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId }),
      }).catch(() => {});
    }
    void fetchStatus();
  }, [sessionId, fetchStatus]);

  useEffect(() => {
    const intervalMs = live.chromiumRunning || live.loginPause.active ? 1500 : 6000;
    const timer = setInterval(() => {
      if (typeof document === 'undefined' || !document.hidden) {
        void fetchStatus();
      }
    }, intervalMs);

    const onVisibility = () => {
      if (!document.hidden) {
        void fetchStatus();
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
  }, [live.chromiumRunning, live.loginPause.active, fetchStatus]);

  const handleResumed = useCallback(
    (resumePayload) => {
      actions.selectStep(null);
      if (resumePayload && Array.isArray(resumePayload.steps)) {
        applyStatusData(resumePayload);
      } else {
        setLive((prev) => ({
          ...prev,
          loginPause: { ...prev.loginPause, active: false },
        }));
        void fetchStatus();
      }
    },
    [actions, applyStatusData, fetchStatus],
  );

  const steps = live.steps;
  const isWaitingLogin = Boolean(live.loginPause && live.loginPause.active);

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
          minHeight: 0,
          overflow: 'hidden',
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
            tone={isWaitingLogin ? 'warn' : live.chromiumRunning ? 'ok' : 'idle'}
            label={
              isWaitingLogin
                ? '等待人工登录 · 实时交互已开启'
                : live.chromiumRunning
                  ? steps.length > 0
                    ? '网页操作就绪 · 实时同步'
                    : '网页操作环境已就绪'
                  : '网页操作待命中'
            }
          />
          <Button size="sm" variant="secondary" icon="refresh" onClick={fetchStatus}>
            刷新
          </Button>
        </div>

        {isWaitingLogin ? (
          <InteractiveLoginView loginPause={live.loginPause} onResumed={handleResumed} />
        ) : current ? (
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
                {current.waiting_login ? <Tag icon="lock">等待人工登录</Tag> : null}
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

            <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', overscrollBehavior: 'contain', padding: '10px 12px 16px' }}>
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
              desc="在左侧对话框输入如“打开百度帮我搜索……”后，此处将实时展示每一步网页画面与操作标记；遇到需要登录的系统时可在此直接手动登录。"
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
