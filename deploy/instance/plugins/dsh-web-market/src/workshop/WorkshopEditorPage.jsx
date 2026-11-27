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
  if (cat === 'skill') return '技能';
  return '连接器';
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

  const [savedItem, setSavedItem] = useState(initialItem);
  const editSpec = (savedItem && savedItem.spec) || {};
  const draftKey = `dsh.ws.draft.${category}.${(savedItem && savedItem.id) || 'new'}`;

  const savedDraft = useMemo(() => {
    if (typeof localStorage === 'undefined') return null;
    try {
      const raw = localStorage.getItem(draftKey);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }, [draftKey]);

  const [title, setTitle] = useState(() => (savedDraft && savedDraft.title) ?? ((savedItem && savedItem.title) || ''));
  const [desc, setDesc] = useState(
    () => (savedDraft && savedDraft.desc) ?? ((savedItem && savedItem.description) || ''),
  );
  const [avatarChar, setAvatarChar] = useState(
    () =>
      (savedDraft && savedDraft.avatarChar) ??
      (editSpec.avatarChar || editSpec.avatar || (savedItem && savedItem.title && savedItem.title[0]) || '专'),
  );
  const [roleTitle, setRoleTitle] = useState(
    () => (savedDraft && savedDraft.roleTitle) ?? (editSpec.roleTitle || '业务专员'),
  );
  const [jobPrompt, setJobPrompt] = useState(
    () => (savedDraft && savedDraft.jobPrompt) ?? (editSpec.systemPrompt || ''),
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

  const [dirty, setDirty] = useState(Boolean(savedDraft));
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
  }, [title, desc, avatarChar, roleTitle, jobPrompt, selectedSkills, selectedMcps, playwright, skillMd, mcpUrl, draftKey]);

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
    map.set('platform', { value: 'platform', label: '资料库检索与母版' });
    for (const m of runtimeMcps || []) {
      if (m && m.id && m.id !== 'browser') {
        map.set(m.id, { value: m.id, label: String(m.title || m.id).replace(/\bMCP\b/gi, '连接器') });
      }
    }
    for (const c of catalogItems || []) {
      if (c && c.category === 'mcp' && c.enabled) {
        map.set(c.item, { value: c.item, label: c.title || c.item });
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
          transport: 'streamable-http',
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
      if (toast) toast(`${categoryTitle(category)}「${item.title}」已保存并就绪`);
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
                    : '例如：设备台账查询连接器'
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
              placeholder="简明说明适用场景与交付结果，显示在能力卡片摘要处"
            />
          </Field>

          {category === 'preset' ? (
            <>
              <Field label="配备技能">
                <Combobox
                  multiple
                  searchable
                  value={selectedSkills}
                  onChange={setSelectedSkills}
                  options={skillOptions}
                  placeholder="按需勾选配套技能"
                />
              </Field>

              <Field label="配备连接器">
                <Combobox
                  multiple
                  searchable
                  value={selectedMcps}
                  onChange={setSelectedMcps}
                  options={connectorOptions}
                  placeholder="按需勾选配套连接器"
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
                  <div style={{ fontSize: 13, fontWeight: 500, color: 'var(--q-text-1)' }}>网页自动操作</div>
                  <div className="q-subtle">允许访问白名单内网网页并记录步骤画面</div>
                </div>
                <Switch
                  checked={playwright}
                  label="启用网页自动操作"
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
                hint="用清晰自然的条款写明工作目标、参考依据、输出版式要求与不可逾越的边界"
              >
                <Textarea
                  mode="doc"
                  value={jobPrompt}
                  onChange={(e) => setJobPrompt(e.target.value)}
                  data-testid="ws-job-prompt"
                  placeholder={
                    '示例：\n1. 你负责协助整理每周运行分析简报，优先检索资料库中的周度台账；\n2. 涉及具体指标数值必须标注来源文档名称，未查证的数据标注「待核实」；\n3. 输出结构固定为：本周概况、重点指标对比表、风险提示与下周计划。'
                  }
                />
              </Field>
            ) : category === 'skill' ? (
              <Field
                label="技能说明文档"
                required={!archiveB64}
                hint="编写标准作业步骤、校验清单与输出规范（支持 Markdown 标题与列表）"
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
                <h3 style={{ margin: '0 0 8px', fontSize: 16, fontWeight: 600 }}>远程连接器接入说明</h3>
                <p className="q-muted">
                  连接器用于让数字员工按需访问您所在部门已获批的内网业务服务接口。为保障内网边界与数据安全，请确认以下事项：
                </p>
                <ul className="q-muted" style={{ paddingLeft: 20 }}>
                  <li>目标主机地址与端口须由平台管理员在「网络与凭据 → 出站白名单」中预先登记；</li>
                  <li>认证请求头保存后仅在服务端单向加密存储，浏览器端不会回显明文；</li>
                  <li>个人保存后即可在本人会话装备栏或数字员工中选用；如需团队共享，请点击右上角「申请上架」。</li>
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
          <Field label="拟共享组织范围" required hint="管理员审批通过后，将按所选组织范围向对应成员开放">
            <Combobox
              value={publishScope}
              onChange={(v) => setPublishScope(v || 'dept')}
              options={scopeOptions}
              placeholder="选择可见组织范围"
              testId="ws-publish-scope"
            />
          </Field>
          <Field label="场景与测试说明">
            <Textarea
              rows={3}
              value={publishNote}
              onChange={(e) => setPublishNote(e.target.value)}
              placeholder="简述适用业务场景与自测验证情况，便于管理员审核"
            />
          </Field>
        </div>
      </Modal>
    </div>
  );
}
