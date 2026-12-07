import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as Slots from '@deepseek-ai/dsh-client-ui-slots';
import {
  Button,
  Drawer,
  Field,
  Icon,
  InlineNotice,
  Input,
  QinghengRoot,
  Tag,
  fillComposerInput,
  formatBytes,
  instanceApiUrl,
  submitComposerInput,
  useToast,
  warmSession,
} from '@dsh-web/ui';
import { PBASE } from '../defaults.js';
import { runtimeBus } from '../runtimeBus.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';
import { armCapabilityInSession, attachCitationToSession } from './citationBus.js';

function fmtSec(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

function pickSupportedAudioMime() {
  if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') {
    return { mime: 'audio/webm', ext: '.webm' };
  }
  const candidates = [
    { mime: 'audio/webm;codecs=opus', ext: '.webm' },
    { mime: 'audio/webm', ext: '.webm' },
    { mime: 'audio/mp4', ext: '.m4a' },
    { mime: 'audio/ogg;codecs=opus', ext: '.ogg' },
  ];
  for (const c of candidates) {
    if (MediaRecorder.isTypeSupported(c.mime)) return c;
  }
  return { mime: '', ext: '.webm' };
}

function canUseLiveMic() {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') return false;
  return Boolean(
    window.isSecureContext &&
      navigator.mediaDevices &&
      typeof navigator.mediaDevices.getUserMedia === 'function' &&
      typeof MediaRecorder !== 'undefined',
  );
}

function findAuthorizedSupervisionPanelId(slots) {
  try {
    const entries = (slots && typeof slots.entries === 'function' && slots.entries('sidebar.panellist')) || [];
    for (const s of entries) {
      const id = String((s.options && s.options.id) || '');
      const label = String(Slots.resolveSlotLabel(s.options && s.options.label) || '');
      if (/supervision|督办/i.test(`${id} ${label}`)) {
        return id;
      }
    }
  } catch {
    // ignore
  }
  for (const app of runtimeBus.apps || []) {
    if (app && /supervision|督办/i.test(`${app.item || ''} ${app.title || ''}`)) {
      return app.item;
    }
  }
  return '';
}

function MeetingMinutesDrawerInner({
  open,
  onClose,
  sessions,
  uiWorkspace,
  remote,
  layout,
  slots,
}) {
  const toast = useToast();

  const [meetingTitle, setMeetingTitle] = useState('');
  const [recState, setRecState] = useState('idle'); // 'idle' | 'recording' | 'paused' | 'finalizing'
  const [elapsedSec, setElapsedSec] = useState(0);
  const [savedChunks, setSavedChunks] = useState(0);
  const [savedBytes, setSavedBytes] = useState(0);
  const [savedRelPath, setSavedRelPath] = useState('');
  const [audioBlob, setAudioBlob] = useState(null);
  const [audioFilename, setAudioFilename] = useState('');

  const [diarizing, setDiarizing] = useState(false);
  const [diarizeError, setDiarizeError] = useState('');
  const [rawSegments, setRawSegments] = useState([]);
  const [rawFullText, setRawFullText] = useState('');
  const [speakerMap, setSpeakerMap] = useState({});
  const [generatingDocx, setGeneratingDocx] = useState(false);
  const [quickVoiceState, setQuickVoiceState] = useState('idle'); // 'idle' | 'recording' | 'transcribing'

  const fileInputRef = useRef(null);
  const quickFileInputRef = useRef(null);
  const quickRecRef = useRef(null);
  const quickStreamRef = useRef(null);
  const quickChunksRef = useRef([]);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksMemRef = useRef([]);
  const recordingIdRef = useRef('');
  const recExtRef = useRef('.webm');
  const appendChainRef = useRef(Promise.resolve());
  const timerRef = useRef(null);

  const stopTracksAndTimer = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      try {
        streamRef.current.getTracks().forEach((t) => t.stop());
      } catch {
        // ignore
      }
      streamRef.current = null;
    }
    if (quickStreamRef.current) {
      try {
        quickStreamRef.current.getTracks().forEach((t) => t.stop());
      } catch {
        // ignore
      }
      quickStreamRef.current = null;
    }
  }, []);

  useEffect(() => () => stopTracksAndTimer(), [stopTracksAndTimer]);

  const distinctSpeakers = useMemo(() => {
    const seen = [];
    for (const seg of rawSegments) {
      const sp = String(seg?.speaker || '发言人 1').trim();
      if (sp && !seen.includes(sp)) seen.push(sp);
    }
    return seen;
  }, [rawSegments]);

  const renamedSegments = useMemo(
    () =>
      rawSegments.map((seg) => {
        const orig = String(seg?.speaker || '发言人 1').trim();
        const mapped = String(speakerMap[orig] || '').trim() || orig;
        return {
          ...seg,
          origSpeaker: orig,
          speaker: mapped,
        };
      }),
    [rawSegments, speakerMap],
  );

  const formattedDialogueText = useMemo(() => {
    if (renamedSegments.length > 0) {
      return renamedSegments
        .map((s) => `[${fmtSec(s.start)} - ${fmtSec(s.end)}] ${s.speaker}：${String(s.text || '').trim()}`)
        .join('\n');
    }
    let out = String(rawFullText || '');
    for (const [orig, next] of Object.entries(speakerMap)) {
      const cleanNext = String(next || '').trim();
      if (orig && cleanNext && orig !== cleanNext) {
        out = out.split(orig).join(cleanNext);
      }
    }
    return out;
  }, [renamedSegments, rawFullText, speakerMap]);

  const enqueueChunkAppend = useCallback(
    (blobChunk) => {
      if (!blobChunk || blobChunk.size === 0 || !recordingIdRef.current) return Promise.resolve();
      const recId = recordingIdRef.current;
      const ext = recExtRef.current;
      const curTitle = meetingTitle.trim();
      const nextTask = appendChainRef.current
        .then(async () => {
          const qs = new URLSearchParams({
            recordingId: recId,
            ext,
            ...(curTitle ? { title: curTitle } : {}),
          });
          const r = await fetch(instanceApiUrl(`api/dsh-web-library/recording/append?${qs.toString()}`), {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'content-type': blobChunk.type || 'application/octet-stream' },
            body: blobChunk,
          });
          const data = await r.json().catch(() => ({}));
          if (r.ok && data?.ok !== false) {
            setSavedChunks((n) => n + 1);
            if (data.size_bytes) setSavedBytes(Number(data.size_bytes));
            if (data.relPath) setSavedRelPath(String(data.relPath));
          }
        })
        .catch(() => {});
      appendChainRef.current = nextTask;
      return nextTask;
    },
    [meetingTitle],
  );

  const handleStartRecording = async () => {
    setDiarizeError('');
    if (!canUseLiveMic()) {
      setDiarizeError(
        '当前访问地址未开启 HTTPS 安全连接，浏览器限制直接调用麦克风录音。您可直接点击右侧「上传本地音频」选择 .mp3 / .m4a / .wav / .webm 会议录音文件（不受 HTTP/HTTPS 限制），或改用 HTTPS 地址访问。',
      );
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const { mime, ext } = pickSupportedAudioMime();
      recExtRef.current = ext;
      recordingIdRef.current = `rec_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
      chunksMemRef.current = [];
      setSavedChunks(0);
      setSavedBytes(0);
      setSavedRelPath('');
      setElapsedSec(0);

      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      recorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksMemRef.current.push(ev.data);
          void enqueueChunkAppend(ev.data);
        }
      };

      // 每 30 秒自动切片落入个人资料库「个人上传与笔记/会议录音/」，意外关闭标签页不丢已录片段
      recorder.start(30_000);
      setRecState('recording');
      timerRef.current = setInterval(() => {
        setElapsedSec((s) => s + 1);
      }, 1000);
    } catch (err) {
      stopTracksAndTimer();
      setDiarizeError(
        `无法访问麦克风（${err?.message || '权限被拒绝或未检测到音频输入设备'}），也可直接上传本地音频文件进行转写。`,
      );
    }
  };

  const handlePauseResume = () => {
    const rec = recorderRef.current;
    if (!rec) return;
    if (rec.state === 'recording') {
      rec.pause();
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      setRecState('paused');
    } else if (rec.state === 'paused') {
      rec.resume();
      timerRef.current = setInterval(() => {
        setElapsedSec((s) => s + 1);
      }, 1000);
      setRecState('recording');
    }
  };

  const handleStopRecording = async () => {
    const rec = recorderRef.current;
    if (!rec || rec.state === 'inactive') return;
    setRecState('finalizing');

    await new Promise((resolve) => {
      const prevOnStop = rec.onstop;
      rec.onstop = (ev) => {
        if (typeof prevOnStop === 'function') prevOnStop(ev);
        resolve();
      };
      try {
        rec.stop();
      } catch {
        resolve();
      }
    });

    stopTracksAndTimer();
    await appendChainRef.current;

    const ext = recExtRef.current || '.webm';
    const fullBlob = new Blob(chunksMemRef.current, {
      type: (chunksMemRef.current[0] && chunksMemRef.current[0].type) || 'audio/webm',
    });

    try {
      const finResp = await fetch(instanceApiUrl('api/dsh-web-library/recording/finalize'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          recordingId: recordingIdRef.current,
          title: meetingTitle.trim(),
        }),
      });
      const finData = await finResp.json().catch(() => ({}));
      if (finResp.ok && finData?.file) {
        setSavedRelPath(finData.file.relPath);
        setSavedBytes(finData.file.size_bytes || fullBlob.size);
        setAudioFilename(finData.file.title || `会议录音${ext}`);
        if (toast) toast(`录音已归档至资料库：${finData.file.relPath}`);
      } else {
        setAudioFilename(`${meetingTitle.trim() || '现场会议录音'}${ext}`);
      }
    } catch {
      setAudioFilename(`${meetingTitle.trim() || '现场会议录音'}${ext}`);
    }

    setAudioBlob(fullBlob);
    setRecState('idle');
  };

  const handleLocalAudioPicked = async (e) => {
    const file = e.target && e.target.files && e.target.files[0];
    if (e.target) e.target.value = '';
    if (!file) return;
    setDiarizeError('');
    setAudioBlob(file);
    setAudioFilename(file.name);
    if (!meetingTitle.trim()) {
      setMeetingTitle(file.name.replace(/\.[a-z0-9]{2,5}$/i, ''));
    }

    // 同步流式存入个人资料库「个人上传与笔记/会议录音/」备查
    try {
      const qs = new URLSearchParams({
        parentPath: '个人上传与笔记/会议录音',
        filename: file.name,
      });
      const up = await fetch(instanceApiUrl(`api/dsh-web-library/upload?${qs.toString()}`), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': file.type || 'application/octet-stream' },
        body: file,
      });
      const upData = await up.json().catch(() => ({}));
      if (up.ok && upData?.file?.relPath) {
        setSavedRelPath(upData.file.relPath);
        setSavedBytes(upData.file.size_bytes || file.size);
      }
    } catch {
      // ignore optional archive failure
    }
  };

  const handleRunDiarize = async () => {
    if (!audioBlob) {
      if (toast) toast('请先完成现场录音或选择本地会议音频文件', 'danger');
      return;
    }
    setDiarizing(true);
    setDiarizeError('');
    try {
      await warmSession(PBASE);
      const fd = new FormData();
      fd.append('file', audioBlob, audioFilename || 'meeting.webm');
      const resp = await fetch(`${PBASE}/api/open/v1/speech/diarize`, {
        method: 'POST',
        credentials: 'include',
        body: fd,
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.status === 503) {
        throw new Error(
          (data && (data.detail || data.error)) ||
            '平台尚未在管理后台配置多人声纹分离与语音转写服务池，请联系管理员在「运营管理台」配置语音服务地址。',
        );
      }
      if (!resp.ok) {
        throw new Error(
          (data && (data.detail || data.error || data.message)) ||
            `声纹分离转写请求失败（HTTP ${resp.status}）`,
        );
      }
      const segs = Array.isArray(data?.segments) ? data.segments : [];
      const text = String(data?.text || '').trim();
      setRawSegments(segs);
      setRawFullText(text);
      const initMap = {};
      for (const s of segs) {
        const sp = String(s?.speaker || '发言人 1').trim();
        if (sp && !(sp in initMap)) initMap[sp] = sp;
      }
      setSpeakerMap(initMap);
      if (toast) toast('多人声纹分离转写已完成，可在上方修改参会人真实姓名');
    } catch (err) {
      setDiarizeError(err.message || '声纹分离转写失败，请检查语音服务状态');
    } finally {
      setDiarizing(false);
    }
  };

  const transcribeQuickBlobToComposer = async (blob, filename = 'voice-input.webm') => {
    if (!blob || blob.size === 0) return;
    setQuickVoiceState('transcribing');
    setDiarizeError('');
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
            '平台尚未配置语音识别服务池，请管理员在「运营管理台 → 运营管控 → 公共能力与密钥」填写语音服务地址。',
        );
      }
      if (!r.ok) {
        throw new Error((data && (data.detail || data.error)) || `语音识别请求失败（HTTP ${r.status}）`);
      }
      const recognized = String(data?.text || '').trim();
      if (!recognized) {
        if (toast) toast('未识别到清晰语音内容，请靠近麦克风重试');
        return;
      }
      fillComposerInput(recognized, { onlyIfEmpty: false });
      onClose();
      if (toast) toast('已将语音识别文字填入当前对话输入框');
    } catch (err) {
      setDiarizeError(err.message || '语音转文字失败，请稍后重试');
    } finally {
      setQuickVoiceState('idle');
    }
  };

  const handleQuickDictateClick = async () => {
    if (quickVoiceState === 'transcribing') return;
    if (quickVoiceState === 'recording') {
      const rec = quickRecRef.current;
      if (rec && rec.state !== 'inactive') rec.stop();
      return;
    }
    setDiarizeError('');
    if (!canUseLiveMic()) {
      setDiarizeError('当前环境不支持直接开启浏览器麦克风，可点击旁侧「选择语音文件转文字」上传音频填入对话。');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      quickStreamRef.current = stream;
      quickChunksRef.current = [];
      const { mime, ext } = pickSupportedAudioMime();
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      quickRecRef.current = rec;
      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) quickChunksRef.current.push(ev.data);
      };
      rec.onstop = () => {
        if (quickStreamRef.current) {
          try {
            quickStreamRef.current.getTracks().forEach((t) => t.stop());
          } catch {
            // ignore
          }
          quickStreamRef.current = null;
        }
        const blob = new Blob(quickChunksRef.current, { type: rec.mimeType || mime || 'audio/webm' });
        void transcribeQuickBlobToComposer(blob, `voice-input${ext}`);
      };
      rec.start();
      setQuickVoiceState('recording');
    } catch (err) {
      setDiarizeError(`无法开启麦克风权限（${err?.message || '请检查站点麦克风授权'}），可改用选择语音文件转文字。`);
      setQuickVoiceState('idle');
    }
  };

  const handleQuickAudioFile = (e) => {
    const file = e.target && e.target.files && e.target.files[0];
    if (e.target) e.target.value = '';
    if (!file) return;
    void transcribeQuickBlobToComposer(file, file.name);
  };

  const handleInsertTranscriptToChat = () => {
    const transcript = formattedDialogueText.trim();
    if (!transcript) return;
    fillComposerInput(transcript, { onlyIfEmpty: false });
    onClose();
    if (toast) toast('已将转写对话记录填入当前对话输入框');
  };

  const handleGenerateOfficialDocx = async () => {
    const transcript = formattedDialogueText.trim();
    if (!transcript) {
      if (toast) toast('请先执行声纹分离转写获得会议对话记录', 'danger');
      return;
    }
    setGeneratingDocx(true);
    try {
      const cleanTitle = (meetingTitle.trim() || '会议纪要').replace(/[<>:"/\\|?*]+/g, '_');
      const mdFilename = `${cleanTitle}_转写对话稿.md`;
      const mdBody = `# ${cleanTitle}（多人声纹分离转写稿）\n\n${transcript}\n`;
      const mdBlob = new Blob([mdBody], { type: 'text/markdown;charset=utf-8' });
      const qs = new URLSearchParams({
        parentPath: '个人上传与笔记/会议录音',
        filename: mdFilename,
      });
      const upResp = await fetch(instanceApiUrl(`api/dsh-web-library/upload?${qs.toString()}`), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'text/markdown;charset=utf-8' },
        body: mdBlob,
      });
      const upData = await upResp.json().catch(() => ({}));
      const savedTranscriptRel = upData?.file?.relPath || '';

      onClose();
      const sid = await ensureBlankSessionWithPreset(
        { sessions, uiWorkspace, remote, layout },
        'standard',
      );
      const targetKey = sid || 'draft';
      armCapabilityInSession(targetKey, { skillId: 'skill-audio-minutes' });
      armCapabilityInSession(targetKey, { skillId: 'skill-sgcc-word' });
      if (savedTranscriptRel) {
        attachCitationToSession(
          {
            id: savedTranscriptRel,
            relPath: savedTranscriptRel,
            scope: 'file',
            title: upData.file.title || mdFilename,
            ext: '.md',
          },
          targetKey,
        );
      }

      const prompt = savedTranscriptRel
        ? `请读取已关联的会议转写稿《${upData.file.title || mdFilename}》，结合 skill-audio-minutes 与 skill-sgcc-word 技能规范，提炼会议议题、讨论共识与议定待办责任清单，生成符合 GB/T 9704 国标公文版式的正式《${cleanTitle}.docx》会议纪要文档。`
        : `请结合 skill-audio-minutes 与 skill-sgcc-word 技能规范，将以下会议转写记录提炼整理为符合 GB/T 9704 国标公文版式的正式《${cleanTitle}.docx》会议纪要文档：\n\n${transcript.slice(0, 12000)}`;
      submitComposerInput(prompt, { onlyIfEmpty: false });
    } catch (err) {
      if (toast) toast(err.message || '发起正式会议纪要生成失败', 'danger');
    } finally {
      setGeneratingDocx(false);
    }
  };

  const handlePushToSupervision = () => {
    const transcript = formattedDialogueText.trim();
    if (!transcript) {
      if (toast) toast('请先执行声纹分离转写获得会议记录后再推送立项', 'danger');
      return;
    }
    const intentPayload = {
      type: 'create_from_minutes',
      title: meetingTitle.trim() || '会议议定督办事项',
      text: transcript,
      segments: renamedSegments,
      at: new Date().toISOString(),
    };
    try {
      sessionStorage.setItem('dsh.scenario.intent', JSON.stringify(intentPayload));
    } catch {
      // ignore sessionStorage quota error
    }
    window.dispatchEvent(new CustomEvent('dsh:scenario-intent', { detail: intentPayload }));

    const supPanelId = findAuthorizedSupervisionPanelId(slots);
    onClose();
    if (supPanelId && layout) {
      try {
        if (typeof layout.selectPanel === 'function') layout.selectPanel(supPanelId);
        else if (typeof layout.openPanel === 'function') layout.openPanel(supPanelId);
        if (toast) toast('已将会议议定事项推送至督办工作台立项');
        return;
      } catch {
        // ignore
      }
    }
    if (toast) {
      toast('议定事项已就绪并写入跨场景总线，请在左侧打开已授权的督办应用完成立项');
    }
  };

  const hasTranscript = renamedSegments.length > 0 || Boolean(rawFullText.trim());
  const hasDraftState = Boolean(audioBlob || hasTranscript || savedRelPath || meetingTitle.trim());

  const handleResetSession = useCallback(() => {
    stopTracksAndTimer();
    recorderRef.current = null;
    quickRecRef.current = null;
    chunksMemRef.current = [];
    recordingIdRef.current = '';
    setRecState('idle');
    setQuickVoiceState('idle');
    setElapsedSec(0);
    setSavedChunks(0);
    setSavedBytes(0);
    setSavedRelPath('');
    setAudioBlob(null);
    setAudioFilename('');
    setDiarizeError('');
    setRawSegments([]);
    setRawFullText('');
    setSpeakerMap({});
    setMeetingTitle('');
    if (toast) toast('已清空当前会议音频与转写内容');
  }, [stopTracksAndTimer, toast]);

  const handleDrawerClose = useCallback(() => {
    if (recState !== 'idle' || quickVoiceState !== 'idle') {
      stopTracksAndTimer();
      recorderRef.current = null;
      quickRecRef.current = null;
      setRecState('idle');
      setQuickVoiceState('idle');
    }
    if (onClose) onClose();
  }, [recState, quickVoiceState, stopTracksAndTimer, onClose]);

  return (
    <Drawer
      open={Boolean(open)}
      size="l"
      eyebrow="智能语音与会议协同"
      title="语音输入与会议纪要"
      onClose={handleDrawerClose}
      testId="meeting-minutes-drawer"
      footer={
        <>
          {hasDraftState ? (
            <Button
              variant="ghost"
              disabled={recState !== 'idle' || diarizing || generatingDocx}
              data-testid="minutes-reset-btn"
              onClick={handleResetSession}
            >
              清空重置
            </Button>
          ) : null}
          <Button variant="ghost" onClick={handleDrawerClose}>
            关闭
          </Button>
          <Button
            variant="secondary"
            icon="message"
            disabled={!hasTranscript}
            data-testid="minutes-insert-chat-btn"
            onClick={handleInsertTranscriptToChat}
          >
            填入当前对话
          </Button>
          <Button
            variant="secondary"
            icon="external"
            disabled={!hasTranscript}
            data-testid="minutes-push-supervision-btn"
            onClick={handlePushToSupervision}
          >
            推送议定事项至督办立项
          </Button>
          <Button
            variant="primary"
            icon="fileText"
            busy={generatingDocx}
            disabled={!hasTranscript}
            data-testid="minutes-generate-docx-btn"
            onClick={handleGenerateOfficialDocx}
          >
            生成正式会议纪要（.docx）
          </Button>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        {/* 快捷语音速记（一句话转文字填入当前对话输入框） */}
        <div className="q-minutes-card" data-testid="voice-quick-dictate-card">
          <div className="q-minutes-card__head">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Icon name="mic" size={16} />
              <span className="q-minutes-card__title">快捷语音输入（直接转文字填入对话输入框）</span>
            </div>
            {quickVoiceState === 'recording' ? <Tag tone="brand">正在聆听口述…</Tag> : null}
          </div>
          <div className="q-subtle">
            日常提问或交办任务时，可直接口述一段语音或选择短语音文件，识别结果将自动填入当前对话输入框供您审阅发送。
          </div>
          <input
            ref={quickFileInputRef}
            type="file"
            accept=".mp3,.m4a,.wav,.webm,.ogg,audio/*"
            style={{ display: 'none' }}
            onChange={handleQuickAudioFile}
          />
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <Button
              variant={quickVoiceState === 'recording' ? 'danger' : 'primary'}
              icon={quickVoiceState === 'recording' ? 'stop' : 'mic'}
              busy={quickVoiceState === 'transcribing'}
              disabled={recState !== 'idle'}
              data-testid="voice-quick-dictate-btn"
              onClick={() => void handleQuickDictateClick()}
            >
              {quickVoiceState === 'transcribing'
                ? '正在识别转文字…'
                : quickVoiceState === 'recording'
                  ? '结束口述并填入输入框'
                  : '开始语音口述'}
            </Button>
            <Button
              variant="secondary"
              icon="upload"
              disabled={quickVoiceState !== 'idle' || recState !== 'idle'}
              data-testid="voice-quick-upload-btn"
              onClick={() => quickFileInputRef.current && quickFileInputRef.current.click()}
            >
              选择语音文件转文字
            </Button>
          </div>
        </div>

        <Field label="会议主题名称（长时会议纪要）" hint="长时录音分片与转写文稿将自动归档至「个人资料库 → 个人上传与笔记 / 会议录音」">
          <Input
            value={meetingTitle}
            onChange={(e) => setMeetingTitle(e.target.value)}
            placeholder="例如：迎峰度冬保供电专题调度例会"
            data-testid="minutes-title-input"
          />
        </Field>

        {/* 步骤 1：长时防丢录音或上传音频 */}
        <div className="q-minutes-card">
          <div className="q-minutes-card__head">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Icon name="mic" size={16} />
              <span className="q-minutes-card__title">1. 现场防丢录音 / 上传会议音频</span>
            </div>
            {recState !== 'idle' ? (
              <Tag tone="brand">
                {recState === 'paused' ? `已暂停 · ${fmtSec(elapsedSec)}` : `录音中 · ${fmtSec(elapsedSec)}`}
              </Tag>
            ) : audioFilename ? (
              <Tag tone="brand">{`已就绪：${audioFilename}`}</Tag>
            ) : null}
          </div>

          <div className="q-subtle">
            现场录音每 30 秒自动分片落盘至个人资料库，即使意外关闭浏览器标签页也不会丢失已录片段；同样支持直接选择本地 .mp3 / .m4a / .wav / .webm 录音文件。
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept=".mp3,.m4a,.wav,.webm,.ogg,audio/*"
            style={{ display: 'none' }}
            onChange={handleLocalAudioPicked}
          />

          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            {recState === 'idle' ? (
              <Button
                variant="primary"
                icon="mic"
                data-testid="minutes-start-record-btn"
                onClick={handleStartRecording}
              >
                开始现场防丢录音
              </Button>
            ) : (
              <>
                <Button
                  variant="secondary"
                  icon={recState === 'paused' ? 'play' : 'pause'}
                  disabled={recState === 'finalizing'}
                  data-testid="minutes-pause-record-btn"
                  onClick={handlePauseResume}
                >
                  {recState === 'paused' ? '继续录音' : '暂停录音'}
                </Button>
                <Button
                  variant="danger"
                  icon="stop"
                  busy={recState === 'finalizing'}
                  data-testid="minutes-stop-record-btn"
                  onClick={handleStopRecording}
                >
                  结束并保存录音
                </Button>
              </>
            )}

            <Button
              variant="secondary"
              icon="upload"
              disabled={recState !== 'idle'}
              data-testid="minutes-upload-audio-btn"
              onClick={() => fileInputRef.current && fileInputRef.current.click()}
            >
              上传本地音频（.mp3/.m4a/.wav/.webm）
            </Button>

            <Button
              variant="primary"
              icon="waveform"
              busy={diarizing}
              disabled={!audioBlob || recState !== 'idle'}
              data-testid="minutes-run-diarize-btn"
              onClick={handleRunDiarize}
            >
              {diarizing ? '正在声纹分离转写…' : '开始多人声纹分离转写'}
            </Button>
          </div>

          {savedChunks > 0 || savedRelPath ? (
            <div className="q-minutes-status-line" data-testid="minutes-autosave-status">
              <span>
                {savedChunks > 0
                  ? `已自动落盘防丢保存 ${savedChunks} 个分片（${formatBytes(savedBytes)}）`
                  : `已归档音频原件（${formatBytes(savedBytes)}）`}
              </span>
              {savedRelPath ? <span>{`保存位置：${savedRelPath}`}</span> : null}
            </div>
          ) : null}
        </div>

        {diarizeError ? (
          <InlineNotice tone="warn" title="语音录制或转写提示">
            {diarizeError}
          </InlineNotice>
        ) : null}

        {/* 步骤 2：发言人姓名批量映射与带时间轴对话流 */}
        {hasTranscript ? (
          <div className="q-minutes-card" data-testid="minutes-transcript-section">
            <div className="q-minutes-card__head">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Icon name="waveform" size={16} />
                <span className="q-minutes-card__title">2. 发言人姓名映射与时间轴对话流</span>
              </div>
              <Tag>{`共识别 ${distinctSpeakers.length || 1} 位发言人 · ${renamedSegments.length} 段发言`}</Tag>
            </div>

            {distinctSpeakers.length > 0 ? (
              <div className="q-minutes-speaker-bar" data-testid="minutes-speaker-rename-bar">
                <div className="q-subtle" style={{ marginBottom: 6 }}>
                  发言人姓名映射（输入真实参会人姓名后，下方全部对话流与导出的纪要将实时批量替换）：
                </div>
                <div className="q-minutes-speaker-grid">
                  {distinctSpeakers.map((origSp) => (
                    <div key={origSp} className="q-minutes-speaker-chip">
                      <span className="q-minutes-speaker-orig">{origSp}</span>
                      <span className="q-sep">→</span>
                      <Input
                        size="sm"
                        value={speakerMap[origSp] ?? origSp}
                        onChange={(e) =>
                          setSpeakerMap((prev) => ({ ...prev, [origSp]: e.target.value }))
                        }
                        placeholder="输入真实姓名"
                        data-testid={`speaker-rename-input-${origSp}`}
                      />
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            <div className="q-minutes-dialogue-list" data-testid="minutes-dialogue-stream">
              {renamedSegments.length > 0 ? (
                renamedSegments.map((seg, idx) => (
                  <div key={idx} className="q-minutes-seg">
                    <div className="q-minutes-seg__meta">
                      <span className="q-minutes-seg__speaker">{seg.speaker}</span>
                      <span className="q-minutes-seg__time">
                        {fmtSec(seg.start)} - {fmtSec(seg.end)}
                      </span>
                    </div>
                    <div className="q-minutes-seg__text">{seg.text}</div>
                  </div>
                ))
              ) : (
                <div className="q-minutes-seg">
                  <div className="q-minutes-seg__text">{formattedDialogueText}</div>
                </div>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </Drawer>
  );
}

export function MeetingMinutesDrawer(props) {
  const [everOpened, setEverOpened] = useState(Boolean(props.open));
  useEffect(() => {
    if (props.open) setEverOpened(true);
  }, [props.open]);
  if (!everOpened && !props.open) return null;
  return (
    <QinghengRoot>
      <MeetingMinutesDrawerInner {...props} open={Boolean(props.open)} />
    </QinghengRoot>
  );
}
