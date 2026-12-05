import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Icon,
  QinghengRoot,
  fillComposerInput,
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
import {
  attachCitationToSession,
  getSessionEquipment,
  migrateDraftEquipmentIfNeeded,
  setActiveEquipmentSession,
  subscribeSessionEquipment,
  syncEquipmentToHost,
} from './citationBus.js';

function cleanToolTitle(m) {
  if (!m) return '扩展工具连接器';
  if (m.id === 'browser') return '网页操作';
  if (m.id === 'platform') return '个人资料库检索';
  return String(m.title || m.id).trim();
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
  const [menuOpen, setMenuOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [menuPos, setMenuPos] = useState({ top: 0, left: 0, openUp: false });

  // 「极速 | 思考」双态逻辑档位（严禁暴露底层模型 ID，默认选中「极速」）
  const [modelMode, setModelMode] = useState(() => getCurrentModelMode());

  // 短语音录入状态
  const [voiceState, setVoiceState] = useState('idle'); // 'idle' | 'recording' | 'transcribing'
  const [minutesOpen, setMinutesOpen] = useState(false);
  const [density, setDensity] = useState('normal'); // 'normal' | 'compact' | 'tight'

  const prevKeyRef = useRef(sessionKey);
  const barRef = useRef(null);
  const uploadInputRef = useRef(null);
  const toolsBtnRef = useRef(null);
  const menuRef = useRef(null);
  const voiceRecRef = useRef(null);
  const voiceStreamRef = useRef(null);
  const voiceChunksRef = useRef([]);

  // 标记宿主输入框底栏左右槽位并监听输入框实际可用宽度，保障 1280x800 / 分屏态严格单行不折行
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
        Array.from(toolbarEl.children).forEach((child) => {
          if (
            !child.contains(barEl) &&
            child.tagName !== 'INPUT' &&
            !child.hidden &&
            child.getAttribute('type') !== 'file'
          ) {
            child.setAttribute('data-dsh-composer-right', 'true');
          }
        });
      }
    }

    const updateDensity = () => {
      const w = (cardEl && cardEl.clientWidth) || window.innerWidth || 1440;
      const next = w < 620 ? 'tight' : w < 840 ? 'compact' : 'normal';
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

  // 初始化同步宿主当前模型档位，并监听全局「新建智能会议纪要」指令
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
      if (voiceStreamRef.current) {
        try {
          voiceStreamRef.current.getTracks().forEach((t) => t.stop());
        } catch {
          // ignore
        }
        voiceStreamRef.current = null;
      }
    };
  }, [sessions, remote]);

  const handleSwitchModelMode = useCallback(
    async (nextMode) => {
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
    prevKeyRef.current = sessionKey;
    setEquip(migrated || getSessionEquipment(sessionKey));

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

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onDocDown = (e) => {
      if (
        menuRef.current &&
        !menuRef.current.contains(e.target) &&
        toolsBtnRef.current &&
        !toolsBtnRef.current.contains(e.target)
      ) {
        setMenuOpen(false);
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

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

  const handleToggleBrowser = () => {
    toggleConnector('browser');
  };

  const handleShortVoiceClick = async () => {
    if (voiceState === 'transcribing') return;
    if (voiceState === 'recording') {
      const rec = voiceRecRef.current;
      if (rec && rec.state !== 'inactive') {
        rec.stop();
      }
      return;
    }

    if (
      typeof window === 'undefined' ||
      !window.isSecureContext ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== 'function' ||
      typeof MediaRecorder === 'undefined'
    ) {
      if (toast) {
        toast(
          '当前为非加密 HTTP 访问，浏览器限制直接调用麦克风；请开启 HTTPS 访问（并安装内网根证书），或点击「会议纪要」上传本地音频转写。',
          'danger',
        );
      }
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      voiceStreamRef.current = stream;
      voiceChunksRef.current = [];
      const rec = new MediaRecorder(stream);
      voiceRecRef.current = rec;

      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) voiceChunksRef.current.push(ev.data);
      };

      rec.onstop = async () => {
        if (voiceStreamRef.current) {
          try {
            voiceStreamRef.current.getTracks().forEach((t) => t.stop());
          } catch {
            // ignore
          }
          voiceStreamRef.current = null;
        }
        const blob = new Blob(voiceChunksRef.current, { type: rec.mimeType || 'audio/webm' });
        if (blob.size === 0) {
          setVoiceState('idle');
          return;
        }
        setVoiceState('transcribing');
        try {
          await warmSession(PBASE);
          const fd = new FormData();
          fd.append('file', blob, 'voice-input.webm');
          fd.append('model', 'whisper-1');
          const r = await fetch(`${PBASE}/api/open/v1/speech/v1/audio/transcriptions`, {
            method: 'POST',
            credentials: 'include',
            body: fd,
          });
          const data = await r.json().catch(() => ({}));
          if (r.status === 503) {
            if (toast) {
              toast(
                (data && (data.detail || data.error)) ||
                  '平台尚未配置语音识别服务池，请管理员在「运营管理台 → 模型与算力路由」填写语音服务地址。',
                'danger',
              );
            }
            return;
          }
          if (!r.ok) {
            throw new Error((data && (data.detail || data.error)) || `语音识别请求失败（HTTP ${r.status}）`);
          }
          const recognized = String(data?.text || '').trim();
          if (recognized) {
            fillComposerInput(recognized, { onlyIfEmpty: false });
          } else if (toast) {
            toast('未识别到清晰语音内容，请靠近麦克风重试');
          }
        } catch (err) {
          if (toast) toast(err.message || '短语音转文字失败，请稍后重试', 'danger');
        } finally {
          setVoiceState('idle');
        }
      };

      rec.start();
      setVoiceState('recording');
    } catch {
      if (toast) {
        toast('无法开启麦克风权限，请检查浏览器站点权限设置或改用上传音频文件', 'danger');
      }
      setVoiceState('idle');
    }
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
        }
      }
      if (uploadedItems.length > 0) {
        attachCitationToSession(uploadedItems, sessionKey);
      }
    } catch {
      // ignore transient upload error
    } finally {
      setUploading(false);
    }
  };

  const openLibraryPicker = () => {
    if (typeof window.__dshLibraryPickModal === 'function') {
      window.__dshLibraryPickModal((picked) => {
        attachCitationToSession(picked, sessionKey);
      });
    }
  };

  const openToolsMenu = () => {
    if (menuOpen) {
      setMenuOpen(false);
      return;
    }
    if (toolsBtnRef.current) {
      const rect = toolsBtnRef.current.getBoundingClientRect();
      const openUp = rect.bottom + 300 > window.innerHeight && rect.top > 240;
      setMenuPos({
        left: Math.max(8, Math.min(rect.left, window.innerWidth - 270)),
        top: openUp ? rect.top - 6 : rect.bottom + 6,
        openUp,
      });
    }
    setMenuOpen(true);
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

  const browserArmed = equip.mcps.includes('browser');
  const activeNonBrowserMcps = equip.mcps.filter((id) => id !== 'browser');
  const activeToolsCount = equip.skills.length + activeNonBrowserMcps.length;
  const citeCount = equip.citations.length;
  const hasAllScope = equip.citations.some((c) => c.scope === 'all' || c.id === '__library_all__');
  const hasToolsDropdown = selectableSkills.length > 0 || nonBrowserTools.length > 0;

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
        <div
          className="q-mode-pill"
          role="group"
          aria-label="响应速度与思考深度档位"
          data-testid="composer-model-mode-pill"
        >
          <button
            type="button"
            className={`q-mode-pill__item${modelMode === 'fast' ? ' is-active' : ''}`}
            aria-pressed={modelMode === 'fast' ? 'true' : 'false'}
            data-testid="model-mode-fast-btn"
            title="极速档：秒级响应并启用并发批处理工具加速，适合日常问答、公文起草与批量核查"
            onClick={() => void handleSwitchModelMode('fast')}
          >
            <Icon name="bolt" size={13} />
            <span>极速</span>
          </button>
          <button
            type="button"
            className={`q-mode-pill__item${modelMode === 'thinking' ? ' is-active' : ''}`}
            aria-pressed={modelMode === 'thinking' ? 'true' : 'false'}
            data-testid="model-mode-thinking-btn"
            title="思考档：开启多步深度逻辑推演，适合复杂制度比对、专题方案设计与疑难分析"
            onClick={() => void handleSwitchModelMode('thinking')}
          >
            <Icon name="spark" size={13} />
            <span>思考</span>
          </button>
        </div>

        <button
          type="button"
          className="q-equip-btn"
          disabled={uploading}
          data-testid="composer-upload-file-btn"
          title="从本地电脑上传参考文档或表格（自动存入资料库「个人上传与笔记」并关联至本轮对话）"
          onClick={() => uploadInputRef.current && uploadInputRef.current.click()}
        >
          <Icon name="upload" size={14} />
          <span>{uploading ? '上传中…' : '上传'}</span>
        </button>

        <button
          type="button"
          className={`q-equip-btn${citeCount > 0 ? ' q-equip-btn--active' : ''}`}
          data-testid="composer-cite-library-btn"
          title="关联全量个人资料库、指定文件夹或多份参考文件"
          onClick={openLibraryPicker}
        >
          <Icon name="book" size={14} />
          <span>资料库</span>
          {citeCount > 0 ? (
            <span className="q-equip-count">{hasAllScope ? '全库' : citeCount}</span>
          ) : null}
        </button>

        <button
          type="button"
          className="q-equip-btn"
          data-testid="composer-meeting-minutes-btn"
          title="长时防丢会议录音或上传音频，多人声纹分离并一键生成正式公文纪要或推送督办立项"
          onClick={() => setMinutesOpen(true)}
        >
          <Icon name="waveform" size={14} />
          <span>会议纪要</span>
        </button>

        <button
          type="button"
          className={`q-equip-btn q-equip-btn--icon${voiceState === 'recording' ? ' q-equip-btn--recording' : ''}`}
          disabled={voiceState === 'transcribing'}
          data-testid="composer-voice-input-btn"
          aria-label="语音输入"
          title={
            voiceState === 'transcribing'
              ? '语音输入（正在识别转为文字…）'
              : voiceState === 'recording'
                ? '正在录音，再次点击结束并转为文字填入输入框'
                : '语音输入（短语音转文字）'
          }
          onClick={() => void handleShortVoiceClick()}
        >
          {voiceState === 'transcribing' ? (
            <span className="q-spin" aria-hidden="true" />
          ) : (
            <Icon name={voiceState === 'recording' ? 'stop' : 'mic'} size={15} />
          )}
        </button>

        <button
          type="button"
          className={`q-equip-btn q-equip-btn--capsule${browserArmed ? ' q-equip-btn--active' : ''}`}
          aria-pressed={browserArmed ? 'true' : 'false'}
          aria-label="网页操作"
          data-testid="composer-browser-toggle-btn"
          title="开启后可自动打开网页采集信息，遇到登录页自动弹出右侧面板供人工登录接管"
          onClick={handleToggleBrowser}
        >
          <Icon name="globe" size={14} />
          <span className="q-equip-cap-label">
            网页<span className="q-equip-cap-sub">操作</span>
          </span>
        </button>

        {hasToolsDropdown ? (
          <button
            ref={toolsBtnRef}
            type="button"
            className={`q-equip-btn q-equip-btn--capsule${activeToolsCount > 0 ? ' q-equip-btn--active' : ''}`}
            aria-expanded={menuOpen ? 'true' : 'false'}
            aria-label="技能与工具"
            data-testid="composer-tools-btn"
            title="按需勾选专业办公技能与扩展工具连接器"
            onClick={openToolsMenu}
          >
            <Icon name="layers" size={14} />
            <span className="q-equip-cap-label">
              技能<span className="q-equip-cap-sub">与工具</span>
            </span>
            {activeToolsCount > 0 ? <span className="q-equip-count">{activeToolsCount}</span> : null}
          </button>
        ) : null}
      </div>

      <MeetingMinutesDrawer
        open={minutesOpen}
        onClose={() => setMinutesOpen(false)}
        sessions={sessions}
        uiWorkspace={uiWorkspace}
        remote={remote}
        layout={layout}
        slots={slots}
      />

      {menuOpen && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={menuRef}
              className="q-equip-menu"
              data-testid="composer-tools-menu"
              style={{
                position: 'fixed',
                left: menuPos.left,
                top: menuPos.openUp ? undefined : menuPos.top,
                bottom: menuPos.openUp ? window.innerHeight - menuPos.top : undefined,
                zIndex: 1200,
              }}
            >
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
                        <span className="q-equip-menu__box">{checked ? <Icon name="check" size={12} /> : null}</span>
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
                        <span className="q-equip-menu__box">{checked ? <Icon name="check" size={12} /> : null}</span>
                        <span className="q-equip-menu__name">{cleanToolTitle(m)}</span>
                      </button>
                    );
                  })}
                </div>
              ) : null}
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
