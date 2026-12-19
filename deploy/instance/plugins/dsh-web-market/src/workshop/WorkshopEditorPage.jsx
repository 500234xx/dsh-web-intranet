import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Avatar,
  Button,
  Combobox,
  Field,
  FileDropzone,
  HelpTip,
  IconButton,
  InlineNotice,
  Input,
  Modal,
  PersonalKbTokensModal,
  Switch,
  Tag,
  Textarea,
  getInspectContext,
  instanceApiUrl,
  platformFetch,
  useConfirm,
  useDirtyGuard,
  useToast,
} from '@dsh-web/ui';
import { PBASE } from '../defaults.js';
import { useRuntimeRoster } from '../runtimeBus.js';
import { ConnectorForm } from './ConnectorForm.jsx';
import { McpInspectorPane } from './McpInspectorPane.jsx';
import {
  RUNNABLE_SCRIPT_EXT_RE,
  SkillWorkspacePane,
  b64ToText,
} from './SkillWorkspacePane.jsx';

function nowHHmm() {
  const parts = {};
  for (const p of new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(new Date())) {
    parts[p.type] = p.value;
  }
  return `${parts.hour === '24' ? '00' : parts.hour}:${parts.minute}`;
}

function categoryTitle(cat) {
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '技能';
  return 'MCP 连接器';
}

function sanitizeKebabSlug(raw) {
  return String(raw || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64);
}

function extractSimpleFrontmatter(md) {
  const txt = String(md || '').replace(/^\uFEFF/, '');
  const m = txt.match(/^[ \t]*---[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*---[ \t]*(?:\r?\n|$)/);
  if (!m) return {};
  const fm = m[1];
  const out = {};
  const readScalar = (key) => {
    const r = new RegExp(`^${key}\\s*:\\s*(.+)$`, 'm').exec(fm);
    if (!r) return '';
    return r[1].trim().replace(/^["']|["']$/g, '');
  };
  out.name = readScalar('name');
  out.license = readScalar('license');
  out.compatibility = readScalar('compatibility');
  out.allowedTools = readScalar('allowed-tools');
  const metaMatch = fm.match(/^metadata\s*:\s*\r?\n((?:[ \t]+[^\r\n]+\r?\n?)*)/m);
  if (metaMatch) {
    const rows = [];
    for (const ln of metaMatch[1].split(/\r?\n/)) {
      const kv = ln.match(/^[ \t]+([A-Za-z0-9_.-]+)\s*:\s*(.*)$/);
      if (kv) {
        rows.push({
          id: `meta-${rows.length}-${kv[1]}`,
          key: kv[1].trim(),
          value: kv[2].trim().replace(/^["']|["']$/g, ''),
        });
      }
    }
    out.metadataRows = rows;
  }
  return out;
}

export function WorkshopEditorPage({
  category,
  initialItem = null,
  catalogItems = [],
  workshopItems = [],
  onBack,
  onSaved,
}) {
  const confirm = useConfirm();
  const toast = useToast();
  const { skills: runtimeSkills, mcps: runtimeMcps } = useRuntimeRoster();

  const isCloneSeed = Boolean(initialItem && (!initialItem.id || initialItem.isCloneSeed));
  const [savedItem, setSavedItem] = useState(() => (initialItem && initialItem.id ? initialItem : null));
  const editSpec = (initialItem && initialItem.spec) || {};
  const draftKey = `dsh.ws.draft.${category}.${(savedItem && savedItem.id) || 'new'}`;

  const savedDraft = useMemo(() => {
    if (isCloneSeed || typeof localStorage === 'undefined') return null;
    try {
      const raw = localStorage.getItem(draftKey);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }, [draftKey, isCloneSeed]);

  const initialFm = useMemo(
    () => extractSimpleFrontmatter((savedDraft && savedDraft.skillMd) ?? (editSpec.skill_md || '')),
    [], // eslint-disable-line react-hooks/exhaustive-deps
  );

  const [title, setTitle] = useState(
    () => (savedDraft && savedDraft.title) ?? ((initialItem && initialItem.title) || ''),
  );
  const [skillSlug, setSkillSlug] = useState(
    () =>
      (savedDraft && savedDraft.skillSlug) ??
      ((initialItem && initialItem.slug) || initialFm.name || ''),
  );
  const [desc, setDesc] = useState(
    () => (savedDraft && savedDraft.desc) ?? ((initialItem && initialItem.description) || ''),
  );
  const [skillLicense, setSkillLicense] = useState(
    () => (savedDraft && savedDraft.skillLicense) ?? (initialFm.license || ''),
  );
  const [skillCompatibility, setSkillCompatibility] = useState(
    () => (savedDraft && savedDraft.skillCompatibility) ?? (initialFm.compatibility || ''),
  );
  const [skillAllowedTools, setSkillAllowedTools] = useState(
    () => (savedDraft && savedDraft.skillAllowedTools) ?? (initialFm.allowedTools || ''),
  );
  const [skillMetadataRows, setSkillMetadataRows] = useState(() =>
    Array.isArray(savedDraft && savedDraft.skillMetadataRows)
      ? savedDraft.skillMetadataRows
      : Array.isArray(initialFm.metadataRows)
        ? initialFm.metadataRows
        : [],
  );

  const [avatarChar, setAvatarChar] = useState(
    () =>
      (savedDraft && savedDraft.avatarChar) ??
      (editSpec.avatarChar || editSpec.avatar || (initialItem && initialItem.title && initialItem.title[0]) || '专'),
  );
  const [roleTitle, setRoleTitle] = useState(
    () => (savedDraft && savedDraft.roleTitle) ?? (editSpec.roleTitle || '业务专员'),
  );
  const [jobPrompt, setJobPrompt] = useState(
    () => (savedDraft && savedDraft.jobPrompt) ?? (editSpec.systemPrompt || ''),
  );
  const [starterPrompts, setStarterPrompts] = useState(() =>
    Array.isArray(savedDraft && savedDraft.starterPrompts)
      ? savedDraft.starterPrompts
      : Array.isArray(editSpec.starterPrompts)
        ? editSpec.starterPrompts
        : [],
  );
  const [selectedSkills, setSelectedSkills] = useState(() =>
    Array.isArray(savedDraft && savedDraft.selectedSkills)
      ? savedDraft.selectedSkills
      : Array.isArray(editSpec.skills)
        ? editSpec.skills
        : [],
  );
  const [selectedMcps, setSelectedMcps] = useState(() =>
    Array.isArray(savedDraft && savedDraft.selectedMcps)
      ? savedDraft.selectedMcps
      : Array.isArray(editSpec.mcps) && editSpec.mcps.length > 0
        ? editSpec.mcps
        : ['platform'],
  );
  const [selectedKbSpaces, setSelectedKbSpaces] = useState(() =>
    Array.isArray(savedDraft && savedDraft.selectedKbSpaces)
      ? savedDraft.selectedKbSpaces
      : Array.isArray(editSpec.kb_space_ids)
        ? editSpec.kb_space_ids
        : [],
  );
  const [availableKbSpaces, setAvailableKbSpaces] = useState([]);
  const [kbSpacesLoaded, setKbSpacesLoaded] = useState(false);
  const [kbTokenModalOpen, setKbTokenModalOpen] = useState(false);
  const [playwright, setPlaywright] = useState(() =>
    savedDraft && typeof savedDraft.playwright === 'boolean'
      ? savedDraft.playwright
      : Boolean(editSpec.playwright),
  );
  const [ptcEnabled, setPtcEnabled] = useState(() =>
    savedDraft && typeof savedDraft.ptcEnabled === 'boolean'
      ? savedDraft.ptcEnabled
      : Boolean(editSpec.ptcEnabled ?? editSpec.ptc_enabled),
  );

  const [skillMd, setSkillMd] = useState(
    () => (savedDraft && savedDraft.skillMd) ?? (editSpec.skill_md || ''),
  );
  const [skillFiles, setSkillFiles] = useState(() =>
    Array.isArray(savedDraft && savedDraft.skillFiles)
      ? savedDraft.skillFiles
      : Array.isArray(editSpec.files)
        ? editSpec.files
        : [],
  );
  const [activeFileTab, setActiveFileTab] = useState('SKILL.md');
  const [runArgs, setRunArgs] = useState('');
  const [runningScript, setRunningScript] = useState(false);
  const [runResult, setRunResult] = useState(null);
  const [archiveB64, setArchiveB64] = useState('');
  const [archiveName, setArchiveName] = useState('');
  const folderInputRef = useRef(null);
  const metaTouchedRef = useRef(false);

  const [mcpMode, setMcpMode] = useState(
    () => (savedDraft && savedDraft.mcpMode) ?? (editSpec.mode || 'remote_mcp'),
  );
  const [mcpTransport, setMcpTransport] = useState(() => {
    const rawT = String((savedDraft && savedDraft.mcpTransport) ?? (editSpec.transport || 'streamable-http')).toLowerCase();
    return rawT === 'stdio' ? 'stdio' : rawT === 'sse' ? 'sse' : 'streamable-http';
  });
  const [mcpUrl, setMcpUrl] = useState(
    () => (savedDraft && savedDraft.mcpUrl) ?? (editSpec.url || ''),
  );
  const [mcpCommand, setMcpCommand] = useState(
    () => (savedDraft && savedDraft.mcpCommand) ?? (editSpec.command || ''),
  );
  const [mcpArgs, setMcpArgs] = useState(() =>
    Array.isArray(savedDraft && savedDraft.mcpArgs)
      ? savedDraft.mcpArgs
      : Array.isArray(editSpec.args)
        ? editSpec.args
        : [],
  );
  const [mcpCwd, setMcpCwd] = useState(
    () => (savedDraft && savedDraft.mcpCwd) ?? (editSpec.cwd || ''),
  );
  const [mcpEnv, setMcpEnv] = useState(() => {
    if (Array.isArray(savedDraft && savedDraft.mcpEnv) && savedDraft.mcpEnv.length > 0) {
      return savedDraft.mcpEnv;
    }
    const rawEnv = editSpec && typeof editSpec.env === 'object' && editSpec.env ? editSpec.env : {};
    return Object.entries(rawEnv).map(([k, v], idx) => {
      const masked = String(v || '') === '******';
      return {
        id: `env-${idx}-${k}`,
        key: String(k),
        value: masked ? '' : String(v || ''),
        hasStoredSecret: masked,
      };
    });
  });
  const [mcpBaseUrl, setMcpBaseUrl] = useState(
    () => (savedDraft && savedDraft.mcpBaseUrl) ?? (editSpec.base_url || ''),
  );
  const [mcpEndpoints, setMcpEndpoints] = useState(() =>
    Array.isArray(savedDraft && savedDraft.mcpEndpoints)
      ? savedDraft.mcpEndpoints
      : Array.isArray(editSpec.endpoints)
        ? editSpec.endpoints
        : [],
  );
  const [mcpHeaders, setMcpHeaders] = useState(() => {
    if (Array.isArray(savedDraft && savedDraft.mcpHeaders) && savedDraft.mcpHeaders.length > 0) {
      return savedDraft.mcpHeaders.map((h, idx) => ({
        id: (h && h.id) || `hdr-${idx}-${(h && h.key) || ''}`,
        key: String((h && h.key) || ''),
        value: String((h && h.value) || ''),
        hasStoredSecret: Boolean(h && h.hasStoredSecret),
      }));
    }
    const rawHdrSource =
      (editSpec && editSpec.mode === 'http_compile' ? editSpec.upstream_headers : editSpec?.headers) || {};
    const raw = typeof rawHdrSource === 'object' ? rawHdrSource : {};
    return Object.entries(raw).map(([k, v], idx) => ({
      id: `hdr-${idx}-${k}`,
      key: String(k),
      value: '',
      hasStoredSecret: Boolean(v),
    }));
  });
  const [importedMcpServers, setImportedMcpServers] = useState([]);

  const [aiIdea, setAiIdea] = useState('');
  const [aiDrafting, setAiDrafting] = useState(false);

  const [testingMcp, setTestingMcp] = useState(false);
  const [callingMcpTool, setCallingMcpTool] = useState(false);
  const [importingMcpSpec, setImportingMcpSpec] = useState(false);
  const [mcpTestResult, setMcpTestResult] = useState(null);

  const [dirty, setDirty] = useState(Boolean(savedDraft || isCloneSeed));
  const [autoSaveAt, setAutoSaveAt] = useState('');
  const [saving, setSaving] = useState(false);
  const [errText, setErrText] = useState('');

  const [publishOpen, setPublishOpen] = useState(false);
  const [publishScope, setPublishScope] = useState('public');
  const [publishNote, setPublishNote] = useState('');
  const [publishing, setPublishing] = useState(false);

  useDirtyGuard(dirty);

  const loadAvailableKbSpaces = useCallback(async (forceRefresh = false, silent = true) => {
    try {
      const res = await platformFetch(
        PBASE,
        forceRefresh ? '/api/library/kb/spaces?refresh=1' : '/api/library/kb/spaces',
      );
      const spaces = Array.isArray(res?.spaces) ? res.spaces : [];
      setAvailableKbSpaces(spaces);
      setKbSpacesLoaded(true);
    } catch (err) {
      if (!silent && toast) {
        toast((err && err.message) || '刷新知识空间失败，请稍后重试', 'danger');
      }
    }
  }, [toast]);

  useEffect(() => {
    if (category !== 'preset') return undefined;
    void loadAvailableKbSpaces(false);
    return undefined;
  }, [category, loadAvailableKbSpaces]);

  const kbSpaceOptions = useMemo(
    () =>
      availableKbSpaces.map((sp) => ({
        value: String(sp.space_id),
        label: String(sp.name || sp.space_id),
        sub:
          sp.source === 'personal'
            ? `专属 Token（${sp.token_label || '专属 Token'}，上架审批后自动安全托管共享）`
            : sp.source === 'assigned'
              ? `场景共享（${sp.token_label || '平台托管'}）`
              : '公司公共知识库',
      })),
    [availableKbSpaces],
  );

  const selectedPersonalKbTokens = useMemo(() => {
    if (!kbSpacesLoaded) {
      return Array.isArray(editSpec.kb_token_ids) ? editSpec.kb_token_ids : [];
    }
    const idSet = new Set(selectedKbSpaces || []);
    const tokIds = new Set();
    for (const sp of availableKbSpaces || []) {
      if (sp && sp.source === 'personal' && sp.token_id && idSet.has(String(sp.space_id))) {
        tokIds.add(String(sp.token_id));
      }
    }
    return Array.from(tokIds);
  }, [availableKbSpaces, editSpec.kb_token_ids, kbSpacesLoaded, selectedKbSpaces]);

  const persistDraftSnapshot = useCallback(() => {
    if (getInspectContext().active || typeof localStorage === 'undefined') return;
    try {
      const draftHeaders = Array.isArray(mcpHeaders)
        ? mcpHeaders.map((h, idx) => {
            const k = String((h && h.key) || '');
            const isSecretHeader =
              /^(authorization|proxy-authorization|cookie|x-api-key|api-key|x-auth-token)$/i.test(
                k.trim(),
              );
            return {
              id: (h && h.id) || `hdr-${idx}-${k}`,
              key: k,
              value: isSecretHeader ? '' : String((h && h.value) || ''),
              hasStoredSecret: Boolean(h && h.hasStoredSecret),
            };
          })
        : [];
      const draftEnv = Array.isArray(mcpEnv)
        ? mcpEnv.map((r, idx) => {
            const k = String((r && r.key) || '');
            const isSecret = /(token|secret|key|pass|pwd|auth|cookie|credential)/i.test(k);
            return {
              id: (r && r.id) || `env-${idx}-${k}`,
              key: k,
              value: isSecret ? '' : String((r && r.value) || ''),
              hasStoredSecret: Boolean(r && r.hasStoredSecret),
            };
          })
        : [];
      localStorage.setItem(
        draftKey,
        JSON.stringify({
          title,
          skillSlug,
          desc,
          skillLicense,
          skillCompatibility,
          skillAllowedTools,
          skillMetadataRows,
          avatarChar,
          roleTitle,
          jobPrompt,
          starterPrompts,
          selectedSkills,
          selectedMcps,
          selectedKbSpaces,
          playwright,
          ptcEnabled,
          skillMd,
          skillFiles,
          mcpMode,
          mcpTransport,
          mcpUrl,
          mcpCommand,
          mcpArgs,
          mcpCwd,
          mcpEnv: draftEnv,
          mcpBaseUrl,
          mcpEndpoints,
          mcpHeaders: draftHeaders,
          updatedAt: new Date().toISOString(),
        }),
      );
      setAutoSaveAt(nowHHmm());
    } catch {
      // ignore storage quota
    }
  }, [
    draftKey,
    title,
    skillSlug,
    desc,
    skillLicense,
    skillCompatibility,
    skillAllowedTools,
    skillMetadataRows,
    avatarChar,
    roleTitle,
    jobPrompt,
    starterPrompts,
    selectedSkills,
    selectedMcps,
    selectedKbSpaces,
    playwright,
    ptcEnabled,
    skillMd,
    skillFiles,
    mcpMode,
    mcpTransport,
    mcpUrl,
    mcpCommand,
    mcpArgs,
    mcpCwd,
    mcpEnv,
    mcpBaseUrl,
    mcpEndpoints,
    mcpHeaders,
  ]);

  const mountedRef = useRef(false);
  const skipNextDirtyRef = useRef(false);
  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      return undefined;
    }
    if (skipNextDirtyRef.current) {
      skipNextDirtyRef.current = false;
      return undefined;
    }
    setDirty(true);
    const timer = setTimeout(() => {
      persistDraftSnapshot();
    }, 1500);
    return () => clearTimeout(timer);
  }, [persistDraftSnapshot]);

  const skillOptions = useMemo(() => {
    const map = new Map();
    for (const s of runtimeSkills || []) {
      if (s && s.id) map.set(s.id, { value: s.id, label: s.title || s.id });
    }
    for (const c of catalogItems || []) {
      if (c && c.category === 'skill' && c.enabled) {
        map.set(c.item, { value: c.item, label: c.title || c.item });
      }
    }
    for (const w of workshopItems || []) {
      if (w && w.category === 'skill' && w.status === 'active') {
        const sid = `custom-${w.slug}`;
        map.set(sid, { value: sid, label: `${w.title}（个人工坊）` });
      }
    }
    return Array.from(map.values());
  }, [runtimeSkills, catalogItems, workshopItems]);

  const connectorOptions = useMemo(() => {
    const map = new Map();
    map.set('platform', { value: 'platform', label: '个人资料库检索' });
    for (const m of runtimeMcps || []) {
      if (m && m.id && m.id !== 'browser') {
        map.set(m.id, { value: m.id, label: String(m.title || m.id) });
      }
    }
    for (const c of catalogItems || []) {
      if (c && c.category === 'mcp' && c.enabled && c.item !== 'browser') {
        map.set(c.item, { value: c.item, label: String(c.title || c.item) });
      }
    }
    for (const w of workshopItems || []) {
      if (w && w.category === 'mcp' && w.status === 'active') {
        const mid = `custom-${w.slug}`;
        map.set(mid, { value: mid, label: `${w.title}（个人工坊）` });
      }
    }
    return Array.from(map.values());
  }, [runtimeMcps, catalogItems, workshopItems]);

  const scopeOptions = useMemo(
    () => [
      {
        value: 'public',
        label: '全员公开',
        sub: '管理员审批通过后，平台全部已准入成员均可启用',
      },
      {
        value: 'assigned',
        label: '指定人员可用',
        sub: '管理员审批通过后，仅对管理员定向授权的人员开放',
      },
    ],
    [],
  );

  const handleBack = async () => {
    if (dirty) {
      const ok = confirm
        ? await confirm({
            title: '放弃未正式保存的修改？',
            body: '当前编辑内容尚未点击「保存」提交生效，离开后将仅保留本地草稿。',
            confirmText: '确认返回',
            cancelText: '继续编辑',
            tone: 'danger',
          })
        : window.confirm('放弃未正式保存的修改？');
      if (!ok) return;
      persistDraftSnapshot();
    }
    onBack();
  };

  const handleTitleChange = (val) => {
    setTitle(val);
    if (!savedItem && category === 'preset' && (!avatarChar || avatarChar === '专') && val.trim()) {
      setAvatarChar(val.trim().slice(0, 1));
    }
  };

  const handleAiDraft = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    const idea = aiIdea.trim();
    if (!idea) {
      setErrText(
        category === 'skill'
          ? '请先输入一句话技能需求描述，例如：读取工作空间两张 Excel 台账对比差异并输出异常明细表'
          : '请先输入一句话办公需求描述，例如：帮我做一个每周核对机房巡检表并生成隐患通报的助手',
      );
      return;
    }
    setErrText('');
    setAiDrafting(true);
    try {
      if (category === 'skill') {
        const res = await platformFetch(PBASE, '/api/workshop/ai-draft-skill', {
          method: 'POST',
          body: { idea },
        });
        const d = (res && res.draft) || res || {};
        if (d.title) setTitle(d.title);
        if (d.slug && !savedItem) setSkillSlug(sanitizeKebabSlug(d.slug));
        if (d.description) setDesc(d.description);
        if (d.skill_md) setSkillMd(d.skill_md);
        if (Array.isArray(d.files)) setSkillFiles(d.files);
        setActiveFileTab('SKILL.md');
        setDirty(true);
        if (toast) toast('已按 agentskills.io 标准生成 SKILL.md 与配套目录文件，可试运行或点击「保存」立即启用');
        return;
      }
      const res = await platformFetch(PBASE, '/api/workshop/ai-draft', {
        method: 'POST',
        body: { idea },
      });
      const d = (res && res.draft) || res || {};
      if (d.title) setTitle(d.title);
      if (d.avatarChar) setAvatarChar(String(d.avatarChar).slice(0, 1));
      if (d.roleTitle) setRoleTitle(d.roleTitle);
      if (d.description) setDesc(d.description);
      if (d.systemPrompt) setJobPrompt(d.systemPrompt);
      if (Array.isArray(d.skills)) setSelectedSkills(d.skills);
      if (typeof d.playwright === 'boolean') setPlaywright(d.playwright);
      if (Array.isArray(d.starterPrompts)) setStarterPrompts(d.starterPrompts);
      setDirty(true);
      if (toast) toast('已智能生成全套数字员工配置，确认后点击右上角「保存」即可启用');
    } catch (err) {
      setErrText(err.message || '智能生成失败，请稍后重试或直接手工填写');
    } finally {
      setAiDrafting(false);
    }
  };

  const handleRunScript = async () => {
    const curFile = skillFiles.find((f) => f.path === activeFileTab);
    if (!curFile || !RUNNABLE_SCRIPT_EXT_RE.test(curFile.path)) return;
    setRunningScript(true);
    setRunResult(null);
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-web-market/run-skill-script'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          targetFile: curFile.path,
          content: b64ToText(curFile.content_b64),
          args: runArgs,
          skillMd,
          files: skillFiles,
        }),
      });
      const data = await resp.json();
      setRunResult(data);
    } catch (err) {
      setRunResult({
        ok: false,
        exitCode: 1,
        stdout: '',
        stderr: err.message || '试运行沙箱暂时不可用，请稍后重试',
        durationMs: 0,
        generatedFiles: [],
      });
    } finally {
      setRunningScript(false);
    }
  };

  const runMcpInspector = async ({ callTool = null, readResource = null, getPrompt = null } = {}) => {
    const isAction = Boolean(callTool || readResource || getPrompt);
    if (isAction) setCallingMcpTool(true);
    else {
      setTestingMcp(true);
      setMcpTestResult(null);
    }
    try {
      if (mcpMode === 'http_compile') {
        const headersObj = {};
        for (const row of mcpHeaders) {
          const k = String(row.key || '').trim();
          if (!k) continue;
          headersObj[k] = row.value !== '' ? String(row.value) : row.hasStoredSecret ? '******' : '';
        }
        const res = await platformFetch(PBASE, '/api/workshop/mcps/test-compile', {
          method: 'POST',
          body: {
            ...(savedItem && savedItem.id ? { id: savedItem.id } : {}),
            title: title.trim() || 'HTTP 转换连接器',
            base_url: mcpBaseUrl.trim(),
            endpoints: mcpEndpoints,
            upstream_headers: headersObj,
            ...(callTool ? { call_tool: callTool } : {}),
          },
        });
        const toolsArr = Array.isArray(res.tools) ? res.tools : [];
        const callOut = res.call_result
          ? {
              ok: !res.call_result.isError,
              text: Array.isArray(res.call_result.content)
                ? res.call_result.content.map((c) => c.text || JSON.stringify(c)).join('\n')
                : JSON.stringify(res.call_result, null, 2),
            }
          : null;
        setMcpTestResult({
          ok: Boolean(res.ok),
          transport: 'streamable-http',
          protocolVersion: res.protocol_version || '2025-03-26',
          serverInfo: res.server_info || {},
          latencyMs: res.ms ?? 0,
          tools: toolsArr.map((t) => t.name),
          toolSchemas: toolsArr,
          resources: res.resources || [],
          prompts: res.prompts || [],
          callOutput: callOut,
          message: `HTTP 转 MCP 编译就绪（共 ${toolsArr.length} 个工具，耗时 ${res.ms ?? 0} ms）`,
        });
        return;
      }

      const payload =
        mcpTransport === 'stdio'
          ? {
              transport: 'stdio',
              command: mcpCommand.trim(),
              args: (mcpArgs || []).map((a) => String(a || '')).filter(Boolean),
              cwd: mcpCwd.trim(),
              env: (mcpEnv || [])
                .filter((r) => String((r && r.key) || '').trim())
                .map((r) => ({
                  key: String(r.key).trim(),
                  value: r.value || '',
                  useStoredSecret: Boolean(r.hasStoredSecret && !r.value),
                })),
              workshopId: (savedItem && savedItem.id) || null,
              callTool,
              readResource,
              getPrompt,
            }
          : {
              transport: mcpTransport,
              url: mcpUrl.trim(),
              workshopId: (savedItem && savedItem.id) || null,
              callTool,
              readResource,
              getPrompt,
              headers: mcpHeaders
                .filter((r) => String(r.key || '').trim())
                .map((r) => ({
                  key: String(r.key).trim(),
                  value: r.value || '',
                  useStoredSecret: Boolean(r.hasStoredSecret && !r.value),
                })),
            };

      const resp = await fetch(instanceApiUrl('api/dsh-web-market/test-connector'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      setMcpTestResult((prev) => ({
        ...(isAction && prev ? prev : {}),
        ...data,
        ...(isAction && prev && (!Array.isArray(data.toolSchemas) || data.toolSchemas.length === 0)
          ? {
              tools: prev.tools,
              toolSchemas: prev.toolSchemas,
              resources: prev.resources,
              prompts: prev.prompts,
            }
          : {}),
      }));
    } catch (err) {
      setMcpTestResult({
        ok: false,
        message: err.message || 'MCP 探测请求失败，请检查配置后重试',
      });
    } finally {
      setTestingMcp(false);
      setCallingMcpTool(false);
    }
  };

  const applyParsedMcpServer = (srv) => {
    if (!srv) return;
    setMcpMode('remote_mcp');
    const tr = srv.transport === 'stdio' ? 'stdio' : srv.transport === 'sse' ? 'sse' : 'streamable-http';
    setMcpTransport(tr);
    if (srv.title) setTitle(srv.title);
    if (srv.description) setDesc(srv.description);
    if (tr === 'stdio') {
      setMcpCommand(srv.command || '');
      setMcpArgs(Array.isArray(srv.args) ? srv.args : []);
      setMcpCwd(srv.cwd || '');
      setMcpEnv(
        Object.entries(srv.env || {}).map(([k, v], idx) => ({
          id: `env-imp-${Date.now()}-${idx}`,
          key: String(k),
          value: String(v || ''),
          hasStoredSecret: false,
        })),
      );
    } else {
      setMcpUrl(srv.url || '');
      setMcpHeaders(
        Object.entries(srv.headers || {}).map(([k, v], idx) => ({
          id: `hdr-imp-${Date.now()}-${idx}`,
          key: String(k),
          value: String(v || ''),
          hasStoredSecret: false,
        })),
      );
    }
    setMcpTestResult(null);
    setDirty(true);
  };

  const handleBatchImportServers = async (servers) => {
    if (!Array.isArray(servers) || !servers.length) return;
    setSaving(true);
    let okCount = 0;
    try {
      for (const srv of servers) {
        const bodyPayload =
          srv.transport === 'stdio'
            ? {
                title: srv.title || srv.key,
                description: srv.description || '',
                mode: 'remote_mcp',
                transport: 'stdio',
                command: srv.command,
                args: srv.args || [],
                env: srv.env || {},
                cwd: srv.cwd || '',
              }
            : {
                title: srv.title || srv.key,
                description: srv.description || '',
                mode: 'remote_mcp',
                transport: srv.transport || 'streamable-http',
                url: srv.url,
                headers: srv.headers || {},
              };
        await platformFetch(PBASE, '/api/workshop/mcps', { method: 'POST', body: bodyPayload });
        okCount += 1;
      }
      setImportedMcpServers([]);
      toast?.(`已批量保存全部 ${okCount} 个 MCP 连接器并立即可用`);
      if (onSaved) await onSaved();
      onBack();
    } catch (err) {
      setErrText(err.message || `批量导入第 ${okCount + 1} 个服务失败`);
    } finally {
      setSaving(false);
    }
  };

  const handleImportMcpSpec = async (rawText) => {
    setErrText('');
    setImportingMcpSpec(true);
    try {
      const res = await platformFetch(PBASE, '/api/workshop/mcps/import-spec', {
        method: 'POST',
        body: { raw_text: rawText },
      });
      if (res.mode === 'http_compile') {
        setImportedMcpServers([]);
        if (res.title && !title.trim()) setTitle(res.title);
        if (res.description && !desc.trim()) setDesc(res.description);
        setMcpMode('http_compile');
        setMcpBaseUrl(res.base_url || '');
        setMcpEndpoints(Array.isArray(res.endpoints) ? res.endpoints : []);
        if (res.headers && typeof res.headers === 'object') {
          setMcpHeaders(
            Object.entries(res.headers).map(([k, v], idx) => ({
              id: `hdr-imp-${Date.now()}-${idx}`,
              key: String(k),
              value: String(v || ''),
              hasStoredSecret: false,
            })),
          );
        }
        setMcpTestResult(null);
        setDirty(true);
        toast?.(`已识别 ${res.detected_format || 'HTTP'} 规范并提取 ${(res.endpoints || []).length} 个端点`);
        return true;
      }

      const servers = Array.isArray(res.servers) ? res.servers : [];
      setImportedMcpServers(servers);
      if (servers.length > 0) {
        applyParsedMcpServer(servers[0]);
      }
      toast?.(
        servers.length > 1
          ? `已从 mcpServers 解析出 ${servers.length} 个服务，已载入第 1 个，可在下方切换或一键全部保存`
          : '已成功导入标准 mcpServers 配置',
      );
      return true;
    } catch (err) {
      setErrText(err.message || '解析接口规范失败，请检查 JSON / cURL / OpenAPI 格式');
      return false;
    } finally {
      setImportingMcpSpec(false);
    }
  };

  const handleSkillArchiveFiles = (files) => {
    const f = files && files[0];
    if (!f) return;
    if (/\.(tgz|tar\.gz)$/i.test(f.name)) {
      setErrText('技能仅支持 agentskills.io 标准的 .md 或 .zip；.tgz 请在「业务应用」或「工作台插件」上传');
      return;
    }
    setErrText('');
    setArchiveName(f.name);
    const stem = f.name.replace(/\.(zip|md)$/i, '');
    if (!title.trim()) setTitle(stem);
    if (!skillSlug.trim() && !savedItem) setSkillSlug(sanitizeKebabSlug(stem));
    const reader = new FileReader();
    reader.onload = () => {
      const b64 = String(reader.result || '').split(',')[1] || '';
      setArchiveB64(b64);
      if (/\.md$/i.test(f.name)) {
        const txt = b64ToText(b64);
        if (txt) {
          setSkillMd(txt);
          const fm = extractSimpleFrontmatter(txt);
          if (fm.name && !savedItem) setSkillSlug(sanitizeKebabSlug(fm.name));
          if (fm.license) setSkillLicense(fm.license);
          if (fm.compatibility) setSkillCompatibility(fm.compatibility);
          if (fm.allowedTools) setSkillAllowedTools(fm.allowedTools);
          if (Array.isArray(fm.metadataRows) && fm.metadataRows.length) setSkillMetadataRows(fm.metadataRows);
        }
      }
      setDirty(true);
    };
    reader.readAsDataURL(f);
  };

  const handleImportSkillFolder = async (ev) => {
    const rawList = Array.from((ev.target && ev.target.files) || []);
    if (ev.target) ev.target.value = '';
    if (!rawList.length) return;
    setErrText('');
    const rootFolder = String(rawList[0].webkitRelativePath || '').split('/')[0] || '';
    const extra = [];
    let foundMd = '';
    for (const file of rawList) {
      const fullRel = String(file.webkitRelativePath || file.name).replace(/\\/g, '/');
      const rel = rootFolder && fullRel.startsWith(`${rootFolder}/`) ? fullRel.slice(rootFolder.length + 1) : fullRel;
      if (!rel || rel.startsWith('__MACOSX') || rel.includes('/.DS_Store') || rel === '.DS_Store') continue;
      if (file.size > 2 * 1024 * 1024) {
        setErrText(`文件「${rel}」超过 2MB 单文件上限`);
        return;
      }
      const b64 = await new Promise((resolve) => {
        const r = new FileReader();
        r.onload = () => resolve(String(r.result || '').split(',')[1] || '');
        r.onerror = () => resolve('');
        r.readAsDataURL(file);
      });
      if (rel.toLowerCase() === 'skill.md') {
        foundMd = b64ToText(b64);
      } else if (rel.toLowerCase() !== 'package.json') {
        extra.push({ path: rel, content_b64: b64 });
      }
    }
    if (!foundMd.trim()) {
      setErrText('所选文件夹根目录未找到 SKILL.md，请选择符合 agentskills.io 结构的技能文件夹');
      return;
    }
    if (extra.length > 60) {
      setErrText(`技能文件夹附属文件数超过 60 上限（当前 ${extra.length} 个）`);
      return;
    }
    setArchiveB64('');
    setArchiveName('');
    setSkillMd(foundMd);
    setSkillFiles(extra);
    setActiveFileTab('SKILL.md');
    const fm = extractSimpleFrontmatter(foundMd);
    if (!title.trim()) setTitle(fm.name || rootFolder || '导入技能');
    if (!savedItem) setSkillSlug(sanitizeKebabSlug(fm.name || rootFolder));
    if (fm.license) setSkillLicense(fm.license);
    if (fm.compatibility) setSkillCompatibility(fm.compatibility);
    if (fm.allowedTools) setSkillAllowedTools(fm.allowedTools);
    if (Array.isArray(fm.metadataRows)) setSkillMetadataRows(fm.metadataRows);
    setDirty(true);
    toast?.(`已导入文件夹「${rootFolder || 'SKILL'}」（含 SKILL.md 及 ${extra.length} 个附属文件）`);
  };

  const handleSave = async () => {
    setErrText('');
    if (!title.trim()) {
      setErrText(`请填写${categoryTitle(category)}名称`);
      return null;
    }
    if (category === 'preset' && !jobPrompt.trim()) {
      setErrText('请填写数字员工的岗位职责说明');
      return null;
    }
    if (category === 'skill' && !skillMd.trim() && !archiveB64) {
      setErrText('请编写 SKILL.md 主规范或上传 .md / .zip 技能包');
      return null;
    }
    if (category === 'mcp') {
      if (mcpMode === 'http_compile') {
        if (!mcpBaseUrl.trim()) {
          setErrText('请填写业务系统基础地址（Base URL）');
          return null;
        }
        if (!Array.isArray(mcpEndpoints) || mcpEndpoints.length === 0) {
          setErrText('请至少添加或导入 1 个 HTTP 接口端点');
          return null;
        }
      } else if (mcpTransport === 'stdio') {
        if (!mcpCommand.trim()) {
          setErrText('请填写 stdio 启动命令（command）');
          return null;
        }
      } else if (!mcpUrl.trim()) {
        setErrText('请填写 MCP 服务端点地址（URL）');
        return null;
      }
    }
    setSaving(true);
    try {
      let path = '';
      let payload = {};
      if (category === 'preset') {
        const cleanedStarters = (starterPrompts || [])
          .map((s) => String(s || '').trim())
          .filter(Boolean)
          .slice(0, 4);
        path = '/api/workshop/presets';
        payload = {
          ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
          title: title.trim(),
          description: desc.trim(),
          avatarChar: (avatarChar || title.trim().slice(0, 1) || '专').slice(0, 1),
          roleTitle: roleTitle.trim(),
          systemPrompt: jobPrompt,
          starterPrompts: cleanedStarters,
          skills: selectedSkills,
          mcps: selectedMcps,
          kb_space_ids: selectedKbSpaces,
          kb_token_ids: selectedPersonalKbTokens,
          playwright,
          ptcEnabled,
          ptc_enabled: ptcEnabled,
        };
      } else if (category === 'skill') {
        path = '/api/workshop/skills';
        const isZipUpload = Boolean(archiveB64 && /\.zip$/i.test(String(archiveName || '')));
        const cleanMetaObj = {};
        for (const r of skillMetadataRows || []) {
          const mk = String((r && r.key) || '').trim();
          if (mk) cleanMetaObj[mk] = String((r && r.value) || '').trim();
        }
        const fmMeta = {
          license: skillLicense.trim(),
          compatibility: skillCompatibility.trim(),
          'allowed-tools': skillAllowedTools.trim(),
          metadata: cleanMetaObj,
        };
        payload = {
          ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
          ...(skillSlug.trim() && !(savedItem && savedItem.id) ? { slug: sanitizeKebabSlug(skillSlug) } : {}),
          title: title.trim(),
          description: desc.trim(),
          ...(!isZipUpload ? { skill_md: skillMd, files: skillFiles } : {}),
          ...(!isZipUpload && metaTouchedRef.current ? { frontmatter_meta: fmMeta } : {}),
          ...(archiveB64 ? { archive_b64: archiveB64, filename: archiveName } : {}),
        };
      } else {
        path = '/api/workshop/mcps';
        const headersObj = {};
        for (const row of mcpHeaders) {
          const k = String(row.key || '').trim();
          if (!k) continue;
          headersObj[k] = row.value !== '' ? String(row.value) : row.hasStoredSecret ? '******' : '';
        }
        if (mcpMode === 'http_compile') {
          payload = {
            ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
            title: title.trim(),
            description: desc.trim(),
            mode: 'http_compile',
            transport: 'streamable-http',
            base_url: mcpBaseUrl.trim(),
            endpoints: mcpEndpoints,
            upstream_headers: headersObj,
          };
        } else if (mcpTransport === 'stdio') {
          const envObj = {};
          for (const row of mcpEnv || []) {
            const k = String(row.key || '').trim();
            if (!k) continue;
            envObj[k] = row.value !== '' ? String(row.value) : row.hasStoredSecret ? '******' : '';
          }
          payload = {
            ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
            title: title.trim(),
            description: desc.trim(),
            mode: 'remote_mcp',
            transport: 'stdio',
            command: mcpCommand.trim(),
            args: (mcpArgs || []).map((a) => String(a || '')).filter(Boolean),
            env: envObj,
            cwd: mcpCwd.trim(),
          };
        } else {
          payload = {
            ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
            title: title.trim(),
            description: desc.trim(),
            mode: 'remote_mcp',
            transport: mcpTransport,
            url: mcpUrl.trim(),
            headers: headersObj,
          };
        }
      }

      const res = await platformFetch(PBASE, path, {
        method: 'POST',
        body: payload,
      });
      const item = res.item;
      const oldDraftKey = draftKey;
      skipNextDirtyRef.current = true;
      setSavedItem(item);
      if (category === 'skill' && item && item.spec) {
        if (item.slug) setSkillSlug(item.slug);
        if (item.spec.skill_md) {
          setSkillMd(item.spec.skill_md);
          const syncedFm = extractSimpleFrontmatter(item.spec.skill_md);
          setSkillLicense(syncedFm.license || '');
          setSkillCompatibility(syncedFm.compatibility || '');
          setSkillAllowedTools(syncedFm.allowedTools || '');
          setSkillMetadataRows(Array.isArray(syncedFm.metadataRows) ? syncedFm.metadataRows : []);
        }
        if (Array.isArray(item.spec.files)) setSkillFiles(item.spec.files);
        metaTouchedRef.current = false;
        setArchiveB64('');
        setArchiveName('');
      }
      setDirty(false);
      try {
        localStorage.removeItem(oldDraftKey);
        if (item && item.id) localStorage.removeItem(`dsh.ws.draft.${category}.${item.id}`);
      } catch {
        // ignore
      }
      if (category === 'mcp' && item && item.spec) {
        if (item.spec.url) setMcpUrl(item.spec.url);
        const savedHdrMap =
          item.spec.mode === 'http_compile' ? item.spec.upstream_headers : item.spec.headers;
        if (savedHdrMap && typeof savedHdrMap === 'object') {
          setMcpHeaders(
            Object.entries(savedHdrMap).map(([k, v], idx) => ({
              id: `hdr-${idx}-${k}`,
              key: String(k),
              value: '',
              hasStoredSecret: Boolean(v),
            })),
          );
        }
        if (item.spec.env && typeof item.spec.env === 'object') {
          setMcpEnv(
            Object.entries(item.spec.env).map(([k, v], idx) => {
              const masked = String(v || '') === '******';
              return {
                id: `env-${idx}-${k}`,
                key: String(k),
                value: masked ? '' : String(v || ''),
                hasStoredSecret: masked,
              };
            }),
          );
        }
      }
      if (toast) toast(`${categoryTitle(category)}「${item.title}」已保存并立即可用`);
      if (onSaved) await onSaved(item);
      return item;
    } catch (err) {
      setErrText(err.message || '保存失败，请核对填写内容后重试');
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleOpenPublish = async () => {
    let cur = savedItem;
    if (!cur || dirty) {
      cur = await handleSave();
      if (!cur) return;
    }
    setPublishOpen(true);
  };

  const handleSubmitPublish = async () => {
    if (!savedItem || !publishScope) return;
    setPublishing(true);
    try {
      await platformFetch(PBASE, '/api/workshop/publish-requests', {
        method: 'POST',
        body: {
          workshop_item_id: savedItem.id,
          target_scope: publishScope,
          note: publishNote.trim(),
        },
      });
      setPublishOpen(false);
      if (toast) toast(`已提交「${savedItem.title}」的上架审核申请`);
      if (onSaved) await onSaved(savedItem);
    } catch (err) {
      if (toast) toast(err.message || '提交审核失败', 'danger');
    } finally {
      setPublishing(false);
    }
  };

  return (
    <div className="q-ws-editor" data-testid={`workshop-editor-${category}`}>
      <header className="q-ws-topbar">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
          <Button variant="ghost" size="sm" icon="chevronLeft" onClick={handleBack} data-testid="ws-back-btn">
            返回工具箱
          </Button>
          <span className="q-sep">·</span>
          <span style={{ fontWeight: 600, fontSize: 15 }} className="q-nowrap">
            {title.trim() || `新建${categoryTitle(category)}`}
          </span>
          <Tag>{categoryTitle(category)}</Tag>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexShrink: 0 }}>
          {autoSaveAt ? <span className="q-subtle">{`已自动保存 ${autoSaveAt}`}</span> : null}
          {category === 'skill' && savedItem && savedItem.id ? (
            <Button
              variant="ghost"
              size="sm"
              icon="download"
              data-testid="ws-export-skill-zip-btn"
              onClick={() => {
                window.open(`${PBASE}/api/workshop/skills/${savedItem.id}/export`, '_blank', 'noopener');
              }}
            >
              导出 .zip 技能包
            </Button>
          ) : null}
          <Button
            variant="secondary"
            size="sm"
            onClick={handleOpenPublish}
            disabled={saving}
            data-testid="ws-open-publish-btn"
          >
            申请上架
          </Button>
          <Button
            variant="primary"
            size="sm"
            busy={saving}
            onClick={handleSave}
            data-testid="ws-save-btn"
          >
            保存
          </Button>
        </div>
      </header>

      {category === 'preset' || category === 'skill' ? (
        <form className="q-ws-ai-bar" onSubmit={handleAiDraft} data-testid="ws-ai-draft-bar">
          <div className="q-ws-ai-bar__inner">
            <span className="q-ws-ai-bar__label">
              {category === 'skill' ? '一句话智能生成标准技能包' : '一句话智能生成配置'}
            </span>
            <div style={{ flex: 1, minWidth: 240 }}>
              <Input
                value={aiIdea}
                onChange={(e) => setAiIdea(e.target.value)}
                data-testid="ws-ai-draft-input"
                placeholder={
                  category === 'skill'
                    ? '例如：核对两份 Excel 台账金额差异并输出高亮异常清单工作簿'
                    : '例如：帮我做一个每周核对机房巡检表并生成隐患通报的助手'
                }
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              size="md"
              busy={aiDrafting}
              data-testid="ws-ai-draft-btn"
            >
              智能生成
            </Button>
          </div>
        </form>
      ) : null}

      {errText ? (
        <div style={{ padding: '12px 24px 0' }}>
          <InlineNotice tone="danger" testId="workshop-editor-error">
            {errText}
          </InlineNotice>
        </div>
      ) : null}

      <div className="q-ws-columns">
        <aside className="q-ws-meta">
          {category === 'preset' ? (
            <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12 }}>
              <Avatar kind="employee" char={avatarChar || '专'} seed={title || 'preset'} />
              <div style={{ flex: 1 }}>
                <Field label="单字头像" helpTip="用于数字员工卡片与会话发言人头像显示，默认取名称首字。" style={{ marginBottom: 0 }}>
                  <Input
                    size="sm"
                    maxLength={1}
                    value={avatarChar}
                    onChange={(e) => setAvatarChar(e.target.value.slice(0, 1))}
                    placeholder="专"
                  />
                </Field>
              </div>
            </div>
          ) : null}

          <Field label={`${categoryTitle(category)}名称`} required>
            <Input
              value={title}
              onChange={(e) => handleTitleChange(e.target.value)}
              data-testid="ws-title-input"
              placeholder={
                category === 'preset'
                  ? '例如：运检周报审核专员'
                  : category === 'skill'
                    ? '例如：双台账金额差异核对'
                    : '例如：会议室与值班查询连接器'
              }
            />
          </Field>

          {category === 'skill' ? (
            <Field
              label="技能规范标识 (name)"
              helpTip="agentskills.io 唯一目录名：仅限小写字母、数字与单连字符（如 weekly-ledger-audit），导出 .zip 时将用作顶层目录名。"
            >
              <Input
                size="sm"
                value={skillSlug}
                disabled={Boolean(savedItem && savedItem.id)}
                onChange={(e) => setSkillSlug(e.target.value)}
                data-testid="ws-skill-slug-input"
                placeholder="自动生成或填入 kebab-case，如 pdf-audit"
                style={{ fontFamily: 'var(--q-font-mono)' }}
              />
            </Field>
          ) : null}

          {category === 'preset' ? (
            <Field label="职责头衔" helpTip="显示在数字员工卡片副标题处，简要概括专业方向。">
              <Input
                value={roleTitle}
                onChange={(e) => setRoleTitle(e.target.value)}
                placeholder="例如：运维管理 · 台账核验"
              />
            </Field>
          ) : null}

          <Field
            label={category === 'skill' ? `触发条件与职责描述 (${desc.length}/1024)` : '职责简介'}
            helpTip={
              category === 'skill'
                ? '同步写入 SKILL.md 顶部 description 字段（最高 1024 字），模型依据该描述决定何时自动激活本技能。'
                : '简要说明主要用途与适用场景，展示在工具箱卡片摘要处。'
            }
          >
            <Textarea
              rows={category === 'skill' ? 3 : 2}
              value={desc}
              onChange={(e) => setDesc(e.target.value.slice(0, 1024))}
              data-testid="ws-desc-input"
              placeholder={
                category === 'skill'
                  ? '描述何时触发及完成什么任务（最多 1024 字）'
                  : '简要说明主要用途与适用场景'
              }
            />
          </Field>

          {category === 'preset' ? (
            <>
              <Field label="技能" helpTip="按需勾选该数字员工默认挂载的技能（含平台提供与个人自建）。">
                <Combobox
                  multiple
                  searchable
                  value={selectedSkills}
                  onChange={setSelectedSkills}
                  options={skillOptions}
                  placeholder="按需勾选配套技能"
                />
              </Field>

              <Field label="MCP 连接器" helpTip="按需勾选该数字员工可调用的资料库或业务 MCP 连接器。">
                <Combobox
                  multiple
                  searchable
                  value={selectedMcps}
                  onChange={setSelectedMcps}
                  options={connectorOptions}
                  placeholder="按需勾选配套 MCP 连接器"
                />
              </Field>

              <Field
                label="绑定知识库空间"
                helpTip="绑定后，该数字员工回答制度或专业问题时将优先定向检索所选的公司公共、场景共享或专属 Token 知识库空间；如绑定专属 Token 空间，上架审批通过后将由平台加密托管，同组获权同事无需单独配 Token。"
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <Combobox
                    multiple
                    searchable
                    value={selectedKbSpaces}
                    onChange={setSelectedKbSpaces}
                    options={kbSpaceOptions}
                    placeholder={
                      kbSpaceOptions.length > 0
                        ? '可选：绑定定向检索的知识库空间'
                        : '暂无可见知识空间，可点下方管理专属 Token'
                    }
                    testId="ws-kb-spaces-combobox"
                  />
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="key"
                      data-testid="ws-manage-kb-tokens-btn"
                      onClick={() => setKbTokenModalOpen(true)}
                    >
                      管理专属 Token
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      icon="refresh"
                      onClick={() => void loadAvailableKbSpaces(true, false)}
                    >
                      刷新空间
                    </Button>
                  </div>
                </div>
              </Field>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                  paddingTop: 10,
                  borderTop: '1px solid var(--q-line)',
                }}
              >
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--q-text-1)' }}>网页操作</span>
                  <HelpTip text="开启后可打开受控浏览器查资料或巡检门户并留存关键画面；遇到业务登录页时自动暂停由本人接管。" />
                </div>
                <Switch
                  checked={playwright}
                  label="启用网页操作"
                  testId="ws-playwright-switch"
                  onChange={setPlaywright}
                />
              </div>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                  paddingTop: 10,
                  borderTop: '1px solid var(--q-line)',
                }}
              >
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--q-text-1)' }}>
                    多工具并行加速
                  </span>
                  <HelpTip text="开启后可在单轮对话内并行调度多步文档核对与数据计算，显著提速批量办公任务。" />
                </div>
                <Switch
                  checked={ptcEnabled}
                  label="启用多工具并行加速"
                  testId="ws-ptc-switch"
                  onChange={setPtcEnabled}
                />
              </div>
            </>
          ) : null}

          {category === 'skill' ? (
            <>
              <details
                data-testid="ws-skill-frontmatter-adv"
                style={{
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-md)',
                  padding: '8px 10px',
                  background: 'var(--q-surface-1)',
                }}
              >
                <summary style={{ cursor: 'pointer', fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                  高级标准元数据 (agentskills.io)
                </summary>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10, paddingTop: 10 }}>
                  <Field label="license" helpTip="开源或内部许可声明（如 MIT、Apache-2.0、Internal）。">
                    <Input
                      size="sm"
                      value={skillLicense}
                      onChange={(e) => {
                        metaTouchedRef.current = true;
                        setSkillLicense(e.target.value);
                      }}
                      placeholder="例如：MIT"
                    />
                  </Field>
                  <Field label="compatibility" helpTip="运行环境与依赖说明（不超过 500 字）。">
                    <Input
                      size="sm"
                      value={skillCompatibility}
                      onChange={(e) => {
                        metaTouchedRef.current = true;
                        setSkillCompatibility(e.target.value.slice(0, 500));
                      }}
                      placeholder="例如：需要 Python 3.11 + openpyxl"
                    />
                  </Field>
                  <Field label="allowed-tools" helpTip="可选：预授权使用的工具列表（空格分隔）。">
                    <Input
                      size="sm"
                      value={skillAllowedTools}
                      onChange={(e) => {
                        metaTouchedRef.current = true;
                        setSkillAllowedTools(e.target.value);
                      }}
                      placeholder="例如：Bash(python3:*) Read"
                      style={{ fontFamily: 'var(--q-font-mono)' }}
                    />
                  </Field>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                      <span className="q-subtle" style={{ fontSize: 12 }}>metadata 键值</span>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          metaTouchedRef.current = true;
                          setSkillMetadataRows((prev) => [
                            ...prev,
                            { id: `meta-${Date.now()}-${prev.length}`, key: '', value: '' },
                          ]);
                        }}
                      >
                        + 添加字段
                      </Button>
                    </div>
                    {skillMetadataRows.map((row) => (
                      <div
                        key={row.id}
                        style={{ display: 'grid', gridTemplateColumns: '96px minmax(0, 1fr) 28px', gap: 6, alignItems: 'center' }}
                      >
                        <Input
                          size="sm"
                          value={row.key}
                          placeholder="键名"
                          onChange={(e) => {
                            metaTouchedRef.current = true;
                            setSkillMetadataRows((prev) =>
                              prev.map((x) => (x.id === row.id ? { ...x, key: e.target.value } : x)),
                            );
                          }}
                        />
                        <Input
                          size="sm"
                          value={row.value}
                          placeholder="取值"
                          onChange={(e) => {
                            metaTouchedRef.current = true;
                            setSkillMetadataRows((prev) =>
                              prev.map((x) => (x.id === row.id ? { ...x, value: e.target.value } : x)),
                            );
                          }}
                        />
                        <IconButton
                          icon="trash"
                          size="sm"
                          label="删除字段"
                          onClick={() => {
                            metaTouchedRef.current = true;
                            setSkillMetadataRows((prev) => prev.filter((x) => x.id !== row.id));
                          }}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              </details>

              <Field
                label="导入标准技能包"
                helpTip="支持单文件 SKILL.md、标准 .zip 压缩包或直接选择本地技能文件夹（自动识别 SKILL.md 与 scripts/references/assets）。"
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <FileDropzone
                    label={archiveName ? `已选择：${archiveName}` : '拖拽或选择技能文件（.md / .zip）'}
                    accept=".zip,.md"
                    onFiles={handleSkillArchiveFiles}
                  />
                  <input
                    ref={folderInputRef}
                    type="file"
                    webkitdirectory=""
                    multiple
                    style={{ display: 'none' }}
                    onChange={handleImportSkillFolder}
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="folder"
                    data-testid="ws-skill-import-folder-btn"
                    onClick={() => folderInputRef.current && folderInputRef.current.click()}
                  >
                    选择本地技能文件夹导入
                  </Button>
                </div>
              </Field>
            </>
          ) : null}

          {category === 'mcp' ? (
            <ConnectorForm
              mode={mcpMode}
              onModeChange={(nextM) => {
                setMcpMode(nextM);
                setMcpTestResult(null);
                setDirty(true);
              }}
              transport={mcpTransport}
              onTransportChange={(nextT) => {
                setMcpTransport(nextT);
                setMcpTestResult(null);
                setDirty(true);
              }}
              url={mcpUrl}
              onUrlChange={(v) => {
                setMcpUrl(v);
                setMcpTestResult(null);
                setDirty(true);
              }}
              command={mcpCommand}
              onCommandChange={(v) => {
                setMcpCommand(v);
                setMcpTestResult(null);
                setDirty(true);
              }}
              args={mcpArgs}
              onArgsChange={(nextA) => {
                setMcpArgs(nextA);
                setMcpTestResult(null);
                setDirty(true);
              }}
              env={mcpEnv}
              onEnvChange={(nextE) => {
                setMcpEnv(nextE);
                setMcpTestResult(null);
                setDirty(true);
              }}
              cwd={mcpCwd}
              onCwdChange={(v) => {
                setMcpCwd(v);
                setDirty(true);
              }}
              baseUrl={mcpBaseUrl}
              onBaseUrlChange={(v) => {
                setMcpBaseUrl(v);
                setMcpTestResult(null);
                setDirty(true);
              }}
              endpoints={mcpEndpoints}
              onEndpointsChange={(eps) => {
                setMcpEndpoints(eps);
                setMcpTestResult(null);
                setDirty(true);
              }}
              onImportSpec={handleImportMcpSpec}
              importingSpec={importingMcpSpec}
              importedServers={importedMcpServers}
              onSelectImportedServer={applyParsedMcpServer}
              onBatchImportServers={handleBatchImportServers}
              headers={mcpHeaders}
              onHeadersChange={(rows) => {
                setMcpHeaders(rows);
                setMcpTestResult(null);
                setDirty(true);
              }}
              connectorTitle={title || 'mcp-server'}
            />
          ) : null}
        </aside>

        <section className="q-ws-canvas">
          <div className="q-ws-canvas-inner">
            {category === 'preset' ? (
              <>
                <Field
                  label="岗位职责说明"
                  required
                  helpTip="用清晰自然的日常语言写明工作目标、参考依据、输出格式与数据核对要求。"
                >
                  <Textarea
                    mode="doc"
                    value={jobPrompt}
                    onChange={(e) => setJobPrompt(e.target.value)}
                    data-testid="ws-job-prompt"
                    placeholder={
                      '示例：\n1. 你负责协助整理每周运行分析简报，优先检索知识库中的周度台账；\n2. 涉及具体指标数值必须标注来源文档名称，未查证的数据标注「待核实」；\n3. 输出结构固定为：本周概况、重点指标对比表、风险提示与下周计划。'
                    }
                  />
                </Field>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} data-testid="ws-starter-prompts">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <span className="q-field__label">
                      <span>{`典型开场 (${starterPrompts.length}/4)`}</span>
                      <HelpTip text="配置典型任务开场提问（最多 4 条，新建空白会话时在输入框下方 2×2 卡片呈现），点击即可一键填入。" />
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={starterPrompts.length >= 4}
                      data-testid="ws-add-starter-btn"
                      onClick={() => setStarterPrompts((prev) => (prev.length >= 4 ? prev : [...prev, '']))}
                    >
                      + 添加开场提问
                    </Button>
                  </div>

                  <div className="q-ws-starter-table-wrap">
                    <table className="q-table" aria-label="典型开场提问列表">
                      <thead>
                        <tr>
                          <th style={{ width: 56 }}>序号</th>
                          <th>开场提问内容</th>
                          <th style={{ width: 116, textAlign: 'right' }}>操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {starterPrompts.length === 0 ? (
                          <tr>
                            <td colSpan={3} className="q-subtle" style={{ textAlign: 'center', padding: '14px 12px' }}>
                              暂未配置典型开场提问，点击右上角「+ 添加开场提问」新增
                            </td>
                          </tr>
                        ) : (
                          starterPrompts.map((sp, idx) => (
                            <tr key={idx} className="q-row">
                              <td className="q-subtle" style={{ fontFamily: 'var(--q-font-mono)' }}>
                                {String(idx + 1).padStart(2, '0')}
                              </td>
                              <td>
                                <Input
                                  size="sm"
                                  value={sp}
                                  data-testid={`ws-starter-input-${idx}`}
                                  placeholder="例如：帮我整理一份结构清晰的项目会议纪要"
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    setStarterPrompts((prev) =>
                                      prev.map((row, rIdx) => (rIdx === idx ? val : row)),
                                    );
                                  }}
                                />
                              </td>
                              <td style={{ textAlign: 'right' }}>
                                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                                  <IconButton
                                    size="sm"
                                    icon="chevronUp"
                                    label={`上移第 ${idx + 1} 条`}
                                    disabled={idx === 0}
                                    data-testid={`ws-starter-up-${idx}`}
                                    onClick={() =>
                                      setStarterPrompts((prev) => {
                                        if (idx <= 0) return prev;
                                        const next = [...prev];
                                        [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
                                        return next;
                                      })
                                    }
                                  />
                                  <IconButton
                                    size="sm"
                                    icon="chevronDown"
                                    label={`下移第 ${idx + 1} 条`}
                                    disabled={idx === starterPrompts.length - 1}
                                    data-testid={`ws-starter-down-${idx}`}
                                    onClick={() =>
                                      setStarterPrompts((prev) => {
                                        if (idx >= prev.length - 1) return prev;
                                        const next = [...prev];
                                        [next[idx + 1], next[idx]] = [next[idx], next[idx + 1]];
                                        return next;
                                      })
                                    }
                                  />
                                  <IconButton
                                    size="sm"
                                    icon="trash"
                                    label={`删除第 ${idx + 1} 条`}
                                    data-testid={`ws-starter-del-${idx}`}
                                    onClick={() =>
                                      setStarterPrompts((prev) => prev.filter((_, rIdx) => rIdx !== idx))
                                    }
                                  />
                                </div>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            ) : category === 'skill' ? (
              <SkillWorkspacePane
                skillMd={skillMd}
                onSkillMdChange={setSkillMd}
                files={skillFiles}
                onFilesChange={(nextFiles) => {
                  setSkillFiles(nextFiles);
                  setDirty(true);
                }}
                activeFile={activeFileTab}
                onActiveFileChange={(nextFile) => {
                  setActiveFileTab(nextFile);
                  setRunResult(null);
                }}
                archiveB64={archiveB64}
                runArgs={runArgs}
                onRunArgsChange={setRunArgs}
                runningScript={runningScript}
                runResult={runResult}
                onRunScript={handleRunScript}
              />
            ) : (
              <McpInspectorPane
                title={title || 'mcp-server'}
                mode={mcpMode}
                transport={mcpTransport}
                url={mcpUrl}
                baseUrl={mcpBaseUrl}
                endpoints={mcpEndpoints}
                headers={mcpHeaders}
                command={mcpCommand}
                args={mcpArgs}
                env={mcpEnv}
                cwd={mcpCwd}
                testing={testingMcp}
                calling={callingMcpTool}
                testResult={mcpTestResult}
                onProbe={() => void runMcpInspector({})}
                onCallTool={(toolName, argsObj) =>
                  void runMcpInspector({ callTool: { name: toolName, arguments: argsObj } })
                }
                onReadResource={(uri) => void runMcpInspector({ readResource: { uri } })}
                onGetPrompt={(promptName, argsObj) =>
                  void runMcpInspector({ getPrompt: { name: promptName, arguments: argsObj } })
                }
              />
            )}
          </div>
        </section>
      </div>

      <Modal
        open={publishOpen}
        size="s"
        title="申请上架至平台工具箱"
        onClose={() => setPublishOpen(false)}
        testId="ws-publish-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPublishOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={publishing}
              onClick={handleSubmitPublish}
              data-testid="ws-publish-submit"
            >
              提交审核
            </Button>
          </>
        }
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {category === 'preset' && selectedPersonalKbTokens.length > 0 ? (
            <InlineNotice tone="brand" title="专属 Token 将自动托管共享">
              {`该数字员工绑定了 ${selectedPersonalKbTokens.length} 个专属 Token 下的知识空间。管理员批准上架后，平台将在服务端加密托管对应 Token 并按可见范围开放检索，获权同事零配置即可直接使用。`}
            </InlineNotice>
          ) : null}
          <Field label="拟发布可见范围" required helpTip="管理员审批通过后，将按所选可见范围发布至平台工具箱。">
            <Combobox
              value={publishScope}
              onChange={(v) => setPublishScope(v || 'public')}
              options={scopeOptions}
              placeholder="选择拟发布可见范围"
              testId="ws-publish-scope"
            />
          </Field>
          <Field label="场景与自测说明">
            <Textarea
              rows={3}
              value={publishNote}
              onChange={(e) => setPublishNote(e.target.value)}
              placeholder="简述适用工作场景与试用情况，便于管理员审核"
            />
          </Field>
        </div>
      </Modal>

      <PersonalKbTokensModal
        open={kbTokenModalOpen}
        platformBase={PBASE}
        title="管理专属 Token（支持绑定多个）"
        noticeTitle="零配置团队共享机制"
        noticeBody="在此绑定的个人或场景专属 Token 采用服务端加密存储，添加后可立即在左侧「绑定知识库空间」中勾选；当该数字员工申请上架并获管理员批准后，平台会自动加密托管对应 Token 供授权成员零配置直接使用。"
        testId="ws-kb-tokens-modal"
        onClose={() => setKbTokenModalOpen(false)}
        onChanged={() => loadAvailableKbSpaces(true)}
      />
    </div>
  );
}
