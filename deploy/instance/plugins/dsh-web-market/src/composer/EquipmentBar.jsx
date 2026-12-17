import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Icon,
  QinghengRoot,
  instanceApiUrl,
  readSgccSsoStatus,
  resolveActivePresetMeta,
  stripPtcSuffix,
  triggerSgccSsoAuthBtn,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  FALLBACK_CHAT_TIERS,
  getCurrentModelMode,
  getCurrentModelTierState,
  setCurrentModelMode,
  setCurrentModelTierState,
  syncBlankSessionPtcForMode,
} from '../session/startPresetSession.js';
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

// 底栏 3 个跨数字员工高频对话伴随工具（与左侧栏一级工作台严格正交，零双入口重叠；上传文件与文件夹统一收口在最左侧「+」按钮）
export const COMPOSER_QUICK_TOOLS = [
  {
    id: 'library',
    label: '引用资料库',
    icon: 'book',
    testId: 'composer-cite-library-btn',
    meta: '个人/共享/公司库',
    title: '从个人、共享或公司知识库引用文档作为本次问答依据',
  },
  {
    id: 'browser',
    label: '网页操作',
    icon: 'globe',
    testId: 'composer-browser-toggle-btn',
    meta: '受控浏览器',
    title: '开启受控浏览器访问内网门户与业务系统，遇登录或验证页自动暂停由您右侧手操',
  },
  {
    id: 'mail',
    label: '内网邮箱',
    icon: 'mail',
    testId: 'composer-intranet-mail-btn',
    meta: '默认开启',
    title: '内网邮箱已默认开启；首次使用或未认证时点击弹出内网账号安全登录框（个人可在「工具箱 → 技能」按需关闭，在「设置 → 账户信息」切换退出）',
    placeholder: '输入要查的发件人、主题关键词，或交代要整理、起草的内网邮件…',
  },
];

function isNativeComposerAttachBtn(btn, cardEl) {
  if (!btn || !cardEl) return false;
  if (btn.closest('[data-testid="composer-equipment-bar"]')) return false;
  if (btn.id === 'dsh-sgcc-sso-auth-btn' || btn.getAttribute('data-testid') === 'composer-sgcc-sso-btn') return false;
  const toolbar = btn.closest('[data-dsh-composer-toolbar="true"], [data-dsh-composer-left="true"]');
  if (!toolbar) return false;
  const hasFileInput = Boolean(
    (btn.parentElement && btn.parentElement.querySelector('input[type="file"]:not([webkitdirectory])')) ||
      toolbar.querySelector('input[type="file"]:not([webkitdirectory])'),
  );
  if (!hasFileInput) return false;
  const aria = `${btn.getAttribute('aria-label') || ''} ${btn.getAttribute('title') || ''}`.trim();
  const txt = (btn.textContent || '').trim();
  if (/附件|上传|添加|attach|upload|file/i.test(aria)) return true;
  const leftSlot = cardEl.querySelector('[data-dsh-composer-left="true"]') || toolbar;
  if (leftSlot.contains(btn) && (txt === '' || txt === '+')) {
    const nativeBtns = Array.from(leftSlot.querySelectorAll('button')).filter(
      (b) =>
        !b.closest('[data-testid="composer-equipment-bar"]') &&
        b.id !== 'dsh-sgcc-sso-auth-btn' &&
        b.getAttribute('data-testid') !== 'composer-sgcc-sso-btn',
    );
    return nativeBtns[0] === btn;
  }
  return false;
}

export function cleanToolTitle(m, fallback = 'MCP 连接器') {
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

const useFallbackInput = (selector) => selector({ draft: '', phase: 'plain' });

function EquipmentBarInner({
  sessionId,
  inputActions,
  useInput,
  sessions,
  remote,
}) {
  const confirm = useConfirm();
  const toast = useToast();
  const [folderUploadProgress, setFolderUploadProgress] = useState(null);
  const [attachMenuOpen, setAttachMenuOpen] = useState(false);
  const [attachMenuPos, setAttachMenuPos] = useState({ left: 16, bottom: 72, maxHeight: 240 });
  const attachMenuRef = useRef(null);
  const attachAnchorBtnRef = useRef(null);
  const bypassNativeAttachRef = useRef(false);
  const { presets, skills, mcps, loaded: rosterLoaded } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));
  const [activePresetId, setActivePresetId] = useState(() => readActivePresetId(sessions, sessionId));

  const useInputHook = typeof useInput === 'function' ? useInput : useFallbackInput;
  const inputDraft = useInputHook((s) => (s && typeof s.draft === 'string' ? s.draft : ''));
  const inputPhase = useInputHook((s) => (s && s.phase ? s.phase : 'plain'));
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

  // 单层「技能与连接器」上拉清单与内网统一认证实时状态
  const [moreOpen, setMoreOpen] = useState(false);
  const [morePos, setMorePos] = useState({
    left: 0,
    top: undefined,
    bottom: 80,
    maxHeight: 368,
    openUp: true,
  });
  const [ssoStatus, setSsoStatus] = useState(() => readSgccSsoStatus());
  const [density, setDensity] = useState('normal'); // 'normal' | 'compact' | 'tight'

  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);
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

  // 标记宿主输入框底栏左侧槽位并监听可用宽度（标准桌面卡片完整展示 3 个高频工具胶囊，仅右侧分屏窄栏时自动收纳）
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

    return () => {
      cancelled = true;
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

  // 合并对话框「+」上传按钮：点击统一弹出「上传文件 / 上传文件夹」双项菜单，严禁另起独立上传按钮
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    const onClickCapture = (ev) => {
      if (bypassNativeAttachRef.current) return;
      const barEl = barRef.current;
      if (!barEl) return;
      const cardEl = barEl.closest('[data-composer-card]') || barEl.closest('[data-composer-seat]');
      if (!cardEl || !cardEl.contains(ev.target)) return;
      const btn = ev.target && typeof ev.target.closest === 'function' ? ev.target.closest('button') : null;
      if (!isNativeComposerAttachBtn(btn, cardEl)) return;
      ev.preventDefault();
      ev.stopPropagation();
      attachAnchorBtnRef.current = btn;
      setModeMenuOpen(false);
      setMoreOpen(false);
      setAttachMenuOpen((prev) => {
        if (!prev) setAttachMenuPos(computeUpwardPopoverPos(btn, 224));
        return !prev;
      });
    };
    document.addEventListener('click', onClickCapture, true);
    return () => {
      document.removeEventListener('click', onClickCapture, true);
    };
  }, []);

  // 统一处理浮层外部点击、Esc 拦截关闭，以及视口缩放/滚动时的实时锚点重算
  useEffect(() => {
    if (!modeMenuOpen && !moreOpen && !attachMenuOpen) return undefined;
    const syncFloatingPos = () => {
      if (modeMenuOpen && modeBtnRef.current) {
        setModeMenuPos(computeUpwardPopoverPos(modeBtnRef.current, 264));
      }
      if (moreOpen && moreBtnRef.current) {
        setMorePos(computeUpwardPopoverPos(moreBtnRef.current, 264));
      }
      if (attachMenuOpen && attachAnchorBtnRef.current) {
        setAttachMenuPos(computeUpwardPopoverPos(attachAnchorBtnRef.current, 224));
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
      if (
        attachMenuOpen &&
        attachMenuRef.current &&
        !attachMenuRef.current.contains(e.target) &&
        attachAnchorBtnRef.current &&
        !attachAnchorBtnRef.current.contains(e.target)
      ) {
        setAttachMenuOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        setModeMenuOpen(false);
        setMoreOpen(false);
        setAttachMenuOpen(false);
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
  }, [modeMenuOpen, moreOpen, attachMenuOpen]);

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

  const handleFolderUploadDone = useCallback(
    (res) => {
      setFolderUploadProgress(null);
      if (!res || res.cancelled) return;
      if (res.busy) {
        if (toast) toast('当前已有文件夹上传任务在进行中，请稍候完成后再试', 'warn');
        return;
      }
      if (res.empty) {
        if (res.ignoredCount > 0 && toast) {
          toast('所选文件夹内仅包含系统隐藏或临时文件，未上传任何文档', 'warn');
        }
        return;
      }
      if (res.citation) {
        attachCitationToSession(res.citation, sessionKey);
        focusComposerEditor();
      }
      if (toast) {
        if (res.uploadedCount === 0 && res.createdEmptyDirs === 0 && res.failedNames?.length > 0) {
          toast(res.firstErrorMsg || `上传文件夹失败（共 ${res.failedNames.length} 项）`, 'danger');
        } else {
          const folderDisplay = res.topFolderName ? `「${res.topFolderName}」` : '';
          const skipSuffix = res.ignoredCount > 0 ? `，已跳过 ${res.ignoredCount} 项隐藏文件` : '';
          const failSuffix =
            res.failedNames && res.failedNames.length > 0
              ? `，${res.failedNames.length} 项失败（${res.firstErrorMsg}）`
              : '';
          toast(
            `已上传文件夹${folderDisplay}（${res.uploadedCount} 个文件${res.createdEmptyDirs > 0 ? `、${res.createdEmptyDirs} 个空目录` : ''}）并关联至当前对话${skipSuffix}${failSuffix}`,
            res.failedNames && res.failedNames.length > 0 ? 'warn' : undefined,
          );
        }
      }
    },
    [sessionKey, toast],
  );

  // 对话区支持直接拖拽本地文件夹上传（纯文件拖拽零拦截，保持宿主原生单/多文件附件行为）
  useEffect(() => {
    if (typeof document === 'undefined') return undefined;
    const isChatDropTarget = (target) => {
      if (!target || typeof target.closest !== 'function') return false;
      if (target.closest('[data-testid="dsh-library-page"]')) return false;
      return Boolean(target.closest('[data-composer-card], [data-composer-seat], main'));
    };
    const onDragOverCapture = (ev) => {
      if (!isChatDropTarget(ev.target)) return;
      // Chromium 出于安全限制在 dragover 阶段 webkitGetAsEntry() 返回 null；只要拖拽包含文件/目录即放行 drop 事件，
      // 严禁调用 stopPropagation 以免影响宿主原生单文件拖拽提示；真正的目录判定在 drop 阶段执行
      const types = Array.from((ev.dataTransfer && ev.dataTransfer.types) || []);
      if (types.includes('Files')) {
        ev.preventDefault();
      }
    };
    const onDropCapture = (ev) => {
      if (!isChatDropTarget(ev.target)) return;
      if (
        typeof window.__dshHasDroppedDirectory === 'function' &&
        typeof window.__dshHandleChatFolderDrop === 'function' &&
        window.__dshHasDroppedDirectory(ev.dataTransfer)
      ) {
        ev.preventDefault();
        ev.stopPropagation();
        void window
          .__dshHandleChatFolderDrop(ev.dataTransfer, {
            confirmFn: confirm,
            onProgress: (p) => setFolderUploadProgress(p),
            onDone: handleFolderUploadDone,
          })
          .catch((err) => {
            setFolderUploadProgress(null);
            if (toast) toast(err?.message || '拖拽上传文件夹失败', 'danger');
          });
      }
    };
    document.addEventListener('dragover', onDragOverCapture, true);
    document.addEventListener('drop', onDropCapture, true);
    return () => {
      document.removeEventListener('dragover', onDragOverCapture, true);
      document.removeEventListener('drop', onDropCapture, true);
    };
  }, [confirm, handleFolderUploadDone, toast]);

  const triggerNativeAttachFiles = () => {
    setAttachMenuOpen(false);
    const btn = attachAnchorBtnRef.current;
    if (btn && btn.isConnected) {
      bypassNativeAttachRef.current = true;
      try {
        btn.click();
      } finally {
        bypassNativeAttachRef.current = false;
      }
      return;
    }
    const barEl = barRef.current;
    const cardEl = barEl && (barEl.closest('[data-composer-card]') || barEl.closest('[data-composer-seat]'));
    const nativeInput = cardEl && cardEl.querySelector('input[type="file"]:not([webkitdirectory])');
    if (nativeInput) nativeInput.click();
  };

  const openChatFolderPicker = () => {
    setAttachMenuOpen(false);
    setMoreOpen(false);
    if (folderUploadProgress) {
      if (toast) toast('当前已有文件夹上传任务在进行中，请稍候完成后再试', 'warn');
      return;
    }
    if (typeof window.__dshPickFolderForChat === 'function') {
      window.__dshPickFolderForChat({
        confirmFn: confirm,
        onProgress: (p) => setFolderUploadProgress(p),
        onDone: handleFolderUploadDone,
        onBusy: () => {
          if (toast) toast('当前已有文件夹上传任务在进行中，请稍候完成后再试', 'warn');
        },
        onError: (err) => {
          setFolderUploadProgress(null);
          if (toast) toast(err?.message || '上传文件夹失败', 'danger');
        },
      });
    } else if (toast) {
      toast('资料库上传服务初始化中，请稍后再试', 'warn');
    }
  };

  const mailSkillEntry = useMemo(
    () => (skills || []).find((s) => s && s.id === 'sgcc-intranet-mail') || null,
    [skills],
  );
  const mailSkillAvailable = Boolean(mailSkillEntry && mailSkillEntry.enabled !== false);
  // 严格尊重用户在「工具箱 → 技能」中的个人关闭意愿：停用后底栏不再强亮或挂载内网邮箱
  const mailAvailable = mailSkillAvailable;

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
    if (!triggerSgccSsoAuthBtn() && toast) {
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
    if (presetHasMail && mailSkillAvailable) {
      if (!curSso.loggedIn) {
        triggerSgccSsoModal();
      } else {
        focusComposerEditor();
        if (toast) toast('内网邮箱已默认开启且账号已认证，直接交代查信、附件归档或起草邮件即可（如需关闭可前往「工具箱 → 技能」）');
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
    setSsoStatus(readSgccSsoStatus());
    setMorePos(computeUpwardPopoverPos(moreBtnRef.current, 264));
    setMoreOpen(true);
  };

  useEffect(() => {
    if (!rosterLoaded || mailAvailable) return;
    if (!equip.skills.includes('sgcc-intranet-mail')) return;
    const cur = getSessionEquipment(sessionKey);
    if (cur.skills.includes('sgcc-intranet-mail')) {
      syncEquipmentToHost(sessionKey, {
        ...cur,
        skills: cur.skills.filter((x) => x !== 'sgcc-intranet-mail'),
      });
    }
  }, [rosterLoaded, mailAvailable, equip.skills, sessionKey]);

  const selectableSkills = useMemo(
    () =>
      (skills || []).filter(
        (s) =>
          s &&
          (s.enabled !== false ||
            (equip.skills.includes(s.id) && (s.id !== 'sgcc-intranet-mail' || mailAvailable))),
      ),
    [skills, equip.skills, mailAvailable],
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
  const mailArmed = mailAvailable && (mailSkillArmed || presetHasMail);
  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const activeNonMailSkills = equip.skills.filter((id) => id !== 'sgcc-intranet-mail');
  const activeToolsCount = activeNonMailSkills.length + activeNonBrowserMcps.length;
  const citeCount = equip.citations.length;
  const hasAllScope = equip.citations.some((c) => c.scope === 'all' || c.id === '__library_all__');
  const hasToolsDropdown = selectableSkills.length > 0 || nonBrowserTools.length > 0;

  const isQuickToolActive = useCallback(
    (toolId) => {
      if (toolId === 'library') return citeCount > 0;
      if (toolId === 'browser') return browserArmed;
      if (toolId === 'mail') return mailArmed;
      return false;
    },
    [citeCount, browserArmed, mailArmed],
  );

  const availableQuickTools = useMemo(
    () => COMPOSER_QUICK_TOOLS.filter((tool) => tool.id !== 'mail' || mailAvailable),
    [mailAvailable],
  );

  const visibleInlineTools = useMemo(() => {
    if (density === 'normal') return availableQuickTools;
    if (density === 'compact') {
      return availableQuickTools.filter((tool, idx) => idx < 2 || isQuickToolActive(tool.id));
    }
    return availableQuickTools.filter((tool) => isQuickToolActive(tool.id)).slice(0, 1);
  }, [density, isQuickToolActive, availableQuickTools]);

  const collapsedQuickTools = useMemo(() => {
    const inlineIds = new Set(visibleInlineTools.map((t) => t.id));
    return availableQuickTools.filter((t) => !inlineIds.has(t.id));
  }, [visibleInlineTools, availableQuickTools]);

  const collapsedActiveCount = collapsedQuickTools.filter((t) => isQuickToolActive(t.id)).length;
  const extraActiveCount = collapsedActiveCount + activeToolsCount;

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
      <div
        ref={barRef}
        className="q-equip-bar"
        data-density={density}
        data-testid="composer-equipment-bar"
      >
        {/* 文件夹上传中的临时进度胶囊（完成后自动消失，零常驻占位） */}
        {folderUploadProgress ? (
          <span
            className="q-scene-pill is-active"
            data-testid="composer-folder-upload-progress"
            title={`正在上传文件夹 ${folderUploadProgress.label || ''}`}
          >
            <Icon name="upload" size={13} />
            <span>{`上传中 ${folderUploadProgress.done}/${folderUploadProgress.total}…`}</span>
          </span>
        ) : null}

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

        {/* 2. 中部 3 个跨员工高频按需工具胶囊（引用资料库 / 网页操作 / 内网邮箱，按授权动态显隐） */}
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

        {/* 3. 单层「技能与连接器」胶囊（直接勾选当前会话按需挂载的技能与连接器，窄分屏下兼顾溢出胶囊收纳） */}
        {hasToolsDropdown || collapsedQuickTools.length > 0 ? (
          <button
            ref={moreBtnRef}
            type="button"
            className={`q-scene-pill q-scene-pill--more${moreOpen || extraActiveCount > 0 ? ' is-active' : ''}`}
            aria-haspopup="menu"
            aria-expanded={moreOpen ? 'true' : 'false'}
            data-testid="composer-more-btn"
            title="为当前会话按需勾选技能与 MCP 连接器"
            onClick={openMoreMenu}
          >
            <Icon name="layers" size={13} />
            <span>技能与连接器</span>
            {extraActiveCount > 0 ? <span className="q-equip-count">{extraActiveCount}</span> : null}
          </button>
        ) : null}
      </div>

      {/* 合并后的「+」统一上传上拉菜单（上传文件 / 上传文件夹） */}
      {attachMenuOpen && portalHost
        ? createPortal(
            <div
              ref={attachMenuRef}
              className="q-composer-pop q-mode-pop"
              role="menu"
              data-testid="composer-attach-menu"
              style={{
                position: 'fixed',
                left: attachMenuPos.left,
                top: attachMenuPos.top,
                bottom: attachMenuPos.bottom,
                maxHeight: attachMenuPos.maxHeight,
                overflowY: 'auto',
                overscrollBehavior: 'contain',
                zIndex: 960,
              }}
            >
              <button
                type="button"
                role="menuitem"
                className="q-mode-pop__opt"
                data-testid="composer-attach-files-btn"
                onClick={triggerNativeAttachFiles}
              >
                <span className="q-mode-pop__icon">
                  <Icon name="file" size={15} />
                </span>
                <span className="q-mode-pop__body">
                  <span className="q-mode-pop__title">上传文件</span>
                  <span className="q-mode-pop__desc">图片、Word、Excel、PDF 等</span>
                </span>
              </button>
              <button
                type="button"
                role="menuitem"
                className="q-mode-pop__opt"
                disabled={Boolean(folderUploadProgress)}
                data-testid="composer-attach-folder-btn"
                onClick={openChatFolderPicker}
              >
                <span className="q-mode-pop__icon">
                  <Icon name="folder" size={15} />
                </span>
                <span className="q-mode-pop__body">
                  <span className="q-mode-pop__title">上传文件夹</span>
                  <span className="q-mode-pop__desc">保留多级目录并关联当前对话</span>
                </span>
              </button>
            </div>,
            portalHost,
          )
        : null}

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

      {/* 单层「技能与连接器」向上弹出勾选清单 */}
      {moreOpen && portalHost
        ? createPortal(
            <div
              ref={moreMenuRef}
              className="q-composer-pop q-more-pop"
              data-testid="composer-tools-menu"
              style={{
                position: 'fixed',
                left: morePos.left,
                top: morePos.top,
                bottom: morePos.bottom,
                maxHeight: morePos.maxHeight,
                overflowY: 'auto',
                overscrollBehavior: 'contain',
                zIndex: 960,
              }}
            >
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
                          <span className="q-equip-count">{hasAllScope ? '全库' : citeCount}</span>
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

              <div className="q-equip-menu__inner">
                {selectableSkills.length > 0 ? (
                  <div className="q-equip-menu__sec">
                    <div className="q-equip-menu__hd">技能</div>
                    {selectableSkills.map((s) => {
                      const checked = equip.skills.includes(s.id);
                      return (
                        <button
                          key={s.id}
                          type="button"
                          className={`q-equip-menu__item${checked ? ' is-checked' : ''}`}
                          onClick={() =>
                            s.id === 'sgcc-intranet-mail' ? handleMailQuickClick() : toggleSkill(s.id)
                          }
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
                    <div className="q-equip-menu__hd">MCP 连接器</div>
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
