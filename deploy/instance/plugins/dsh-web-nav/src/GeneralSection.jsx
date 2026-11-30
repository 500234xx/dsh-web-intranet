import React, { useEffect, useState } from 'react';
import { Segmented, detectHostTheme } from '@dsh-web/ui';

const ALLOWED_GENERAL_ITEMS = [
  'appearance',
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

export function GeneralSection({ renderSlot, themeService, subscribeTheme }) {
  return (
    <div className="dsh-st-general" data-testid="dsh-general-settings">
      {ALLOWED_GENERAL_ITEMS.map((id) => (
        <div key={id} className="dsh-st-item-group" data-general-item={id}>
          {id === 'appearance' ? (
            <AppearancePreferenceRow themeService={themeService} subscribeTheme={subscribeTheme} />
          ) : (
            renderSlot('settings.general.item', {}, { only: id })
          )}
        </div>
      ))}
    </div>
  );
}
