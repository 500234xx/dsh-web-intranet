import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Button,
  EmptyState,
  Field,
  Input,
  Modal,
  QinghengRoot,
  Segmented,
  Tag,
  Textarea,
  fmtTime,
  instanceApiUrl,
  peekSwrCache,
  platformFetch,
  resolveActivePresetMeta,
  stripPtcSuffix,
  swrFetch,
  useToast,
} from '@dsh-web/ui';
import { PBASE, useIdentity } from './identity.js';

const SWR_RUNTIME_KEY = 'cmdk:runtime-state';

const DEFAULT_FEEDBACK_CATEGORIES = [
  { value: 'quality', label: '回答质量' },
  { value: 'feature', label: '功能建议' },
  { value: 'bug', label: '异常报错' },
  { value: 'other', label: '其他问题' },
];

const DEFAULT_FEEDBACK_STATUSES = [
  { value: 'open', label: '待处理' },
  { value: 'in_progress', label: '处理中' },
  { value: 'resolved', label: '已解决' },
  { value: 'closed', label: '已关闭' },
];


function isRawSessionId(text) {
  return /^session-[a-z0-9_-]+$/i.test(String(text || '').trim());
}

function readDomSessionTitle(sessionId) {
  if (typeof document === 'undefined' || !sessionId) return '';
  try {
    const escaped = typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(sessionId) : sessionId;
    const row = document.querySelector(`[data-row-key="session:${escaped}"]`);
    if (row) {
      const txt = String(row.textContent || '').replace(/\s+/g, ' ').trim();
      if (txt && !isRawSessionId(txt)) return txt;
    }
  } catch {
    // ignore selector errors
  }
  return '';
}

function detectActiveSessionContext(sessions) {
  let sessionId = '';
  let sessionTitle = '';
  let presetId = '';
  try {
    const byId = sessions?.list?.getSnapshot?.()?.byId || {};
    const mainActive = Object.values(byId).find(
      (s) => s && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0,
    );
    if (mainActive && mainActive.id) {
      sessionId = String(mainActive.id);
      const rawTitle = String(
        mainActive.title ||
          mainActive.name ||
          mainActive.summary ||
          mainActive.projectionValues?.title ||
          '',
      ).trim();
      if (rawTitle && !isRawSessionId(rawTitle)) {
        sessionTitle = rawTitle;
      }
      const rawPreset =
        mainActive.projectionValues?.agentPreset ||
        mainActive.agentPreset ||
        mainActive.presetId ||
        '';
      if (rawPreset) presetId = stripPtcSuffix(rawPreset);
    }
  } catch {
    // ignore
  }

  if (typeof window !== 'undefined') {
    const presetMap = window.__dshSessionPresetMap;
    if (!presetId && sessionId && presetMap && typeof presetMap.get === 'function') {
      const mapped = presetMap.get(sessionId);
      if (mapped) presetId = stripPtcSuffix(mapped);
    }
    if (typeof document !== 'undefined' && !presetId) {
      const badge = document.querySelector('[data-active-preset-id]');
      if (badge) {
        const attr = badge.getAttribute('data-active-preset-id');
        if (attr) presetId = stripPtcSuffix(attr);
      }
    }
  }

  if (!sessionTitle && sessionId) {
    sessionTitle = readDomSessionTitle(sessionId);
  }

  return {
    sessionId,
    sessionTitle,
    presetId: stripPtcSuffix(presetId || 'standard'),
  };
}

function formatSessionDisplayTitle(sessionId, sessionTitle) {
  const cleanTitle = String(sessionTitle || '').trim();
  if (cleanTitle && !isRawSessionId(cleanTitle)) {
    return cleanTitle.length > 22 ? `${cleanTitle.slice(0, 22)}…` : cleanTitle;
  }
  return sessionId ? '当前对话' : '';
}

function FeedbackModalInner({ open, onClose, sessions }) {
  const toast = useToast();
  const { inspectCtx } = useIdentity();
  const inspectActive = Boolean(inspectCtx?.active);

  const [tab, setTab] = useState('submit'); // 'submit' | 'history'
  const [category, setCategory] = useState('quality');
  const [content, setContent] = useState('');
  const [errorSummary, setErrorSummary] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [ctxMeta, setCtxMeta] = useState({
    sessionId: '',
    sessionTitle: '',
    presetId: 'standard',
  });
  const [runtimeData, setRuntimeData] = useState(() => peekSwrCache(SWR_RUNTIME_KEY) || null);

  const [historyList, setHistoryList] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [categories, setCategories] = useState(DEFAULT_FEEDBACK_CATEGORIES);
  const [statuses, setStatuses] = useState(DEFAULT_FEEDBACK_STATUSES);

  const loadHistory = useCallback(async () => {
    setLoadingHistory(true);
    setHistoryError('');
    try {
      const res = await platformFetch(PBASE, '/api/feedback/mine');
      const items = Array.isArray(res?.tickets) ? res.tickets : Array.isArray(res) ? res : [];
      setHistoryList(items);
      if (Array.isArray(res?.categories) && res.categories.length) {
        setCategories(res.categories);
        setCategory((prev) =>
          res.categories.some((c) => c && c.value === prev) ? prev : String(res.categories[0].value || 'quality'),
        );
      }
      if (Array.isArray(res?.statuses) && res.statuses.length) setStatuses(res.statuses);
    } catch (err) {
      const msg = err?.message || '加载反馈记录失败';
      setHistoryError(msg);
      if (toast) toast(msg, 'danger');
    } finally {
      setLoadingHistory(false);
    }
  }, [toast]);

  useEffect(() => {
    if (!open) return;
    setCtxMeta(detectActiveSessionContext(sessions));
    void swrFetch(
      SWR_RUNTIME_KEY,
      async () => {
        const r = await fetch(instanceApiUrl('api/dsh-web-market/runtime-state'), {
          credentials: 'same-origin',
        });
        if (!r.ok) throw new Error('runtime-state failed');
        return r.json();
      },
      20000,
      { onRevalidate: setRuntimeData },
    )
      .then((d) => {
        if (d) setRuntimeData(d);
      })
      .catch(() => {});
    void loadHistory();
  }, [open, sessions, loadHistory]);

  const activeEmployee = useMemo(
    () => resolveActivePresetMeta(ctxMeta.presetId, runtimeData),
    [ctxMeta.presetId, runtimeData],
  );
  const employeeDisplayName = activeEmployee.title;
  const sessionDisplayTitle = useMemo(
    () => formatSessionDisplayTitle(ctxMeta.sessionId, ctxMeta.sessionTitle),
    [ctxMeta.sessionId, ctxMeta.sessionTitle],
  );

  const handleSubmit = async () => {
    const trimmed = String(content || '').trim();
    if (!trimmed) {
      if (toast) toast('请填写具体问题描述或建议内容', 'danger');
      return;
    }
    if (inspectActive) {
      if (toast) toast('管理员只读巡检模式下不可代成员提交反馈', 'danger');
      return;
    }
    setSubmitting(true);
    try {
      await platformFetch(PBASE, '/api/feedback', {
        method: 'POST',
        body: {
          session_id: ctxMeta.sessionId || '',
          preset_id: activeEmployee.presetId || 'standard',
          category,
          content: trimmed,
          error_summary: String(errorSummary || '').trim(),
        },
      });
      if (toast) toast('反馈已提交，感谢您的宝贵意见');
      setContent('');
      setErrorSummary('');
      setTab('history');
      void loadHistory();
    } catch (err) {
      if (toast) toast(err.message || '提交反馈失败，请稍后重试', 'danger');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="问题反馈与建议"
      size="l"
      footer={
        tab === 'submit' ? (
          <>
            <Button variant="secondary" onClick={onClose}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={submitting}
              disabled={inspectActive || !String(content || '').trim()}
              data-testid="feedback-submit-btn"
              onClick={handleSubmit}
            >
              提交反馈
            </Button>
          </>
        ) : (
          <Button variant="secondary" onClick={onClose}>
            关闭
          </Button>
        )
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16, whiteSpace: 'normal' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <Segmented
            value={tab}
            onChange={setTab}
            items={[
              { value: 'submit', label: '提交新反馈' },
              { value: 'history', label: '我的反馈记录' },
            ]}
          />
          {tab === 'submit' ? (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <Tag tone="brand">当前员工：{employeeDisplayName}</Tag>
              {ctxMeta.sessionId ? (
                <Tag>关联会话：{sessionDisplayTitle}</Tag>
              ) : (
                <Tag>未绑定具体会话</Tag>
              )}
            </div>
          ) : null}
        </div>

        {tab === 'submit' ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <Field label="反馈类别">
              {categories.length ? (
                <Segmented value={category} onChange={setCategory} items={categories} />
              ) : (
                <div className="q-subtle">正在读取反馈分类…</div>
              )}
            </Field>
            <Field label="问题描述或改进建议" required>
              <Textarea
                rows={4}
                data-testid="feedback-content-input"
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder="请描述您遇到的问题现象、期望效果或改进建议…"
              />
            </Field>
            <Field label="异常提示摘要（选填）" hint="如有页面报错文字可粘贴在此处，便于快速排查">
              <Input
                data-testid="feedback-error-input"
                value={errorSummary}
                onChange={(e) => setErrorSummary(e.target.value)}
                placeholder="选填：粘贴异常或报错提示信息"
              />
            </Field>
          </div>
        ) : loadingHistory ? (
          <div className="q-subtle" style={{ padding: '24px 0', textAlign: 'center' }}>
            正在加载历史反馈记录…
          </div>
        ) : historyError ? (
          <EmptyState
            title="加载历史反馈记录失败"
            desc={historyError}
            action={
              <Button size="sm" variant="secondary" onClick={() => void loadHistory()}>
                重新加载
              </Button>
            }
          />
        ) : historyList.length === 0 ? (
          <EmptyState
            title="暂无历史反馈记录"
            desc="您提交的问题反馈与管理员处理回复将在此处集中展示。"
          />
        ) : (
          <div className="q-fb-history-list" data-testid="feedback-history-list">
            {historyList.map((item, idx) => {
              const replyText = String(item.admin_reply || '').trim();
              const statusRaw = String(item.status || '').toLowerCase();
              const statusLabel =
                item.status_label ||
                statuses.find((s) => s.value === statusRaw)?.label ||
                statusRaw;
              const categoryLabel =
                item.category_label ||
                categories.find((c) => c.value === item.category)?.label ||
                item.category ||
                '问题反馈';
              const tone = statusRaw === 'resolved' || statusRaw === 'closed' ? 'brand' : 'neutral';
              return (
                <div key={item.ticket_id || item.id || idx} className="q-fb-item">
                  <div className="q-fb-item__head">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <Tag tone={tone}>{statusLabel}</Tag>
                      <span style={{ fontWeight: 500, color: 'var(--q-text-1)' }}>{categoryLabel}</span>
                    </div>
                    <span className="q-subtle">{fmtTime(item.created_at || item.at)}</span>
                  </div>
                  <div className="q-fb-item__content">{item.content}</div>
                  {item.error_summary ? (
                    <div className="q-fb-item__err">异常摘要：{item.error_summary}</div>
                  ) : null}
                  {replyText ? (
                    <div className="q-fb-item__reply">
                      <span className="q-fb-item__reply-label">处理回复：</span>
                      <span>{replyText}</span>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </Modal>
  );
}

export function FeedbackModalHost({ sessions }) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onOpen = () => setOpen(true);
    window.addEventListener('dsh:open-feedback', onOpen);
    return () => window.removeEventListener('dsh:open-feedback', onOpen);
  }, []);

  if (!open) return null;

  return (
    <QinghengRoot overlay>
      <FeedbackModalInner open={open} onClose={() => setOpen(false)} sessions={sessions} />
    </QinghengRoot>
  );
}
