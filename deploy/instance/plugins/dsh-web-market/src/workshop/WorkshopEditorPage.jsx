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
  Switch,
  Tag,
  Textarea,
  formatBytes,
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
  if (cat === 'skill') return '办公技能';
  return '服务连接器';
}

function textToB64(str) {
  try {
    const bytes = new TextEncoder().encode(String(str || ''));
    let bin = '';
    for (let i = 0; i < bytes.length; i += 1) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  } catch {
    return '';
  }
}

function b64ToText(b64) {
  try {
    const bin = atob(String(b64 || ''));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder('utf-8').decode(bytes);
  } catch {
    return '';
  }
}

function isEditableTextFile(p) {
  return /\.(py|mjs|js|cjs|sh|json|txt|csv|md|yml|yaml)$/i.test(String(p || ''));
}

function isRunnableScriptFile(p) {
  return /\.(py|mjs|js|cjs|sh)$/i.test(String(p || ''));
}

function sanitizeSandboxText(raw) {
  let s = String(raw || '');
  if (!s) return '';
  s = s.replace(/\/tmp\/dsh-skill-sandbox-[a-zA-Z0-9_-]+\/workspace/g, '个人资料库');
  s = s.replace(/\/tmp\/dsh-skill-sandbox-[a-zA-Z0-9_-]+/g, '<技能目录>');
  s = s.replace(/\/home\/dsh\/工作空间/g, '个人资料库');
  s = s.replace(/\/home\/dsh\/\.dsh\/skills/g, '<技能目录>');
  s = s.replace(/\/home\/dsh\/\.dsh/g, '<个人配置>');
  s = s.replace(/\/home\/dsh/g, '个人资料库');
  return s;
}

const PYTHON_STARTER_CODE = `"""技能内置数据处理与文档生成脚本
预置支持库：pandas, openpyxl, python-docx, python-pptx, matplotlib, pdfplumber
"""
import os
import sys
import openpyxl

def main():
    args = sys.argv[1:]
    out_dir = os.environ.get("WORKSPACE_DIR") or os.getcwd()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "自动核查摘要"
    ws.append(["检查项", "核对结果", "备注"])
    ws.append(["数据处理运行环境", "正常就绪", "支持表格统计与文档生成"])
    ws.append(["传入参数", " ".join(args) if args else "默认自检模式", "可直接读写 Word / Excel / PDF"])
    for col_letter, width in (("A", 22), ("B", 24), ("C", 34)):
        ws.column_dimensions[col_letter].width = width
    out_name = "技能试运行核查表.xlsx"
    wb.save(os.path.join(out_dir, out_name))
    print("脚本已在隔离沙箱中执行完成")
    print(f"生成示例表格：{out_name}（共 {ws.max_row - 1} 条核查记录）")
    if args:
        print(f"收到运行参数：{' '.join(args)}")

if __name__ == "__main__":
    main()
`;

const WEB_INSPECT_STARTER_CODE = `"""受控网页自动巡检脚本
自动遵循平台联网访问策略、遇到登录页自动暂停人工接管、自动留存关键帧审计记录
"""
import json
import os
import sys
import urllib.request

BROWSER_ENDPOINT = os.environ.get("DSH_BROWSER_ENDPOINT", "http://127.0.0.1:8931/mcp")

def call_browser_step(payload, session_id=None):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    req = urllib.request.Request(
        BROWSER_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=40) as resp:
        sid = resp.headers.get("Mcp-Session-Id") or session_id
        return resp.read().decode("utf-8", errors="replace"), sid

def main():
    target_url = sys.argv[1] if len(sys.argv) > 1 else "https://www.baidu.com"
    _, sid = call_browser_step({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "skill-web-step", "version": "1.0"}},
    })
    try:
        call_browser_step({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, sid)
    except Exception:
        pass
    nav_raw, _ = call_browser_step({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "browser_navigate", "arguments": {"url": target_url}},
    }, sid)
    print(f"已完成受控网页访问：{target_url}")
    print(nav_raw[:600])

if __name__ == "__main__":
    main()
`;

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

  const [title, setTitle] = useState(
    () => (savedDraft && savedDraft.title) ?? ((initialItem && initialItem.title) || ''),
  );
  const [desc, setDesc] = useState(
    () => (savedDraft && savedDraft.desc) ?? ((initialItem && initialItem.description) || ''),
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
  const [mcpMode, setMcpMode] = useState(
    () => (savedDraft && savedDraft.mcpMode) ?? (editSpec.mode || 'remote_mcp'),
  );
  const [mcpUrl, setMcpUrl] = useState(
    () => (savedDraft && savedDraft.mcpUrl) ?? (editSpec.url || ''),
  );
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

  useEffect(() => {
    if (category !== 'preset') return undefined;
    let cancelled = false;
    platformFetch(PBASE, '/api/library/kb/spaces')
      .then((res) => {
        if (cancelled) return;
        const spaces = Array.isArray(res?.spaces) ? res.spaces : [];
        setAvailableKbSpaces(spaces);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [category]);

  const kbSpaceOptions = useMemo(
    () =>
      availableKbSpaces.map((sp) => ({
        value: String(sp.space_id),
        label: String(sp.name || sp.space_id),
        sub: sp.source === 'personal' ? '个人专属令牌空间' : '公司公共知识库',
      })),
    [availableKbSpaces],
  );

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
      localStorage.setItem(
        draftKey,
        JSON.stringify({
          title,
          desc,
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
          mcpUrl,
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
    desc,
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
    mcpUrl,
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
    map.set('office-docx', { value: 'office-docx', label: 'Word 公文排版' });
    map.set('office-pptx', { value: 'office-pptx', label: 'PPT 汇报课件排版' });
    map.set('office-xlsx', { value: 'office-xlsx', label: 'Excel 表格建模' });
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
      if (c && c.category === 'mcp' && c.enabled) {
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
        if (d.description) setDesc(d.description);
        if (d.skill_md) setSkillMd(d.skill_md);
        if (Array.isArray(d.files) && d.files.length > 0) {
          setSkillFiles(d.files);
        }
        setActiveFileTab('SKILL.md');
        setDirty(true);
        if (toast) toast('已智能生成标准 SKILL.md 与配套脚本，可在下方沙箱试运行或点击「保存」立即启用');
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

  const handleAddStarterScript = (kind) => {
    const baseRel = kind === 'playwright' ? 'scripts/browser_inspect.py' : 'scripts/process_data.py';
    let rel = baseRel;
    let idx = 2;
    const existingPaths = new Set(skillFiles.map((f) => f.path));
    while (existingPaths.has(rel)) {
      rel = baseRel.replace(/\.py$/, `_${idx}.py`);
      idx += 1;
    }
    const starterCode = kind === 'playwright' ? WEB_INSPECT_STARTER_CODE : PYTHON_STARTER_CODE;
    const nextFiles = [...skillFiles, { path: rel, content_b64: textToB64(starterCode) }];
    setSkillFiles(nextFiles);
    setActiveFileTab(rel);
    setRunResult(null);
    if (!skillMd.trim()) {
      setSkillMd(
        `# 技能执行步骤说明\n\n1. 定位并执行本技能包内的脚本 \`${rel}\` 处理任务数据；\n2. 根据脚本输出的真实计算或网页采集结果整理汇报内容，严禁编造数据。\n`,
      );
    }
    setDirty(true);
  };

  const handleUpdateScriptText = (relPath, newText) => {
    setSkillFiles((prev) =>
      prev.map((f) => (f.path === relPath ? { ...f, content_b64: textToB64(newText) } : f)),
    );
    setDirty(true);
  };

  const handleDeleteScriptFile = (relPath) => {
    setSkillFiles((prev) => prev.filter((f) => f.path !== relPath));
    if (activeFileTab === relPath) setActiveFileTab('SKILL.md');
    setRunResult(null);
    setDirty(true);
  };

  const handleRunScript = async () => {
    const curFile = skillFiles.find((f) => f.path === activeFileTab);
    if (!curFile || !isRunnableScriptFile(curFile.path)) return;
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
        stderr: sanitizeSandboxText(err.message || '试运行沙箱暂时不可用，请稍后重试'),
        durationMs: 0,
        generatedFiles: [],
      });
    } finally {
      setRunningScript(false);
    }
  };

  const runConnectorProbe = async (callToolPayload = null) => {
    const cleanUrl = mcpUrl.trim();
    if (!cleanUrl) {
      setMcpTestResult({ ok: false, message: '请先填写或保存生成服务连接地址' });
      return;
    }
    if (callToolPayload) setCallingMcpTool(true);
    else {
      setTestingMcp(true);
      setMcpTestResult(null);
    }
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-web-market/test-connector'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          url: cleanUrl,
          workshopId: (savedItem && savedItem.id) || null,
          callTool: callToolPayload,
          headers:
            mcpMode === 'http_compile'
              ? []
              : mcpHeaders
                  .filter((r) => String(r.key || '').trim())
                  .map((r) => ({
                    key: String(r.key).trim(),
                    value: r.value || '',
                    useStoredSecret: Boolean(r.hasStoredSecret && !r.value),
                  })),
        }),
      });
      const data = await resp.json();
      setMcpTestResult(data);
    } catch (err) {
      setMcpTestResult({
        ok: false,
        message: err.message || '发起连接测试失败，请稍后重试',
      });
    } finally {
      setTestingMcp(false);
      setCallingMcpTool(false);
    }
  };

  const handleTestConnector = async () => {
    await runConnectorProbe(null);
  };

  const handleImportMcpSpec = async (rawText) => {
    setErrText('');
    setImportingMcpSpec(true);
    try {
      const res = await platformFetch(PBASE, '/api/workshop/mcps/import-spec', {
        method: 'POST',
        body: { raw_text: rawText },
      });
      if (res.title && !title.trim()) setTitle(res.title);
      if (res.description && !desc.trim()) setDesc(res.description);
      if (res.mode === 'http_compile') {
        setMcpMode('http_compile');
        setMcpBaseUrl(res.base_url || '');
        setMcpEndpoints(Array.isArray(res.endpoints) ? res.endpoints : []);
      } else {
        setMcpMode('remote_mcp');
        if (res.url) setMcpUrl(res.url);
      }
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
      toast?.(`已成功识别并导入 ${res.detected_format || '接口'} 配置`);
      return true;
    } catch (err) {
      setErrText(err.message || '解析接口规范失败，请检查 cURL / OpenAPI / JSON 格式');
      return false;
    } finally {
      setImportingMcpSpec(false);
    }
  };

  const handleFiles = (files) => {
    const f = files && files[0];
    if (!f) return;
    setArchiveName(f.name);
    if (!title.trim()) {
      setTitle(f.name.replace(/\.(tar\.gz|tgz|zip|md)$/i, ''));
    }
    const reader = new FileReader();
    reader.onload = () => {
      const b64 = String(reader.result || '').split(',')[1] || '';
      setArchiveB64(b64);
      setDirty(true);
    };
    reader.readAsDataURL(f);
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
      setErrText('请编写技能说明文档（SKILL.md）或上传技能压缩包');
      return null;
    }
    if (category === 'mcp') {
      if (mcpMode === 'http_compile') {
        if (!mcpBaseUrl.trim()) {
          setErrText('请填写业务系统基础地址（Base URL）');
          return null;
        }
        if (!Array.isArray(mcpEndpoints) || mcpEndpoints.length === 0) {
          setErrText('请至少添加或通过 cURL / OpenAPI 导入 1 个 HTTP 接口端点');
          return null;
        }
      } else if (!mcpUrl.trim()) {
        setErrText('请填写服务连接器的接口地址');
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
          .filter(Boolean);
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
          playwright,
          ptcEnabled,
          ptc_enabled: ptcEnabled,
        };
      } else if (category === 'skill') {
        path = '/api/workshop/skills';
        payload = {
          ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
          title: title.trim(),
          description: desc.trim(),
          skill_md: skillMd,
          files: skillFiles,
          ...(archiveB64 ? { archive_b64: archiveB64, filename: archiveName } : {}),
        };
      } else {
        path = '/api/workshop/mcps';
        const headersObj = {};
        for (const row of mcpHeaders) {
          const k = String(row.key || '').trim();
          if (!k) continue;
          headersObj[k] = row.value !== '' ? String(row.value) : row.hasStoredSecret ? '' : '';
        }
        payload =
          mcpMode === 'http_compile'
            ? {
                ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
                title: title.trim(),
                description: desc.trim(),
                mode: 'http_compile',
                base_url: mcpBaseUrl.trim(),
                endpoints: mcpEndpoints,
                upstream_headers: headersObj,
              }
            : {
                ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
                title: title.trim(),
                description: desc.trim(),
                mode: 'remote_mcp',
                url: mcpUrl.trim(),
                headers: headersObj,
              };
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
        if (item.spec.skill_md) setSkillMd(item.spec.skill_md);
        if (Array.isArray(item.spec.files)) setSkillFiles(item.spec.files);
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
              {category === 'skill' ? '一句话智能生成技能与脚本' : '一句话智能生成配置'}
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
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <Avatar kind="employee" char={avatarChar || '专'} seed={title || 'preset'} />
              <div style={{ flex: 1 }}>
                <Field label="单字头像" helpTip="用于数字员工卡片与会话发言人头像显示，默认取名称首字。">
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
                    ? '例如：巡检缺陷核对规范'
                    : '例如：会议室与值班查询连接器'
              }
            />
          </Field>

          {category === 'preset' ? (
            <Field label="职责头衔" helpTip="显示在数字员工卡片副标题处，简要概括专业方向。">
              <Input
                value={roleTitle}
                onChange={(e) => setRoleTitle(e.target.value)}
                placeholder="例如：运维管理 · 台账核验"
              />
            </Field>
          ) : null}

          <Field label="职责简介" helpTip="用日常话语简要说明能帮大家处理什么工作，展示在工具箱卡片摘要处。">
            <Textarea
              rows={2}
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              data-testid="ws-desc-input"
              placeholder="简要说明主要用途与适用场景"
            />
          </Field>

          {category === 'preset' ? (
            <>
              <Field label="办公技能" helpTip="按需勾选该数字员工默认挂载的办公技能。">
                <Combobox
                  multiple
                  searchable
                  value={selectedSkills}
                  onChange={setSelectedSkills}
                  options={skillOptions}
                  placeholder="按需勾选配套办公技能"
                />
              </Field>

              <Field label="服务连接器" helpTip="按需勾选该数字员工可调用的资料库或内部业务服务连接器。">
                <Combobox
                  multiple
                  searchable
                  value={selectedMcps}
                  onChange={setSelectedMcps}
                  options={connectorOptions}
                  placeholder="按需勾选配套服务连接器"
                />
              </Field>

              {kbSpaceOptions.length > 0 ? (
                <Field
                  label="绑定知识库空间"
                  helpTip="绑定后，该数字员工回答制度或专业问题时将优先定向检索所选的公司公共或个人授权知识库空间。"
                >
                  <Combobox
                    multiple
                    searchable
                    value={selectedKbSpaces}
                    onChange={setSelectedKbSpaces}
                    options={kbSpaceOptions}
                    placeholder="可选：绑定定向检索的知识库空间"
                    testId="ws-kb-spaces-combobox"
                  />
                </Field>
              ) : null}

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
            <Field
              label="导入技能包"
              helpTip="兼容纯规范 .md、模板资料包（含 references/templates/assets）或复合脚本包（含 scripts）的 .zip / .tgz 文件。"
            >
              <FileDropzone
                label={archiveName ? `已选择：${archiveName}` : '拖拽或选择技能文件（.md / .zip / .tgz）'}
                accept=".zip,.tgz,.tar.gz,.md"
                onFiles={handleFiles}
              />
            </Field>
          ) : null}

          {category === 'mcp' ? (
            <ConnectorForm
              mode={mcpMode}
              onModeChange={(nextM) => {
                setMcpMode(nextM);
                setMcpTestResult(null);
                setDirty(true);
              }}
              url={mcpUrl}
              onUrlChange={(v) => {
                setMcpUrl(v);
                setMcpTestResult(null);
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
              headers={mcpHeaders}
              onHeadersChange={(rows) => {
                setMcpHeaders(rows);
                setMcpTestResult(null);
                setDirty(true);
              }}
              onTestConnection={handleTestConnector}
              onCallTool={(toolName, argsObj) =>
                void runConnectorProbe({ name: toolName, arguments: argsObj })
              }
              testing={testingMcp}
              callingTool={callingMcpTool}
              testResult={mcpTestResult}
              connectorTitle={title || 'custom-connector'}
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
                      <span>典型开场</span>
                      <HelpTip text="配置典型任务开场提问（新建空白会话时在输入框下方最多展示前 4 条），点击即可一键填入输入框。" />
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      data-testid="ws-add-starter-btn"
                      onClick={() => setStarterPrompts((prev) => [...prev, ''])}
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
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }} data-testid="ws-skill-workbench">
                <div
                  style={{
                    padding: '10px 14px',
                    borderRadius: 'var(--q-r-md)',
                    background: 'var(--q-surface-1)',
                    border: '1px solid var(--q-line)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ fontSize: 12.5, color: 'var(--q-text-2)' }}>
                    内置沙箱环境：支持 Python 数据统计、Word / Excel / PPT / PDF 文档处理与网页自动操作脚本
                  </div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleAddStarterScript('python')}
                      data-testid="ws-add-py-script-btn"
                    >
                      + 添加 Python 脚本
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleAddStarterScript('playwright')}
                      data-testid="ws-add-pw-script-btn"
                    >
                      + 添加网页自动操作脚本
                    </Button>
                  </div>
                </div>

                <div
                  role="tablist"
                  aria-label="技能包文件切换"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    flexWrap: 'wrap',
                    borderBottom: '1px solid var(--q-line)',
                    paddingBottom: 8,
                  }}
                >
                  <Button
                    size="sm"
                    variant={activeFileTab === 'SKILL.md' ? 'primary' : 'ghost'}
                    onClick={() => {
                      setActiveFileTab('SKILL.md');
                      setRunResult(null);
                    }}
                    data-testid="ws-tab-skill-md"
                  >
                    SKILL.md（技能说明）
                  </Button>
                  {skillFiles.map((f) => (
                    <Button
                      key={f.path}
                      size="sm"
                      variant={activeFileTab === f.path ? 'primary' : 'ghost'}
                      onClick={() => {
                        setActiveFileTab(f.path);
                        setRunResult(null);
                      }}
                      data-testid={`ws-tab-file-${f.path}`}
                    >
                      {f.path}
                    </Button>
                  ))}
                </div>

                {activeFileTab === 'SKILL.md' ? (
                  <Field
                    label="技能说明（SKILL.md）"
                    required={!archiveB64}
                    helpTip="编写标准作业步骤、何时调用 scripts/ 目录下的脚本以及输出格式规范。"
                  >
                    <Textarea
                      mode="doc"
                      value={skillMd}
                      onChange={(e) => setSkillMd(e.target.value)}
                      data-testid="ws-skill-md"
                      placeholder={'# 作业步骤规范\n\n1. 先核查输入表格字段完整性；\n2. 调用包内 scripts/ 脚本执行精确计算或网页巡检并输出结果。'}
                    />
                  </Field>
                ) : (
                  (() => {
                    const activeFile = skillFiles.find((f) => f.path === activeFileTab);
                    if (!activeFile) return null;
                    const editable = isEditableTextFile(activeFile.path);
                    const runnable = isRunnableScriptFile(activeFile.path);
                    return (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                        <div
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 10,
                            flexWrap: 'wrap',
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1, minWidth: 220 }}>
                            <Tag>{activeFile.path}</Tag>
                            {runnable ? (
                              <div style={{ flex: 1, maxWidth: 320 }}>
                                <Input
                                  size="sm"
                                  value={runArgs}
                                  onChange={(e) => setRunArgs(e.target.value)}
                                  placeholder="可选试运行参数（如网址或测试文件名）"
                                  data-testid="ws-script-args-input"
                                />
                              </div>
                            ) : null}
                          </div>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            {runnable ? (
                              <Button
                                size="sm"
                                variant="primary"
                                busy={runningScript}
                                onClick={handleRunScript}
                                data-testid="ws-run-script-btn"
                              >
                                在沙箱中试运行
                              </Button>
                            ) : null}
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleDeleteScriptFile(activeFile.path)}
                              data-testid="ws-delete-script-btn"
                            >
                              移除文件
                            </Button>
                          </div>
                        </div>

                        {editable ? (
                          <Textarea
                            rows={16}
                            value={b64ToText(activeFile.content_b64)}
                            onChange={(e) => handleUpdateScriptText(activeFile.path, e.target.value)}
                            style={{ fontFamily: 'var(--q-font-mono)', fontSize: 13, lineHeight: 1.6 }}
                            data-testid="ws-script-code-editor"
                          />
                        ) : (
                          <InlineNotice tone="info">
                            {`二进制资源文件「${activeFile.path}」已随技能打包保存，对话执行时脚本可通过相对路径直接读取。`}
                          </InlineNotice>
                        )}

                        {runResult ? (
                          <div
                            data-testid="ws-script-run-output"
                            style={{
                              borderRadius: 'var(--q-r-md)',
                              border: '1px solid var(--q-line)',
                              background: 'var(--q-surface-1)',
                              padding: '12px 14px',
                              display: 'flex',
                              flexDirection: 'column',
                              gap: 8,
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                              <span
                                style={{
                                  fontWeight: 600,
                                  fontSize: 13,
                                  color: runResult.ok ? 'var(--q-brand)' : 'var(--q-danger)',
                                }}
                              >
                                {runResult.ok
                                  ? `沙箱试运行通过 · 耗时 ${runResult.durationMs} ms`
                                  : `沙箱试运行未通过 · 耗时 ${runResult.durationMs} ms`}
                              </span>
                            </div>
                            {runResult.stdout ? (
                              <pre
                                style={{
                                  margin: 0,
                                  padding: 10,
                                  borderRadius: 'var(--q-r-sm)',
                                  background: 'var(--q-surface-0)',
                                  border: '1px solid var(--q-line)',
                                  fontFamily: 'var(--q-font-mono)',
                                  fontSize: 12.5,
                                  whiteSpace: 'pre-wrap',
                                  wordBreak: 'break-word',
                                  maxHeight: 240,
                                  overflowY: 'auto',
                                }}
                              >
                                {sanitizeSandboxText(runResult.stdout)}
                              </pre>
                            ) : runResult.ok && (!runResult.generatedFiles || runResult.generatedFiles.length === 0) ? (
                              <div className="q-subtle">脚本已顺利执行完毕（无控制台文本输出）。</div>
                            ) : null}
                            {Array.isArray(runResult.generatedFiles) && runResult.generatedFiles.length > 0 ? (
                              <div
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: 8,
                                  flexWrap: 'wrap',
                                  paddingTop: 2,
                                }}
                              >
                                <span className="q-subtle">试运行生成文件（仅沙箱内验证，不写入正式资料库）：</span>
                                {runResult.generatedFiles.map((gf) => (
                                  <Tag key={gf.name} icon="fileText">
                                    {`${gf.name} (${formatBytes(gf.sizeBytes)})`}
                                  </Tag>
                                ))}
                              </div>
                            ) : null}
                            {runResult.stderr ? (
                              <pre
                                style={{
                                  margin: 0,
                                  padding: 10,
                                  borderRadius: 'var(--q-r-sm)',
                                  background: 'var(--q-surface-0)',
                                  border: '1px solid var(--q-line)',
                                  color: 'var(--q-danger)',
                                  fontFamily: 'var(--q-font-mono)',
                                  fontSize: 12.5,
                                  whiteSpace: 'pre-wrap',
                                  wordBreak: 'break-word',
                                  maxHeight: 200,
                                  overflowY: 'auto',
                                }}
                              >
                                {sanitizeSandboxText(runResult.stderr)}
                              </pre>
                            ) : null}
                          </div>
                        ) : null}
                      </div>
                    );
                  })()
                )}
              </div>
            ) : (
              <div className="q-prose">
                <h3 style={{ margin: '0 0 8px', fontSize: 16, fontWeight: 600 }}>服务连接器接入说明</h3>
                <p className="q-muted">
                  服务连接器用于让数字员工按需查询您所在部门已开通的内部业务服务接口（填好服务接口地址与认证请求头后，可点击「测试连接」验证连通性与可用工具列表）。为保障网络安全，请确认以下事项：
                </p>
                <ul className="q-muted" style={{ paddingLeft: 20 }}>
                  <li>目标服务地址须符合平台管理员配置的联网访问策略；</li>
                  <li>认证请求头保存后仅在服务端单向加密存储，浏览器端不会回显明文；</li>
                  <li>个人保存后即可在对话「技能与工具」或数字员工中选用；如需团队共享，请点击右上角「申请上架」。</li>
                </ul>
              </div>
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
    </div>
  );
}
