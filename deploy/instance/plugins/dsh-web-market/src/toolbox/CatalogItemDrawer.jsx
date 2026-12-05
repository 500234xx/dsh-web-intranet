import React from 'react';
import { Avatar, Button, Drawer, Icon, Switch, Tag } from '@dsh-web/ui';
import { resolveCapabilityChar, resolveEmployeeChar } from '../defaults.js';

function categoryLabel(cat) {
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '技能';
  if (cat === 'mcp') return '扩展工具连接器';
  if (cat === 'plugin') return '工作台插件';
  return '能力';
}

function friendlyToolName(id) {
  if (id === 'platform') return '个人资料库检索';
  return String(id || '');
}

export function CatalogItemDrawer({
  item,
  toggling = false,
  pluginPendingRestart = false,
  restartingInstance = false,
  onRestartInstance,
  onClose,
  onToggle,
  onStartChat,
  onUseCapability,
  onClonePreset,
}) {
  if (!item) return null;
  const spec = item.spec || {};
  const p = spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;
  const char =
    item.category === 'preset'
      ? resolveEmployeeChar({ ...p, presetId: p.presetId || item.item, title: item.title })
      : resolveCapabilityChar(item.title, '能');

  const skills = Array.isArray(p.skills) ? p.skills : [];
  const mcps = Array.isArray(p.mcps) ? p.mcps : [];
  const presetId = p.presetId || item.item;

  const demoVideoUrl = String(item.demo_video_url || '').trim();
  const manualUrl = String(item.manual_url || '').trim();
  const screenshots = Array.isArray(item.screenshots)
    ? item.screenshots.map((u) => String(u || '').trim()).filter(Boolean)
    : [];
  const ownerDept = String(item.owner_dept || '').trim();
  const ownerContact = String(item.owner_contact || '').trim();
  const enabledCount = Number(item.enabled_count);
  const hasEnabledCount = Number.isFinite(enabledCount) && enabledCount >= 0;

  return (
    <Drawer
      open={Boolean(item)}
      size="m"
      eyebrow={categoryLabel(item.category)}
      title={item.title}
      onClose={onClose}
      testId="catalog-item-drawer"
      footer={
        <>
          {item.category === 'plugin' && pluginPendingRestart && onRestartInstance ? (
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
          {item.category === 'preset' && item.enabled && onStartChat ? (
            <Button
              variant="primary"
              icon="message"
              onClick={() => {
                onClose();
                onStartChat(presetId);
              }}
            >
              发起对话
            </Button>
          ) : null}
          {item.category === 'preset' && onClonePreset ? (
            <Button
              variant="secondary"
              icon="plus"
              data-testid="catalog-clone-preset-btn"
              onClick={() => {
                onClose();
                onClonePreset(item);
              }}
            >
              复制为我的数字员工
            </Button>
          ) : null}
          {(item.category === 'skill' || item.category === 'mcp') && onUseCapability ? (
            <Button
              variant="primary"
              icon="message"
              data-testid="catalog-use-in-chat-btn"
              onClick={() => {
                onClose();
                onUseCapability(item);
              }}
            >
              {item.enabled ? '去对话使用' : '开启并去对话使用'}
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
                {item.featured ? <Tag tone="brand">重点推荐</Tag> : null}
                {item.ptc_enabled || p.ptcEnabled ? <Tag>并发加速</Tag> : null}
              </div>
              <div className="q-subtle">
                {item.source === 'builtin'
                  ? '平台预置'
                  : item.source === 'workshop'
                    ? '工坊共享'
                    : '组织分发'}
                {item.default_enabled ? ' · 默认开启' : ''}
                {hasEnabledCount ? ` · ${enabledCount} 人已启用` : ''}
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
            <span className="q-subtle">{item.enabled ? '已开启' : '已关闭'}</span>
            <Switch
              checked={Boolean(item.enabled)}
              disabled={toggling}
              label={`启用 ${item.title}`}
              onChange={(next) => onToggle(item, next)}
            />
          </div>
        </div>

        {demoVideoUrl ? (
          <div data-testid="catalog-drawer-video-section">
            <div className="q-section-title" style={{ marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
              <Icon name="video" size={15} />
              <span>实机操作演示视频</span>
            </div>
            <video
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
                icon="external"
                data-testid="catalog-manual-preview-btn"
                onClick={() => window.open(manualUrl, '_blank', 'noopener')}
              >
                在线预览手册
              </Button>
              <Button
                size="sm"
                variant="ghost"
                icon="download"
                data-testid="catalog-manual-download-btn"
                onClick={() => {
                  const a = document.createElement('a');
                  a.href = manualUrl;
                  a.download = '';
                  document.body.appendChild(a);
                  a.click();
                  a.remove();
                }}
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
          {item.category === 'skill' && typeof spec.skill_md === 'string' && spec.skill_md.trim() ? (
            <div style={{ marginTop: 14 }}>
              <div className="q-section-title" style={{ marginBottom: 8 }}>
                技能要点摘录
              </div>
              <pre
                style={{
                  margin: 0,
                  padding: 12,
                  borderRadius: 'var(--q-r-md)',
                  background: 'var(--q-surface-1)',
                  border: '1px solid var(--q-line)',
                  fontSize: 13,
                  lineHeight: '22px',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                  fontFamily: 'var(--q-font-sans)',
                }}
              >
                {spec.skill_md.replace(/^---[\s\S]*?---\s*/, '').trim()}
              </pre>
            </div>
          ) : null}
        </div>

        {screenshots.length > 0 ? (
          <div data-testid="catalog-drawer-screenshots">
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              界面与成果截图画廊
            </div>
            <div className="q-tb-gallery">
              {screenshots.map((src, idx) => (
                <a
                  key={`${src}-${idx}`}
                  href={src}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="q-tb-gallery__card"
                  title="点击在新标签页查看高清原图"
                >
                  <img src={src} alt={`${item.title} 截图 ${idx + 1}`} className="q-tb-gallery__img" loading="lazy" />
                </a>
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

        {skills.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              已配办公技能
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {skills.map((s) => (
                <Tag key={s} icon="layers">
                  {s}
                </Tag>
              ))}
            </div>
          </div>
        ) : null}

        {mcps.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              已配扩展工具连接器
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {mcps.map((m) => (
                <Tag key={m} icon="plug">
                  {friendlyToolName(m)}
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
              item.visibility_mode === 'public'
                ? '全员可用'
                : item.visibility_mode === 'orgs'
                  ? '本部门可用'
                  : '指定成员可用'
            }`}
          </span>
          {ownerDept ? <span>{`归口部门：${ownerDept}`}</span> : null}
          {ownerContact ? <span>{`责任联系人：${ownerContact}`}</span> : null}
        </div>
      </div>
    </Drawer>
  );
}
