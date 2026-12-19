import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  Combobox,
  EmptyState,
  Field,
  HelpTip,
  Icon,
  IconButton,
  InlineNotice,
  Input,
  QinghengRoot,
  SearchInput,
  Tag,
  Textarea,
  activatePanelById,
  fmtTime,
  formatBytes,
  instanceApiUrl,
  platformFetch,
  submitComposerInput,
  useConfirm,
  useToast,
  warmSession,
} from '@dsh-web/ui';
import { canUseLiveMic, fmtSec, pickSupportedAudioMime } from '../composer/audioUtils.js';
import { attachCitationToSession } from '../composer/citationBus.js';
import { MEETINGS_PANEL_ID, PBASE } from '../defaults.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';

const STANDARD_MEETING_TEMPLATE_ID = 'gbt9704';

function emptySummaryData(participants = []) {
  const today = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());
  return {
    meeting_date: today,
    host: '',
    attendees: participants.join('、'),
    overview: '',
    topics: [{ title: '', discussion: '', conclusion: '' }],
    action_items: [{ task: '', owner: '', dept: '', deadline: '', quote: '' }],
  };
}

async function libraryJsonFetch(subPath, { method = 'GET', body } = {}) {
  const resp = await fetch(instanceApiUrl(`api/dsh-web-library/${subPath.replace(/^\/+/, '')}`), {
    method,
    credentials: 'same-origin',
    headers: body !== undefined ? { 'content-type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || data?.ok === false) {
    throw new Error((data && (data.error || data.detail || data.message)) || `请求失败（HTTP ${resp.status}）`);
  }
  return data;
}

function MeetingWorkbenchInner({ layout, sessions, uiWorkspace, remote }) {
  const toast = useToast();
  const confirm = useConfirm();
  const inspectReadOnly = Boolean(globalThis.__dshInspectContext?.active);

  // 左侧历史台账
  const [meetings, setMeetings] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [activeId, setActiveId] = useState('');

  // 当前选中/草稿会议状态
  const [folderRelPath, setFolderRelPath] = useState('');
  const [meetingTitle, setMeetingTitle] = useState('');
  const [audioRelPath, setAudioRelPath] = useState('');
  const [audioFilename, setAudioFilename] = useState('');
  const [localAudioBlob, setLocalAudioBlob] = useState(null);
  const [rawSegments, setRawSegments] = useState([]);
  const [rawFullText, setRawFullText] = useState('');
  const [speakerMap, setSpeakerMap] = useState({});
  const [editingSegIdx, setEditingSegIdx] = useState(-1);
  const [activeTimeSec, setActiveTimeSec] = useState(0);

  // 录音状态
  const [recState, setRecState] = useState('idle'); // 'idle' | 'recording' | 'paused' | 'finalizing'
  const [elapsedSec, setElapsedSec] = useState(0);
  const [savedChunks, setSavedChunks] = useState(0);
  const [savedBytes, setSavedBytes] = useState(0);
  const [noticeErr, setNoticeErr] = useState('');
  const [diarizing, setDiarizing] = useState(false);
  const [savingMeta, setSavingMeta] = useState(false);

  // 右侧纪要与待办结构化提炼（统一单一通用标准纪要格式）
  const [summaryData, setSummaryData] = useState(() => emptySummaryData([]));
  const [synthesizing, setSynthesizing] = useState(false);
  const [exportingFmt, setExportingFmt] = useState('');
  const [docxRelPath, setDocxRelPath] = useState('');
  const [xlsxRelPath, setXlsxRelPath] = useState('');

  // 单位通讯录名录（用于参会人声纹一键实名映射与待办责任人快选）
  const [directoryUsers, setDirectoryUsers] = useState([]);

  const audioRef = useRef(null);
  const fileInputRef = useRef(null);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const chunksMemRef = useRef([]);
  const recordingIdRef = useRef('');
  const recExtRef = useRef('.webm');
  const appendChainRef = useRef(Promise.resolve());
  const timerRef = useRef(null);
  const activeIdRef = useRef('');
  const audioRelPathRef = useRef('');
  const sessionAudioRelRef = useRef('');
  const chunkAppendFailedRef = useRef(false);
  activeIdRef.current = activeId;
  audioRelPathRef.current = audioRelPath;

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
  }, []);

  useEffect(() => () => stopTracksAndTimer(), [stopTracksAndTimer]);

  useEffect(() => {
    let cancelled = false;
    platformFetch(PBASE, '/api/idp/directory')
      .then((res) => {
        if (cancelled) return;
        const users = Array.isArray(res?.users) ? res.users.filter((u) => u && u.enabled !== false) : [];
        setDirectoryUsers(users);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const colleagueOptions = useMemo(
    () =>
      directoryUsers.map((u) => {
        const displayName = String(u.display_name || u.real_name || u.name || u.username || '').trim();
        const dept = String(u.dept_name || u.org_name || '').trim();
        return {
          value: displayName,
          label: displayName,
          sub: dept || u.position_name || '',
          dept,
          keywords: `${displayName} ${u.username || ''} ${dept}`,
        };
      }),
    [directoryUsers],
  );

  const hydrateMeetingRecord = useCallback((m) => {
    if (!m) {
      activeIdRef.current = '';
      audioRelPathRef.current = '';
      setActiveId('');
      setFolderRelPath('');
      setMeetingTitle('');
      setAudioRelPath('');
      setAudioFilename('');
      setLocalAudioBlob(null);
      setRawSegments([]);
      setRawFullText('');
      setSpeakerMap({});
      setEditingSegIdx(-1);
      setSummaryData(emptySummaryData([]));
      setDocxRelPath('');
      setXlsxRelPath('');
      setNoticeErr('');
      return;
    }
    activeIdRef.current = m.id || '';
    audioRelPathRef.current = m.audioRelPath || '';
    setActiveId(m.id || '');
    setFolderRelPath(m.folderRelPath || '');
    setMeetingTitle(m.title || '');
    setAudioRelPath(m.audioRelPath || '');
    setAudioFilename(m.audioFilename || '');
    setLocalAudioBlob(null);
    setRawSegments(Array.isArray(m.rawSegments) ? m.rawSegments : []);
    setRawFullText(String(m.rawFullText || ''));
    setSpeakerMap(m.speakerMap && typeof m.speakerMap === 'object' ? m.speakerMap : {});
    setEditingSegIdx(-1);
    setSummaryData(
      m.summaryData && typeof m.summaryData === 'object'
        ? {
            ...emptySummaryData([]),
            ...m.summaryData,
            topics:
              Array.isArray(m.summaryData.topics) && m.summaryData.topics.length > 0
                ? m.summaryData.topics
                : [{ title: '', discussion: '', conclusion: '' }],
            action_items:
              Array.isArray(m.summaryData.action_items) && m.summaryData.action_items.length > 0
                ? m.summaryData.action_items
                : [{ task: '', owner: '', dept: '', deadline: '', quote: '' }],
          }
        : emptySummaryData([]),
    );
    setDocxRelPath(m.docxRelPath || '');
    setXlsxRelPath(m.xlsxRelPath || '');
    setNoticeErr('');
  }, []);

  const loadMeetings = useCallback(
    async (preferSelectId = '', { autoSelectFirst = false } = {}) => {
      setLoadingList(true);
      try {
        const res = await libraryJsonFetch('meetings');
        const list = Array.isArray(res?.meetings) ? res.meetings : [];
        setMeetings(list);
        if (preferSelectId) {
          const hit = list.find((x) => x.id === preferSelectId || x.folderRelPath === preferSelectId);
          if (hit) hydrateMeetingRecord(hit);
        } else if (autoSelectFirst && !activeIdRef.current && list.length > 0) {
          hydrateMeetingRecord(list[0]);
        }
      } catch (err) {
        setNoticeErr(err?.message || '读取会议台账失败');
      } finally {
        setLoadingList(false);
      }
    },
    [hydrateMeetingRecord],
  );

  useEffect(() => {
    void loadMeetings('', { autoSelectFirst: true });
    const onFilesChanged = () => void loadMeetings('', { autoSelectFirst: false });
    if (typeof window !== 'undefined') {
      window.addEventListener('dsh:library-files-changed', onFilesChanged);
      return () => window.removeEventListener('dsh:library-files-changed', onFilesChanged);
    }
    return undefined;
  }, [loadMeetings]);

  const persistCurrentMeeting = useCallback(
    async (overrides = {}) => {
      if (inspectReadOnly) return null;
      setSavingMeta(true);
      try {
        const payload = {
          id: activeId || undefined,
          folderRelPath: overrides.folderRelPath !== undefined ? overrides.folderRelPath : folderRelPath,
          title:
            (overrides.title !== undefined ? overrides.title : meetingTitle).trim() ||
            '未命名会议纪要',
          renameFolder: Boolean(overrides.renameFolder),
          audioRelPath: overrides.audioRelPath !== undefined ? overrides.audioRelPath : audioRelPath,
          audioFilename:
            overrides.audioFilename !== undefined ? overrides.audioFilename : audioFilename,
          rawSegments: overrides.rawSegments !== undefined ? overrides.rawSegments : rawSegments,
          rawFullText: overrides.rawFullText !== undefined ? overrides.rawFullText : rawFullText,
          speakerMap: overrides.speakerMap !== undefined ? overrides.speakerMap : speakerMap,
          templateId: STANDARD_MEETING_TEMPLATE_ID,
          summaryData: overrides.summaryData !== undefined ? overrides.summaryData : summaryData,
          docxRelPath: overrides.docxRelPath !== undefined ? overrides.docxRelPath : docxRelPath,
          xlsxRelPath: overrides.xlsxRelPath !== undefined ? overrides.xlsxRelPath : xlsxRelPath,
        };
        const res = await libraryJsonFetch('meetings/save', { method: 'POST', body: payload });
        const saved = res?.meeting;
        if (saved) {
          setActiveId(saved.id);
          setFolderRelPath(saved.folderRelPath);
          if (saved.audioRelPath) setAudioRelPath(saved.audioRelPath);
          if (saved.audioFilename) setAudioFilename(saved.audioFilename);
          setMeetings((prev) => {
            const others = prev.filter(
              (m) => m.id !== saved.id && m.folderRelPath !== saved.folderRelPath,
            );
            return [saved, ...others];
          });
        }
        return saved;
      } catch (err) {
        toast?.(err?.message || '保存会议记录失败', 'danger');
        return null;
      } finally {
        setSavingMeta(false);
      }
    },
    [
      inspectReadOnly,
      activeId,
      folderRelPath,
      meetingTitle,
      audioRelPath,
      audioFilename,
      rawSegments,
      rawFullText,
      speakerMap,
      summaryData,
      docxRelPath,
      xlsxRelPath,
      toast,
    ],
  );

  const distinctSpeakers = useMemo(() => {
    const seen = [];
    if (rawSegments.length > 0) {
      for (const seg of rawSegments) {
        const sp = String(seg?.speaker || '发言人 1').trim();
        if (sp && !seen.includes(sp)) seen.push(sp);
      }
      return seen;
    }
    for (const line of String(rawFullText || '').split(/\r?\n/)) {
      const m = line.trim().match(/^([^：\n:]{1,16})[：:]\s*\S/);
      if (m) {
        const sp = m[1].trim();
        if (sp && !seen.includes(sp)) seen.push(sp);
      }
    }
    return seen;
  }, [rawSegments, rawFullText]);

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

  const audioPlaybackUrl = useMemo(() => {
    if (!audioRelPath) return '';
    return instanceApiUrl(
      `api/dsh-web-library/download?path=${encodeURIComponent(audioRelPath)}&inline=1`,
    );
  }, [audioRelPath]);

  const handleSeekAudio = (sec) => {
    const el = audioRef.current;
    if (!el || !audioPlaybackUrl) return;
    try {
      el.currentTime = Math.max(0, Number(sec) || 0);
      const p = el.play();
      if (p && typeof p.catch === 'function') p.catch(() => {});
    } catch {
      // ignore media seek failure
    }
  };

  const enqueueChunkAppend = useCallback(
    (blobChunk, targetDir) => {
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
            ...(targetDir ? { targetFolder: targetDir } : {}),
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
            if (data.relPath) {
              const nextRel = String(data.relPath);
              sessionAudioRelRef.current = nextRel;
              audioRelPathRef.current = nextRel;
              setAudioRelPath(nextRel);
            }
          } else {
            chunkAppendFailedRef.current = true;
            setNoticeErr(
              `录音分片落盘失败（HTTP ${r.status}：${data?.error || '请检查空间配额或网络连接'}），停止录音时将自动尝试整段补传。`,
            );
          }
        })
        .catch((err) => {
          chunkAppendFailedRef.current = true;
          setNoticeErr(
            `录音分片保存异常（${err?.message || '网络波动'}），停止录音时将自动尝试整段补传。`,
          );
        });
      appendChainRef.current = nextTask;
      return nextTask;
    },
    [meetingTitle],
  );

  const handleStartRecording = async () => {
    if (inspectReadOnly) return;
    setNoticeErr('');
    if (!canUseLiveMic()) {
      setNoticeErr(
        '当前连接未开启 HTTPS 安全上下文，浏览器限制直接调用麦克风。请点击「上传录音文件」选择 .mp3 / .m4a / .wav / .webm 音频文件，或使用 HTTPS 地址访问。',
      );
      return;
    }
    try {
      let targetDir = folderRelPath;
      if (!targetDir) {
        const created = await persistCurrentMeeting({
          title: meetingTitle.trim() || `现场会议_${new Date().toLocaleDateString('zh-CN').replace(/\//g, '-')}`,
        });
        targetDir = created?.folderRelPath || '会议纪要';
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const { mime, ext } = pickSupportedAudioMime();
      recExtRef.current = ext;
      recordingIdRef.current = `rec_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
      sessionAudioRelRef.current = '';
      chunkAppendFailedRef.current = false;
      chunksMemRef.current = [];
      setSavedChunks(0);
      setSavedBytes(0);
      setElapsedSec(0);

      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      recorderRef.current = recorder;
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksMemRef.current.push(ev.data);
          void enqueueChunkAppend(ev.data, targetDir);
        }
      };
      recorder.start(30_000);
      setRecState('recording');
      timerRef.current = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    } catch (err) {
      stopTracksAndTimer();
      setNoticeErr(`无法开启麦克风（${err?.message || '未授权或无音频输入设备'}），可直接上传本地录音文件。`);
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
      timerRef.current = setInterval(() => setElapsedSec((s) => s + 1), 1000);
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
    chunksMemRef.current = [];

    let finalRel = sessionAudioRelRef.current || '';
    let finalName = `${meetingTitle.trim() || '现场会议录音'}${ext}`;
    if (!chunkAppendFailedRef.current) {
      try {
        const finData = await libraryJsonFetch('recording/finalize', {
          method: 'POST',
          body: {
            recordingId: recordingIdRef.current,
            title: meetingTitle.trim(),
          },
        });
        if (finData?.file?.relPath) {
          finalRel = finData.file.relPath;
          finalName = finData.file.title || finalName;
          sessionAudioRelRef.current = finalRel;
          audioRelPathRef.current = finalRel;
          setAudioRelPath(finalRel);
          setAudioFilename(finalName);
        }
      } catch {
        // keep existing appended relPath or fall back to fullBlob upload below
      }
    }

    if ((!finalRel || chunkAppendFailedRef.current) && fullBlob.size > 0) {
      try {
        const targetFolder = folderRelPath || '会议纪要';
        const qs = new URLSearchParams({
          parentPath: targetFolder,
          filename: finalName,
        });
        const up = await fetch(instanceApiUrl(`api/dsh-web-library/upload?${qs.toString()}`), {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': fullBlob.type || 'application/octet-stream' },
          body: fullBlob,
        });
        const upData = await up.json().catch(() => ({}));
        if (up.ok && upData?.file?.relPath) {
          finalRel = String(upData.file.relPath);
          sessionAudioRelRef.current = finalRel;
          audioRelPathRef.current = finalRel;
          chunkAppendFailedRef.current = false;
          setAudioRelPath(finalRel);
          setAudioFilename(finalName);
          setSavedBytes(upData.file.size_bytes || fullBlob.size);
          setNoticeErr('');
        } else {
          setNoticeErr(upData?.error || '录音归档上传失败，请检查个人资料库空间后重试');
        }
      } catch (err) {
        setNoticeErr(err?.message || '录音归档上传失败，请检查网络连接后重试');
      }
    }
    if (!finalRel) {
      finalRel = audioRelPathRef.current || audioRelPath;
    }

    setLocalAudioBlob(fullBlob);
    setRecState('idle');
    await persistCurrentMeeting({ audioRelPath: finalRel, audioFilename: finalName });
    if (finalRel) {
      toast?.('录音已自动归档至「资料库 → 会议纪要」');
    }
  };

  const handleUploadAudio = async (e) => {
    const file = e.target?.files?.[0];
    if (e.target) e.target.value = '';
    if (!file || inspectReadOnly) return;
    setNoticeErr('');
    const inferredTitle = meetingTitle.trim() || file.name.replace(/\.[a-z0-9]{2,5}$/i, '');
    if (!meetingTitle.trim()) setMeetingTitle(inferredTitle);

    try {
      let targetFolder = folderRelPath;
      if (!targetFolder) {
        const created = await persistCurrentMeeting({ title: inferredTitle });
        targetFolder = created?.folderRelPath || '会议纪要';
      }
      const qs = new URLSearchParams({
        parentPath: targetFolder,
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
        setLocalAudioBlob(file);
        setAudioFilename(file.name);
        audioRelPathRef.current = String(upData.file.relPath);
        setAudioRelPath(upData.file.relPath);
        setSavedBytes(upData.file.size_bytes || file.size);
        await persistCurrentMeeting({
          folderRelPath: targetFolder,
          title: inferredTitle,
          audioRelPath: upData.file.relPath,
          audioFilename: file.name,
        });
        toast?.(`录音文件已存入「${upData.file.relPath}」`);
      } else {
        setNoticeErr(upData?.error || `上传会议录音失败（HTTP ${up.status}），请检查文件大小与资料库配额`);
      }
    } catch (err) {
      setNoticeErr(err?.message || '上传会议录音失败');
    }
  };

  const handleRunDiarize = async () => {
    if (inspectReadOnly) return;
    setDiarizing(true);
    setNoticeErr('');
    try {
      let blobToSend = localAudioBlob;
      if (!blobToSend && audioPlaybackUrl) {
        const dl = await fetch(audioPlaybackUrl, { credentials: 'same-origin' });
        if (!dl.ok) throw new Error('读取已归档的会议录音文件失败');
        blobToSend = await dl.blob();
      }
      if (!blobToSend) {
        throw new Error('请先开始实时会议录音或上传本地会议音频文件');
      }
      await warmSession(PBASE);
      const fd = new FormData();
      fd.append('file', blobToSend, audioFilename || 'meeting.webm');
      const resp = await fetch(`${PBASE}/api/open/v1/speech/diarize`, {
        method: 'POST',
        credentials: 'include',
        body: fd,
      });
      const data = await resp.json().catch(() => ({}));
      if (resp.status === 503) {
        const msg =
          data?.detail ||
          data?.error?.message ||
          '平台尚未在运营管理台挂载多人声纹分离语音服务，请联系管理员在「运营管理台 → 服务与模型」配置语音服务池。';
        throw new Error(msg);
      }
      if (!resp.ok) {
        throw new Error(data?.detail || data?.error?.message || `声纹分离转写失败（HTTP ${resp.status}）`);
      }
      const segs = Array.isArray(data?.segments) ? data.segments : [];
      const text = String(data?.text || '').trim();
      const initMap = {};
      for (const s of segs) {
        const sp = String(s?.speaker || '发言人 1').trim();
        if (sp && !(sp in initMap)) initMap[sp] = sp;
      }
      setRawSegments(segs);
      setRawFullText(text);
      setSpeakerMap(initMap);
      await persistCurrentMeeting({
        rawSegments: segs,
        rawFullText: text,
        speakerMap: initMap,
      });
      toast?.('多人声纹分离转写已完成，可在下方选择通讯录同事一键替换发言人姓名');
    } catch (err) {
      setNoticeErr(err?.message || '多人声纹分离转写失败');
    } finally {
      setDiarizing(false);
    }
  };

  const handleUpdateSpeakerName = (origSp, nextName) => {
    const nextMap = { ...speakerMap, [origSp]: nextName };
    setSpeakerMap(nextMap);
    void persistCurrentMeeting({ speakerMap: nextMap });
  };

  const handleSegmentTextChange = (idx, nextText) => {
    setRawSegments((prev) => prev.map((s, i) => (i === idx ? { ...s, text: nextText } : s)));
  };

  const handleSynthesize = async () => {
    if (inspectReadOnly) return;
    const transcript = formattedDialogueText.trim();
    if (!transcript) {
      toast?.('请先完成录音转写或录入对话内容后再提炼纪要', 'danger');
      return;
    }
    setSynthesizing(true);
    setNoticeErr('');
    try {
      const participants = Array.from(
        new Set(
          distinctSpeakers
            .map((sp) => String(speakerMap[sp] || sp).trim())
            .filter(Boolean),
        ),
      );
      const res = await libraryJsonFetch('meetings/synthesize', {
        method: 'POST',
        body: {
          title: meetingTitle.trim() || '会议纪要',
          templateId: STANDARD_MEETING_TEMPLATE_ID,
          transcript,
          participants,
        },
      });
      if (res?.summaryData) {
        const sd = {
          ...emptySummaryData(participants),
          ...res.summaryData,
          topics:
            Array.isArray(res.summaryData.topics) && res.summaryData.topics.length > 0
              ? res.summaryData.topics
              : [{ title: '', discussion: '', conclusion: '' }],
          action_items:
            Array.isArray(res.summaryData.action_items) && res.summaryData.action_items.length > 0
              ? res.summaryData.action_items
              : [{ task: '', owner: '', dept: '', deadline: '', quote: '' }],
        };
        setSummaryData(sd);
        await persistCurrentMeeting({ summaryData: sd });
        toast?.('已提炼结构化会议纪要与行动待办台账');
      }
    } catch (err) {
      setNoticeErr(err?.message || 'AI 提炼会议纪要失败');
    } finally {
      setSynthesizing(false);
    }
  };

  const handleExportDeliverables = async (fmt) => {
    if (inspectReadOnly) return;
    setExportingFmt(fmt);
    setNoticeErr('');
    try {
      let targetFolder = folderRelPath;
      if (!targetFolder) {
        const saved = await persistCurrentMeeting();
        targetFolder = saved?.folderRelPath || '';
      }
      const res = await libraryJsonFetch('meetings/export', {
        method: 'POST',
        body: {
          folderRelPath: targetFolder,
          title: meetingTitle.trim() || '会议纪要',
          templateId: STANDARD_MEETING_TEMPLATE_ID,
          summaryData,
          exportFormat: fmt,
        },
      });
      if (res?.docxFile?.relPath) setDocxRelPath(res.docxFile.relPath);
      if (res?.xlsxFile?.relPath) setXlsxRelPath(res.xlsxFile.relPath);
      if (res?.meeting) {
        setFolderRelPath(res.meeting.folderRelPath);
        setMeetings((prev) => {
          const others = prev.filter(
            (m) => m.id !== res.meeting.id && m.folderRelPath !== res.meeting.folderRelPath,
          );
          return [res.meeting, ...others];
        });
      }
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('dsh:library-files-changed'));
      }
      const targetRelToOpen =
        fmt === 'xlsx' ? res?.xlsxFile?.relPath : res?.docxFile?.relPath || res?.xlsxFile?.relPath;
      toast?.(`已生成正式会议成果并归档至「${targetRelToOpen || '资料库 → 会议纪要'}」`);
    } catch (err) {
      setNoticeErr(err?.message || '导出会议成品文件失败');
    } finally {
      setExportingFmt('');
    }
  };

  const handleOpenInUniver = async (relPath) => {
    if (!relPath) return;
    if (typeof window !== 'undefined' && typeof window.__dshOpenNativeFilePreview === 'function') {
      activatePanelById(layout, null);
      await window.__dshOpenNativeFilePreview(relPath, { readOnly: inspectReadOnly, keepPanel: false });
    }
  };

  const handleBringToChat = async () => {
    const saved = !inspectReadOnly ? await persistCurrentMeeting() : null;
    const fRel = saved?.folderRelPath || folderRelPath;
    const sid = await ensureBlankSessionWithPreset(
      { sessions, uiWorkspace, remote, layout },
      'standard',
    );
    const targetKey = sid || 'draft';
    const cites = [];
    if (fRel) {
      cites.push({
        id: `${fRel}/转写对话实录.md`,
        relPath: `${fRel}/转写对话实录.md`,
        scope: 'file',
        title: `${meetingTitle.trim() || '会议'}-转写对话实录.md`,
        ext: '.md',
      });
    }
    if (docxRelPath) {
      cites.push({
        id: docxRelPath,
        relPath: docxRelPath,
        scope: 'file',
        title: docxRelPath.split('/').pop(),
        ext: '.docx',
      });
    }
    if (cites.length > 0) attachCitationToSession(cites, targetKey);
    submitComposerInput(
      `请基于已引用的《${meetingTitle.trim() || '本次会议'}》转写实录与纪要，协助核查关键议定事项或补充专项汇报材料。`,
      { onlyIfEmpty: true },
    );
  };

  const handleDeleteMeeting = async (item) => {
    if (inspectReadOnly) return;
    const targetRel = item.folderRelPath || item.audioRelPath;
    if (!targetRel) return;
    const ok = await confirm({
      title: '移入资料库回收站',
      body: `确认将《${item.title || '该场会议'}》及其关联录音、转写实录和纪要文件移入回收站吗？7 天内可随时在「资料库 → 回收站」一键完整恢复。`,
      confirmText: '移入回收站',
      danger: true,
    });
    if (!ok) return;
    try {
      await libraryJsonFetch('meetings/delete', {
        method: 'POST',
        body: { folderRelPath: item.folderRelPath, audioRelPath: item.audioRelPath },
      });
      toast?.('已移入 7 天防误删回收站');
      const nextList = meetings.filter(
        (m) => m.id !== item.id && m.folderRelPath !== item.folderRelPath,
      );
      setMeetings(nextList);
      if (item.id === activeId || item.folderRelPath === folderRelPath) {
        hydrateMeetingRecord(nextList[0] || null);
      }
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('dsh:library-files-changed'));
      }
    } catch (err) {
      toast?.(err?.message || '移入回收站失败', 'danger');
    }
  };

  const filteredMeetings = useMemo(() => {
    const kw = searchQuery.trim().toLowerCase();
    if (!kw) return meetings;
    return meetings.filter((m) => {
      const hay = [
        m.title,
        m.rawFullText,
        Object.values(m.speakerMap || {}).join(' '),
        m.summaryData?.overview,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return hay.includes(kw);
    });
  }, [meetings, searchQuery]);

  return (
    <div
      data-testid="meeting-workbench-page"
      style={{
        display: 'grid',
        gridTemplateColumns: '252px minmax(360px, 1.12fr) minmax(360px, 1fr)',
        height: '100%',
        minHeight: 0,
        background: 'var(--q-bg)',
        color: 'var(--q-text-1)',
        fontFamily: 'var(--q-font-sans)',
      }}
    >
      {/* 左栏：历史会议台账 */}
      <aside
        style={{
          display: 'flex',
          flexDirection: 'column',
          borderRight: '1px solid var(--q-line)',
          background: 'var(--q-surface-1)',
          minHeight: 0,
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '14px 14px 10px',
            gap: 8,
          }}
        >
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Icon name="recordCircle" size={16} style={{ color: 'var(--q-brand)' }} />
            <span style={{ fontSize: 15, fontWeight: 600 }}>会议纪要</span>
            <HelpTip title="会议纪要工作台说明">
              所有会议录音、转写实录、标准 Word 纪要与 Excel 待办台账统一归档于个人资料库「会议纪要/」目录；删除会议自动进入 7 天回收站。
            </HelpTip>
          </div>
          <Button
            size="sm"
            variant="primary"
            icon="plus"
            disabled={inspectReadOnly || recState !== 'idle'}
            data-testid="meeting-wb-new-btn"
            onClick={() => hydrateMeetingRecord(null)}
          >
            新建会议
          </Button>
        </div>

        <div style={{ padding: '0 12px 10px' }}>
          <SearchInput
            value={searchQuery}
            onChange={setSearchQuery}
            placeholder="搜索会议名称或参会人…"
            testId="meeting-wb-search"
          />
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: '0 8px 12px', display: 'flex', flexDirection: 'column', gap: 4 }}>
          {loadingList ? (
            <div className="q-subtle" style={{ padding: 18, textAlign: 'center', fontSize: 12.5 }}>
              正在读取会议台账…
            </div>
          ) : filteredMeetings.length === 0 ? (
            <div className="q-subtle" style={{ padding: '28px 12px', textAlign: 'center', fontSize: 12.5 }}>
              暂无历史会议记录，点击右上角「新建会议」开始实时录音或上传音频。
            </div>
          ) : (
            filteredMeetings.map((item) => {
              const isAct =
                (activeId && item.id === activeId) ||
                (folderRelPath && item.folderRelPath && item.folderRelPath === folderRelPath);
              const segCnt = Array.isArray(item.rawSegments) ? item.rawSegments.length : 0;
              return (
                <div
                  key={item.id || item.folderRelPath || item.audioRelPath}
                  role="button"
                  tabIndex={0}
                  data-testid={`meeting-wb-item-${item.id}`}
                  onClick={() => {
                    if (recState !== 'idle') return;
                    hydrateMeetingRecord(item);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && recState === 'idle') hydrateMeetingRecord(item);
                  }}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 5,
                    padding: '9px 10px',
                    borderRadius: 'var(--q-r-md)',
                    border: isAct ? '1px solid var(--q-brand)' : '1px solid transparent',
                    background: isAct ? 'var(--q-brand-subtle)' : 'transparent',
                    cursor: 'pointer',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                    <span
                      style={{
                        fontSize: 13.5,
                        fontWeight: isAct ? 600 : 500,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        minWidth: 0,
                        flex: 1,
                      }}
                      title={item.title}
                    >
                      {item.title || '未命名会议'}
                    </span>
                    {!inspectReadOnly ? (
                      <IconButton
                        icon="trash"
                        size="sm"
                        label="移入回收站"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDeleteMeeting(item);
                        }}
                      />
                    ) : null}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <span className="q-subtle" style={{ fontSize: 11.5 }}>
                      {fmtTime(item.updatedAt)}
                    </span>
                    {segCnt > 0 ? <Tag>{`${segCnt} 段发言`}</Tag> : null}
                    {item.docxRelPath ? <Tag tone="brand">已出纪要</Tag> : null}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* 中栏：录音/上传 · 音频定位回放 · 通讯录实名映射 · 互动对话流 */}
      <section
        style={{
          display: 'flex',
          flexDirection: 'column',
          borderRight: '1px solid var(--q-line)',
          minHeight: 0,
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            padding: '14px 16px 12px',
            borderBottom: '1px solid var(--q-line)',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
            background: 'var(--q-surface-1)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Input
              value={meetingTitle}
              disabled={inspectReadOnly}
              onChange={(e) => setMeetingTitle(e.target.value)}
              onBlur={() => {
                if (folderRelPath && meetingTitle.trim()) {
                  void persistCurrentMeeting({ renameFolder: true });
                }
              }}
              placeholder="输入会议主题（例如：迎峰度夏信息通信保障周例会）"
              data-testid="meeting-wb-title-input"
              style={{ fontWeight: 600, fontSize: 14.5 }}
            />
            {savingMeta ? <Tag>保存中…</Tag> : folderRelPath ? <Tag>已归档至资料库</Tag> : null}
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept=".mp3,.m4a,.wav,.webm,.ogg,audio/*"
            style={{ display: 'none' }}
            onChange={handleUploadAudio}
          />

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {recState === 'idle' ? (
              <Button
                size="sm"
                variant="primary"
                icon="recordCircle"
                disabled={inspectReadOnly}
                data-testid="meeting-wb-record-btn"
                onClick={() => void handleStartRecording()}
              >
                开始实时录音
              </Button>
            ) : (
              <>
                <Button
                  size="sm"
                  variant="secondary"
                  icon={recState === 'paused' ? 'play' : 'pause'}
                  disabled={recState === 'finalizing'}
                  onClick={handlePauseResume}
                >
                  {recState === 'paused' ? `继续 (${fmtSec(elapsedSec)})` : `暂停 (${fmtSec(elapsedSec)})`}
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  icon="stop"
                  busy={recState === 'finalizing'}
                  onClick={() => void handleStopRecording()}
                >
                  结束并保存
                </Button>
              </>
            )}

            <Button
              size="sm"
              variant="secondary"
              icon="upload"
              disabled={inspectReadOnly || recState !== 'idle'}
              data-testid="meeting-wb-upload-btn"
              onClick={() => fileInputRef.current?.click()}
            >
              上传录音文件
            </Button>

            <Button
              size="sm"
              variant="primary"
              icon="waveform"
              busy={diarizing}
              disabled={inspectReadOnly || recState !== 'idle' || (!localAudioBlob && !audioRelPath)}
              data-testid="meeting-wb-diarize-btn"
              onClick={() => void handleRunDiarize()}
            >
              {diarizing ? '声纹分离转写中…' : '多人声纹分离转写'}
            </Button>

            <HelpTip title="30 秒防丢分片与点击跳播说明">
              实时录音每 30 秒自动切片落入「资料库 → 会议纪要」，意外关闭网页不丢已录音频；转写完成后点击下方任意发言时间戳即可定位回放原声。
            </HelpTip>
          </div>

          {savedChunks > 0 || audioPlaybackUrl ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {savedChunks > 0 && recState !== 'idle' ? (
                <span className="q-subtle" style={{ fontSize: 12 }}>
                  {`已自动落盘保存 ${savedChunks} 个分片（${formatBytes(savedBytes)}）`}
                </span>
              ) : null}
              {recState === 'idle' && audioPlaybackUrl ? (
                <audio
                  ref={audioRef}
                  controls
                  preload="metadata"
                  src={audioPlaybackUrl}
                  onTimeUpdate={(e) => setActiveTimeSec(e.currentTarget.currentTime || 0)}
                  data-testid="meeting-wb-audio-player"
                  style={{ width: '100%', height: 34 }}
                />
              ) : null}
            </div>
          ) : null}
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 12 }}>
          {noticeErr ? (
            <InlineNotice tone="warn" title="会议录音与转写提示">
              {noticeErr}
            </InlineNotice>
          ) : null}

          {distinctSpeakers.length > 0 ? (
            <div
              style={{
                padding: '10px 12px',
                borderRadius: 'var(--q-r-md)',
                border: '1px solid var(--q-line)',
                background: 'var(--q-surface-1)',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
              data-testid="meeting-wb-speaker-mapper"
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                  参会人声纹实名映射（点选单位名录同事或直接输入姓名）
                </span>
                <Tag>{`${distinctSpeakers.length} 位发言人`}</Tag>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {distinctSpeakers.map((origSp) => (
                  <div
                    key={origSp}
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '76px 14px minmax(0, 1.1fr) minmax(0, 1fr)',
                      alignItems: 'center',
                      gap: 6,
                    }}
                  >
                    <Tag>{origSp}</Tag>
                    <span className="q-subtle" style={{ textAlign: 'center' }}>
                      →
                    </span>
                    <Combobox
                      value={colleagueOptions.some((o) => o.value === speakerMap[origSp]) ? speakerMap[origSp] : ''}
                      onChange={(val) => {
                        if (val) handleUpdateSpeakerName(origSp, val);
                      }}
                      options={colleagueOptions}
                      searchable
                      allowClear={false}
                      disabled={inspectReadOnly}
                      placeholder="从通讯录选同事"
                      searchPlaceholder="搜姓名或部门…"
                    />
                    <Input
                      size="sm"
                      disabled={inspectReadOnly}
                      value={speakerMap[origSp] ?? origSp}
                      onChange={(e) =>
                        setSpeakerMap((prev) => ({ ...prev, [origSp]: e.target.value }))
                      }
                      onBlur={() => void persistCurrentMeeting()}
                      placeholder="或直接输入姓名"
                      data-testid={`meeting-wb-speaker-input-${origSp}`}
                    />
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {renamedSegments.length > 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} data-testid="meeting-wb-segments">
              {renamedSegments.map((seg, idx) => {
                const startN = Number(seg.start) || 0;
                const endN = Number(seg.end) || startN + 3;
                const isPlayingSeg =
                  audioPlaybackUrl && activeTimeSec >= startN && activeTimeSec <= endN;
                const isEditing = editingSegIdx === idx && !inspectReadOnly;
                return (
                  <div
                    key={idx}
                    style={{
                      padding: '9px 12px',
                      borderRadius: 'var(--q-r-md)',
                      border: isPlayingSeg ? '1.5px solid var(--q-brand)' : '1px solid var(--q-line)',
                      background: isPlayingSeg ? 'var(--q-brand-subtle)' : 'var(--q-surface-1)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 5,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-1)' }}>
                        {seg.speaker}
                      </span>
                      <button
                        type="button"
                        data-testid={`meeting-wb-seek-${idx}`}
                        onClick={() => handleSeekAudio(startN)}
                        title="点击跳转至该时刻播放原声"
                        style={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: 4,
                          padding: '2px 7px',
                          borderRadius: 'var(--q-r-sm)',
                          border: '1px solid var(--q-line)',
                          background: 'var(--q-surface-2)',
                          color: 'var(--q-brand)',
                          fontSize: 11.5,
                          cursor: audioPlaybackUrl ? 'pointer' : 'default',
                          fontFamily: 'var(--q-font-mono)',
                        }}
                      >
                        <Icon name="play" size={11} />
                        {`${fmtSec(startN)} - ${fmtSec(endN)}`}
                      </button>
                    </div>

                    {isEditing ? (
                      <Textarea
                        rows={2}
                        value={seg.text || ''}
                        onChange={(e) => handleSegmentTextChange(idx, e.target.value)}
                        onBlur={() => {
                          setEditingSegIdx(-1);
                          void persistCurrentMeeting();
                        }}
                        autoFocus
                      />
                    ) : (
                      <div
                        onClick={() => {
                          if (!inspectReadOnly) setEditingSegIdx(idx);
                        }}
                        title={inspectReadOnly ? '' : '点击可直接修正转写字词'}
                        style={{
                          fontSize: 13.5,
                          lineHeight: 1.6,
                          color: 'var(--q-text-1)',
                          cursor: inspectReadOnly ? 'default' : 'text',
                        }}
                      >
                        {seg.text}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : rawFullText.trim() ? (
            <Field label="会议转写实录（可直接修订错别字）">
              <Textarea
                rows={14}
                disabled={inspectReadOnly}
                value={rawFullText}
                onChange={(e) => setRawFullText(e.target.value)}
                onBlur={() => void persistCurrentMeeting()}
              />
            </Field>
          ) : (
            <EmptyState
              icon="waveform"
              title="等待开始录音或上传会议音频"
              description="支持实时麦克风分片防丢录音或上传 .mp3 / .m4a / .wav / .webm 音频；也可直接在下方粘贴速记文稿后由右侧一键提炼标准会议纪要与待办台账。"
              action={
                !inspectReadOnly ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      setRawFullText(
                        '发言人 1：请各部门汇报重点工作推进情况。\n发言人 2：目前各项任务均按计划节点推进。\n',
                      )
                    }
                  >
                    直接录入文字速记
                  </Button>
                ) : null
              }
            />
          )}
        </div>
      </section>

      {/* 右栏：3 套纪要模板 · 结构化议题与待办台账 · Word/Excel 双导出与 Univer 在线精修 */}
      <section
        style={{
          display: 'flex',
          flexDirection: 'column',
          minHeight: 0,
          overflow: 'hidden',
          background: 'var(--q-surface-1)',
        }}
      >
        <div
          style={{
            padding: '14px 16px 12px',
            borderBottom: '1px solid var(--q-line)',
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span style={{ fontSize: 14, fontWeight: 600 }}>会议纪要与行动待办台账</span>
            <Button
              size="sm"
              variant="primary"
              icon="sparkles"
              busy={synthesizing}
              disabled={inspectReadOnly || !formattedDialogueText.trim()}
              data-testid="meeting-wb-synthesize-btn"
              onClick={() => void handleSynthesize()}
            >
              {synthesizing ? 'AI 提炼中…' : 'AI 提炼纪要与待办'}
            </Button>
          </div>
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'grid', gridTemplateColumns: '130px 120px 1fr', gap: 8 }}>
            <Field label="会议日期">
              <Input
                size="sm"
                disabled={inspectReadOnly}
                value={summaryData.meeting_date || ''}
                onChange={(e) =>
                  setSummaryData((p) => ({ ...p, meeting_date: e.target.value }))
                }
                onBlur={() => void persistCurrentMeeting()}
              />
            </Field>
            <Field label="主持人">
              <Input
                size="sm"
                disabled={inspectReadOnly}
                value={summaryData.host || ''}
                onChange={(e) => setSummaryData((p) => ({ ...p, host: e.target.value }))}
                onBlur={() => void persistCurrentMeeting()}
                placeholder="姓名"
              />
            </Field>
            <Field label="参会人员">
              <Input
                size="sm"
                disabled={inspectReadOnly}
                value={summaryData.attendees || ''}
                onChange={(e) => setSummaryData((p) => ({ ...p, attendees: e.target.value }))}
                onBlur={() => void persistCurrentMeeting()}
                placeholder="顿号分隔"
              />
            </Field>
          </div>

          <Field label="会议总体概况与核心结论">
            <Textarea
              rows={2}
              disabled={inspectReadOnly}
              value={summaryData.overview || ''}
              onChange={(e) => setSummaryData((p) => ({ ...p, overview: e.target.value }))}
              onBlur={() => void persistCurrentMeeting()}
              placeholder="概述本次会议背景与总体部署要求…"
            />
          </Field>

          {/* 结构化可编辑议题与结论表 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                会议议题与议定事项
              </span>
              {!inspectReadOnly ? (
                <Button
                  size="sm"
                  variant="ghost"
                  icon="plus"
                  onClick={() =>
                    setSummaryData((p) => ({
                      ...p,
                      topics: [...(p.topics || []), { title: '', discussion: '', conclusion: '' }],
                    }))
                  }
                >
                  添加议题
                </Button>
              ) : null}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {(summaryData.topics || []).map((tp, idx) => (
                <div
                  key={idx}
                  style={{
                    padding: '8px 10px',
                    borderRadius: 'var(--q-r-md)',
                    border: '1px solid var(--q-line)',
                    background: 'var(--q-bg)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <Tag>{`议题 ${idx + 1}`}</Tag>
                    <Input
                      size="sm"
                      disabled={inspectReadOnly}
                      value={tp.title || ''}
                      onChange={(e) =>
                        setSummaryData((p) => ({
                          ...p,
                          topics: p.topics.map((x, i) =>
                            i === idx ? { ...x, title: e.target.value } : x,
                          ),
                        }))
                      }
                      onBlur={() => void persistCurrentMeeting()}
                      placeholder="议题标题"
                      style={{ flex: 1 }}
                    />
                    {!inspectReadOnly && (summaryData.topics || []).length > 1 ? (
                      <IconButton
                        icon="trash"
                        size="sm"
                        label="移除议题"
                        onClick={() => {
                          const nextSummary = {
                            ...summaryData,
                            topics: (summaryData.topics || []).filter((_, i) => i !== idx),
                          };
                          setSummaryData(nextSummary);
                          void persistCurrentMeeting({ summaryData: nextSummary });
                        }}
                      />
                    ) : null}
                  </div>
                  <Textarea
                    rows={2}
                    disabled={inspectReadOnly}
                    value={tp.discussion || ''}
                    onChange={(e) =>
                      setSummaryData((p) => ({
                        ...p,
                        topics: p.topics.map((x, i) =>
                          i === idx ? { ...x, discussion: e.target.value } : x,
                        ),
                      }))
                    }
                    onBlur={() => void persistCurrentMeeting()}
                    placeholder="讨论要点与事实陈述…"
                  />
                  <Input
                    size="sm"
                    disabled={inspectReadOnly}
                    value={tp.conclusion || ''}
                    onChange={(e) =>
                      setSummaryData((p) => ({
                        ...p,
                        topics: p.topics.map((x, i) =>
                          i === idx ? { ...x, conclusion: e.target.value } : x,
                        ),
                      }))
                    }
                    onBlur={() => void persistCurrentMeeting()}
                    placeholder="议定结论 / 明确要求…"
                  />
                </div>
              ))}
            </div>
          </div>

          {/* 结构化可编辑行动待办台账表 */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                行动待办责任台账（可一键导出 Excel 跟进表）
              </span>
              {!inspectReadOnly ? (
                <Button
                  size="sm"
                  variant="ghost"
                  icon="plus"
                  data-testid="meeting-wb-add-action-btn"
                  onClick={() =>
                    setSummaryData((p) => ({
                      ...p,
                      action_items: [
                        ...(p.action_items || []),
                        { task: '', owner: '', dept: '', deadline: '', quote: '' },
                      ],
                    }))
                  }
                >
                  新增待办
                </Button>
              ) : null}
            </div>

            <div
              style={{
                border: '1px solid var(--q-line)',
                borderRadius: 'var(--q-r-md)',
                overflow: 'hidden',
              }}
            >
              <table className="q-table" style={{ width: '100%', fontSize: 12.5 }}>
                <thead>
                  <tr>
                    <th>待办事项</th>
                    <th style={{ width: 92 }}>责任人</th>
                    <th style={{ width: 96 }}>部门</th>
                    <th style={{ width: 88 }}>完成时限</th>
                    {!inspectReadOnly ? <th style={{ width: 38 }} /> : null}
                  </tr>
                </thead>
                <tbody>
                  {(summaryData.action_items || []).map((act, idx) => (
                    <tr key={idx}>
                      <td>
                        <Input
                          size="sm"
                          disabled={inspectReadOnly}
                          value={act.task || ''}
                          onChange={(e) =>
                            setSummaryData((p) => ({
                              ...p,
                              action_items: p.action_items.map((x, i) =>
                                i === idx ? { ...x, task: e.target.value } : x,
                              ),
                            }))
                          }
                          onBlur={() => void persistCurrentMeeting()}
                          placeholder="具体待办动作"
                        />
                      </td>
                      <td>
                        <Input
                          size="sm"
                          disabled={inspectReadOnly}
                          value={act.owner || ''}
                          onChange={(e) => {
                            const val = e.target.value;
                            const hit = colleagueOptions.find((o) => o.value === val.trim());
                            setSummaryData((p) => ({
                              ...p,
                              action_items: p.action_items.map((x, i) =>
                                i === idx
                                  ? { ...x, owner: val, dept: x.dept || hit?.dept || '' }
                                  : x,
                              ),
                            }));
                          }}
                          onBlur={() => void persistCurrentMeeting()}
                          placeholder="姓名"
                        />
                      </td>
                      <td>
                        <Input
                          size="sm"
                          disabled={inspectReadOnly}
                          value={act.dept || ''}
                          onChange={(e) =>
                            setSummaryData((p) => ({
                              ...p,
                              action_items: p.action_items.map((x, i) =>
                                i === idx ? { ...x, dept: e.target.value } : x,
                              ),
                            }))
                          }
                          onBlur={() => void persistCurrentMeeting()}
                          placeholder="部门"
                        />
                      </td>
                      <td>
                        <Input
                          size="sm"
                          disabled={inspectReadOnly}
                          value={act.deadline || ''}
                          onChange={(e) =>
                            setSummaryData((p) => ({
                              ...p,
                              action_items: p.action_items.map((x, i) =>
                                i === idx ? { ...x, deadline: e.target.value } : x,
                              ),
                            }))
                          }
                          onBlur={() => void persistCurrentMeeting()}
                          placeholder="时限"
                        />
                      </td>
                      {!inspectReadOnly ? (
                        <td>
                          <IconButton
                            icon="trash"
                            size="sm"
                            label="移除待办"
                            onClick={() => {
                              const prevItems = summaryData.action_items || [];
                              const nextSummary = {
                                ...summaryData,
                                action_items:
                                  prevItems.length > 1
                                    ? prevItems.filter((_, i) => i !== idx)
                                    : [{ task: '', owner: '', dept: '', deadline: '', quote: '' }],
                              };
                              setSummaryData(nextSummary);
                              void persistCurrentMeeting({ summaryData: nextSummary });
                            }}
                          />
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {docxRelPath || xlsxRelPath ? (
            <div
              style={{
                padding: '9px 12px',
                borderRadius: 'var(--q-r-md)',
                border: '1px solid var(--q-brand)',
                background: 'var(--q-brand-subtle)',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
              data-testid="meeting-wb-exported-files"
            >
              <span style={{ fontSize: 12.5, fontWeight: 600 }}>已归档成品（点击可在右侧在线打开精修）：</span>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {docxRelPath ? (
                  <Button size="sm" variant="secondary" icon="fileText" onClick={() => void handleOpenInUniver(docxRelPath)}>
                    {`打开 Word 纪要（${docxRelPath.split('/').pop()}）`}
                  </Button>
                ) : null}
                {xlsxRelPath ? (
                  <Button size="sm" variant="secondary" icon="table" onClick={() => void handleOpenInUniver(xlsxRelPath)}>
                    {`打开待办台账（${xlsxRelPath.split('/').pop()}）`}
                  </Button>
                ) : null}
              </div>
            </div>
          ) : null}
        </div>

        <div
          style={{
            padding: '10px 16px',
            borderTop: '1px solid var(--q-line)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            flexWrap: 'wrap',
            background: 'var(--q-surface-1)',
          }}
        >
          <Button
            size="sm"
            variant="ghost"
            icon="message"
            onClick={() => void handleBringToChat()}
            data-testid="meeting-wb-bring-chat-btn"
          >
            带入对话
          </Button>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <Button
              size="sm"
              variant="secondary"
              icon="table"
              busy={exportingFmt === 'xlsx'}
              disabled={inspectReadOnly || Boolean(exportingFmt)}
              data-testid="meeting-wb-export-xlsx-btn"
              onClick={() => void handleExportDeliverables('xlsx')}
            >
              导出待办 (.xlsx)
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon="fileText"
              busy={exportingFmt === 'docx'}
              disabled={inspectReadOnly || Boolean(exportingFmt)}
              data-testid="meeting-wb-export-docx-btn"
              onClick={() => void handleExportDeliverables('docx')}
            >
              导出 Word 纪要 (.docx)
            </Button>
          </div>
        </div>
      </section>
    </div>
  );
}

export function MeetingWorkbenchPage(props) {
  return (
    <QinghengRoot>
      <MeetingWorkbenchInner {...props} />
    </QinghengRoot>
  );
}
export { MEETINGS_PANEL_ID };
