import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Avatar, Button, Drawer, Icon, Modal, Switch, Tag, formatBytes } from '@dsh-web/ui';
import {
  resolveCapabilityChar,
  resolveEmployeeChar,
  resolveMcpFormTag,
  resolveProductName,
} from '../defaults.js';
import { EDITABLE_TEXT_EXT_RE, b64ByteLength, b64ToText } from '../workshop/SkillWorkspacePane.jsx';

function isSafeMediaUrl(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s) return false;
  if (s.startsWith('//')) return false;
  if (s.startsWith('/services/platform/api/catalog-media/') || s.startsWith('/api/catalog-media/')) {
    return true;
  }
  try {
    const u = new URL(s);
    return u.protocol === 'http:' || u.protocol === 'https:';
  } catch {
    return false;
  }
}

function isPdfManualUrl(rawUrl) {
  const s = String(rawUrl || '').trim().split(/[?#]/)[0].toLowerCase();
  return s.endsWith('.pdf');
}

function buildPdfPreviewUrl(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s) return '';
  return s.includes('#') ? s : `${s}#view=FitH&toolbar=1`;
}

function categoryLabel(cat) {
  if (cat === 'app') return '业务应用';
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '技能';
  if (cat === 'mcp') return 'MCP 连接器';
  if (cat === 'plugin') return '工作台插件';
  return '能力';
}

function parseSkillFrontmatterBrief(md) {
  const txt = String(md || '').replace(/^\uFEFF/, '');
  const m = txt.match(/^[ \t]*---[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*---[ \t]*(?:\r?\n|$)/);
  if (!m) return {};
  const fm = m[1];
  const pick = (key) => {
    const r = new RegExp(`^${key}\\s*:\\s*(.+)$`, 'm').exec(fm);
    return r ? r[1].trim().replace(/^["']|["']$/g, '') : '';
  };
  return {
    name: pick('name'),
    license: pick('license'),
    compatibility: pick('compatibility'),
    allowedTools: pick('allowed-tools'),
  };
}

const BUILTIN_CAPABILITY_TITLES = Object.freeze({
  'skill-platform-help': '平台使用帮助与常见问答',
  'skill-sgcc-word': '国网公文写作、去 AI 味审校与排版合稿',
  'skill-excel-processor': 'Excel 表格批处理与数据分析',
  'skill-pdf-toolkit': 'PDF 精读、表格提取与拆并',
  'skill-chart-report': 'Word/PPT 高清中文配图生成',
  'skill-multimodal-studio': '识图 OCR、语音转写与图像生成',
  'dsh-sgcc-sso-auth': '国网内网邮箱（含安全登录）',
  'office-docx': 'Word 公文排版',
  'office-pptx': 'PPT 汇报课件排版',
  'office-xlsx': 'Excel 表格建模',
  univer: 'Office 文档在线直编与预览',
  platform: '个人资料库检索',
  browser: '网页操作（受控浏览器）',
});

function resolveCapabilityDisplayTitle(rawId, catalogTitleMap, productName) {
  const key = String(rawId || '').trim();
  if (!key) return '';
  if (catalogTitleMap && catalogTitleMap.has(key)) {
    return catalogTitleMap.get(key);
  }
  if (key === 'skill-dsh-intranet-spec') {
    return `${productName}内网扩展与场景研发规范`;
  }
  if (Object.prototype.hasOwnProperty.call(BUILTIN_CAPABILITY_TITLES, key)) {
    return BUILTIN_CAPABILITY_TITLES[key];
  }
  return key;
}

export function CatalogItemDrawer({
  item,
  catalogItems = [],
  toggling = false,
  inspectActive = false,
  pluginPendingRestart = false,
  restartingInstance = false,
  onRestartInstance,
  onOpenApp,
  onClose,
  onToggle,
}) {
  const productName = resolveProductName();
  const catalogTitleMap = useMemo(() => {
    const map = new Map();
    for (const c of catalogItems || []) {
      const cid = String((c && (c.item || c.id || c.slug)) || '').trim();
      const ctitle = String((c && c.title) || '').trim();
      if (cid && ctitle) {
        map.set(cid, ctitle);
      }
    }
    return map;
  }, [catalogItems]);

  const [activeSkillFile, setActiveSkillFile] = useState('SKILL.md');
  const [mediaModal, setMediaModal] = useState(null);
  const [lightboxZoom, setLightboxZoom] = useState('fit');
  const [imgNaturalWidth, setImgNaturalWidth] = useState(0);
  const inlineVideoRef = useRef(null);
  const itemKey = item ? String(item.item || '') : '';
  useEffect(() => {
    setActiveSkillFile('SKILL.md');
    setMediaModal(null);
    setLightboxZoom('fit');
    setImgNaturalWidth(0);
  }, [itemKey]);

  const mediaModalKind = mediaModal ? mediaModal.kind : '';
  const mediaModalUrl = mediaModal ? mediaModal.url : '';
  useEffect(() => {
    setLightboxZoom('fit');
    setImgNaturalWidth(0);
  }, [mediaModalKind, mediaModalUrl]);

  const stepLightboxZoom = (delta) => {
    setLightboxZoom((cur) => {
      const base = cur === 'fit' || cur === 'actual' ? 100 : Number(cur) || 100;
      return Math.max(50, Math.min(300, base + delta));
    });
  };

  const screenshots = useMemo(
    () =>
      item && Array.isArray(item.screenshots)
        ? item.screenshots.map((u) => String(u || '').trim()).filter(isSafeMediaUrl)
        : [],
    [item],
  );

  const isImageLightbox = Boolean(mediaModal && mediaModal.kind === 'image');
  useEffect(() => {
    if (!isImageLightbox || typeof document === 'undefined') {
      return undefined;
    }
    const onKey = (e) => {
      if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'ArrowLeft' && screenshots.length > 1) {
        e.preventDefault();
        setLightboxZoom('fit');
        setMediaModal((prev) => {
          if (!prev || prev.kind !== 'image') return prev;
          const nextIdx = (prev.index - 1 + screenshots.length) % screenshots.length;
          return { kind: 'image', index: nextIdx, url: screenshots[nextIdx] };
        });
      } else if (e.key === 'ArrowRight' && screenshots.length > 1) {
        e.preventDefault();
        setLightboxZoom('fit');
        setMediaModal((prev) => {
          if (!prev || prev.kind !== 'image') return prev;
          const nextIdx = (prev.index + 1) % screenshots.length;
          return { kind: 'image', index: nextIdx, url: screenshots[nextIdx] };
        });
      } else if (e.key === '+' || e.key === '=') {
        e.preventDefault();
        stepLightboxZoom(25);
      } else if (e.key === '-' || e.key === '_') {
        e.preventDefault();
        stepLightboxZoom(-25);
      } else if (e.key === '0') {
        e.preventDefault();
        setLightboxZoom('fit');
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [isImageLightbox, screenshots]);

  const skillMeta = useMemo(() => {
    if (!item || item.category !== 'skill') return {};
    const sp = item.spec || {};
    return parseSkillFrontmatterBrief(sp.skill_md || '');
  }, [item]);

  if (!item) return null;
  const spec = item.spec || {};
  const p = spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;
  const skillExtraFiles = Array.isArray(spec.files)
    ? spec.files.filter((f) => f && typeof f.path === 'string' && f.path.trim())
    : [];
  const activeExtraFileObj =
    activeSkillFile !== 'SKILL.md'
      ? skillExtraFiles.find((f) => f.path === activeSkillFile) || null
      : null;
  const char =
    item.category === 'preset'
      ? resolveEmployeeChar({ ...p, presetId: p.presetId || item.item, title: item.title })
      : resolveCapabilityChar(item.title, '能');

  const skills = Array.isArray(p.skills) ? p.skills : [];
  const mcps = Array.isArray(p.mcps) ? p.mcps : [];
  const nativePresets = Array.isArray(spec.nativePresets) ? spec.nativePresets : [];
  const isApp = item.category === 'app';
  const isLockedCore = Boolean(item.systemAgent || item.core_protected);

  const rawDemoVideoUrl = String(item.demo_video_url || '').trim();
  const demoVideoUrl = isSafeMediaUrl(rawDemoVideoUrl) ? rawDemoVideoUrl : '';
  const rawManualUrl = String(item.manual_url || '').trim();
  const manualUrl = isSafeMediaUrl(rawManualUrl) ? rawManualUrl : '';
  const ownerDept = String(item.owner_dept || '').trim();
  const ownerContact = String(item.owner_contact || '').trim();
  const enabledCount = Number(item.enabled_count);
  const hasEnabledCount = Number.isFinite(enabledCount) && enabledCount >= 0;

  const triggerManualDownload = () => {
    if (!manualUrl) return;
    const a = document.createElement('a');
    a.href = manualUrl;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  return (
    <>
    <Drawer
      open={Boolean(item)}
      size="m"
      eyebrow={categoryLabel(item.category)}
      title={item.title}
      onClose={onClose}
      testId="catalog-item-drawer"
      footer={
        <>
          {isApp && item.enabled && onOpenApp ? (
            <Button
              variant="primary"
              icon="external"
              data-testid="drawer-open-app-btn"
              onClick={() => {
                onOpenApp(item);
                if (onClose) onClose();
              }}
            >
              打开工作台
            </Button>
          ) : null}
          {!inspectActive &&
          (item.category === 'plugin' ||
            (isApp && Boolean(spec.hasHostService || spec.requiresHostBoot))) &&
          pluginPendingRestart &&
          onRestartInstance ? (
            <Button
              variant="primary"
              icon="refresh"
              busy={restartingInstance}
              data-testid="drawer-plugin-restart-btn"
              onClick={onRestartInstance}
            >
              {restartingInstance ? '正在重启…' : '立即重启工作台生效'}
            </Button>
          ) : null}
          <Button variant="ghost" onClick={onClose}>
            关闭
          </Button>
        </>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            paddingBottom: 16,
            borderBottom: '1px solid var(--q-line)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
            <Avatar
              kind={item.category === 'preset' ? 'employee' : 'person'}
              char={char}
              seed={item.item}
            />
            <div style={{ minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <span style={{ fontWeight: 600, fontSize: 15, color: 'var(--q-text-1)' }}>
                  {item.title}
                </span>
                {item.category === 'mcp' ? <Tag>{resolveMcpFormTag(item)}</Tag> : null}
                {item.ptc_enabled || p.ptcEnabled ? <Tag>多工具并行加速</Tag> : null}
              </div>
              <div className="q-subtle">
                {isApp
                  ? '独立业务应用 · 可按需开启或隐藏'
                  : isLockedCore
                    ? '核心底座能力 · 常驻开启'
                    : item.source === 'builtin'
                      ? '平台预置'
                      : item.source === 'workshop'
                        ? '个人共享'
                        : '组织分发'}
                {!isLockedCore && item.default_enabled ? ' · 默认开启' : ''}
                {hasEnabledCount ? ` · ${enabledCount} 人已启用` : ''}
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
            <span className="q-subtle">{item.enabled ? '已开启' : '已关闭'}</span>
            <Switch
              checked={Boolean(item.enabled)}
              disabled={inspectActive || isLockedCore || toggling}
              label={
                isLockedCore
                  ? `${item.title} 为平台核心底座能力，始终开启`
                  : `启用 ${item.title}`
              }
              onChange={(next) => {
                if (inspectActive || isLockedCore || !onToggle) return;
                onToggle(item, next);
              }}
            />
          </div>
        </div>

        {demoVideoUrl ? (
          <div data-testid="catalog-drawer-video-section">
            <div
              style={{
                marginBottom: 8,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 8,
              }}
            >
              <div className="q-section-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <Icon name="video" size={15} />
                <span>实机操作演示视频</span>
              </div>
              <Button
                size="sm"
                variant="ghost"
                icon="eye"
                data-testid="catalog-video-expand-btn"
                onClick={() => {
                  if (inlineVideoRef.current && typeof inlineVideoRef.current.pause === 'function') {
                    inlineVideoRef.current.pause();
                  }
                  setMediaModal({ kind: 'video', url: demoVideoUrl });
                }}
              >
                放大播放
              </Button>
            </div>
            <video
              ref={inlineVideoRef}
              controls
              preload="metadata"
              src={demoVideoUrl}
              className="q-tb-demo-video"
              data-testid="catalog-demo-video"
            />
          </div>
        ) : null}

        {manualUrl ? (
          <div className="q-tb-manual-bar" data-testid="catalog-drawer-manual-bar">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Icon name="fileText" size={16} />
              <span style={{ fontWeight: 500, color: 'var(--q-text-1)', fontSize: 13.5 }}>
                配套使用操作手册
              </span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Button
                size="sm"
                variant="secondary"
                icon="eye"
                data-testid="catalog-manual-preview-btn"
                onClick={() => setMediaModal({ kind: 'manual', url: manualUrl })}
              >
                在线预览手册
              </Button>
              <Button
                size="sm"
                variant="ghost"
                icon="download"
                data-testid="catalog-manual-download-btn"
                onClick={triggerManualDownload}
              >
                下载手册
              </Button>
            </div>
          </div>
        ) : null}

        <div className="q-prose">
          <p>{item.description || p.welcomePrompt || '暂无详细说明。'}</p>
          {item.category === 'plugin' ? (
            <div style={{ marginTop: 12 }} className="q-subtle">
              <div>{`离线软件包标识：${item.item}`}</div>
              <div style={{ marginTop: 4 }}>
                切换工作台插件开关后，点击顶部「立即重启工作台生效」即可完成个人工作台底层加载或卸载；涉及办公预览、文档编辑与流程图生成的插件统一与个人「资料库」无缝衔接。
              </div>
            </div>
          ) : null}
          {item.category === 'skill' && (skillMeta.license || skillMeta.compatibility || skillMeta.allowedTools) ? (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 10 }}>
              {skillMeta.license ? <Tag>{`许可证：${skillMeta.license}`}</Tag> : null}
              {skillMeta.compatibility ? <Tag>{`环境要求：${skillMeta.compatibility}`}</Tag> : null}
              {skillMeta.allowedTools ? <Tag>{`建议工具：${skillMeta.allowedTools}`}</Tag> : null}
            </div>
          ) : null}
          {item.category === 'skill' &&
          ((typeof spec.skill_md === 'string' && spec.skill_md.trim()) || skillExtraFiles.length > 0) ? (
            <details className="q-skill-md-fold" data-testid="catalog-skill-md-fold" style={{ marginTop: 14 }}>
              <summary className="q-skill-md-fold__sum">
                {skillExtraFiles.length > 0
                  ? `查看技能包文件（SKILL.md + ${skillExtraFiles.length} 个随包文件）`
                  : '查看技能底层执行说明（SKILL.md）'}
              </summary>
              {skillExtraFiles.length > 0 ? (
                <div
                  style={{
                    display: 'flex',
                    gap: 6,
                    flexWrap: 'wrap',
                    marginTop: 10,
                  }}
                >
                  <Button
                    size="sm"
                    variant={activeSkillFile === 'SKILL.md' ? 'primary' : 'secondary'}
                    onClick={() => setActiveSkillFile('SKILL.md')}
                  >
                    SKILL.md
                  </Button>
                  {skillExtraFiles.map((f) => (
                    <Button
                      key={f.path}
                      size="sm"
                      variant={activeSkillFile === f.path ? 'primary' : 'secondary'}
                      onClick={() => setActiveSkillFile(f.path)}
                    >
                      {f.path}
                    </Button>
                  ))}
                </div>
              ) : null}
              {activeExtraFileObj ? (
                EDITABLE_TEXT_EXT_RE.test(activeExtraFileObj.path) ? (
                  <pre
                    style={{
                      margin: '8px 0 0',
                      padding: 12,
                      borderRadius: 'var(--q-r-md)',
                      background: 'var(--q-surface-1)',
                      border: '1px solid var(--q-line)',
                      fontSize: 12.5,
                      lineHeight: '20px',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                      fontFamily: 'var(--q-font-mono)',
                      maxHeight: 360,
                      overflowY: 'auto',
                    }}
                  >
                    {b64ToText(activeExtraFileObj.content_b64 || '') || '（空文件）'}
                  </pre>
                ) : (
                  <div
                    style={{
                      marginTop: 8,
                      padding: '10px 12px',
                      borderRadius: 'var(--q-r-md)',
                      background: 'var(--q-surface-1)',
                      border: '1px solid var(--q-line)',
                      fontSize: 12.5,
                      color: 'var(--q-text-2)',
                    }}
                  >
                    {`二进制静态资源：${activeExtraFileObj.path}（${formatBytes(b64ByteLength(activeExtraFileObj.content_b64 || ''))}）`}
                  </div>
                )
              ) : (
                <pre
                  style={{
                    margin: '8px 0 0',
                    padding: 12,
                    borderRadius: 'var(--q-r-md)',
                    background: 'var(--q-surface-1)',
                    border: '1px solid var(--q-line)',
                    fontSize: 13,
                    lineHeight: '22px',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word',
                    fontFamily: 'var(--q-font-sans)',
                    maxHeight: 380,
                    overflowY: 'auto',
                  }}
                >
                  {String(spec.skill_md || '').trim()}
                </pre>
              )}
            </details>
          ) : null}
        </div>

        {screenshots.length > 0 ? (
          <div data-testid="catalog-drawer-screenshots">
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              界面与成果截图画廊
            </div>
            <div className="q-tb-gallery">
              {screenshots.map((src, idx) => (
                <button
                  key={`${src}-${idx}`}
                  type="button"
                  className="q-tb-gallery__card"
                  data-testid={`catalog-screenshot-btn-${idx}`}
                  title="点击放大查看高清截图"
                  onClick={() => setMediaModal({ kind: 'image', index: idx, url: src })}
                >
                  <img src={src} alt={`${item.title} 截图 ${idx + 1}`} className="q-tb-gallery__img" loading="lazy" />
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {Array.isArray(p.starterPrompts) && p.starterPrompts.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              常见任务示例
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {p.starterPrompts.map((sp, idx) => (
                <div
                  key={idx}
                  style={{
                    padding: '8px 12px',
                    borderRadius: 'var(--q-r-sm)',
                    background: 'var(--q-surface-1)',
                    fontSize: 13,
                    color: 'var(--q-text-2)',
                  }}
                >
                  {sp}
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {isApp && nativePresets.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              随包数字员工
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {nativePresets.map((np, idx) => (
                <Tag key={np.id || np.title || idx} icon="spark">
                  {np.title || np.name || np.id}
                </Tag>
              ))}
            </div>
          </div>
        ) : null}

        {skills.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              已配技能
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {skills.map((s) => (
                <Tag key={s} icon="layers">
                  {resolveCapabilityDisplayTitle(s, catalogTitleMap, productName)}
                </Tag>
              ))}
            </div>
          </div>
        ) : null}

        {mcps.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              已配 MCP 连接器
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {mcps.map((m) => (
                <Tag key={m} icon="plug">
                  {resolveCapabilityDisplayTitle(m, catalogTitleMap, productName)}
                </Tag>
              ))}
            </div>
          </div>
        ) : null}

        <div
          style={{
            borderTop: '1px solid var(--q-line)',
            paddingTop: 12,
            display: 'flex',
            gap: '8px 18px',
            flexWrap: 'wrap',
          }}
          className="q-subtle"
        >
          <span>{`当前版本：v${item.version || '1.0.0'}`}</span>
          <span>
            {`开放范围：${
              item.systemAgent || item.visibility_mode === 'public' ? '全员可用' : '指定成员可用'
            }`}
          </span>
          {ownerDept ? <span>{`归口部门：${ownerDept}`}</span> : null}
          {ownerContact ? <span>{`责任联系人：${ownerContact}`}</span> : null}
        </div>
      </div>
    </Drawer>
    {mediaModal ? (
      <Modal
        open={Boolean(mediaModal)}
        size="xl"
        testId="catalog-media-modal"
        title={
          mediaModal.kind === 'manual'
            ? `${item.title} · 操作手册`
            : mediaModal.kind === 'video'
              ? `${item.title} · 实机演示视频`
              : `${item.title} · 界面截图 (${(mediaModal.index || 0) + 1} / ${screenshots.length})`
        }
        onClose={() => setMediaModal(null)}
        footer={
          mediaModal.kind === 'manual' ? (
            <>
              <Button size="sm" variant="secondary" icon="download" onClick={triggerManualDownload}>
                下载手册
              </Button>
              <Button size="sm" variant="primary" onClick={() => setMediaModal(null)}>
                关闭
              </Button>
            </>
          ) : mediaModal.kind === 'image' ? (
            <>
              <div className="q-media-zoom-bar">
                <Button
                  size="sm"
                  variant="ghost"
                  data-testid="catalog-lightbox-zoom-out-btn"
                  disabled={typeof lightboxZoom === 'number' && lightboxZoom <= 50}
                  onClick={() => stepLightboxZoom(-25)}
                >
                  缩小
                </Button>
                <span className="q-media-zoom-val" data-testid="catalog-lightbox-zoom-label">
                  {lightboxZoom === 'fit' ? '适应' : lightboxZoom === 'actual' ? '1:1' : `${lightboxZoom}%`}
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  data-testid="catalog-lightbox-zoom-in-btn"
                  disabled={typeof lightboxZoom === 'number' && lightboxZoom >= 300}
                  onClick={() => stepLightboxZoom(25)}
                >
                  放大
                </Button>
                <Button
                  size="sm"
                  variant={lightboxZoom === 'fit' ? 'secondary' : 'ghost'}
                  data-testid="catalog-lightbox-zoom-reset-btn"
                  onClick={() => setLightboxZoom('fit')}
                >
                  适应窗口
                </Button>
                <Button
                  size="sm"
                  variant={lightboxZoom === 'actual' ? 'secondary' : 'ghost'}
                  data-testid="catalog-lightbox-zoom-actual-btn"
                  onClick={() => setLightboxZoom('actual')}
                >
                  1:1 原图
                </Button>
              </div>
              {screenshots.length > 1 ? (
                <>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="chevronLeft"
                    data-testid="catalog-lightbox-prev-btn"
                    onClick={() => {
                      const nextIdx = ((mediaModal.index || 0) - 1 + screenshots.length) % screenshots.length;
                      setLightboxZoom('fit');
                      setMediaModal({ kind: 'image', index: nextIdx, url: screenshots[nextIdx] });
                    }}
                  >
                    上一张
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="chevronRight"
                    data-testid="catalog-lightbox-next-btn"
                    onClick={() => {
                      const nextIdx = ((mediaModal.index || 0) + 1) % screenshots.length;
                      setLightboxZoom('fit');
                      setMediaModal({ kind: 'image', index: nextIdx, url: screenshots[nextIdx] });
                    }}
                  >
                    下一张
                  </Button>
                </>
              ) : null}
              <Button size="sm" variant="primary" onClick={() => setMediaModal(null)}>
                关闭
              </Button>
            </>
          ) : (
            <Button size="sm" variant="primary" onClick={() => setMediaModal(null)}>
              关闭
            </Button>
          )
        }
      >
        {mediaModal.kind === 'manual' ? (
          isPdfManualUrl(mediaModal.url) ? (
            <iframe
              src={buildPdfPreviewUrl(mediaModal.url)}
              title={`${item.title} 操作手册预览`}
              className="q-media-pdf-frame"
              data-testid="catalog-manual-iframe"
            />
          ) : (
            <div
              data-testid="catalog-manual-nonpdf-notice"
              style={{
                padding: '32px 24px',
                textAlign: 'center',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                gap: 12,
                color: 'var(--q-text-2)',
              }}
            >
              <Icon name="fileText" size={32} />
              <div style={{ fontWeight: 600, fontSize: 14, color: 'var(--q-text-1)' }}>
                当前操作手册为非 PDF 文档格式，暂不支持页内直渲
              </div>
              <div className="q-subtle" style={{ fontSize: 12.5 }}>
                请点击下方「下载手册」保存至本地或资料库中打开查阅。
              </div>
            </div>
          )
        ) : null}
        {mediaModal.kind === 'video' ? (
          <video
            controls
            autoPlay
            src={mediaModal.url}
            className="q-media-video-modal"
            data-testid="catalog-video-modal-player"
          />
        ) : null}
        {mediaModal.kind === 'image' ? (
          <div
            className={`q-media-lightbox${lightboxZoom !== 'fit' ? ' q-media-lightbox--zoomed' : ''}`}
            data-testid="catalog-image-lightbox"
          >
            <img
              src={mediaModal.url}
              alt={`${item.title} 高清截图 ${(mediaModal.index || 0) + 1}`}
              className={`q-media-lightbox__img ${
                lightboxZoom === 'fit'
                  ? 'q-media-lightbox__img--fit'
                  : lightboxZoom === 'actual'
                    ? 'q-media-lightbox__img--actual'
                    : 'q-media-lightbox__img--scaled'
              }`}
              style={
                typeof lightboxZoom === 'number'
                  ? {
                      width:
                        imgNaturalWidth > 0
                          ? `${Math.round((imgNaturalWidth * lightboxZoom) / 100)}px`
                          : `${lightboxZoom}%`,
                    }
                  : undefined
              }
              title={lightboxZoom === 'fit' ? '点击放大至 150%' : '点击恢复适应窗口'}
              onLoad={(ev) => {
                const nw = Number(ev.currentTarget?.naturalWidth || 0);
                if (nw > 0) setImgNaturalWidth(nw);
              }}
              onClick={() => setLightboxZoom((cur) => (cur === 'fit' ? 150 : 'fit'))}
            />
          </div>
        ) : null}
      </Modal>
    ) : null}
    </>
  );
}
