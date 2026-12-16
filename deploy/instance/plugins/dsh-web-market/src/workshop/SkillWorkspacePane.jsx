import React, { useMemo, useRef, useState } from 'react';
import {
  Button,
  Field,
  HelpTip,
  Icon,
  IconButton,
  InlineNotice,
  Input,
  Tag,
  Textarea,
  formatBytes,
  useToast,
} from '@dsh-web/ui';

export const EDITABLE_TEXT_EXT_RE =
  /\.(py|mjs|js|cjs|ts|tsx|sh|json|txt|csv|tsv|md|yml|yaml|toml|xml|html|css|sql|jinja2|j2|ini|cfg)$/i;

export const RUNNABLE_SCRIPT_EXT_RE = /\.(py|mjs|js|cjs|sh)$/i;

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

export function b64ToText(b64) {
  try {
    const bin = atob(String(b64 || ''));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder('utf-8').decode(bytes);
  } catch {
    return '';
  }
}

export function b64ByteLength(b64) {
  const s = String(b64 || '').replace(/=+$/, '');
  return Math.floor((s.length * 3) / 4);
}

function triggerB64Download(filename, b64) {
  try {
    const bin = atob(String(b64 || ''));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    const blob = new Blob([bytes], { type: 'application/octet-stream' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename.split('/').pop() || 'asset.bin';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch {
    // ignore
  }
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

const STANDARD_DIRS = [
  {
    prefix: 'scripts/',
    label: 'scripts/',
    hint: '可执行脚本（Python / Shell / Node），支持下方沙箱试运行',
    defaultFile: 'process.py',
    starterContent: '#!/usr/bin/env python3\nimport os\nimport sys\n\ndef main():\n    ws_dir = os.environ.get("WORKSPACE_DIR") or os.getcwd()\n    print("ready:", ws_dir, sys.argv[1:])\n\nif __name__ == "__main__":\n    main()\n',
  },
  {
    prefix: 'references/',
    label: 'references/',
    hint: '规范条款、核查清单与参考文档（按需加载，不占首屏上下文）',
    defaultFile: 'checklist.md',
    starterContent: '# 参考核查清单\n\n- 核查项 1：\n- 核查项 2：\n',
  },
  {
    prefix: 'assets/',
    label: 'assets/',
    hint: '模板、样例表、图标与二进制静态资源（支持任意格式上传）',
    defaultFile: 'template.txt',
    starterContent: '',
  },
];

export function SkillWorkspacePane({
  skillMd,
  onSkillMdChange,
  files = [],
  onFilesChange,
  activeFile = 'SKILL.md',
  onActiveFileChange,
  archiveB64 = '',
  runArgs = '',
  onRunArgsChange,
  runningScript = false,
  runResult = null,
  onRunScript,
}) {
  const toast = useToast();
  const [creatingDir, setCreatingDir] = useState('');
  const [newFileName, setNewFileName] = useState('');
  const [renamingPath, setRenamingPath] = useState('');
  const [renameDraft, setRenameDraft] = useState('');
  const uploadInputRef = useRef(null);
  const uploadTargetDirRef = useRef('assets/');

  const groupedFiles = useMemo(() => {
    const groups = { 'scripts/': [], 'references/': [], 'assets/': [], other: [] };
    for (const f of files || []) {
      const p = String((f && f.path) || '');
      if (p.startsWith('scripts/')) groups['scripts/'].push(f);
      else if (p.startsWith('references/')) groups['references/'].push(f);
      else if (p.startsWith('assets/')) groups['assets/'].push(f);
      else if (p) groups.other.push(f);
    }
    return groups;
  }, [files]);

  const activeFileObj = useMemo(
    () => (activeFile !== 'SKILL.md' ? (files || []).find((f) => f.path === activeFile) || null : null),
    [files, activeFile],
  );

  const handleCreateFileInDir = (dirMeta) => {
    const cleanRel = String(newFileName || '')
      .trim()
      .replace(/\\/g, '/')
      .replace(/^\/+/, '');
    if (!cleanRel || cleanRel.includes('..') || cleanRel.endsWith('/')) {
      toast?.('请输入合法的文件名（不含 ..）', 'danger');
      return;
    }
    const fullPath = cleanRel.startsWith(dirMeta.prefix) ? cleanRel : `${dirMeta.prefix}${cleanRel}`;
    if (fullPath.toLowerCase() === 'skill.md') {
      toast?.('SKILL.md 已位于根目录，无需重复创建', 'danger');
      return;
    }
    if ((files || []).some((f) => f.path === fullPath)) {
      toast?.(`文件「${fullPath}」已存在`, 'danger');
      return;
    }
    const content = fullPath.endsWith('.py') && dirMeta.prefix === 'scripts/'
      ? dirMeta.starterContent
      : fullPath.endsWith('.md') && dirMeta.prefix === 'references/'
        ? dirMeta.starterContent
        : '';
    onFilesChange([...(files || []), { path: fullPath, content_b64: textToB64(content) }]);
    onActiveFileChange(fullPath);
    setCreatingDir('');
    setNewFileName('');
  };

  const handleUploadFilesToDir = async (ev) => {
    const list = Array.from((ev.target && ev.target.files) || []);
    if (ev.target) ev.target.value = '';
    if (!list.length) return;
    const prefix = uploadTargetDirRef.current || 'assets/';
    const existingMap = new Map((files || []).map((f) => [f.path, f]));
    for (const file of list) {
      if (file.size > 2 * 1024 * 1024) {
        toast?.(`文件「${file.name}」超过 2MB 单文件上限，已跳过`, 'danger');
        continue;
      }
      const b64 = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || '').split(',')[1] || '');
        reader.onerror = () => resolve('');
        reader.readAsDataURL(file);
      });
      const rel = `${prefix}${file.name.replace(/\\/g, '/').replace(/^\/+/, '')}`;
      existingMap.set(rel, { path: rel, content_b64: b64 });
    }
    const nextList = Array.from(existingMap.values());
    if (nextList.length > 60) {
      toast?.('技能附属文件总数不能超过 60 个', 'danger');
      return;
    }
    onFilesChange(nextList);
    if (list[0]) {
      onActiveFileChange(`${prefix}${list[0].name.replace(/\\/g, '/').replace(/^\/+/, '')}`);
    }
  };

  const handleRenameConfirm = (oldPath) => {
    const nextPath = String(renameDraft || '')
      .trim()
      .replace(/\\/g, '/')
      .replace(/^\/+/, '');
    if (!nextPath || nextPath.includes('..') || nextPath.toLowerCase() === 'skill.md') {
      toast?.('新路径不合法', 'danger');
      return;
    }
    if (nextPath !== oldPath && (files || []).some((f) => f.path === nextPath)) {
      toast?.(`路径「${nextPath}」已存在`, 'danger');
      return;
    }
    onFilesChange((files || []).map((f) => (f.path === oldPath ? { ...f, path: nextPath } : f)));
    if (activeFile === oldPath) onActiveFileChange(nextPath);
    setRenamingPath('');
    setRenameDraft('');
  };

  const handleDeleteFile = (relPath) => {
    onFilesChange((files || []).filter((f) => f.path !== relPath));
    if (activeFile === relPath) onActiveFileChange('SKILL.md');
  };

  return (
    <div
      data-testid="ws-skill-workbench"
      style={{
        display: 'grid',
        gridTemplateColumns: '228px minmax(0, 1fr)',
        gap: 16,
        alignItems: 'start',
      }}
    >
      <input
        ref={uploadInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={handleUploadFilesToDir}
      />

      <aside
        data-testid="ws-skill-file-tree"
        style={{
          border: '1px solid var(--q-line)',
          borderRadius: 'var(--q-r-md)',
          background: 'var(--q-surface-0)',
          padding: '10px',
          display: 'flex',
          flexDirection: 'column',
          gap: 10,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-1)' }}>
            技能目录树
          </span>
          <HelpTip text="严格遵循 agentskills.io 开放标准：根目录必需 SKILL.md，按需在 scripts/、references/、assets/ 中组织脚本、参考资料与模板资源。" />
        </div>

        <button
          type="button"
          data-testid="ws-tab-skill-md"
          onClick={() => onActiveFileChange('SKILL.md')}
          style={{
            width: '100%',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 6,
            padding: '7px 9px',
            borderRadius: 'var(--q-r-sm)',
            border: 'none',
            cursor: 'pointer',
            background: activeFile === 'SKILL.md' ? 'var(--q-brand-subtle)' : 'var(--q-surface-1)',
            color: activeFile === 'SKILL.md' ? 'var(--q-brand)' : 'var(--q-text-1)',
            fontFamily: 'var(--q-font-mono)',
            fontSize: 12.5,
            fontWeight: activeFile === 'SKILL.md' ? 600 : 500,
          }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Icon name="fileText" size={14} />
            <span>SKILL.md</span>
          </span>
          <Tag>必需</Tag>
        </button>

        {STANDARD_DIRS.map((dir) => {
          const list = groupedFiles[dir.prefix] || [];
          const isCreating = creatingDir === dir.prefix;
          return (
            <div
              key={dir.prefix}
              data-testid={`ws-skill-dir-${dir.prefix.replace('/', '')}`}
              style={{
                borderTop: '1px solid var(--q-line)',
                paddingTop: 8,
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 4 }}>
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    fontSize: 12,
                    fontWeight: 600,
                    fontFamily: 'var(--q-font-mono)',
                    color: 'var(--q-text-2)',
                  }}
                >
                  <span>{dir.label}</span>
                  <HelpTip text={dir.hint} />
                </span>
                <div style={{ display: 'inline-flex', gap: 2 }}>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-testid={`ws-skill-new-${dir.prefix.replace('/', '')}`}
                    onClick={() => {
                      setCreatingDir(isCreating ? '' : dir.prefix);
                      setNewFileName(dir.defaultFile);
                    }}
                  >
                    + 新建
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-testid={`ws-skill-upload-${dir.prefix.replace('/', '')}`}
                    onClick={() => {
                      uploadTargetDirRef.current = dir.prefix;
                      if (uploadInputRef.current) uploadInputRef.current.click();
                    }}
                  >
                    上传
                  </Button>
                </div>
              </div>

              {isCreating ? (
                <div style={{ display: 'flex', gap: 4, alignItems: 'center', padding: '4px 0' }}>
                  <Input
                    size="sm"
                    value={newFileName}
                    onChange={(e) => setNewFileName(e.target.value)}
                    placeholder={dir.defaultFile}
                    data-testid={`ws-skill-new-input-${dir.prefix.replace('/', '')}`}
                    onKeyDown={(e) => {
                      if (e.nativeEvent?.isComposing || e.isComposing) return;
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        handleCreateFileInDir(dir);
                      } else if (e.key === 'Escape') {
                        setCreatingDir('');
                      }
                    }}
                  />
                  <Button
                    size="sm"
                    variant="primary"
                    data-testid={`ws-skill-new-confirm-${dir.prefix.replace('/', '')}`}
                    onClick={() => handleCreateFileInDir(dir)}
                  >
                    确定
                  </Button>
                </div>
              ) : null}

              {list.length === 0 ? (
                <div className="q-subtle" style={{ fontSize: 11.5, padding: '2px 4px' }}>
                  空目录
                </div>
              ) : (
                list.map((f) => {
                  const shortName = f.path.slice(dir.prefix.length);
                  const isAct = activeFile === f.path;
                  return (
                    <button
                      key={f.path}
                      type="button"
                      data-testid={`ws-tab-file-${f.path}`}
                      onClick={() => onActiveFileChange(f.path)}
                      style={{
                        width: '100%',
                        textAlign: 'left',
                        padding: '5px 8px',
                        borderRadius: 'var(--q-r-sm)',
                        border: 'none',
                        cursor: 'pointer',
                        background: isAct ? 'var(--q-brand-subtle)' : 'transparent',
                        color: isAct ? 'var(--q-brand)' : 'var(--q-text-1)',
                        fontFamily: 'var(--q-font-mono)',
                        fontSize: 12,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                      title={f.path}
                    >
                      {shortName}
                    </button>
                  );
                })
              )}
            </div>
          );
        })}

        {groupedFiles.other.length > 0 ? (
          <div style={{ borderTop: '1px solid var(--q-line)', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--q-text-2)' }}>其他附属文件</span>
            {groupedFiles.other.map((f) => {
              const isAct = activeFile === f.path;
              return (
                <button
                  key={f.path}
                  type="button"
                  data-testid={`ws-tab-file-${f.path}`}
                  onClick={() => onActiveFileChange(f.path)}
                  style={{
                    width: '100%',
                    textAlign: 'left',
                    padding: '5px 8px',
                    borderRadius: 'var(--q-r-sm)',
                    border: 'none',
                    cursor: 'pointer',
                    background: isAct ? 'var(--q-brand-subtle)' : 'transparent',
                    color: isAct ? 'var(--q-brand)' : 'var(--q-text-1)',
                    fontFamily: 'var(--q-font-mono)',
                    fontSize: 12,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {f.path}
                </button>
              );
            })}
          </div>
        ) : null}
      </aside>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12, minWidth: 0 }}>
        {activeFile === 'SKILL.md' ? (
          <Field
            label="技能主规范（SKILL.md）"
            required={!archiveB64}
            helpTip="保存时自动以 PyYAML 无损同步顶部 YAML Frontmatter（name / description / license / compatibility / allowed-tools / metadata），正文写明触发时机、标准步骤与输出格式。"
          >
            <Textarea
              mode="doc"
              value={skillMd}
              onChange={(e) => onSkillMdChange(e.target.value)}
              data-testid="ws-skill-md"
              placeholder={'# 适用时机\n\n当用户需要处理……时启用本技能。\n\n## 执行步骤\n\n1. 先读取 references/ 下的核查标准；\n2. 按需调用 scripts/ 中的脚本完成计算，严禁编造数据。\n\n## 交付物规范\n\n将结果输出至个人工作空间并清晰汇报要点。'}
            />
          </Field>
        ) : activeFileObj ? (
          (() => {
            const editable = EDITABLE_TEXT_EXT_RE.test(activeFileObj.path);
            const runnable = RUNNABLE_SCRIPT_EXT_RE.test(activeFileObj.path);
            const isRenaming = renamingPath === activeFileObj.path;
            return (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                    flexWrap: 'wrap',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1, minWidth: 200 }}>
                    {isRenaming ? (
                      <>
                        <Input
                          size="sm"
                          value={renameDraft}
                          onChange={(e) => setRenameDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.nativeEvent?.isComposing || e.isComposing) return;
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              handleRenameConfirm(activeFileObj.path);
                            } else if (e.key === 'Escape') {
                              setRenamingPath('');
                            }
                          }}
                          style={{ maxWidth: 240, fontFamily: 'var(--q-font-mono)' }}
                        />
                        <Button size="sm" variant="primary" onClick={() => handleRenameConfirm(activeFileObj.path)}>
                          保存路径
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setRenamingPath('')}>
                          取消
                        </Button>
                      </>
                    ) : (
                      <>
                        <Tag>{activeFileObj.path}</Tag>
                        <IconButton
                          size="sm"
                          icon="pencil"
                          label="重命名文件"
                          onClick={() => {
                            setRenamingPath(activeFileObj.path);
                            setRenameDraft(activeFileObj.path);
                          }}
                        />
                      </>
                    )}
                    {runnable ? (
                      <div style={{ flex: 1, maxWidth: 300 }}>
                        <Input
                          size="sm"
                          value={runArgs}
                          onChange={(e) => onRunArgsChange(e.target.value)}
                          placeholder="可选试运行参数"
                          data-testid="ws-script-args-input"
                        />
                      </div>
                    ) : null}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    {runnable ? (
                      <Button
                        size="sm"
                        variant="primary"
                        busy={runningScript}
                        onClick={onRunScript}
                        data-testid="ws-run-script-btn"
                      >
                        在沙箱中试运行
                      </Button>
                    ) : null}
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => handleDeleteFile(activeFileObj.path)}
                      data-testid="ws-delete-script-btn"
                    >
                      移除文件
                    </Button>
                  </div>
                </div>

                {editable ? (
                  <Textarea
                    rows={16}
                    value={b64ToText(activeFileObj.content_b64)}
                    onChange={(e) => {
                      const nextTxt = e.target.value;
                      onFilesChange(
                        (files || []).map((f) =>
                          f.path === activeFileObj.path ? { ...f, content_b64: textToB64(nextTxt) } : f,
                        ),
                      );
                    }}
                    style={{ fontFamily: 'var(--q-font-mono)', fontSize: 13, lineHeight: 1.6 }}
                    data-testid="ws-script-code-editor"
                  />
                ) : (
                  <div
                    style={{
                      padding: '16px 18px',
                      borderRadius: 'var(--q-r-md)',
                      border: '1px solid var(--q-line)',
                      background: 'var(--q-surface-1)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 12,
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 500, fontSize: 13.5 }}>{activeFileObj.path}</div>
                      <div className="q-subtle" style={{ fontSize: 12.5, marginTop: 2 }}>
                        {`二进制模板/资源文件（约 ${formatBytes(b64ByteLength(activeFileObj.content_b64))}），对话执行时脚本可通过相对路径直接读取。`}
                      </div>
                    </div>
                    <Button
                      size="sm"
                      variant="secondary"
                      icon="download"
                      onClick={() => triggerB64Download(activeFileObj.path, activeFileObj.content_b64)}
                    >
                      下载查看
                    </Button>
                  </div>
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
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                        <span className="q-subtle" style={{ fontSize: 12 }}>
                          试运行生成文件（仅沙箱内验证，不写入正式资料库）：
                        </span>
                        {runResult.generatedFiles.map((gf) => (
                          <div
                            key={gf.name}
                            style={{
                              padding: '6px 8px',
                              borderRadius: 'var(--q-r-sm)',
                              border: '1px solid var(--q-line)',
                              background: 'var(--q-surface-0)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                              <Tag icon="fileText">{`${gf.name} (${formatBytes(gf.sizeBytes)})`}</Tag>
                            </div>
                            {gf.preview ? (
                              <pre
                                style={{
                                  margin: '6px 0 0',
                                  padding: 8,
                                  borderRadius: 'var(--q-r-sm)',
                                  background: 'var(--q-surface-1)',
                                  fontFamily: 'var(--q-font-mono)',
                                  fontSize: 11.5,
                                  maxHeight: 140,
                                  overflowY: 'auto',
                                  whiteSpace: 'pre-wrap',
                                  wordBreak: 'break-word',
                                }}
                              >
                                {gf.preview}
                              </pre>
                            ) : null}
                          </div>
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
        ) : (
          <InlineNotice tone="info">请在左侧目录树选择要编辑的文件。</InlineNotice>
        )}
      </div>
    </div>
  );
}
