import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Avatar,
  Button,
  Combobox,
  Field,
  FileDropzone,
  InlineNotice,
  Input,
  Modal,
  Switch,
  Tag,
  Textarea,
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
  return '扩展工具';
}

export function WorkshopEditorPage({
  category,
  initialItem = null,
  catalogItems = [],
  workshopItems = [],
  myOrg = {},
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
  const [playwright, setPlaywright] = useState(() =>
    savedDraft && typeof savedDraft.playwright === 'boolean'
      ? savedDraft.playwright
      : Boolean(editSpec.playwright),
  );
  const [skillMd, setSkillMd] = useState(
    () => (savedDraft && savedDraft.skillMd) ?? (editSpec.skill_md || ''),
  );
  const [archiveB64, setArchiveB64] = useState('');
  const [archiveName, setArchiveName] = useState('');
  const [mcpUrl, setMcpUrl] = useState(
    () => (savedDraft && savedDraft.mcpUrl) ?? (editSpec.url || ''),
  );
  const [mcpHeaders, setMcpHeaders] = useState(() => {
    const raw = editSpec && editSpec.headers && typeof editSpec.headers === 'object' ? editSpec.headers : {};
    return Object.entries(raw).map(([k, v], idx) => ({
      id: `hdr-${idx}-${k}`,
      key: String(k),
      value: '',
      hasStoredSecret: Boolean(v),
    }));
  });

  const [aiIdea, setAiIdea] = useState('');
  const [aiDrafting, setAiDrafting] = useState(false);

  const [dirty, setDirty] = useState(Boolean(savedDraft || isCloneSeed));
  const [autoSaveAt, setAutoSaveAt] = useState('');
  const [saving, setSaving] = useState(false);
  const [errText, setErrText] = useState('');

  const [publishOpen, setPublishOpen] = useState(false);
  const [publishScope, setPublishScope] = useState('dept');
  const [publishNote, setPublishNote] = useState('');
  const [publishing, setPublishing] = useState(false);

  useDirtyGuard(dirty);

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
      try {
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
            playwright,
            skillMd,
            mcpUrl,
          }),
        );
        setAutoSaveAt(nowHHmm());
      } catch {
        // ignore storage quota
      }
    }, 1500);
    return () => clearTimeout(timer);
  }, [
    title,
    desc,
    avatarChar,
    roleTitle,
    jobPrompt,
    starterPrompts,
    selectedSkills,
    selectedMcps,
    playwright,
    skillMd,
    mcpUrl,
    draftKey,
  ]);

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
    map.set('platform', { value: 'platform', label: '知识库检索与标准模板' });
    for (const m of runtimeMcps || []) {
      if (m && m.id && m.id !== 'browser') {
        map.set(m.id, { value: m.id, label: String(m.title || m.id).replace(/连接器/g, '工具') });
      }
    }
    for (const c of catalogItems || []) {
      if (c && c.category === 'mcp' && c.enabled) {
        map.set(c.item, { value: c.item, label: String(c.title || c.item).replace(/连接器/g, '工具') });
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

  const scopeOptions = useMemo(() => {
    const opts = [
      {
        value: 'dept',
        label: myOrg.dept_name ? `本部门 · ${myOrg.dept_name}` : '本部门可见',
        sub: '所属部门及下级班组成员可见',
      },
    ];
    if (myOrg.company_id || myOrg.company_name) {
      opts.push({
        value: 'company',
        label: myOrg.company_name ? `本单位 · ${myOrg.company_name}` : '本单位可见',
        sub: '所属单位全体成员可见',
      });
    }
    return opts;
  }, [myOrg]);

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
      setErrText('请先输入一句话办公需求描述，例如：帮我做一个每周核对机房巡检表并生成隐患通报的助手');
      return;
    }
    setErrText('');
    setAiDrafting(true);
    try {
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

  const handleFiles = (files) => {
    const f = files && files[0];
    if (!f) return;
    setArchiveName(f.name);
    if (!title.trim()) {
      setTitle(f.name.replace(/\.(zip|md)$/i, ''));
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
    setSaving(true);
    try {
      let path = '';
      let payload = {};
      if (category === 'preset') {
        path = '/api/workshop/presets';
        payload = {
          ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
          title: title.trim(),
          description: desc.trim(),
          avatarChar: (avatarChar || title.trim().slice(0, 1) || '专').slice(0, 1),
          roleTitle: roleTitle.trim(),
          systemPrompt: jobPrompt,
          starterPrompts,
          skills: selectedSkills,
          mcps: selectedMcps,
          playwright,
        };
      } else if (category === 'skill') {
        path = '/api/workshop/skills';
        payload = {
          ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
          title: title.trim(),
          description: desc.trim(),
          skill_md: skillMd,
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
        payload = {
          ...(savedItem && savedItem.id ? { id: savedItem.id, slug: savedItem.slug } : {}),
          title: title.trim(),
          description: desc.trim(),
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
      if (category === 'mcp' && item && item.spec && item.spec.headers) {
        setMcpHeaders(
          Object.entries(item.spec.headers).map(([k, v], idx) => ({
            id: `hdr-${idx}-${k}`,
            key: String(k),
            value: '',
            hasStoredSecret: Boolean(v),
          })),
        );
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
            我的工坊
          </Button>
          <span className="q-sep">·</span>
          <span style={{ fontWeight: 600, fontSize: 15 }} className="q-nowrap">
            {title.trim() || `新建${categoryTitle(category)}`}
          </span>
          <Tag>{categoryTitle(category)}</Tag>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexShrink: 0 }}>
          {autoSaveAt ? <span className="q-subtle">{`已自动保存 ${autoSaveAt}`}</span> : null}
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

      {category === 'preset' ? (
        <form className="q-ws-ai-bar" onSubmit={handleAiDraft} data-testid="ws-ai-draft-bar">
          <div className="q-ws-ai-bar__inner">
            <span className="q-ws-ai-bar__label">一句话智能生成配置</span>
            <div style={{ flex: 1, minWidth: 240 }}>
              <Input
                value={aiIdea}
                onChange={(e) => setAiIdea(e.target.value)}
                data-testid="ws-ai-draft-input"
                placeholder="例如：帮我做一个每周核对机房巡检表并生成隐患通报的助手"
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
                <Field label="单字头像标识">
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
                    : '例如：设备台账查询工具'
              }
            />
          </Field>

          {category === 'preset' ? (
            <Field label="职责头衔">
              <Input
                value={roleTitle}
                onChange={(e) => setRoleTitle(e.target.value)}
                placeholder="例如：运维管理 · 台账核验"
              />
            </Field>
          ) : null}

          <Field label="一句话职责简介">
            <Textarea
              rows={2}
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              data-testid="ws-desc-input"
              placeholder="用日常话语简要说明能帮大家处理什么工作，显示在卡片摘要处"
            />
          </Field>

          {category === 'preset' ? (
            <>
              <Field label="配备办公技能">
                <Combobox
                  multiple
                  searchable
                  value={selectedSkills}
                  onChange={setSelectedSkills}
                  options={skillOptions}
                  placeholder="按需勾选配套办公技能"
                />
              </Field>

              <Field label="配备扩展工具">
                <Combobox
                  multiple
                  searchable
                  value={selectedMcps}
                  onChange={setSelectedMcps}
                  options={connectorOptions}
                  placeholder="按需勾选配套扩展工具"
                />
              </Field>

              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 12,
                  paddingTop: 6,
                  borderTop: '1px solid var(--q-line)',
                }}
              >
                <div>
                  <div style={{ fontSize: 13, fontWeight: 500, color: 'var(--q-text-1)' }}>网页操作能力</div>
                  <div className="q-subtle">开启后可打开网页查资料或巡检门户并留存画面</div>
                </div>
                <Switch
                  checked={playwright}
                  label="启用网页操作能力"
                  testId="ws-playwright-switch"
                  onChange={setPlaywright}
                />
              </div>
            </>
          ) : null}

          {category === 'skill' ? (
            <Field label="导入技能压缩包（可选）" hint="支持包含说明文档与模板脚本的 .zip 或 .md 文件">
              <FileDropzone
                label={archiveName ? `已选择：${archiveName}` : '拖拽或选择技能包文件'}
                accept=".zip,.md"
                onFiles={handleFiles}
              />
            </Field>
          ) : null}

          {category === 'mcp' ? (
            <ConnectorForm
              url={mcpUrl}
              onUrlChange={(v) => {
                setMcpUrl(v);
                setDirty(true);
              }}
              headers={mcpHeaders}
              onHeadersChange={(rows) => {
                setMcpHeaders(rows);
                setDirty(true);
              }}
            />
          ) : null}
        </aside>

        <section className="q-ws-canvas">
          <div className="q-ws-canvas-inner">
            {category === 'preset' ? (
              <Field
                label="岗位职责说明"
                required
                hint="用清晰自然的日常语言写明工作目标、参考依据、输出格式要求与数据核对要求"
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
            ) : category === 'skill' ? (
              <Field
                label="技能说明文档"
                required={!archiveB64}
                hint="编写标准作业步骤、核查清单与输出规范（支持标题与编号列表）"
              >
                <Textarea
                  mode="doc"
                  value={skillMd}
                  onChange={(e) => setSkillMd(e.target.value)}
                  data-testid="ws-skill-md"
                  placeholder={'# 作业步骤规范\n\n1. 先核查输入表格字段完整性；\n2. 按既定口径输出核对结果与异常清单。'}
                />
              </Field>
            ) : (
              <div className="q-prose">
                <h3 style={{ margin: '0 0 8px', fontSize: 16, fontWeight: 600 }}>业务扩展工具接入说明</h3>
                <p className="q-muted">
                  扩展工具用于让数字员工按需查询您所在部门已开通的业务服务接口。为保障网络安全，请确认以下事项：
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
        title="申请上架至能力广场"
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
          <Field label="拟共享组织范围" required hint="管理员审批通过后，将按所选组织范围向对应同事开放">
            <Combobox
              value={publishScope}
              onChange={(v) => setPublishScope(v || 'dept')}
              options={scopeOptions}
              placeholder="选择可见组织范围"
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
