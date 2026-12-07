import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Icon,
  QinghengRoot,
  appendComposerInput,
  instanceApiUrl,
  useToast,
  warmSession,
} from '@dsh-web/ui';
import { PBASE } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';
import {
  getCurrentModelMode,
  setCurrentModelMode,
  syncBlankSessionPtcForMode,
} from '../session/startPresetSession.js';
import { MeetingMinutesDrawer } from './MeetingMinutesDrawer.jsx';
import { canUseLiveMic, fmtSec, pickSupportedAudioMime } from './audioUtils.js';
import {
  attachCitationToSession,
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

const OFFICE_SCENES = [
  {
    id: 'writing',
    label: '帮我写作',
    icon: 'penLine',
    testId: 'composer-scene-writing-btn',
    skills: ['skill-sgcc-writing', 'skill-sgcc-word'],
    placeholder: '输入公文、汇报、通知或总结主题，为您起草标准版式文稿…',
  },
  {
    id: 'ppt',
    label: 'PPT 生成',
    icon: 'pptSlide',
    testId: 'composer-scene-ppt-btn',
    skills: ['skill-sgcc-pptx', 'skill-chart-report'],
    placeholder: '输入汇报主题、大纲或关联参考材料，为您生成 16:9 演示文稿…',
  },
  {
    id: 'data',
    label: '数据分析',
    icon: 'pieChart',
    testId: 'composer-scene-data-btn',
    skills: ['skill-excel-diff', 'skill-chart-report'],
    placeholder: '上传或引用表格数据，为您执行多表比对、口径统计与图表生成…',
  },
  {
    id: 'minutes',
    label: '记录会议',
    icon: 'recordCircle',
    testId: 'composer-scene-minutes-btn',
    action: 'open-minutes',
  },
];

function cleanToolTitle(m) {
  if (!m) return '扩展工具连接器';
  if (m.id === 'browser') return '网页操作';
  if (m.id === 'platform') return '个人资料库检索';
  return String(m.title || m.id).trim();
}

function applyComposerPlaceholder(nextPlaceholder) {
  if (typeof document === 'undefined') return;
  const card =
    document.querySelector('[data-composer-card]') ||
    document.querySelector('[data-composer-seat]');
  if (!card) return;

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
    const phCandidates = Array.from(
      card.querySelectorAll('[data-placeholder], [class*="placeholder" i]'),
    );
    phCandidates.forEach((node) => {
      if (node === ce || node.contains(ce) || node.children.length > 0) return;
      if (node.dataset.dshOrigText === undefined) {
        node.dataset.dshOrigText = node.textContent || '';
      }
      node.textContent = nextPlaceholder || node.dataset.dshOrigText || '';
    });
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

function computeUpwardPopoverPos(anchorEl, popWidth = 256) {
  if (!anchorEl || typeof window === 'undefined') {
    return { left: 16, top: undefined, bottom: 80, openUp: true };
  }
  const rect = anchorEl.getBoundingClientRect();
  const openUp = rect.top > 210 || window.innerHeight - rect.bottom < 260;
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - popWidth - 12));
  return {
    left,
    top: openUp ? undefined : rect.bottom + 8,
    bottom: openUp ? window.innerHeight - rect.top + 8 : undefined,
    openUp,
  };
}

function EquipmentBarInner({
  sessionId,
  sessions,
  uiWorkspace,
  remote,
  layout,
  slots,
}) {
  const toast = useToast();
  const { skills, mcps } = useRuntimeRoster();
  const sessionKey = sessionId || 'draft';
  const [equip, setEquip] = useState(() => getSessionEquipment(sessionKey));

  // 左侧折叠式单胶囊「极速 / 思考」上拉菜单
  const [modelMode, setModelMode] = useState(() => getCurrentModelMode());
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [modeMenuPos, setModeMenuPos] = useState({ left: 0, top: undefined, bottom: 80, openUp: true });

  // 中部高频办公场景胶囊与「更多」上拉菜单
  const [activeScene, setActiveScene] = useState('');
  const sceneOwnedSkillsRef = useRef([]);
  const [moreOpen, setMoreOpen] = useState(false);
  const [moreView, setMoreView] = useState('main'); // 'main' | 'tools'
  const [morePos, setMorePos] = useState({ left: 0, top: undefined, bottom: 80, openUp: true });
  const [ssoStatus, setSsoStatus] = useState(() => readSgccSsoStatus());

  // 独立「记录会议」工作台抽屉与大文件上传状态
  const [minutesOpen, setMinutesOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [density, setDensity] = useState('normal'); // 'normal' | 'compact' | 'tight'

  // 右下角独立圆形麦克风：纯对话语音转文字（Dictation）
  const [dictationHost, setDictationHost] = useState(null);
  const [dictState, setDictState] = useState('idle'); // 'idle' | 'recording' | 'transcribing'
  const [dictSec, setDictSec] = useState(0);
  const [dictFallbackOpen, setDictFallbackOpen] = useState(false);
  const [dictFallbackMsg, setDictFallbackMsg] = useState('');
  const [dictFallbackPos, setDictFallbackPos] = useState({ left: 0, top: undefined, bottom: 80, openUp: true });

  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);
  const uploadInputRef = useRef(null);
  const dictFileInputRef = useRef(null);
  const modeBtnRef = useRef(null);
  const modeMenuRef = useRef(null);
  const moreBtnRef = useRef(null);
  const moreMenuRef = useRef(null);
  const voiceBtnRef = useRef(null);
  const dictFallbackRef = useRef(null);
  const dictRecRef = useRef(null);
  const dictStreamRef = useRef(null);
  const dictChunksRef = useRef([]);
  const dictCancelRef = useRef(false);
  const dictTimerRef = useRef(null);

  const stopDictationResources = useCallback(() => {
    if (dictTimerRef.current) {
      clearInterval(dictTimerRef.current);
      dictTimerRef.current = null;
    }
    if (dictStreamRef.current) {
      try {
        dictStreamRef.current.getTracks().forEach((t) => t.stop());
      } catch {
        // ignore
      }
      dictStreamRef.current = null;
    }
  }, []);

  useEffect(() => () => {
    stopDictationResources();
    applyComposerPlaceholder('');
  }, [stopDictationResources]);

  // 标记宿主输入框底栏左右槽位、挂载右下角独立麦克风宿主，并监听可用宽度以在分屏/窄屏下自动收纳场景胶囊
  useEffect(() => {
    const barEl = barRef.current;
    if (!barEl || typeof window === 'undefined') return undefined;

    const cardEl =
      barEl.closest('[data-composer-card]') ||
      barEl.closest('[data-composer-seat]') ||
      barEl.parentElement;

    let mountedHost = null;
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
        let rightSlotEl = null;
        Array.from(toolbarEl.children).forEach((child) => {
          if (
            !child.contains(barEl) &&
            child.tagName !== 'INPUT' &&
            !child.hidden &&
            child.getAttribute('type') !== 'file'
          ) {
            child.setAttribute('data-dsh-composer-right', 'true');
            rightSlotEl = child;
          }
        });
        if (rightSlotEl) {
          let hostSpan = rightSlotEl.querySelector('[data-dsh-dictation-host="true"]');
          if (!hostSpan) {
            hostSpan = document.createElement('span');
            hostSpan.setAttribute('data-dsh-dictation-host', 'true');
            hostSpan.className = 'q-dictation-host';
            rightSlotEl.insertBefore(hostSpan, rightSlotEl.firstChild);
          }
          mountedHost = hostSpan;
          setDictationHost(hostSpan);
        }
      }
    }

    const updateDensity = () => {
      const w = (cardEl && cardEl.clientWidth) || window.innerWidth || 1440;
      const next = w < 460 ? 'tight' : w < 760 ? 'compact' : 'normal';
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
      if (mountedHost && mountedHost.parentElement) {
        mountedHost.parentElement.removeChild(mountedHost);
      }
    };
  }, []);

  // 初始化同步宿主当前模型档位，并监听全局「记录会议」唤起事件
  useEffect(() => {
    let cancelled = false;
    fetch(instanceApiUrl('api/dsh-web-market/model-mode'), { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (cancelled || !data || !data.mode) return;
        const next = setCurrentModelMode(data.mode);
        setModelMode(next);
        void syncBlankSessionPtcForMode({ sessions, remote }, next);
      })
      .catch(() => {});

    const onOpenMinutes = () => setMinutesOpen(true);
    window.addEventListener('dsh:open-meeting-minutes', onOpenMinutes);
    return () => {
      cancelled = true;
      window.removeEventListener('dsh:open-meeting-minutes', onOpenMinutes);
    };
  }, [sessions, remote]);

  const handleSwitchModelMode = useCallback(
    async (nextMode) => {
      setModeMenuOpen(false);
      if (nextMode !== 'fast' && nextMode !== 'thinking') return;
      if (nextMode === modelMode) return;
      const prevMode = modelMode;
      setCurrentModelMode(nextMode);
      setModelMode(nextMode);
      const targetModelId = nextMode === 'thinking' ? 'dsh-default' : 'dsh-fast';

      try {
        if (remote?.agentDefaultModel && typeof remote.agentDefaultModel.saveSelection === 'function') {
          await remote.agentDefaultModel.saveSelection({
            provider: 'intranet',
            model: targetModelId,
          });
        }
        const resp = await fetch(instanceApiUrl('api/dsh-web-market/model-mode'), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ mode: nextMode }),
        });
        if (!resp.ok) throw new Error('切换推理模式失败');
        await syncBlankSessionPtcForMode({ sessions, remote }, nextMode);
      } catch {
        setCurrentModelMode(prevMode);
        setModelMode(prevMode);
        if (toast) toast('切换模式失败，请稍后重试', 'danger');
      }
    },
    [modelMode, remote, sessions, toast],
  );

  useEffect(() => {
    setActiveEquipmentSession(sessionKey);
    const migrated = migrateDraftEquipmentIfNeeded(prevKeyRef.current, sessionKey);
    const changedSession = prevKeyRef.current !== sessionKey;
    prevKeyRef.current = sessionKey;
    const nextEquip = migrated || getSessionEquipment(sessionKey);
    setEquip(nextEquip);
    if (changedSession && sessionKey !== 'draft') {
      // 保留草稿态迁入新会话的场景提示，切换到已有历史会话时自动按实际技能匹配或恢复默认提示
      const matched = OFFICE_SCENES.find(
        (sc) => Array.isArray(sc.skills) && sc.skills.every((id) => nextEquip.skills.includes(id)),
      );
      setActiveScene(matched ? matched.id : '');
      applyComposerPlaceholder(matched ? matched.placeholder || '' : '');
    }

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

  // 统一处理浮层外部点击与 Esc 关闭
  useEffect(() => {
    if (!modeMenuOpen && !moreOpen && !dictFallbackOpen) return undefined;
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
        dictFallbackOpen &&
        dictFallbackRef.current &&
        !dictFallbackRef.current.contains(e.target) &&
        voiceBtnRef.current &&
        !voiceBtnRef.current.contains(e.target)
      ) {
        setDictFallbackOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setModeMenuOpen(false);
        setMoreOpen(false);
        setDictFallbackOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [modeMenuOpen, moreOpen, dictFallbackOpen]);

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

  const handleSceneClick = (scene) => {
    if (scene.action === 'open-minutes') {
      setMoreOpen(false);
      setMinutesOpen(true);
      return;
    }
    const cur = getSessionEquipment(sessionKey);
    const prevOwned = sceneOwnedSkillsRef.current || [];
    if (activeScene === scene.id) {
      const dropSet = new Set([...prevOwned, ...(scene.skills || [])]);
      const nextSkills = cur.skills.filter((id) => !dropSet.has(id));
      sceneOwnedSkillsRef.current = [];
      setActiveScene('');
      applyComposerPlaceholder('');
      syncEquipmentToHost(sessionKey, { ...cur, skills: nextSkills });
      return;
    }
    const baseSkills = cur.skills.filter((id) => !prevOwned.includes(id));
    const newlyAdded = (scene.skills || []).filter((id) => !baseSkills.includes(id));
    const mergedSkills = Array.from(new Set([...baseSkills, ...(scene.skills || [])]));
    sceneOwnedSkillsRef.current = newlyAdded;
    setActiveScene(scene.id);
    applyComposerPlaceholder(scene.placeholder || '');
    syncEquipmentToHost(sessionKey, { ...cur, skills: mergedSkills });
    setMoreOpen(false);
    const ce =
      document.querySelector('[data-composer-seat] [contenteditable="true"]') ||
      document.querySelector('[contenteditable="true"][role="textbox"]');
    if (ce) ce.focus();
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

  const openModeMenu = () => {
    if (modeMenuOpen) {
      setModeMenuOpen(false);
      return;
    }
    setMoreOpen(false);
    setDictFallbackOpen(false);
    setModeMenuPos(computeUpwardPopoverPos(modeBtnRef.current, 264));
    setModeMenuOpen(true);
  };

  const openMoreMenu = () => {
    if (moreOpen) {
      setMoreOpen(false);
      return;
    }
    setModeMenuOpen(false);
    setDictFallbackOpen(false);
    setMoreView('main');
    setSsoStatus(readSgccSsoStatus());
    setMorePos(computeUpwardPopoverPos(moreBtnRef.current, 264));
    setMoreOpen(true);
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
      toast('当前账号未启用内网统一认证扩展，可在工具箱开启后使用');
    }
  };

  // 纯对话语音转文字（Dictation）识别与直填输入框
  const transcribeDictationBlob = useCallback(
    async (blob, filename = 'dictation.webm') => {
      if (!blob || blob.size === 0) {
        setDictState('idle');
        return;
      }
      setDictState('transcribing');
      try {
        await warmSession(PBASE);
        const fd = new FormData();
        fd.append('file', blob, filename);
        fd.append('model', 'whisper-1');
        const r = await fetch(`${PBASE}/api/open/v1/speech/v1/audio/transcriptions`, {
          method: 'POST',
          credentials: 'include',
          body: fd,
        });
        const data = await r.json().catch(() => ({}));
        if (r.status === 503) {
          throw new Error(
            (data && (data.detail || data.error)) ||
              '平台尚未配置语音转写服务池，请联系管理员在运营管理台挂载语音服务地址。',
          );
        }
        if (!r.ok) {
          throw new Error((data && (data.detail || data.error)) || `语音转文字失败（HTTP ${r.status}）`);
        }
        const recognized = String(data?.text || '').trim();
        if (!recognized) {
          if (toast) toast('未识别到清晰语音，请靠近麦克风重试');
          return;
        }
        appendComposerInput(recognized);
      } catch (err) {
        if (toast) toast(err.message || '语音转文字失败，请稍后重试', 'danger');
      } finally {
        setDictState('idle');
        setDictSec(0);
      }
    },
    [toast],
  );

  const handleStartDictation = async () => {
    if (dictState !== 'idle') return;
    setModeMenuOpen(false);
    setMoreOpen(false);
    if (!canUseLiveMic()) {
      setDictFallbackMsg(
        '当前连接未开启 HTTPS 或浏览器限制直接调用麦克风，可选择本地短语音自动转文字填入输入框。',
      );
      setDictFallbackPos(computeUpwardPopoverPos(voiceBtnRef.current, 272));
      setDictFallbackOpen(true);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      dictStreamRef.current = stream;
      dictChunksRef.current = [];
      dictCancelRef.current = false;
      setDictSec(0);
      const { mime, ext } = pickSupportedAudioMime();
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      dictRecRef.current = rec;
      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) dictChunksRef.current.push(ev.data);
      };
      rec.onstop = () => {
        stopDictationResources();
        if (dictCancelRef.current) {
          dictChunksRef.current = [];
          setDictState('idle');
          setDictSec(0);
          return;
        }
        const blob = new Blob(dictChunksRef.current, { type: rec.mimeType || mime || 'audio/webm' });
        void transcribeDictationBlob(blob, `dictation${ext}`);
      };
      rec.start();
      setDictState('recording');
      dictTimerRef.current = setInterval(() => {
        setDictSec((s) => s + 1);
      }, 1000);
    } catch (err) {
      stopDictationResources();
      setDictState('idle');
      setDictFallbackMsg(
        `无法开启麦克风（${err?.message || '权限未授予'}），也可选择本地短语音转文字填入输入框。`,
      );
      setDictFallbackPos(computeUpwardPopoverPos(voiceBtnRef.current, 272));
      setDictFallbackOpen(true);
    }
  };

  const handleFinishDictation = () => {
    dictCancelRef.current = false;
    const rec = dictRecRef.current;
    if (rec && rec.state !== 'inactive') {
      rec.stop();
    } else {
      stopDictationResources();
      setDictState('idle');
    }
  };

  const handleCancelDictation = () => {
    dictCancelRef.current = true;
    const rec = dictRecRef.current;
    if (rec && rec.state !== 'inactive') {
      rec.stop();
    } else {
      stopDictationResources();
      setDictState('idle');
      setDictSec(0);
    }
  };

  const handleDictFallbackFile = (e) => {
    const file = e.target && e.target.files && e.target.files[0];
    if (e.target) e.target.value = '';
    setDictFallbackOpen(false);
    if (!file) return;
    void transcribeDictationBlob(file, file.name);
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

  const visibleInlineScenes = useMemo(() => {
    if (density === 'normal') return OFFICE_SCENES;
    if (density === 'compact') {
      return OFFICE_SCENES.filter(
        (sc, idx) => idx < 2 || sc.id === activeScene,
      );
    }
    return OFFICE_SCENES.filter((sc) => sc.id === activeScene);
  }, [density, activeScene]);

  const collapsedSkillScenes = useMemo(() => {
    const inlineIds = new Set(visibleInlineScenes.map((s) => s.id));
    return OFFICE_SCENES.filter((sc) => sc.id !== 'minutes' && !inlineIds.has(sc.id));
  }, [visibleInlineScenes]);

  const browserArmed = equip.mcps.includes('browser');
  const pdfToolkitArmed = equip.skills.includes('skill-pdf-toolkit');
  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const activeToolsCount = equip.skills.length + activeNonBrowserMcps.length;
  const citeCount = equip.citations.length;
  const hasAllScope = equip.citations.some((c) => c.scope === 'all' || c.id === '__library_all__');
  const hasToolsDropdown = selectableSkills.length > 0 || nonBrowserTools.length > 0;
  const extraActiveCount =
    (citeCount > 0 ? 1 : 0) +
    (browserArmed ? 1 : 0) +
    (pdfToolkitArmed ? 1 : 0) +
    activeNonBrowserMcps.length;

  const dictationWidget = (
    <div className="q-dictation-wrap">
      {dictState === 'recording' ? (
        <div className="q-dictation-live" data-testid="composer-dictation-live">
          <span className="q-dictation-pulse" aria-hidden="true" />
          <span className="q-dictation-timer">{fmtSec(dictSec)}</span>
          <button
            type="button"
            className="q-dictation-act q-dictation-act--done"
            data-testid="dictation-finish-btn"
            title="完成口述并转文字填入输入框"
            onClick={handleFinishDictation}
          >
            <Icon name="check" size={13} />
            <span>完成</span>
          </button>
          <button
            type="button"
            className="q-dictation-act q-dictation-act--cancel"
            data-testid="dictation-cancel-btn"
            aria-label="取消语音输入"
            title="取消本次语音口述"
            onClick={handleCancelDictation}
          >
            <Icon name="x" size={13} />
          </button>
        </div>
      ) : dictState === 'transcribing' ? (
        <div className="q-dictation-live q-dictation-live--busy" data-testid="composer-dictation-busy">
          <Icon name="waveform" size={14} />
          <span>转文字中…</span>
        </div>
      ) : (
        <button
          ref={voiceBtnRef}
          type="button"
          className="q-dictation-btn"
          data-testid="composer-voice-btn"
          aria-label="语音转文字"
          title="语音转文字：口述内容直接插入当前对话输入框"
          onClick={() => void handleStartDictation()}
        >
          <Icon name="mic" size={15} />
        </button>
      )}
    </div>
  );

  return (
    <>
      <input
        ref={uploadInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadFiles}
      />
      <input
        ref={dictFileInputRef}
        type="file"
        accept=".mp3,.m4a,.wav,.webm,.ogg,audio/*"
        style={{ display: 'none' }}
        onChange={handleDictFallbackFile}
      />

      <div
        ref={barRef}
        className="q-equip-bar"
        data-density={density}
        data-testid="composer-equipment-bar"
      >
        <span className="q-equip-divider" aria-hidden="true" />

        {/* 1. 左侧折叠式「极速 / 思考」单胶囊上拉触发器 */}
        <button
          ref={modeBtnRef}
          type="button"
          className={`q-mode-trigger${modeMenuOpen ? ' is-open' : ''}${modelMode === 'thinking' ? ' is-thinking' : ''}`}
          aria-haspopup="menu"
          aria-expanded={modeMenuOpen ? 'true' : 'false'}
          data-testid="composer-model-mode-pill"
          title={
            modelMode === 'thinking'
              ? '当前：思考模式（擅长复杂推理与深度分析），点击切换'
              : '当前：极速模式（快速获取答案与日常办公），点击切换'
          }
          onClick={openModeMenu}
        >
          <Icon name={modelMode === 'thinking' ? 'spark' : 'bolt'} size={13} />
          <span>{modelMode === 'thinking' ? '思考' : '极速'}</span>
          <Icon name="chevronRight" size={12} className="q-mode-trigger__chev" />
        </button>

        {/* 2. 中部高频真实办公场景快捷胶囊 */}
        {visibleInlineScenes.map((scene) => {
          const isMinutes = scene.action === 'open-minutes';
          const isActive = isMinutes ? minutesOpen : activeScene === scene.id;
          return (
            <button
              key={scene.id}
              type="button"
              className={`q-scene-pill${isActive ? ' is-active' : ''}`}
              aria-pressed={!isMinutes ? (isActive ? 'true' : 'false') : undefined}
              data-testid={scene.testId}
              onClick={() => handleSceneClick(scene)}
            >
              <Icon name={scene.icon} size={13} />
              <span>{scene.label}</span>
            </button>
          );
        })}

        {/* 3. 「更多」胶囊（向上弹出完整场景与底层高阶装备，首屏极简且能力零阉割） */}
        <button
          ref={moreBtnRef}
          type="button"
          className={`q-scene-pill q-scene-pill--more${moreOpen || extraActiveCount > 0 ? ' is-active' : ''}`}
          aria-haspopup="menu"
          aria-expanded={moreOpen ? 'true' : 'false'}
          data-testid="composer-more-btn"
          title="展开更多办公场景、个人资料库引用、网页操作与技能连接器"
          onClick={openMoreMenu}
        >
          <Icon name="grid" size={13} />
          <span>{uploading ? '上传中…' : '更多'}</span>
          {extraActiveCount > 0 ? <span className="q-equip-count">{extraActiveCount}</span> : null}
        </button>

        {/* 若宿主右侧发送槽尚未挂载，兜底在工具条末端渲染语音转文字按钮 */}
        {!dictationHost ? dictationWidget : null}
      </div>

      {/* 4. 右下角紧贴发送箭头左侧的独立圆形麦克风（纯对话语音转文字） */}
      {dictationHost ? createPortal(dictationWidget, dictationHost) : null}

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

      {/* 极速 / 思考 向上圆角选择卡片 */}
      {modeMenuOpen && typeof document !== 'undefined'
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
                zIndex: 1220,
              }}
            >
              <button
                type="button"
                role="menuitemradio"
                aria-checked={modelMode === 'fast' ? 'true' : 'false'}
                className={`q-mode-pop__opt${modelMode === 'fast' ? ' is-selected' : ''}`}
                data-testid="model-mode-fast-btn"
                onClick={() => void handleSwitchModelMode('fast')}
              >
                <span className="q-mode-pop__icon">
                  <Icon name="bolt" size={15} />
                </span>
                <span className="q-mode-pop__body">
                  <span className="q-mode-pop__title">极速</span>
                  <span className="q-mode-pop__desc">快速获取答案与日常办公</span>
                </span>
                <span className="q-mode-pop__check">
                  {modelMode === 'fast' ? <Icon name="check" size={15} /> : null}
                </span>
              </button>

              <button
                type="button"
                role="menuitemradio"
                aria-checked={modelMode === 'thinking' ? 'true' : 'false'}
                className={`q-mode-pop__opt${modelMode === 'thinking' ? ' is-selected' : ''}`}
                data-testid="model-mode-thinking-btn"
                onClick={() => void handleSwitchModelMode('thinking')}
              >
                <span className="q-mode-pop__icon">
                  <Icon name="spark" size={15} />
                </span>
                <span className="q-mode-pop__body">
                  <span className="q-mode-pop__title">思考</span>
                  <span className="q-mode-pop__desc">擅长复杂推理与深度分析</span>
                </span>
                <span className="q-mode-pop__check">
                  {modelMode === 'thinking' ? <Icon name="check" size={15} /> : null}
                </span>
              </button>
            </div>,
            document.body,
          )
        : null}

      {/* 「更多」向上弹出菜单（支持主菜单与技能连接器细粒度勾选二级视图） */}
      {moreOpen && typeof document !== 'undefined'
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
                zIndex: 1220,
              }}
            >
              {moreView === 'main' ? (
                <>
                  <div className="q-more-pop__sec">
                    <button
                      type="button"
                      className="q-more-pop__item"
                      data-testid="more-item-minutes"
                      onClick={() => {
                        setMoreOpen(false);
                        setMinutesOpen(true);
                      }}
                    >
                      <Icon name="recordCircle" size={15} />
                      <span className="q-more-pop__label">记录会议</span>
                      <span className="q-more-pop__meta">录音转纪要</span>
                    </button>

                    {collapsedSkillScenes.map((sc) => {
                      const on = activeScene === sc.id;
                      return (
                        <button
                          key={sc.id}
                          type="button"
                          className={`q-more-pop__item${on ? ' is-active' : ''}`}
                          data-testid={`more-scene-${sc.id}`}
                          onClick={() => handleSceneClick(sc)}
                        >
                          <Icon name={sc.icon} size={15} />
                          <span className="q-more-pop__label">{sc.label}</span>
                          {on ? <Icon name="check" size={14} /> : null}
                        </button>
                      );
                    })}

                    <button
                      type="button"
                      className={`q-more-pop__item${pdfToolkitArmed ? ' is-active' : ''}`}
                      data-testid="more-item-pdf-toolkit"
                      onClick={() => toggleSkill('skill-pdf-toolkit')}
                    >
                      <Icon name="fileText" size={15} />
                      <span className="q-more-pop__label">文档解析转换</span>
                      {pdfToolkitArmed ? (
                        <Icon name="check" size={14} />
                      ) : (
                        <span className="q-more-pop__meta">PDF/OFD</span>
                      )}
                    </button>
                  </div>

                  <div className="q-more-pop__sec">
                    <button
                      type="button"
                      className={`q-more-pop__item${citeCount > 0 ? ' is-active' : ''}`}
                      data-testid="composer-cite-library-btn"
                      onClick={openLibraryPicker}
                    >
                      <Icon name="book" size={15} />
                      <span className="q-more-pop__label">引用个人资料库</span>
                      {citeCount > 0 ? (
                        <span className="q-equip-count">{hasAllScope ? '全库' : citeCount}</span>
                      ) : null}
                    </button>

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
                      className={`q-more-pop__item${browserArmed ? ' is-active' : ''}`}
                      data-testid="composer-browser-toggle-btn"
                      onClick={() => toggleConnector('browser')}
                    >
                      <Icon name="globe" size={15} />
                      <span className="q-more-pop__label">网页操作</span>
                      {browserArmed ? (
                        <Icon name="check" size={14} />
                      ) : (
                        <span className="q-more-pop__meta">受控浏览器</span>
                      )}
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

                    {ssoStatus.mounted ? (
                      <button
                        type="button"
                        className={`q-more-pop__item${ssoStatus.loggedIn ? ' is-active' : ''}`}
                        data-testid="more-item-sgcc-sso"
                        onClick={triggerSgccSsoModal}
                      >
                        <Icon name="shield" size={15} />
                        <span className="q-more-pop__label">内网统一认证</span>
                        <span className="q-more-pop__right">
                          <span
                            className={`q-sso-dot${ssoStatus.loggedIn ? ' is-on' : ''}`}
                            aria-hidden="true"
                          />
                          <span className="q-more-pop__meta">
                            {ssoStatus.loggedIn ? '已认证' : '去登录'}
                          </span>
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
                      <div className="q-equip-menu__hd">扩展工具连接器</div>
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
            document.body,
          )
        : null}

      {/* 非 HTTPS 或麦克风受限时的轻量非阻塞短语音转文字提示 */}
      {dictFallbackOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={dictFallbackRef}
              className="q-composer-pop q-dict-pop"
              data-testid="dictation-fallback-popover"
              style={{
                position: 'fixed',
                left: dictFallbackPos.left,
                top: dictFallbackPos.top,
                bottom: dictFallbackPos.bottom,
                zIndex: 1220,
              }}
            >
              <div className="q-dict-pop__msg">{dictFallbackMsg}</div>
              <button
                type="button"
                className="q-more-pop__item is-active"
                data-testid="dictation-upload-audio-btn"
                onClick={() => dictFileInputRef.current && dictFileInputRef.current.click()}
              >
                <Icon name="upload" size={14} />
                <span className="q-more-pop__label">选择本地短语音转文字</span>
              </button>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}

export function EquipmentBar(props) {
  return (
    <QinghengRoot className="q-equip-root">
      <EquipmentBarInner {...props} />
    </QinghengRoot>
  );
}
