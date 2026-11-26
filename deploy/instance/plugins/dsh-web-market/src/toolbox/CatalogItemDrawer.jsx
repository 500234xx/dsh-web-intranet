import React from 'react';
import { Avatar, Button, Drawer, Switch, Tag } from '@dsh-web/ui';
import { resolveEmployeeChar } from '../defaults.js';

function categoryLabel(cat) {
  if (cat === 'preset') return '数字员工';
  if (cat === 'skill') return '技能';
  if (cat === 'mcp') return '连接器';
  return '能力';
}

export function CatalogItemDrawer({ item, onClose, onToggle, onStartChat }) {
  if (!item) return null;
  const spec = item.spec || {};
  const p = spec.preset && typeof spec.preset === 'object' ? { ...spec, ...spec.preset } : spec;
  const char =
    item.category === 'preset'
      ? resolveEmployeeChar({ ...p, presetId: p.presetId || item.item, title: item.title })
      : String(item.title || '能').slice(0, 1);

  const skills = Array.isArray(p.skills) ? p.skills : [];
  const mcps = Array.isArray(p.mcps) ? p.mcps : [];
  const presetId = p.presetId || item.item;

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
          <Button variant="secondary" onClick={onClose}>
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
              <div style={{ fontWeight: 600, fontSize: 15, color: 'var(--q-text-1)' }}>{item.title}</div>
              <div className="q-subtle">
                {item.source === 'builtin'
                  ? '平台预置'
                  : item.source === 'workshop'
                    ? '工坊共享'
                    : '组织分发'}
                {item.default_enabled ? ' · 默认开启' : ''}
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
            <span className="q-subtle">{item.enabled ? '已开启' : '已关闭'}</span>
            <Switch
              checked={Boolean(item.enabled)}
              label={`启用 ${item.title}`}
              onChange={(next) => onToggle(item, next)}
            />
          </div>
        </div>

        <div className="q-prose">
          <p>{item.description || p.welcomePrompt || '暂无详细说明。'}</p>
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

        {skills.length > 0 ? (
          <div>
            <div className="q-section-title" style={{ marginBottom: 8 }}>
              已含技能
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
              已含连接器
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {mcps.map((m) => (
                <Tag key={m} icon="plug">
                  {m === 'platform' ? '资料库检索与母版' : m}
                </Tag>
              ))}
            </div>
          </div>
        ) : null}

        <details style={{ borderTop: '1px solid var(--q-line)', paddingTop: 12 }}>
          <summary
            style={{
              cursor: 'pointer',
              fontSize: 13,
              fontWeight: 500,
              color: 'var(--q-text-2)',
              userSelect: 'none',
            }}
          >
            高级信息
          </summary>
          <div style={{ marginTop: 10, display: 'grid', gap: 6 }} className="q-subtle">
            <div>{`内部标识：${item.item}`}</div>
            <div>{`当前版本：v${item.version || '1.0.0'}`}</div>
            <div>
              {`可见范围：${
                item.visibility_mode === 'public'
                  ? '全员可用'
                  : item.visibility_mode === 'orgs'
                    ? '指定组织可用'
                    : '指定人员可用'
              }`}
            </div>
          </div>
        </details>
      </div>
    </Drawer>
  );
}
