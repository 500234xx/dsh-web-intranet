import React, { useEffect, useState } from 'react';
import { Segmented, detectHostTheme, instanceApiUrl } from '@dsh-web/ui';

const ALLOWED_GENERAL_ITEMS = [
  'appearance',
  'genui-cards',
  'font-size',
  'language',
  'transcript-view',
  'composer-enter',
  'shortcuts',
];

const APPEARANCE_ITEMS = [
  { value: 'light', label: '浅色', testId: 'theme-opt-light' },
  { value: 'dark', label: '深色', testId: 'theme-opt-dark' },
];

const GENUI_MODE_ITEMS = [
  { value: 'off', label: '按需', testId: 'genui-opt-off' },
  { value: 'mini', label: '精简', testId: 'genui-opt-mini' },
  { value: 'standard', label: '标准', testId: 'genui-opt-standard' },
  { value: 'plus', label: '全量', testId: 'genui-opt-plus' },
];

const GENUI_MODE_HINTS = {
  off: '按需省流（默认）：卡片渲染器常驻就绪，仅在绘制交互图表/数据看板时自动加载规范，日常问答零上下文占用',
  mini: '每轮常驻注入基础表格、表单与轻量数据概览卡规范，保持回答紧凑',
  standard: '每轮常驻注入 12 类统计图表、数据看板、对比卡与筛选测算规范',
  plus: '每轮常驻注入全部交互图表、数据看板与低代码扩展表单控件规范',
};

export function readRawThemePreference(themeSvc, snapOverride) {
  const snap = snapOverride !== undefined ? snapOverride : themeSvc?.getTheme?.();
  if (typeof snap === 'string' && snap) return snap;
  if (snap && typeof snap === 'object') {
    if (typeof snap.preference === 'string' && snap.preference) return snap.preference;
    if (snap.active && typeof snap.active.id === 'string' && snap.active.id) return snap.active.id;
  }
  return '';
}

export function normalizeThemePreference(themeSvc, snapOverride) {
  if (!themeSvc || typeof themeSvc.getTheme !== 'function') {
    return detectHostTheme() === 'dark' ? 'dark' : 'light';
  }
  const raw = readRawThemePreference(themeSvc, snapOverride);
  if (raw === 'light' || raw === 'dark') {
    return raw;
  }
  if (typeof themeSvc.setTheme === 'function') {
    try {
      themeSvc.setTheme('light');
    } catch {
      // ignore invalid or unavailable theme write
    }
  }
  return 'light';
}

function AppearancePreferenceRow({ themeService, subscribeTheme }) {
  const [mode, setMode] = useState(() => normalizeThemePreference(themeService));

  useEffect(() => {
    const synced = normalizeThemePreference(themeService);
    setMode(synced);
    if (typeof subscribeTheme !== 'function') return undefined;
    const off = subscribeTheme((snap) => {
      const next = normalizeThemePreference(themeService, snap);
      setMode(next);
    });
    return () => {
      if (typeof off === 'function') off();
    };
  }, [themeService, subscribeTheme]);

  const handleChange = (nextVal) => {
    const target = nextVal === 'dark' ? 'dark' : 'light';
    setMode(target);
    if (themeService && typeof themeService.setTheme === 'function') {
      try {
        themeService.setTheme(target);
      } catch {
        // ignore
      }
    }
  };

  return (
    <div className="dsh-st-appearance-row" data-testid="settings-appearance-row">
      <span className="dsh-st-appearance-label">外观</span>
      <Segmented
        items={APPEARANCE_ITEMS}
        value={mode}
        onChange={handleChange}
        testId="settings-appearance-segmented"
      />
    </div>
  );
}

function GenuiCardsPreferenceRow() {
  const [available, setAvailable] = useState(false);
  const [mode, setMode] = useState('off');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    let alive = true;
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    fetch(instanceApiUrl('api/dsh-genui/prompt'), {
      credentials: 'same-origin',
      signal: controller?.signal,
    })
      .then((resp) => {
        if (!resp.ok) return null;
        return resp.json();
      })
      .then((data) => {
        if (!alive || !data || typeof data !== 'object') return;
        const m = typeof data.mode === 'string' && GENUI_MODE_HINTS[data.mode] ? data.mode : 'off';
        setMode(m);
        setAvailable(true);
      })
      .catch(() => {
        // 插件未启用或暂未就绪时不展示该行
      });
    return () => {
      alive = false;
      controller?.abort();
    };
  }, []);

  if (!available) return null;

  const handleChange = async (nextVal) => {
    const target = GENUI_MODE_HINTS[nextVal] ? nextVal : 'off';
    const prev = mode;
    setMode(target);
    setSaving(true);
    setErrorMsg('');
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-genui/prompt'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ mode: target, showPromptToggle: false }),
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const saved = await resp.json().catch(() => null);
      const finalMode = saved && GENUI_MODE_HINTS[saved.mode] ? saved.mode : target;
      setMode(finalMode);
      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent('dsh-genui-prompt-state', {
            detail: { mode: finalMode, showPromptToggle: false },
          }),
        );
      }
    } catch {
      setMode(prev);
      setErrorMsg('保存失败，请稍后重试');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="dsh-st-appearance-row dsh-st-pref-row" data-testid="settings-genui-row">
      <div className="dsh-st-pref-meta">
        <span className="dsh-st-appearance-label">对话可视化卡片</span>
        <span className="dsh-st-pref-hint" data-testid="settings-genui-hint">
          {errorMsg || GENUI_MODE_HINTS[mode]}
        </span>
      </div>
      <div style={{ opacity: saving ? 0.65 : 1, flexShrink: 0 }}>
        <Segmented
          items={GENUI_MODE_ITEMS}
          value={mode}
          onChange={handleChange}
          testId="settings-genui-segmented"
        />
      </div>
    </div>
  );
}

export function GeneralSection({ renderSlot, themeService, subscribeTheme }) {
  return (
    <div className="dsh-st-general" data-testid="dsh-general-settings">
      {ALLOWED_GENERAL_ITEMS.map((id) => (
        <div key={id} className="dsh-st-item-group" data-general-item={id}>
          {id === 'appearance' ? (
            <AppearancePreferenceRow themeService={themeService} subscribeTheme={subscribeTheme} />
          ) : id === 'genui-cards' ? (
            <GenuiCardsPreferenceRow />
          ) : (
            renderSlot('settings.general.item', {}, { only: id })
          )}
        </div>
      ))}
    </div>
  );
}
