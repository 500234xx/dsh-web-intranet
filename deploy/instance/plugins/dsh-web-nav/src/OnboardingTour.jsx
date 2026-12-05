import React, { useCallback, useEffect, useState } from 'react';
import { Button, Icon, QinghengRoot } from '@dsh-web/ui';
import { useIdentity } from './identity.js';

const TOUR_STORAGE_KEY = 'dsh.onboarding.v2.done';

const TOUR_STEPS = [
  {
    key: 'employee-and-mode',
    stepLabel: '第 1 / 3 步',
    title: '选择专属数字员工与「极速 / 思考」模式',
    desc: '在对话首页点选公文成稿、表格对账、合同审校等专属数字员工；输入框左下方提供「极速 | 思考」胶囊，默认开启极速并发处理，复杂推演可一键切至思考模式。',
    icon: 'bolt',
    actionLabel: '回到对话首页',
    actionKind: 'home',
  },
  {
    key: 'library-and-trash',
    stepLabel: '第 2 / 3 步',
    title: '个人资料库在线编辑公文与 7 天回收站',
    desc: '点击左侧「资料库」即可在线预览与编辑 Word、Excel、PPT，支持 OFD 电子公文保真预览；删除文件自动进入 7 天防误删回收站，随时可一键原位恢复。',
    icon: 'book',
    actionLabel: '查看个人资料库',
    actionKind: 'library',
  },
  {
    key: 'toolbox-and-cmdk',
    stepLabel: '第 3 / 3 步',
    title: '工具箱启用办公能力与 Ctrl+K 全局直达',
    desc: '在左侧「工具箱」按需启用办公技能、插件与业务应用，也可在「我的工坊」组装个人数字员工；随时按下 Ctrl + K（或 Cmd + K）即可毫秒级搜索直达任意功能。',
    icon: 'toolbox',
    actionLabel: '查看工具箱',
    actionKind: 'toolbox',
  },
];

function isTourCompleted() {
  try {
    return localStorage.getItem(TOUR_STORAGE_KEY) === '1';
  } catch {
    return true;
  }
}

function markTourCompleted() {
  try {
    localStorage.setItem(TOUR_STORAGE_KEY, '1');
  } catch {
    // ignore storage errors
  }
}

export function OnboardingTour({ layout }) {
  const { inspectCtx } = useIdentity();
  const inspectActive = Boolean(inspectCtx?.active);

  const [open, setOpen] = useState(false);
  const [stepIdx, setStepIdx] = useState(0);

  useEffect(() => {
    if (inspectActive) {
      setOpen(false);
      return undefined;
    }
    let timer = null;
    if (!isTourCompleted()) {
      timer = setTimeout(() => {
        setStepIdx(0);
        setOpen(true);
      }, 900);
    }
    const onReplay = () => {
      setStepIdx(0);
      setOpen(true);
    };
    window.addEventListener('dsh:replay-onboarding', onReplay);
    return () => {
      if (timer) clearTimeout(timer);
      window.removeEventListener('dsh:replay-onboarding', onReplay);
    };
  }, [inspectActive]);

  const handleFinishOrSkip = useCallback(() => {
    markTourCompleted();
    setOpen(false);
  }, []);

  const handleStepAction = useCallback(
    (kind) => {
      try {
        if (kind === 'home') {
          if (layout?.closePanel) layout.closePanel();
          else if (layout?.selectPanel) layout.selectPanel(null);
        } else if (kind === 'library') {
          if (layout?.selectPanel) layout.selectPanel('dsh-web-library');
          else if (layout?.openPanel) layout.openPanel('dsh-web-library');
        } else if (kind === 'toolbox') {
          if (layout?.selectPanel) layout.selectPanel('dsh-web-market');
          else if (layout?.openPanel) layout.openPanel('dsh-web-market');
        }
      } catch {
        // ignore navigation errors
      }
    },
    [layout],
  );

  if (!open || inspectActive) return null;
  const step = TOUR_STEPS[stepIdx] || TOUR_STEPS[0];
  const isLast = stepIdx >= TOUR_STEPS.length - 1;

  return (
    <QinghengRoot>
      <div className="q-tour-float-wrap" data-testid="onboarding-tour-card">
        <div className="q-tour-card" role="dialog" aria-label="新手快速引导">
          <div className="q-tour-card__head">
            <span className="q-tour-card__badge">
              <Icon name={step.icon} size={14} />
              <span>30 秒快速上手 · {step.stepLabel}</span>
            </span>
            <button
              type="button"
              className="q-tour-card__skip"
              data-testid="onboarding-skip-btn"
              onClick={handleFinishOrSkip}
            >
              跳过引导
            </button>
          </div>

          <div className="q-tour-card__title">{step.title}</div>
          <div className="q-tour-card__desc">{step.desc}</div>

          <div className="q-tour-card__dots" aria-hidden="true">
            {TOUR_STEPS.map((s, idx) => (
              <span
                key={s.key}
                className={`q-tour-card__dot${idx === stepIdx ? ' active' : ''}`}
              />
            ))}
          </div>

          <div className="q-tour-card__foot">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => handleStepAction(step.actionKind)}
            >
              {step.actionLabel}
            </Button>
            <div style={{ display: 'flex', gap: 8 }}>
              {stepIdx > 0 ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setStepIdx((i) => Math.max(0, i - 1))}
                >
                  上一步
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="primary"
                data-testid="onboarding-next-btn"
                onClick={() => {
                  if (isLast) {
                    handleFinishOrSkip();
                  } else {
                    setStepIdx((i) => Math.min(TOUR_STEPS.length - 1, i + 1));
                  }
                }}
              >
                {isLast ? '开始使用' : '下一步'}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </QinghengRoot>
  );
}
