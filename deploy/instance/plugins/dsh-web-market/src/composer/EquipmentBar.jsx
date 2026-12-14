import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Icon,
  QinghengRoot,
  activatePanelById,
  instanceApiUrl,
  resolveActivePresetMeta,
  stripPtcSuffix,
  useToast,
} from '@dsh-web/ui';
import { MEETINGS_PANEL_ID } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  FALLBACK_CHAT_TIERS,
  getCurrentModelMode,
  getCurrentModelTierState,
  setCurrentModelMode,
  setCurrentModelTierState,
  syncBlankSessionPtcForMode,
} from '../session/startPresetSession.js';
import { MeetingMinutesDrawer } from './MeetingMinutesDrawer.jsx';
import {
  attachCitationToSession,
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

function isThinkingLikeTier(tier) {
  if (!tier || typeof tier !== 'object') return false;
  const effort = String(tier.reasoning_effort || '').trim().toLowerCase();
  if (tier.id === 'dsh-default' || tier.thinking_mode === 'enable' || (effort && effort !== 'none')) return true;
  return /思考|推理|深度/.test(`${tier.name || ''} ${tier.full_name || ''}`);
}

// 底栏 4 个跨数字员工高频按需工具（与上方数字员工严格正交，零重复冲突）
export const COMPOSER_QUICK_TOOLS = [
  {
    id: 'library',
    label: '引用资料库',
    icon: 'book',
    testId: 'composer-cite-library-btn',
    meta: '个人与共享知识',
    title: '从个人、共享或公司公共知识库引用文档作为本次问答依据',
  },
  {
    id: 'minutes',
    label: '记录会议',
    icon: 'recordCircle',
    testId: 'composer-scene-minutes-btn',
    meta: '录音转纪要',
    title: '打开会议录音与音频上传转写工作台，生成标准 Word 纪要',
  },
  {
    id: 'browser',
    label: '网页操作',
    icon: 'globe',
    testId: 'composer-browser-toggle-btn',
    meta: '受控浏览器',
    title: '开启受控浏览器访问内网门户与业务系统，遇登录页自动暂停由您右侧手登',
  },
  {
    id: 'mail',
    label: '内网邮箱',
    icon: 'mail',
    testId: 'composer-intranet-mail-btn',
    meta: '查信发信',
    title: '按需挂载内网邮箱收发查信能力；首次使用或未认证时自动弹出内网账号登录框',
    placeholder: '输入要查的发件人、主题关键词，或交代要整理、起草的内网邮件…',
  },
];

export function cleanToolTitle(m, fallback = '服务连接器') {
  if (!m) return fallback;
  if (m.id === 'browser') return '网页操作';
  if (m.id === 'platform') return '个人资料库检索';
  return String(m.title || m.id).trim();
}

function readActivePresetId(sessions, sessionId) {
  const byId =
    (sessions && sessions.list && sessions.list.getSnapshot && sessions.list.getSnapshot().byId) || {};
  const curSession =
    (sessionId && byId[sessionId]) ||
    Object.values(byId).find((s) => s && s.blank && ((s.retainedBy && s.retainedBy.mainView) || 0) > 0);
  const rawPreset =
    (curSession && curSession.projectionValues && curSession.projectionValues.agentPreset) || 'standard';
  return stripPtcSuffix(rawPreset);
}

function applyComposerPlaceholder(nextPlaceholder) {
  if (typeof document === 'undefined') return;
  const card =
    document.querySelector('[data-composer-card]') ||
    document.querySelector('[data-composer-seat]');
  if (!card) return;

  const phNodes = card.querySelectorAll('[data-composer-placeholder]');
  phNodes.forEach((node) => {
    if (nextPlaceholder) {
      node.setAttribute('data-scene-placeholder', nextPlaceholder);
    } else {
      node.removeAttribute('data-scene-placeholder');
    }
  });

  const ta = card.querySelector('textarea');
  if (ta) {
    if (ta.dataset.dshOrigPh === undefined) {
      ta.dataset.dshOrigPh = ta.getAttribute('placeholder') || '';
    }
    ta.setAttribute('placeholder', nextPlaceholder || ta.dataset.dshOrigPh || '');
  }

  const ce = card.querySelector('[contenteditable="true"]');
  if (ce) {
    if (ce.dataset.dshOrigAriaPh === undefined) {
      ce.dataset.dshOrigAriaPh = ce.getAttribute('aria-placeholder') || '';
    }
    if (nextPlaceholder) {
      ce.setAttribute('aria-placeholder', nextPlaceholder);
    } else if (ce.dataset.dshOrigAriaPh) {
      ce.setAttribute('aria-placeholder', ce.dataset.dshOrigAriaPh);
    } else {
      ce.removeAttribute('aria-placeholder');
    }
  }
}

function readSgccSsoStatus() {
  if (typeof document === 'undefined') return { mounted: false, loggedIn: false, label: '' };
  const btn =
    document.getElementById('dsh-sgcc-sso-auth-btn') ||
    document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
  if (!btn) return { mounted: false, loggedIn: false, label: '' };
  const txt = String(btn.textContent || '').trim();
  const titleAttr = String(btn.getAttribute('title') || '');
  const loggedIn =
    Boolean(btn.querySelector('.q-sgcc-dot--on, [data-status="on"]')) ||
    /已登录|已认证/.test(`${txt} ${titleAttr}`);
  return { mounted: true, loggedIn, label: txt };
}

function getTopBannerHeight() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return 0;
  try {
    const raw = getComputedStyle(document.documentElement).getPropertyValue('--q-top-banner-h');
    return Math.max(0, parseFloat(raw) || 0);
  } catch {
    return 0;
  }
}

function computeUpwardPopoverPos(anchorEl, popWidth = 256) {
  if (!anchorEl || typeof window === 'undefined') {
    return { left: 16, top: undefined, bottom: 80, maxHeight: 368, openUp: true };
  }
  const rect = anchorEl.getBoundingClientRect();
  const vh = window.innerHeight || 800;
  const vw = window.innerWidth || 1280;
  const topBannerH = getTopBannerHeight();
  const spaceBelow = vh - rect.bottom;
  const flipDown = rect.top < 360 && spaceBelow > rect.top;
  const openUp = !flipDown;
  const left = Math.max(8, Math.min(rect.left, vw - popWidth - 12));
  const maxHeight = openUp
    ? Math.min(368, Math.max(180, Math.floor(rect.top - topBannerH - 16)))
    : Math.min(368, Math.max(180, Math.floor(spaceBelow - 16)));
  return {
    left,
    top: openUp ? undefined : rect.bottom + 8,
    bottom: openUp ? vh - rect.top + 8 : undefined,
    maxHeight,
    openUp,
  };
}

function resolvePortalHost() {
  if (typeof document === 'undefined') return null;
  return document.getElementById('q-portal-host') || document.body;
}

function focusComposerEditor() {
  if (typeof document === 'undefined') return;
  const ce =
    document.querySelector('[data-composer-seat] [contenteditable="true"]') ||
    document.querySelector('[data-composer-card] [contenteditable="true"]');
  if (ce && typeof ce.focus === 'function') ce.focus();
}

function EquipmentBarInner({
  sessionId,
  inputActions,
  useInput,
  sessions,
  uiWorkspace,
  remote,
  layout,
  slots,
}) {
  const toast = useToast();
  const { presets, skills, mcps } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const [activePresetId, setActivePresetId] = useState(() => readActivePresetId(sessions, sessionId));

  const inputDraft =
    typeof useInput === 'function' ? useInput((s) => (s && typeof s.draft === 'string' ? s.draft : '')) : '';
  const inputPhase =
    typeof useInput === 'function' ? useInput((s) => (s && s.phase ? s.phase : 'plain')) : 'plain';
  const inputSnapshotRef = useRef({ draft: inputDraft, phase: inputPhase });
  inputSnapshotRef.current = { draft: inputDraft, phase: inputPhase };

  // 左侧折叠式动态模型档位胶囊与上拉菜单（单档位时自动隐去多余下拉选择器）
  const [modelMode, setModelMode] = useState(() => getCurrentModelMode());
  const [modelTiers, setModelTiers] = useState(() => {
    const snap = getCurrentModelTierState();
    return Array.isArray(snap.tiers) && snap.tiers.length > 0
      ? snap.tiers
      : FALLBACK_CHAT_TIERS; // 快速获取答案与日常办公 / 擅长复杂推理与深度分析
  });
  const [activeTierId, setActiveTierId] = useState(() => getCurrentModelTierState().tierId || 'dsh-fast');
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [modeMenuPos, setModeMenuPos] = useState({
    left: 0,
    top: undefined,
    bottom: 80,
    maxHeight: 368,
    openUp: true,
  });

  // 「更多」上拉菜单与内网统一认证实时状态
  const [moreOpen, setMoreOpen] = useState(false);
  const [moreView, setMoreView] = useState('main'); // 'main' | 'tools'
  const [morePos, setMorePos] = useState({
    left: 0,
    top: undefined,
    bottom: 80,
    maxHeight: 368,
    openUp: true,
  });
  const [ssoStatus, setSsoStatus] = useState(() => readSgccSsoStatus());

  // 独立「记录会议」工作台抽屉与大文件上传状态
  const [minutesOpen, setMinutesOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [density, setDensity] = useState('normal'); // 'normal' | 'compact' | 'tight'

  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);
  const uploadInputRef = useRef(null);
  const modeBtnRef = useRef(null);
  const modeMenuRef = useRef(null);
  const moreBtnRef = useRef(null);
  const moreMenuRef = useRef(null);

  // 订阅当前会话选中的数字员工（用于底栏内网邮箱/网页操作联动高亮）
  useEffect(() => {
    setActivePresetId(readActivePresetId(sessions, sessionId));
    if (!sessions || !sessions.list || !sessions.list.subscribe) return undefined;
    return sessions.list.subscribe(() => {
      const next = readActivePresetId(sessions, sessionId);
      setActivePresetId((prev) => (prev === next ? prev : next));
    });
  }, [sessions, sessionId]);

  const activePresetMeta = useMemo(
    () => resolveActivePresetMeta(activePresetId, presets),
    [activePresetId, presets],
  );
  const presetHasMail = useMemo(
    () =>
      Boolean(
        activePresetMeta &&
          Array.isArray(activePresetMeta.skills) &&
          activePresetMeta.skills.includes('sgcc-intranet-mail'),
      ),
    [activePresetMeta],
  );
  const presetHasBrowser = Boolean(activePresetMeta && activePresetMeta.playwright);

  // 将当前挂载会话的原生 Lexical inputActions 暴露至全局桥接对象，供会议实录插入与一键发起会话优先复用
  useEffect(() => {
    if (typeof window === 'undefined' || !inputActions) return undefined;
    const bridge = {
      sessionId: sessionId || '',
      inputActions,
      getDraft: () => inputSnapshotRef.current.draft,
      getPhase: () => inputSnapshotRef.current.phase,
    };
    window.__dshComposerInputBridge = bridge;
    return () => {
      if (window.__dshComposerInputBridge === bridge) {
        delete window.__dshComposerInputBridge;
      }
    };
  }, [sessionId, inputActions]);

  useEffect(() => () => {
    applyComposerPlaceholder('');
  }, []);

  // 实时同步隐藏的内网统一认证按钮状态（登录后「内网邮箱」与「更多 → 内网账号管理」立即亮绿点）
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    const syncSso = () => {
      const next = readSgccSsoStatus();
      setSsoStatus((prev) =>
        prev.mounted === next.mounted && prev.loggedIn === next.loggedIn && prev.label === next.label
          ? prev
          : next,
      );
    };
    syncSso();
    let btnObs = null;
    const attachBtnObserver = () => {
      const btn =
        document.getElementById('dsh-sgcc-sso-auth-btn') ||
        document.querySelector('[data-testid="composer-sgcc-sso-btn"]');
      if (btn && typeof MutationObserver !== 'undefined') {
        if (btnObs) btnObs.disconnect();
        btnObs = new MutationObserver(syncSso);
        btnObs.observe(btn, { attributes: true, childList: true, subtree: true, characterData: true });
        return true;
      }
      return false;
    };
    let timer = null;
    if (!attachBtnObserver()) {
      timer = window.setInterval(() => {
        syncSso();
        if (attachBtnObserver() && timer) {
          window.clearInterval(timer);
          timer = null;
        }
      }, 1500);
    }
    window.addEventListener('focus', syncSso);
    return () => {
      if (btnObs) btnObs.disconnect();
      if (timer) window.clearInterval(timer);
      window.removeEventListener('focus', syncSso);
    };
  }, []);

  // 标记宿主输入框底栏左侧槽位并监听可用宽度（676px 标准桌面卡片完整展示全部 4 个高频工具胶囊，仅右侧分屏窄栏时自动收纳）
  useEffect(() => {
    const barEl = barRef.current;
    if (!barEl || typeof window === 'undefined') return undefined;

    const cardEl =
      barEl.closest('[data-composer-card]') ||
      barEl.closest('[data-composer-seat]') ||
      barEl.parentElement;

    if (cardEl) {
      let cur = barEl.parentElement;
      let toolbarEl = null;
      let leftSlotEl = null;
      while (cur && cur !== cardEl) {
        const hasEditor = Boolean(
          cur.querySelector('[contenteditable="true"], [role="textbox"], textarea'),
        );
        if (hasEditor) break;
        leftSlotEl = toolbarEl || cur;
        toolbarEl = cur;
        cur = cur.parentElement;
      }
      if (toolbarEl) {
        toolbarEl.setAttribute('data-dsh-composer-toolbar', 'true');
        if (leftSlotEl && leftSlotEl !== toolbarEl) {
          leftSlotEl.setAttribute('data-dsh-composer-left', 'true');
        }
      }
    }

    const updateDensity = () => {
      const w = (cardEl && cardEl.clientWidth) || window.innerWidth || 1440;
      const next = w < 500 ? 'tight' : w < 610 ? 'compact' : 'normal';
      setDensity((prev) => (prev === next ? prev : next));
    };

    updateDensity();
    let ro = null;
    if (cardEl && typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(updateDensity);
      ro.observe(cardEl);
    }
    window.addEventListener('resize', updateDensity);
    return () => {
      if (ro) ro.disconnect();
      window.removeEventListener('resize', updateDensity);
    };
  }, []);

  // 初始化同步宿主当前动态模型档位列表，并监听全局「记录会议」唤起事件
  useEffect(() => {
    let cancelled = false;
    fetch(instanceApiUrl('api/dsh-web-market/model-mode'), { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data) return;
        const incomingTiers =
          Array.isArray(data.tiers) && data.tiers.length > 0 ? data.tiers : undefined;
        if (incomingTiers) {
          setModelTiers(incomingTiers);
        }
        const applied = setCurrentModelTierState({
          tierId: data.tierId || data.model || data.mode,
          mode: data.mode,
          ptcEnabled:
            typeof data.ptcEnabled === 'boolean' ? data.ptcEnabled : undefined,
          tiers: incomingTiers,
        });
        setActiveTierId(applied.tierId);
        setModelMode(applied.mode);
        void syncBlankSessionPtcForMode({ sessions, remote }, applied);
      })
      .catch(() => {});

    const onOpenMinutes = () => {
      if (layout && (typeof layout.selectPanel === 'function' || typeof layout.openPanel === 'function')) {
        activatePanelById(layout, MEETINGS_PANEL_ID);
      } else {
        setMinutesOpen(true);
      }
    };
    window.addEventListener('dsh:open-meeting-minutes', onOpenMinutes);
    return () => {
      cancelled = true;
      window.removeEventListener('dsh:open-meeting-minutes', onOpenMinutes);
    };
  }, [sessions, remote]);

  const handleSwitchModelTier = useCallback(
    async (tierOrId) => {
      setModeMenuOpen(false);
      const targetTier =
        typeof tierOrId === 'object' && tierOrId !== null
          ? tierOrId
          : modelTiers.find(
              (t) =>
                t.id === tierOrId ||
                (tierOrId === 'fast' && t.id === 'dsh-fast') ||
                (tierOrId === 'thinking' && t.id === 'dsh-default'),
            );
      if (!targetTier || !targetTier.id) return;
      if (targetTier.id === activeTierId) return;

      const prevState = getCurrentModelTierState();
      const prevTierId = activeTierId;
      const prevMode = modelMode;

      const optimistic = setCurrentModelTierState({
        tierId: targetTier.id,
        ptcEnabled: Boolean(targetTier.ptc_enabled),
        tiers: modelTiers,
      });
      setActiveTierId(optimistic.tierId);
      setModelMode(optimistic.mode);

      try {
        if (remote?.agentDefaultModel && typeof remote.agentDefaultModel.saveSelection === 'function') {
          await remote.agentDefaultModel.saveSelection({
            provider: 'intranet',
            model: targetTier.id,
          });
        }
        const resp = await fetch(instanceApiUrl('api/dsh-web-market/model-mode'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            tierId: targetTier.id,
            mode: optimistic.mode,
          }),
        });
        if (!resp.ok) throw new Error('切换模型档位失败');
        const saved = await resp.json().catch(() => null);
        const nextTiers =
          saved && Array.isArray(saved.tiers) && saved.tiers.length > 0
            ? saved.tiers
            : modelTiers;
        if (saved && Array.isArray(saved.tiers) && saved.tiers.length > 0) {
          setModelTiers(saved.tiers);
        }
        const confirmed = setCurrentModelTierState({
          tierId: (saved && (saved.tierId || saved.model)) || targetTier.id,
          ptcEnabled:
            saved && typeof saved.ptcEnabled === 'boolean'
              ? saved.ptcEnabled
              : Boolean(targetTier.ptc_enabled),
          tiers: nextTiers,
        });
        setActiveTierId(confirmed.tierId);
        setModelMode(confirmed.mode);
        await syncBlankSessionPtcForMode({ sessions, remote }, confirmed);
      } catch {
        setCurrentModelTierState(prevState);
        setCurrentModelMode(prevMode);
        setActiveTierId(prevTierId);
        setModelMode(prevMode);
        if (toast) toast('切换模式失败，请稍后重试', 'danger');
      }
    },
    [activeTierId, modelMode, modelTiers, remote, sessions, toast],
  );

  useEffect(() => {
    setActiveEquipmentSession(sessionKey);
    const migrated = migrateDraftEquipmentIfNeeded(prevKeyRef.current, sessionKey);
    prevKeyRef.current = sessionKey;
    const nextEquip = migrated || getSessionEquipment(sessionKey);
    setEquip(nextEquip);

    if (sessionId && !globalThis.__dshInspectContext?.active) {
      fetch(instanceApiUrl('api/dsh-web-market/session-equip'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId, activeOnly: true }),
      }).catch(() => {});
      fetch(instanceApiUrl('api/dsh-web-browser/active-session'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ sessionId }),
      }).catch(() => {});
    }

    return subscribeSessionEquipment(sessionKey, (next) => {
      setEquip(next);
    });
  }, [sessionKey, sessionId]);

  const mailSkillArmed = equip.skills.includes('sgcc-intranet-mail');

  // 当通过底栏按需开启「内网邮箱」时同步输入框引导占位文案
  useEffect(() => {
    const mailTool = COMPOSER_QUICK_TOOLS.find((t) => t.id === 'mail');
    applyComposerPlaceholder(mailSkillArmed ? (mailTool && mailTool.placeholder) || '' : '');
  }, [mailSkillArmed, inputDraft]);

  // 统一处理浮层外部点击、Esc 拦截关闭，以及视口缩放/滚动时的实时锚点重算
  useEffect(() => {
    if (!modeMenuOpen && !moreOpen) return undefined;
    const syncFloatingPos = () => {
      if (modeMenuOpen && modeBtnRef.current) {
        setModeMenuPos(computeUpwardPopoverPos(modeBtnRef.current, 264));
      }
      if (moreOpen && moreBtnRef.current) {
        setMorePos(computeUpwardPopoverPos(moreBtnRef.current, 264));
      }
    };
    syncFloatingPos();

    const onDocDown = (e) => {
      if (
        modeMenuOpen &&
        modeMenuRef.current &&
        !modeMenuRef.current.contains(e.target) &&
        modeBtnRef.current &&
        !modeBtnRef.current.contains(e.target)
      ) {
        setModeMenuOpen(false);
      }
      if (
        moreOpen &&
        moreMenuRef.current &&
        !moreMenuRef.current.contains(e.target) &&
        moreBtnRef.current &&
        !moreBtnRef.current.contains(e.target)
      ) {
        setMoreOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        setModeMenuOpen(false);
        setMoreOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', syncFloatingPos);
    window.addEventListener('scroll', syncFloatingPos, true);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey, true);
      window.removeEventListener('resize', syncFloatingPos);
      window.removeEventListener('scroll', syncFloatingPos, true);
    };
  }, [modeMenuOpen, moreOpen]);

  const toggleSkill = (id) => {
    const cur = getSessionEquipment(sessionKey);
    const nextSkills = cur.skills.includes(id)
      ? cur.skills.filter((x) => x !== id)
      : [...cur.skills, id];
    syncEquipmentToHost(sessionKey, { ...cur, skills: nextSkills });
  };

  const toggleConnector = (id) => {
    const cur = getSessionEquipment(sessionKey);
    const wasArmed = cur.mcps.includes(id);
    const nextMcps = wasArmed ? cur.mcps.filter((x) => x !== id) : [...cur.mcps, id];
    syncEquipmentToHost(sessionKey, { ...cur, mcps: nextMcps });
  };

  const handleUploadFiles = async (e) => {
    const files = Array.from((e.target && e.target.files) || []);
    if (e.target) e.target.value = '';
    if (!files.length || uploading) return;
    setUploading(true);
    try {
      const uploadedItems = [];
      for (const f of files) {
        if (f.size > 200 * 1024 * 1024) {
          if (toast) toast(`文件《${f.name}》超过 200 MB 上限`, 'danger');
          continue;
        }
        const qs = new URLSearchParams({
          parentPath: '',
          filename: f.name,
        });
        const resp = await fetch(instanceApiUrl(`api/dsh-web-library/upload?${qs.toString()}`), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': f.type || 'application/octet-stream' },
          body: f,
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data && data.file && data.file.relPath) {
          uploadedItems.push({
            id: data.file.relPath,
            relPath: data.file.relPath,
            scope: 'file',
            title: data.file.title || f.name,
            ext: data.file.ext || '',
          });
        } else if (!resp.ok && toast) {
          toast((data && (data.error || data.detail)) || `上传《${f.name}》失败`, 'danger');
        }
      }
      if (uploadedItems.length > 0) {
        attachCitationToSession(uploadedItems, sessionKey);
        if (toast) toast(`已上传 ${uploadedItems.length} 份文件至个人资料库并关联当前对话`);
      }
    } catch {
      if (toast) toast('上传文件异常，请稍后重试', 'danger');
    } finally {
      setUploading(false);
    }
  };

  const openLibraryPicker = () => {
    setMoreOpen(false);
    if (typeof window.__dshLibraryPickModal === 'function') {
      window.__dshLibraryPickModal((picked) => {
        attachCitationToSession(picked, sessionKey);
      });
    }
  };

  const triggerSgccSsoModal = () => {
    setMoreOpen(false);
    const hiddenBtn =
      typeof document !== 'undefined' &&
      (document.getElementById('dsh-sgcc-sso-auth-btn') ||
        document.querySelector('[data-testid="composer-sgcc-sso-btn"]'));
    if (hiddenBtn) {
      hiddenBtn.click();
    } else if (toast) {
      toast('当前账号未启用内网统一认证扩展，可在「工具箱 → 工作台插件」开启后使用');
    }
  };

  const handleBrowserQuickClick = () => {
    setMoreOpen(false);
    if (presetHasBrowser && !equip.mcps.includes('browser')) {
      if (toast) toast('当前数字员工默认已启用受控网页操作能力');
      return;
    }
    toggleConnector('browser');
  };

  const handleMailQuickClick = () => {
    setMoreOpen(false);
    const curSso = readSgccSsoStatus();
    setSsoStatus(curSso);
    if (presetHasMail) {
      if (!curSso.loggedIn) {
        triggerSgccSsoModal();
      } else {
        focusComposerEditor();
        if (toast) toast('当前数字员工已自带内网邮箱且账号已认证，直接交代查信或起草邮件即可');
      }
      return;
    }
    const cur = getSessionEquipment(sessionKey);
    if (cur.skills.includes('sgcc-intranet-mail')) {
      syncEquipmentToHost(sessionKey, {
        ...cur,
        skills: cur.skills.filter((x) => x !== 'sgcc-intranet-mail'),
      });
      return;
    }
    syncEquipmentToHost(sessionKey, {
      ...cur,
      skills: [...cur.skills, 'sgcc-intranet-mail'],
    });
    if (curSso.mounted && !curSso.loggedIn) {
      triggerSgccSsoModal();
    } else if (!curSso.mounted && toast) {
      toast('已挂载内网邮箱技能；请在「工具箱 → 工作台插件」开启内网统一认证扩展后完成登录');
    } else {
      focusComposerEditor();
    }
  };

  const handleQuickToolClick = (toolId) => {
    if (toolId === 'library') {
      openLibraryPicker();
      return;
    }
    if (toolId === 'minutes') {
      setMoreOpen(false);
      if (layout && (typeof layout.selectPanel === 'function' || typeof layout.openPanel === 'function')) {
        activatePanelById(layout, MEETINGS_PANEL_ID);
      } else {
        setMinutesOpen(true);
      }
      return;
    }
    if (toolId === 'browser') {
      handleBrowserQuickClick();
      return;
    }
    if (toolId === 'mail') {
      handleMailQuickClick();
    }
  };

  const openModeMenu = () => {
    if (modeMenuOpen) {
      setModeMenuOpen(false);
      return;
    }
    setMoreOpen(false);
    setModeMenuPos(computeUpwardPopoverPos(modeBtnRef.current, 264));
    setModeMenuOpen(true);
  };

  const openMoreMenu = () => {
    if (moreOpen) {
      setMoreOpen(false);
      return;
    }
    setModeMenuOpen(false);
    setMoreView('main');
    setSsoStatus(readSgccSsoStatus());
    setMorePos(computeUpwardPopoverPos(moreBtnRef.current, 264));
    setMoreOpen(true);
  };

  const selectableSkills = useMemo(
    () => (skills || []).filter((s) => s && (s.enabled !== false || equip.skills.includes(s.id))),
    [skills, equip.skills],
  );

  const nonBrowserTools = useMemo(
    () =>
      (mcps || []).filter(
        (m) =>
          m &&
          m.id !== 'platform' &&
          m.id !== 'browser' &&
          (m.enabled !== false || equip.mcps.includes(m.id)),
      ),
    [mcps, equip.mcps],
  );

  const browserArmed = equip.mcps.includes('browser') || presetHasBrowser;
  const mailArmed = mailSkillArmed || presetHasMail;
  const pdfToolkitArmed = equip.skills.includes('skill-pdf-toolkit');
  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const activeToolsCount = equip.skills.length + activeNonBrowserMcps.length;
  const citeCount = equip.citations.length;
  const hasAllScope = equip.citations.some((c) => c.scope === 'all' || c.id === '__library_all__');
  const hasToolsDropdown = selectableSkills.length > 0 || nonBrowserTools.length > 0;

  const isQuickToolActive = useCallback(
    (toolId) => {
      if (toolId === 'library') return citeCount > 0;
      if (toolId === 'minutes') return minutesOpen;
      if (toolId === 'browser') return browserArmed;
      if (toolId === 'mail') return mailArmed;
      return false;
    },
    [citeCount, minutesOpen, browserArmed, mailArmed],
  );

  const visibleInlineTools = useMemo(() => {
    if (density === 'normal') return COMPOSER_QUICK_TOOLS;
    if (density === 'compact') {
      return COMPOSER_QUICK_TOOLS.filter((tool, idx) => idx < 2 || isQuickToolActive(tool.id));
    }
    return COMPOSER_QUICK_TOOLS.filter((tool) => isQuickToolActive(tool.id)).slice(0, 1);
  }, [density, isQuickToolActive]);

  const collapsedQuickTools = useMemo(() => {
    const inlineIds = new Set(visibleInlineTools.map((t) => t.id));
    return COMPOSER_QUICK_TOOLS.filter((t) => !inlineIds.has(t.id));
  }, [visibleInlineTools]);

  const collapsedActiveCount = collapsedQuickTools.filter((t) => isQuickToolActive(t.id)).length;
  const extraActiveCount =
    collapsedActiveCount + (pdfToolkitArmed ? 1 : 0) + activeNonBrowserMcps.length;

  const activeTier = useMemo(
    () =>
      modelTiers.find((t) => t && t.id === activeTierId) ||
      modelTiers.find((t) => t && t.is_default) ||
      modelTiers[0] ||
      FALLBACK_CHAT_TIERS[0],
    [modelTiers, activeTierId],
  );
  const activeTierThinking = isThinkingLikeTier(activeTier);
  const showModelTierSwitcher = modelTiers.length >= 2;
  const portalHost = resolvePortalHost();

  return (
    <>
      <input
        ref={uploadInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadFiles}
      />

      <div
        ref={barRef}
        className="q-equip-bar"
        data-density={density}
        data-testid="composer-equipment-bar"
      >
        {/* 1. 左侧折叠式动态模型档位单胶囊上拉触发器（仅配置 2 个及以上可见档位时展示；单档位自动极简隐藏） */}
        {showModelTierSwitcher ? (
          <button
            ref={modeBtnRef}
            type="button"
            className={`q-mode-trigger${modeMenuOpen ? ' is-open' : ''}${activeTierThinking ? ' is-thinking' : ''}`}
            aria-haspopup="menu"
            aria-expanded={modeMenuOpen ? 'true' : 'false'}
            data-testid="composer-model-mode-pill"
            title={
              activeTier.description
                ? `当前：${activeTier.name}（${activeTier.description}），点击切换`
                : `当前：${activeTier.name}，点击切换`
            }
            onClick={openModeMenu}
          >
            <Icon name={activeTierThinking ? 'spark' : 'bolt'} size={13} />
            <span>{activeTier.name}</span>
            <Icon name="chevronRight" size={12} className="q-mode-trigger__chev" />
          </button>
        ) : null}

        {/* 2. 中部 4 个跨员工高频按需工具胶囊（引用资料库 / 记录会议 / 网页操作 / 内网邮箱） */}
        {visibleInlineTools.map((tool) => {
          const isActive = isQuickToolActive(tool.id);
          const isToggle = tool.id === 'browser' || tool.id === 'mail';
          const pillTitle =
            tool.id === 'mail'
              ? ssoStatus.loggedIn
                ? `${tool.title}（当前内网账号已认证）`
                : `${tool.title}（当前未登录内网账号）`
              : tool.title;
          return (
            <button
              key={tool.id}
              type="button"
              className={`q-scene-pill${isActive ? ' is-active' : ''}`}
              aria-pressed={isToggle ? (isActive ? 'true' : 'false') : undefined}
              data-testid={tool.testId}
              title={pillTitle}
              onClick={() => handleQuickToolClick(tool.id)}
            >
              <Icon name={tool.icon} size={13} />
              <span>{tool.label}</span>
              {tool.id === 'library' && citeCount > 0 ? (
                <span className="q-equip-count">{hasAllScope ? '全库' : citeCount}</span>
              ) : null}
              {tool.id === 'mail' && ssoStatus.loggedIn ? (
                <span className="q-sso-dot is-on" aria-hidden="true" />
              ) : null}
            </button>
          );
        })}

        {/* 3. 「更多」胶囊（向上弹出大文件上传、文档解析、内网账号管理与全量底层技能连接器） */}
        <button
          ref={moreBtnRef}
          type="button"
          className={`q-scene-pill q-scene-pill--more${moreOpen || extraActiveCount > 0 ? ' is-active' : ''}`}
          aria-haspopup="menu"
          aria-expanded={moreOpen ? 'true' : 'false'}
          data-testid="composer-more-btn"
          title="展开上传大文件、文档解析转换、内网账号管理与全部技能连接器"
          onClick={openMoreMenu}
        >
          <Icon name="grid" size={13} />
          <span>{uploading ? '上传中…' : '更多'}</span>
          {extraActiveCount > 0 ? <span className="q-equip-count">{extraActiveCount}</span> : null}
        </button>
      </div>

      {/* 纯粹版「记录会议」独立场景工作台抽屉 */}
      <MeetingMinutesDrawer
        open={minutesOpen}
        onClose={() => setMinutesOpen(false)}
        sessions={sessions}
        uiWorkspace={uiWorkspace}
        remote={remote}
        layout={layout}
        slots={slots}
      />

      {/* 动态逻辑模型档位向上圆角选择卡片 */}
      {showModelTierSwitcher && modeMenuOpen && portalHost
        ? createPortal(
            <div
              ref={modeMenuRef}
              className="q-composer-pop q-mode-pop"
              role="menu"
              data-testid="composer-model-mode-menu"
              style={{
                position: 'fixed',
                left: modeMenuPos.left,
                top: modeMenuPos.top,
                bottom: modeMenuPos.bottom,
                maxHeight: modeMenuPos.maxHeight,
                overflowY: 'auto',
                overscrollBehavior: 'contain',
                zIndex: 960,
              }}
            >
              {modelTiers.map((tier) => {
                const selected = tier.id === activeTier.id;
                const thinkingIcon = isThinkingLikeTier(tier);
                const optTestId =
                  tier.id === 'dsh-fast'
                    ? 'model-mode-fast-btn'
                    : tier.id === 'dsh-default'
                      ? 'model-mode-thinking-btn'
                      : `model-mode-tier-${tier.id}-btn`;
                return (
                  <button
                    key={tier.id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={selected ? 'true' : 'false'}
                    className={`q-mode-pop__opt${selected ? ' is-selected' : ''}`}
                    data-testid={optTestId}
                    onClick={() => void handleSwitchModelTier(tier)}
                  >
                    <span className="q-mode-pop__icon">
                      <Icon name={thinkingIcon ? 'spark' : 'bolt'} size={15} />
                    </span>
                    <span className="q-mode-pop__body">
                      <span className="q-mode-pop__title">{tier.name}</span>
                      {tier.description ? (
                        <span className="q-mode-pop__desc">{tier.description}</span>
                      ) : null}
                    </span>
                    <span className="q-mode-pop__check">
                      {selected ? <Icon name="check" size={15} /> : null}
                    </span>
                  </button>
                );
              })}
            </div>,
            portalHost,
          )
        : null}

      {/* 「更多」向上弹出菜单（支持主菜单与技能连接器细粒度勾选二级视图） */}
      {moreOpen && portalHost
        ? createPortal(
            <div
              ref={moreMenuRef}
              className="q-composer-pop q-more-pop"
              data-testid={moreView === 'tools' ? 'composer-tools-menu' : 'composer-more-menu'}
              style={{
                position: 'fixed',
                left: morePos.left,
                top: morePos.top,
                bottom: morePos.bottom,
                maxHeight: morePos.maxHeight,
                zIndex: 960,
              }}
            >
              {moreView === 'main' ? (
                <>
                  {collapsedQuickTools.length > 0 ? (
                    <div className="q-more-pop__sec">
                      {collapsedQuickTools.map((tool) => {
                        const on = isQuickToolActive(tool.id);
                        return (
                          <button
                            key={tool.id}
                            type="button"
                            className={`q-more-pop__item${on ? ' is-active' : ''}`}
                            data-testid={tool.testId}
                            onClick={() => handleQuickToolClick(tool.id)}
                          >
                            <Icon name={tool.icon} size={15} />
                            <span className="q-more-pop__label">{tool.label}</span>
                            {tool.id === 'library' && citeCount > 0 ? (
                              <span className="q-equip-count">
                                {hasAllScope ? '全库' : citeCount}
                              </span>
                            ) : tool.id === 'mail' ? (
                              <span className="q-more-pop__right">
                                {ssoStatus.loggedIn ? (
                                  <span className="q-sso-dot is-on" aria-hidden="true" />
                                ) : null}
                                {on ? (
                                  <Icon name="check" size={14} />
                                ) : (
                                  <span className="q-more-pop__meta">{tool.meta}</span>
                                )}
                              </span>
                            ) : on ? (
                              <Icon name="check" size={14} />
                            ) : (
                              <span className="q-more-pop__meta">{tool.meta}</span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  ) : null}

                  <div className="q-more-pop__sec">
                    <button
                      type="button"
                      className="q-more-pop__item"
                      disabled={uploading}
                      data-testid="composer-upload-file-btn"
                      onClick={() => {
                        setMoreOpen(false);
                        if (uploadInputRef.current) uploadInputRef.current.click();
                      }}
                    >
                      <Icon name="upload" size={15} />
                      <span className="q-more-pop__label">上传大文件至资料库</span>
                      <span className="q-more-pop__meta">200MB</span>
                    </button>

                    <button
                      type="button"
                      className={`q-more-pop__item${pdfToolkitArmed ? ' is-active' : ''}`}
                      data-testid="more-item-pdf-toolkit"
                      onClick={() => {
                        setMoreOpen(false);
                        if (typeof window !== 'undefined' && typeof window.__dshOpenDocToolboxModal === 'function') {
                          window.__dshOpenDocToolboxModal({});
                        } else {
                          toggleSkill('skill-pdf-toolkit');
                        }
                      }}
                    >
                      <Icon name="fileText" size={15} />
                      <span className="q-more-pop__label">文档处理工具</span>
                      <span className="q-more-pop__meta">Word/PDF/解压</span>
                    </button>

                    <button
                      type="button"
                      className={`q-more-pop__item${ssoStatus.loggedIn ? ' is-active' : ''}`}
                      data-testid="more-item-sgcc-sso"
                      onClick={triggerSgccSsoModal}
                    >
                      <Icon name="shield" size={15} />
                      <span className="q-more-pop__label">内网账号管理</span>
                      <span className="q-more-pop__right">
                        <span
                          className={`q-sso-dot${ssoStatus.loggedIn ? ' is-on' : ''}`}
                          aria-hidden="true"
                        />
                        <span className="q-more-pop__meta">
                          {ssoStatus.loggedIn ? '已认证' : ssoStatus.mounted ? '去登录' : '未启用'}
                        </span>
                      </span>
                    </button>

                    {hasToolsDropdown ? (
                      <button
                        type="button"
                        className={`q-more-pop__item${activeToolsCount > 0 ? ' is-active' : ''}`}
                        data-testid="composer-tools-btn"
                        onClick={() => setMoreView('tools')}
                      >
                        <Icon name="layers" size={15} />
                        <span className="q-more-pop__label">技能与连接器</span>
                        <span className="q-more-pop__right">
                          {activeToolsCount > 0 ? (
                            <span className="q-equip-count">{activeToolsCount}</span>
                          ) : null}
                          <Icon name="chevronRight" size={13} />
                        </span>
                      </button>
                    ) : null}
                  </div>
                </>
              ) : (
                <div className="q-equip-menu__inner">
                  <div className="q-more-pop__back-row">
                    <button
                      type="button"
                      className="q-more-pop__back"
                      data-testid="composer-tools-back-btn"
                      onClick={() => setMoreView('main')}
                    >
                      <Icon name="arrowLeft" size={13} />
                      <span>返回</span>
                    </button>
                    <span className="q-more-pop__sub-title">技能与连接器</span>
                  </div>

                  {selectableSkills.length > 0 ? (
                    <div className="q-equip-menu__sec">
                      <div className="q-equip-menu__hd">办公技能</div>
                      {selectableSkills.map((s) => {
                        const checked = equip.skills.includes(s.id);
                        return (
                          <button
                            key={s.id}
                            type="button"
                            className={`q-equip-menu__item${checked ? ' is-checked' : ''}`}
                            onClick={() => toggleSkill(s.id)}
                          >
                            <span className="q-equip-menu__box">
                              {checked ? <Icon name="check" size={12} /> : null}
                            </span>
                            <span className="q-equip-menu__name">{s.title || s.id}</span>
                          </button>
                        );
                      })}
                    </div>
                  ) : null}

                  {nonBrowserTools.length > 0 ? (
                    <div className="q-equip-menu__sec">
                      <div className="q-equip-menu__hd">服务连接器</div>
                      {nonBrowserTools.map((m) => {
                        const checked = equip.mcps.includes(m.id);
                        return (
                          <button
                            key={m.id}
                            type="button"
                            className={`q-equip-menu__item${checked ? ' is-checked' : ''}`}
                            onClick={() => toggleConnector(m.id)}
                          >
                            <span className="q-equip-menu__box">
                              {checked ? <Icon name="check" size={12} /> : null}
                            </span>
                            <span className="q-equip-menu__name">{cleanToolTitle(m)}</span>
                          </button>
                        );
                      })}
                    </div>
                  ) : null}
                </div>
              )}
            </div>,
            portalHost,
          )
        : null}
    </>
  );
}

export function EquipmentBar(props) {
  return (
    <QinghengRoot>
      <EquipmentBarInner {...props} />
    </QinghengRoot>
  );
}
