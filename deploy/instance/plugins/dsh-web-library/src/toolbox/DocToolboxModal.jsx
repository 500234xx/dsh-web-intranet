import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Button,
  Field,
  Icon,
  InlineNotice,
  Input,
  Modal,
  QinghengRoot,
  SearchInput,
  Tag,
  useToast,
} from '@dsh-web/ui';
import { extBadgeText, formatBytes, libraryFetch } from '../libraryStyles.js';

const ARCHIVE_EXTS = new Set(['.zip', '.rar', '.7z']);

const TOOL_CATALOG = [
  {
    id: 'word_gbt9704',
    tab: 'word',
    title: '标准公文版式清洗',
    desc: '自动套用单位公文模板（A4、方正小标宋/黑/楷/仿宋_GBK、29 磅固定行距、表头灰底加粗与奇偶页码），折叠多余空行。',
    exts: ['.docx', '.doc', '.md', '.txt'],
    multi: true,
  },
  {
    id: 'word_merge',
    tab: 'word',
    title: '多份 Word / Markdown 排序合册',
    desc: '将多份分稿按自定义顺序合并为单份汇编 Word 文档，自动生成首页标题与汇编章节目录。',
    exts: ['.docx', '.doc', '.md', '.txt'],
    multi: true,
    minFiles: 2,
  },
  {
    id: 'word_to_pdf',
    tab: 'word',
    title: 'Office 高保真转 PDF',
    desc: '基于公文真字库将 Word、Excel、PPT 批量转换为版式锁定的高清 PDF 文件。',
    exts: ['.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt', '.md'],
    multi: true,
  },
  {
    id: 'legacy_upgrade',
    tab: 'word',
    title: '旧版 .doc / .xls / .ppt 升新版',
    desc: '批量将老旧二进制 Office 文档无损升级为现代 .docx / .xlsx / .pptx，升级后可直接在 Univer 编辑。',
    exts: ['.doc', '.xls', '.ppt'],
    multi: true,
  },
  {
    id: 'pdf_watermark',
    tab: 'pdf',
    title: '加盖防泄密斜向文字水印',
    desc: '为 PDF、OFD 或 Office 文档加盖自定义斜向半透明防泄密水印，输出标准 PDF。',
    exts: ['.pdf', '.ofd', '.docx', '.doc', '.pptx', '.ppt'],
    multi: true,
  },
  {
    id: 'pdf_merge',
    tab: 'pdf',
    title: '多文档混排合并转 PDF',
    desc: '支持将 Word、PDF、OFD 与图片按自定义顺序一键合并为单份统一 PDF 汇编。',
    exts: ['.pdf', '.ofd', '.docx', '.doc', '.pptx', '.png', '.jpg', '.jpeg'],
    multi: true,
    minFiles: 2,
  },
  {
    id: 'pdf_split_edit',
    tab: 'pdf',
    title: 'PDF / OFD 拆分、删页与旋转',
    desc: '按页码范围（如 1-3,5）提取独立 PDF、剔除空白/多余页，或对扫描倒置页面执行 90/180 度旋转。',
    exts: ['.pdf', '.ofd'],
    multi: false,
  },
  {
    id: 'ofd_convert',
    tab: 'pdf',
    title: '电子公文 / 发票 OFD 转 PDF 或 Word',
    desc: '原样保留印章版式将 .ofd 转为可检索 PDF，或提取文字层生成可编辑 .docx 文稿。',
    exts: ['.ofd'],
    multi: true,
  },
  {
    id: 'pdf_tables_to_xlsx',
    tab: 'pdf',
    title: 'PDF / OFD 表格无损抽取转 Excel',
    desc: '自动识别版式文档中的数据表格，按页分工作表导出带表头样式的标准 .xlsx 文件。',
    exts: ['.pdf', '.ofd'],
    multi: true,
  },
  {
    id: 'ocr_to_docx',
    tab: 'pdf',
    title: '扫描件 / 图片 OCR 转可编辑 Word',
    desc: '调用平台视觉 OCR 引擎识别扫描 PDF 或图片文字，生成结构化可编辑 .docx 文档。',
    exts: ['.pdf', '.ofd', '.png', '.jpg', '.jpeg', '.webp'],
    multi: true,
  },
];

function flattenWorkspaceFiles(node, out = []) {
  if (!node) return out;
  for (const child of node.children || []) {
    if (child.is_folder) {
      flattenWorkspaceFiles(child, out);
    } else if (child.relPath) {
      out.push(child);
    }
  }
  return out;
}

function inferDefaultTabAndTool(fileRow) {
  const ext = String(fileRow?.ext || '').toLowerCase();
  if (ARCHIVE_EXTS.has(ext)) return { tab: 'archive', toolId: 'archive' };
  if (['.doc', '.xls', '.ppt'].includes(ext)) return { tab: 'word', toolId: 'legacy_upgrade' };
  if (['.docx', '.md', '.txt'].includes(ext)) return { tab: 'word', toolId: 'word_gbt9704' };
  if (ext === '.ofd') return { tab: 'pdf', toolId: 'ofd_convert' };
  if (['.png', '.jpg', '.jpeg', '.webp'].includes(ext)) return { tab: 'pdf', toolId: 'ocr_to_docx' };
  if (ext === '.pdf') return { tab: 'pdf', toolId: 'pdf_watermark' };
  return { tab: 'word', toolId: 'word_gbt9704' };
}

export function isArchiveFileRow(row) {
  return ARCHIVE_EXTS.has(String(row?.ext || '').toLowerCase());
}

export function DocToolboxModal({
  open,
  initialFile = null,
  initialTab = '',
  initialTool = '',
  defaultTargetDir = '',
  onClose,
  onCompleted,
  onOpenFile,
  onCiteFile,
}) {
  const toast = useToast();

  const [activeTab, setActiveTab] = useState('word'); // 'word' | 'pdf' | 'archive'
  const [activeToolId, setActiveToolId] = useState('word_gbt9704');
  const [allFiles, setAllFiles] = useState([]);
  const [folders, setFolders] = useState([]);
  const [loadingTree, setLoadingTree] = useState(false);

  const [fileFilter, setFileFilter] = useState('');
  const [selectedPaths, setSelectedPaths] = useState([]);
  const [targetDir, setTargetDir] = useState('');

  // Tool options
  const [mergeTitle, setMergeTitle] = useState('综合材料汇编');
  const [pdfMergeName, setPdfMergeName] = useState('合并汇编文档.pdf');
  const [watermarkText, setWatermarkText] = useState('内部工作材料 严禁外传');
  const [watermarkOpacity, setWatermarkOpacity] = useState('0.22');
  const [pdfSubOp, setPdfSubOp] = useState('split');
  const [pdfPages, setPdfPages] = useState('1-3');
  const [pdfRotateAngle, setPdfRotateAngle] = useState('90');
  const [ofdTargetFmt, setOfdTargetFmt] = useState('pdf');

  // Archive preview & extract state
  const [archivePath, setArchivePath] = useState('');
  const [archiveMembers, setArchiveMembers] = useState([]);
  const [archiveLoading, setArchiveLoading] = useState(false);
  const [checkedMembers, setCheckedMembers] = useState(() => new Set());

  const [running, setRunning] = useState(false);
  const [lastOutputs, setLastOutputs] = useState([]);
  const [lastWarnings, setLastWarnings] = useState([]);
  const [runError, setRunError] = useState('');

  const loadWorkspaceFiles = useCallback(async () => {
    setLoadingTree(true);
    try {
      const data = await libraryFetch('tree');
      const flat = flattenWorkspaceFiles(data?.root || null, []);
      setAllFiles(flat);
      setFolders(Array.isArray(data?.folders) ? data.folders : []);
    } catch (err) {
      toast?.(err?.message || '读取资料库文件清单失败', 'danger');
    } finally {
      setLoadingTree(false);
    }
  }, [toast]);

  const loadArchiveList = useCallback(
    async (relPath) => {
      if (!relPath) {
        setArchiveMembers([]);
        setCheckedMembers(new Set());
        return;
      }
      setArchiveLoading(true);
      setRunError('');
      try {
        const res = await libraryFetch('archive/list', {
          method: 'POST',
          body: { path: relPath },
        });
        const list = Array.isArray(res?.members) ? res.members : [];
        setArchiveMembers(list);
        setCheckedMembers(new Set(list.filter((m) => !m.is_dir && m.path).map((m) => m.path)));
      } catch (err) {
        setArchiveMembers([]);
        setRunError(err?.message || '读取压缩包目录失败');
      } finally {
        setArchiveLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!open) return;
    setLastOutputs([]);
    setLastWarnings([]);
    setRunError('');
    setFileFilter('');
    void loadWorkspaceFiles();

    if (initialFile && initialFile.relPath) {
      const inferred = inferDefaultTabAndTool(initialFile);
      const nextTab = initialTab || inferred.tab;
      const nextTool = initialTool || inferred.toolId;
      setActiveTab(nextTab);
      if (nextTab === 'archive') {
        setArchivePath(initialFile.relPath);
        void loadArchiveList(initialFile.relPath);
      } else {
        setActiveToolId(nextTool);
        setSelectedPaths([initialFile.relPath]);
      }
      setTargetDir(initialFile.parentPath || defaultTargetDir || '');
    } else {
      const nextTab = initialTab || 'word';
      setActiveTab(nextTab);
      if (initialTool) setActiveToolId(initialTool);
      else if (nextTab === 'pdf') setActiveToolId('pdf_watermark');
      else if (nextTab === 'word') setActiveToolId('word_gbt9704');
      setSelectedPaths([]);
      setArchivePath('');
      setArchiveMembers([]);
      setTargetDir(defaultTargetDir || '');
    }
  }, [open, initialFile, initialTab, initialTool, defaultTargetDir, loadWorkspaceFiles, loadArchiveList]);

  const activeTool = useMemo(
    () => TOOL_CATALOG.find((t) => t.id === activeToolId) || TOOL_CATALOG[0],
    [activeToolId],
  );

  const compatibleFiles = useMemo(() => {
    const kw = fileFilter.trim().toLowerCase();
    if (activeTab === 'archive') {
      return allFiles.filter(
        (f) =>
          ARCHIVE_EXTS.has(String(f.ext || '').toLowerCase()) &&
          (!kw || String(f.relPath || '').toLowerCase().includes(kw)),
      );
    }
    const allowed = new Set(activeTool?.exts || []);
    return allFiles.filter(
      (f) =>
        allowed.has(String(f.ext || '').toLowerCase()) &&
        (!kw || String(f.relPath || '').toLowerCase().includes(kw)),
    );
  }, [allFiles, activeTab, activeTool, fileFilter]);

  const toggleSelectFile = (relPath) => {
    setLastOutputs([]);
    setRunError('');
    if (!activeTool.multi) {
      setSelectedPaths([relPath]);
      return;
    }
    setSelectedPaths((prev) =>
      prev.includes(relPath) ? prev.filter((p) => p !== relPath) : [...prev, relPath],
    );
  };

  const moveSelectedOrder = (idx, dir) => {
    setSelectedPaths((prev) => {
      const next = [...prev];
      const targetIdx = idx + dir;
      if (targetIdx < 0 || targetIdx >= next.length) return prev;
      const tmp = next[idx];
      next[idx] = next[targetIdx];
      next[targetIdx] = tmp;
      return next;
    });
  };

  const handleRunTool = async () => {
    setRunError('');
    setLastOutputs([]);
    setLastWarnings([]);
    if (activeTab === 'archive') {
      if (!archivePath) {
        setRunError('请先选择一份待解压的 .zip / .rar / .7z 压缩包');
        return;
      }
      const chosen = [...checkedMembers];
      if (!chosen.length) {
        setRunError('请至少勾选 1 个包内文件进行解压');
        return;
      }
      setRunning(true);
      try {
        const res = await libraryFetch('archive/extract', {
          method: 'POST',
          body: {
            path: archivePath,
            targetDir: targetDir || undefined,
            members: chosen,
          },
        });
        const files = Array.isArray(res?.files) ? res.files : [];
        setLastOutputs(files);
        toast?.(`已安全解压 ${res?.extractedCount || files.length} 个文件至「${res?.outputDir || '资料库'}」`);
        onCompleted?.(files);
      } catch (err) {
        setRunError(err?.message || '解压失败');
      } finally {
        setRunning(false);
      }
      return;
    }

    const minNeed = activeTool.minFiles || 1;
    if (selectedPaths.length < minNeed) {
      setRunError(`当前工具至少需要选择 ${minNeed} 份资料库文件`);
      return;
    }

    const options = {};
    if (activeTool.id === 'word_merge') options.title = mergeTitle;
    if (activeTool.id === 'pdf_merge') options.output_filename = pdfMergeName;
    if (activeTool.id === 'pdf_watermark') {
      options.watermark_text = watermarkText;
      options.opacity = Number(watermarkOpacity || 0.22);
    }
    if (activeTool.id === 'pdf_split_edit') {
      options.sub_operation = pdfSubOp;
      options.pages = pdfPages;
      options.angle = Number(pdfRotateAngle || 90);
    }
    if (activeTool.id === 'ofd_convert') {
      options.target_format = ofdTargetFmt;
    }

    setRunning(true);
    try {
      const res = await libraryFetch('doc-toolbox/run', {
        method: 'POST',
        body: {
          action: activeTool.id,
          paths: selectedPaths,
          targetDir: targetDir || undefined,
          options,
        },
      });
      const outs = Array.isArray(res?.outputs) ? res.outputs : [];
      const warns = Array.isArray(res?.warnings) ? res.warnings.filter(Boolean) : [];
      setLastOutputs(outs);
      setLastWarnings(warns);
      toast?.(
        warns.length > 0
          ? `已生成 ${outs.length} 份成品文件（存在页数截断提示，请查看下方说明）`
          : `处理完成，已生成 ${outs.length} 份成品文件存入个人资料库`,
        warns.length > 0 ? 'warn' : undefined,
      );
      onCompleted?.(outs);
    } catch (err) {
      setRunError(err?.message || '文档处理执行失败');
    } finally {
      setRunning(false);
    }
  };

  const tabTools = TOOL_CATALOG.filter((t) => t.tab === activeTab);

  return (
    <Modal
      open={open}
      size="l"
      title="全格式办公文档批处理（纯离线内网运行）"
      onClose={onClose}
      testId="doc-toolbox-modal"
      footer={
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
            <span className="q-subtle" style={{ fontSize: 12.5 }}>
              成品保存目录：
            </span>
            <select
              className="q-input"
              value={targetDir}
              onChange={(e) => setTargetDir(e.target.value)}
              style={{ width: 210 }}
              data-testid="doc-toolbox-target-dir"
            >
              <option value="">自动存入原文件所在目录</option>
              <option value="个人上传与笔记">个人上传与笔记</option>
              {folders.map((f) => (
                <option key={f.relPath} value={f.relPath}>
                  {f.relPath}
                </option>
              ))}
            </select>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Button variant="ghost" onClick={onClose}>
              关闭
            </Button>
            <Button
              variant="primary"
              busy={running}
              data-testid="doc-toolbox-run-btn"
              onClick={() => void handleRunTool()}
            >
              {activeTab === 'archive' ? '一键解压至资料库' : `开始执行 · ${activeTool.title}`}
            </Button>
          </div>
        </div>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', gap: 8, borderBottom: '1px solid var(--q-line)', paddingBottom: 10 }}>
          {[
            { id: 'word', label: 'Word 公文与旧版升级' },
            { id: 'pdf', label: 'PDF / OFD 与扫描 OCR' },
            { id: 'archive', label: '压缩包查看与解压 (.zip/.rar/.7z)' },
          ].map((tab) => {
            const isAct = activeTab === tab.id;
            return (
              <Button
                key={tab.id}
                size="sm"
                variant={isAct ? 'primary' : 'secondary'}
                data-testid={`doc-toolbox-tab-${tab.id}`}
                onClick={() => {
                  setActiveTab(tab.id);
                  setLastOutputs([]);
                  setRunError('');
                  if (tab.id !== 'archive') {
                    const first = TOOL_CATALOG.find((t) => t.tab === tab.id);
                    if (first) setActiveToolId(first.id);
                    setSelectedPaths([]);
                  }
                }}
              >
                {tab.label}
              </Button>
            );
          })}
        </div>

        {activeTab !== 'archive' ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(215px, 1fr))', gap: 8 }}>
            {tabTools.map((tool) => {
              const isSel = tool.id === activeTool.id;
              return (
                <button
                  key={tool.id}
                  type="button"
                  data-testid={`doc-toolbox-item-${tool.id}`}
                  onClick={() => {
                    setActiveToolId(tool.id);
                    setLastOutputs([]);
                    setRunError('');
                    const allowed = new Set(tool.exts);
                    setSelectedPaths((prev) =>
                      prev.filter((p) => {
                        const ext = `.${p.split('.').pop()?.toLowerCase() || ''}`;
                        return allowed.has(ext);
                      }),
                    );
                  }}
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 4,
                    padding: '10px 12px',
                    borderRadius: 'var(--q-r-md)',
                    border: isSel ? '1.5px solid var(--q-brand)' : '1px solid var(--q-line)',
                    background: isSel ? 'var(--q-brand-subtle)' : 'var(--q-surface-1)',
                    textAlign: 'left',
                    cursor: 'pointer',
                    fontFamily: 'var(--q-font-sans)',
                  }}
                >
                  <span style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--q-text-1)' }}>
                    {tool.title}
                  </span>
                  <span style={{ fontSize: 12, color: 'var(--q-text-2)', lineHeight: 1.45 }}>
                    {tool.desc}
                  </span>
                </button>
              );
            })}
          </div>
        ) : null}

        {/* 工具专属参数区 */}
        {activeTab !== 'archive' && activeTool.id === 'word_merge' ? (
          <Field label="合册汇编总标题">
            <Input
              value={mergeTitle}
              onChange={(e) => setMergeTitle(e.target.value)}
              placeholder="例如：2026年迎峰度夏各部门准备情况汇编"
            />
          </Field>
        ) : null}

        {activeTab !== 'archive' && activeTool.id === 'pdf_merge' ? (
          <Field label="合并输出 PDF 文件名">
            <Input
              value={pdfMergeName}
              onChange={(e) => setPdfMergeName(e.target.value)}
              placeholder="例如：项目送审全套材料汇编.pdf"
            />
          </Field>
        ) : null}

        {activeTab !== 'archive' && activeTool.id === 'pdf_watermark' ? (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 160px', gap: 10 }}>
            <Field label="斜向水印文字" required>
              <Input
                value={watermarkText}
                onChange={(e) => setWatermarkText(e.target.value)}
                placeholder="例如：国网重庆信通内部材料 · 2026"
                data-testid="doc-toolbox-watermark-input"
              />
            </Field>
            <Field label="水印深浅">
              <select className="q-input" value={watermarkOpacity} onChange={(e) => setWatermarkOpacity(e.target.value)}>
                <option value="0.14">清淡（14%）</option>
                <option value="0.22">标准（22%）</option>
                <option value="0.35">醒目（35%）</option>
              </select>
            </Field>
          </div>
        ) : null}

        {activeTab !== 'archive' && activeTool.id === 'pdf_split_edit' ? (
          <div style={{ display: 'grid', gridTemplateColumns: '180px 1fr 150px', gap: 10 }}>
            <Field label="页面操作类型">
              <select className="q-input" value={pdfSubOp} onChange={(e) => setPdfSubOp(e.target.value)}>
                <option value="split">提取指定页码为新 PDF</option>
                <option value="delete_pages">删除指定页码</option>
                <option value="rotate">旋转页面方向</option>
              </select>
            </Field>
            <Field label={pdfSubOp === 'rotate' ? '页码范围（留空旋转全部页）' : '页码范围（如 1-3,5）'} required={pdfSubOp !== 'rotate'}>
              <Input
                value={pdfPages}
                onChange={(e) => setPdfPages(e.target.value)}
                placeholder="例如：1-3 或 2,4,6"
              />
            </Field>
            {pdfSubOp === 'rotate' ? (
              <Field label="顺时针旋转角度">
                <select className="q-input" value={pdfRotateAngle} onChange={(e) => setPdfRotateAngle(e.target.value)}>
                  <option value="90">顺时针 90 度</option>
                  <option value="180">旋转 180 度</option>
                  <option value="270">逆时针 90 度</option>
                </select>
              </Field>
            ) : null}
          </div>
        ) : null}

        {activeTab !== 'archive' && activeTool.id === 'ofd_convert' ? (
          <Field label="转换目标格式">
            <select className="q-input" value={ofdTargetFmt} onChange={(e) => setOfdTargetFmt(e.target.value)}>
              <option value="pdf">含红章高保真可检索 PDF (.pdf)</option>
              <option value="docx">提取正文生成可编辑 Word (.docx)</option>
            </select>
          </Field>
        ) : null}

        {/* 文件选择与压缩包预览区 */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: activeTab === 'archive' ? '260px 1fr' : activeTool.minFiles >= 2 ? '1fr 260px' : '1fr',
            gap: 12,
          }}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                {activeTab === 'archive'
                  ? '1. 选择资料库中的压缩包'
                  : `选择待处理文件（支持 ${activeTool.exts.join(' / ')}）`}
              </span>
              <SearchInput
                value={fileFilter}
                onChange={setFileFilter}
                placeholder="筛选文件名…"
                style={{ width: 170 }}
              />
            </div>

            <div
              style={{
                maxHeight: 210,
                overflowY: 'auto',
                border: '1px solid var(--q-line)',
                borderRadius: 'var(--q-r-md)',
                background: 'var(--q-surface-1)',
              }}
            >
              {loadingTree ? (
                <div className="q-subtle" style={{ padding: 16, textAlign: 'center' }}>
                  正在读取资料库文件…
                </div>
              ) : compatibleFiles.length === 0 ? (
                <div className="q-subtle" style={{ padding: 20, textAlign: 'center' }}>
                  资料库暂无该类型文件，可先将本地文件上传至资料库。
                </div>
              ) : (
                compatibleFiles.map((f) => {
                  const checked =
                    activeTab === 'archive'
                      ? archivePath === f.relPath
                      : selectedPaths.includes(f.relPath);
                  const badge = extBadgeText(f);
                  return (
                    <button
                      key={f.relPath}
                      type="button"
                      data-testid={`doc-toolbox-file-${f.relPath}`}
                      onClick={() => {
                        if (activeTab === 'archive') {
                          setArchivePath(f.relPath);
                          void loadArchiveList(f.relPath);
                        } else {
                          toggleSelectFile(f.relPath);
                        }
                      }}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 8,
                        width: '100%',
                        padding: '8px 10px',
                        border: 0,
                        borderBottom: '1px solid var(--q-line)',
                        background: checked ? 'var(--q-brand-subtle)' : 'transparent',
                        cursor: 'pointer',
                        textAlign: 'left',
                        fontFamily: 'var(--q-font-sans)',
                      }}
                    >
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0, flex: 1 }}>
                        <input
                          type={activeTab === 'archive' || !activeTool.multi ? 'radio' : 'checkbox'}
                          checked={checked}
                          readOnly
                          style={{ accentColor: 'var(--q-brand)', pointerEvents: 'none' }}
                        />
                        <span className="q-ext-badge" data-ext={badge}>
                          {badge}
                        </span>
                        <span
                          style={{
                            fontSize: 13,
                            fontWeight: 500,
                            color: 'var(--q-text-1)',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                          }}
                          title={f.relPath}
                        >
                          {f.title}
                        </span>
                      </span>
                      <span className="q-subtle" style={{ fontSize: 12, flexShrink: 0 }}>
                        {f.parentPath || '根目录'}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {activeTab === 'archive' ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                  {`2. 包内目录预览（已选 ${checkedMembers.size} 项文件）`}
                </span>
                {archiveMembers.length > 0 ? (
                  <div style={{ display: 'flex', gap: 6 }}>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        setCheckedMembers(
                          new Set(archiveMembers.filter((m) => !m.is_dir && m.path).map((m) => m.path)),
                        )
                      }
                    >
                      全选
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setCheckedMembers(new Set())}>
                      清空
                    </Button>
                  </div>
                ) : null}
              </div>

              <div
                style={{
                  maxHeight: 210,
                  overflowY: 'auto',
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-md)',
                  background: 'var(--q-surface-1)',
                }}
              >
                {archiveLoading ? (
                  <div className="q-subtle" style={{ padding: 20, textAlign: 'center' }}>
                    正在解析压缩包结构…
                  </div>
                ) : !archivePath ? (
                  <div className="q-subtle" style={{ padding: 20, textAlign: 'center' }}>
                    请在左侧点选一份压缩包查看内部文件清单
                  </div>
                ) : archiveMembers.length === 0 ? (
                  <div className="q-subtle" style={{ padding: 20, textAlign: 'center' }}>
                    压缩包为空或未读取到成员
                  </div>
                ) : (
                  archiveMembers
                    .filter((m) => !m.is_dir && m.path)
                    .map((m) => {
                      const isChk = checkedMembers.has(m.path);
                      return (
                        <label
                          key={m.path}
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 8,
                            padding: '7px 10px',
                            borderBottom: '1px solid var(--q-line)',
                            fontSize: 12.5,
                            cursor: 'pointer',
                          }}
                        >
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                            <input
                              type="checkbox"
                              checked={isChk}
                              onChange={() => {
                                setCheckedMembers((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(m.path)) next.delete(m.path);
                                  else next.add(m.path);
                                  return next;
                                });
                              }}
                              style={{ accentColor: 'var(--q-brand)' }}
                            />
                            <span
                              style={{
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                                color: 'var(--q-text-1)',
                              }}
                              title={m.path}
                            >
                              {m.path}
                            </span>
                          </span>
                          <span className="q-subtle" style={{ flexShrink: 0 }}>
                            {formatBytes(m.size_bytes || m.size || 0)}
                          </span>
                        </label>
                      );
                    })
                )}
              </div>
            </div>
          ) : activeTool.minFiles >= 2 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--q-text-2)' }}>
                {`合册顺序（已选 ${selectedPaths.length} 份，可上下调序）`}
              </span>
              <div
                style={{
                  maxHeight: 210,
                  overflowY: 'auto',
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-md)',
                  background: 'var(--q-surface-1)',
                  padding: 6,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 4,
                }}
              >
                {selectedPaths.length === 0 ? (
                  <div className="q-subtle" style={{ padding: 16, textAlign: 'center', fontSize: 12.5 }}>
                    在左侧勾选 2 份以上文档后可在此调整合并先后顺序
                  </div>
                ) : (
                  selectedPaths.map((rp, idx) => (
                    <div
                      key={rp}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 6,
                        padding: '5px 8px',
                        borderRadius: 'var(--q-r-sm)',
                        background: 'var(--q-surface-2)',
                        fontSize: 12.5,
                      }}
                    >
                      <span
                        style={{
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          minWidth: 0,
                          flex: 1,
                        }}
                        title={rp}
                      >
                        {`${idx + 1}. ${rp.split('/').pop()}`}
                      </span>
                      <span style={{ display: 'inline-flex', gap: 2, flexShrink: 0 }}>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={idx === 0}
                          onClick={() => moveSelectedOrder(idx, -1)}
                        >
                          上移
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={idx === selectedPaths.length - 1}
                          onClick={() => moveSelectedOrder(idx, 1)}
                        >
                          下移
                        </Button>
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          ) : null}
        </div>

        {runError ? (
          <InlineNotice tone="danger" title="处理未能完成">
            {runError}
          </InlineNotice>
        ) : null}

        {lastWarnings.length > 0 ? (
          <InlineNotice tone="warn" title="部分页面已截断提示">
            {lastWarnings.join(' ')}
          </InlineNotice>
        ) : null}

        {lastOutputs.length > 0 ? (
          <div
            style={{
              padding: '10px 12px',
              borderRadius: 'var(--q-r-md)',
              border: '1px solid var(--q-brand)',
              background: 'var(--q-brand-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: 8,
            }}
            data-testid="doc-toolbox-outputs"
          >
            <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--q-text-1)' }}>
              {`已生成 ${lastOutputs.length} 份成品文件并存入资料库：`}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 130, overflowY: 'auto' }}>
              {lastOutputs.map((out) => (
                <div
                  key={out.relPath}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                    padding: '6px 10px',
                    borderRadius: 'var(--q-r-sm)',
                    background: 'var(--q-surface-1)',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                    <Icon name="fileText" size={14} style={{ color: 'var(--q-brand)', flexShrink: 0 }} />
                    <span
                      style={{
                        fontSize: 13,
                        fontWeight: 500,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                      title={out.relPath}
                    >
                      {out.relPath}
                    </span>
                    <Tag>{formatBytes(out.size_bytes || 0)}</Tag>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
                    {onOpenFile ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          onClose?.();
                          onOpenFile(out);
                        }}
                      >
                        打开查看/编辑
                      </Button>
                    ) : null}
                    {onCiteFile ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          onClose?.();
                          onCiteFile(out);
                        }}
                      >
                        引用到对话
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    </Modal>
  );
}

export function GlobalDocToolboxOverlayHost({ onOpenNativePreview }) {
  const [modalState, setModalState] = useState({ open: false, opts: {} });

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const openFn = (opts = {}) => {
      setModalState({ open: true, opts: opts || {} });
    };
    window.__dshOpenDocToolboxModal = openFn;
    const onEvt = (ev) => openFn(ev?.detail || {});
    window.addEventListener('dsh:open-doc-toolbox', onEvt);
    return () => {
      window.removeEventListener('dsh:open-doc-toolbox', onEvt);
      if (window.__dshOpenDocToolboxModal === openFn) {
        delete window.__dshOpenDocToolboxModal;
      }
    };
  }, []);

  if (!modalState.open) return null;

  return (
    <QinghengRoot overlay>
      <DocToolboxModal
        open={modalState.open}
        initialFile={modalState.opts.initialFile || null}
        initialTab={modalState.opts.initialTab || ''}
        initialTool={modalState.opts.initialTool || ''}
        defaultTargetDir={modalState.opts.defaultTargetDir || ''}
        onClose={() => setModalState({ open: false, opts: {} })}
        onCompleted={(outs) => {
          modalState.opts.onCompleted?.(outs);
          if (typeof window !== 'undefined') {
            window.dispatchEvent(new CustomEvent('dsh:library-files-changed'));
          }
        }}
        onOpenFile={(fileRow) => {
          if (modalState.opts.onOpenFile) {
            modalState.opts.onOpenFile(fileRow);
          } else if (onOpenNativePreview && fileRow?.relPath) {
            void onOpenNativePreview(fileRow.relPath, { readOnly: false, keepPanel: false });
          }
        }}
        onCiteFile={(fileRow) => {
          if (modalState.opts.onCiteFile) {
            modalState.opts.onCiteFile(fileRow);
          } else if (
            fileRow?.relPath &&
            typeof window !== 'undefined' &&
            typeof window.__dshInsertLibraryCitation === 'function'
          ) {
            window.__dshInsertLibraryCitation({
              id: fileRow.relPath,
              relPath: fileRow.relPath,
              scope: 'file',
              title: fileRow.title || fileRow.relPath.split('/').pop(),
              ext: fileRow.ext || '',
            });
          }
        }}
      />
    </QinghengRoot>
  );
}
