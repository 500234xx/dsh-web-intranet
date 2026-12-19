import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  EmptyState,
  Icon,
  IconButton,
  InlineNotice,
  SearchInput,
  Skeleton,
  Tag,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { instanceApiUrl } from '@dsh-web/ui';
import { useIdentity } from './identity.js';

const DEFAULT_CATEGORIES = [
  { key: 'user', label: '个人画像', desc: '关于我的身份、岗位与长期背景', hasProject: false, hasGoal: false },
  { key: 'soul', label: '沟通风格', desc: '期望的回复语气、结构与互动习惯', hasProject: false, hasGoal: false },
  { key: 'rules', label: '规则偏好', desc: '格式规范、写作标准与必须遵循的准则', hasProject: true, hasGoal: false },
  { key: 'fact', label: '常用事实', desc: '长期有效的业务事实、指标口径与环境知识', hasProject: true, hasGoal: false },
  { key: 'project', label: '专项背景', desc: '特定专项或数字员工场景下的上下文', hasProject: true, projectRequired: true, hasGoal: false },
  { key: 'lesson', label: '经验教训', desc: '避坑记录、排查心得与最佳实践', hasProject: true, hasGoal: false },
  { key: 'topic', label: '持续话题', desc: '正在跟进的周期事项与长期目标', hasProject: true, hasGoal: true },
];

const IMPORTANCE_OPTIONS = [
  { value: 1, label: '一般' },
  { value: 2, label: '常用' },
  { value: 3, label: '核心' },
];

function formatMemTime(ts) {
  const n = Number(ts || 0);
  if (!Number.isFinite(n) || n <= 0) return '—';
  const d = new Date(n);
  if (Number.isNaN(d.getTime())) return '—';
  const pad = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function KeywordChipEditor({ value, onChange, disabled }) {
  const [draft, setDraft] = useState('');
  const composingRef = useRef(false);
  const chips = Array.isArray(value) ? value : [];

  const commitDraft = () => {
    const clean = String(draft || '').trim();
    if (!clean) return;
    if (!chips.includes(clean) && chips.length < 16) {
      onChange([...chips, clean]);
    }
    setDraft('');
  };

  return (
    <div className="q-mem-chips-editor">
      {chips.map((kw) => (
        <span key={kw} className="q-mem-chip-edit">
          <span>{kw}</span>
          {!disabled ? (
            <button
              type="button"
              className="q-mem-chip-edit__rm"
              aria-label={`移除关键词 ${kw}`}
              onClick={() => onChange(chips.filter((c) => c !== kw))}
            >
              ×
            </button>
          ) : null}
        </span>
      ))}
      {!disabled ? (
        <input
          type="text"
          className="q-mem-chip-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onCompositionStart={() => {
            composingRef.current = true;
          }}
          onCompositionEnd={() => {
            composingRef.current = false;
          }}
          onKeyDown={(e) => {
            if (composingRef.current || e.isComposing || e.keyCode === 229) return;
            if (e.key === 'Enter') {
              e.preventDefault();
              commitDraft();
            } else if (e.key === 'Backspace' && !draft && chips.length > 0) {
              onChange(chips.slice(0, -1));
            }
          }}
          onBlur={commitDraft}
          placeholder="输入关键词按回车添加"
        />
      ) : null}
    </div>
  );
}

function MemoryEditorForm({
  mode,
  initial,
  categories,
  scopeOptions,
  saving,
  onSave,
  onCancel,
}) {
  const [category, setCategory] = useState(initial?.category || 'rules');
  const [title, setTitle] = useState(initial?.title || '');
  const [content, setContent] = useState(initial?.content || '');
  const [project, setProject] = useState(initial?.project || '');
  const [goal, setGoal] = useState(initial?.goal || '');
  const [importance, setImportance] = useState(Number(initial?.importance || 2));
  const [keywords, setKeywords] = useState(Array.isArray(initial?.keywords) ? initial.keywords : []);

  const catMeta = useMemo(
    () => categories.find((c) => c.key === category) || DEFAULT_CATEGORIES[2],
    [categories, category],
  );

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!String(content || '').trim()) return;
    onSave({
      id: initial?.id,
      category: initial?.category || category,
      next_category: category,
      title: String(title || '').trim(),
      content: String(content || '').trim(),
      project: catMeta.hasProject ? String(project || '').trim() : '',
      goal: catMeta.hasGoal ? String(goal || '').trim() : '',
      importance,
      keywords,
    });
  };

  return (
    <form className="q-mem-form" onSubmit={handleSubmit} data-testid={`memory-form-${mode}`}>
      <div className="q-mem-form__head">
        <span className="q-mem-form__title">{mode === 'create' ? '新增个人记忆' : '编辑记忆'}</span>
        <span className="q-mem-form__hint">{catMeta.desc}</span>
      </div>

      <div className="q-mem-form__grid">
        <label className="q-mem-field">
          <span className="q-mem-field__label">记忆分类</span>
          <select
            className="q-mem-select"
            data-testid="memory-form-category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            disabled={saving}
          >
            {categories.map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </select>
        </label>

        {catMeta.hasProject ? (
          <label className="q-mem-field">
            <span className="q-mem-field__label">适用范围</span>
            <select
              className="q-mem-select"
              data-testid="memory-form-project"
              value={project}
              onChange={(e) => setProject(e.target.value)}
              disabled={saving}
            >
              <option value="">全局（全部数字员工共享）</option>
              {scopeOptions.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <div className="q-mem-field">
            <span className="q-mem-field__label">适用范围</span>
            <div className="q-mem-static-val">全局（全账号通用）</div>
          </div>
        )}

        <label className="q-mem-field">
          <span className="q-mem-field__label">重要程度</span>
          <select
            className="q-mem-select"
            data-testid="memory-form-importance"
            value={importance}
            onChange={(e) => setImportance(Number(e.target.value))}
            disabled={saving}
          >
            {IMPORTANCE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <label className="q-mem-field">
        <span className="q-mem-field__label">标题（选填）</span>
        <input
          type="text"
          className="q-mem-input"
          data-testid="memory-form-title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="如：公文排版口径 / 汇报写作风格"
          disabled={saving}
        />
      </label>

      <label className="q-mem-field">
        <span className="q-mem-field__label">记忆正文</span>
        <textarea
          className="q-mem-textarea"
          data-testid="memory-form-content"
          rows={4}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="写下希望跨对话长期记住的偏好、背景、事实或规范…"
          required
          disabled={saving}
        />
      </label>

      {catMeta.hasGoal ? (
        <label className="q-mem-field">
          <span className="q-mem-field__label">阶段目标（选填）</span>
          <input
            type="text"
            className="q-mem-input"
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="该持续话题期望达成的目标"
            disabled={saving}
          />
        </label>
      ) : null}

      <div className="q-mem-field">
        <span className="q-mem-field__label">关键词标签（选填）</span>
        <KeywordChipEditor value={keywords} onChange={setKeywords} disabled={saving} />
      </div>

      <div className="q-mem-form__actions">
        <Button type="button" variant="secondary" size="sm" onClick={onCancel} disabled={saving}>
          取消
        </Button>
        <Button
          type="submit"
          variant="primary"
          size="sm"
          busy={saving}
          disabled={saving || !String(content || '').trim()}
          data-testid="memory-form-save"
        >
          {saving ? '保存中…' : '保存记忆'}
        </Button>
      </div>
    </form>
  );
}

export function MemorySection() {
  const { inspectCtx } = useIdentity();
  const inspectActive = Boolean(inspectCtx?.active);
  const confirm = useConfirm();
  const toast = useToast();

  const [subTab, setSubTab] = useState('all'); // 'all' | 'timeline'
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [items, setItems] = useState([]);
  const [counts, setCounts] = useState({});
  const [total, setTotal] = useState(0);
  const [categories, setCategories] = useState(DEFAULT_CATEGORIES);
  const [dbProjects, setDbProjects] = useState([]);
  const [employeeNames, setEmployeeNames] = useState([]);

  const [categoryFilter, setCategoryFilter] = useState('all');
  const [projectFilter, setProjectFilter] = useState('all');
  const [query, setQuery] = useState('');

  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineError, setTimelineError] = useState('');
  const [timelineEvents, setTimelineEvents] = useState([]);

  const [creating, setCreating] = useState(false);
  const [editingKey, setEditingKey] = useState('');
  const [saving, setSaving] = useState(false);
  const [deletingKey, setDeletingKey] = useState('');

  const loadMemories = useCallback(async () => {
    setError('');
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-web-nav/memory'), {
        credentials: 'same-origin',
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.ok) {
        throw new Error((data && data.error) || `加载失败 (${resp.status})`);
      }
      setItems(Array.isArray(data.items) ? data.items : []);
      setCounts(data.counts && typeof data.counts === 'object' ? data.counts : {});
      setTotal(Number(data.total || 0));
      if (Array.isArray(data.categories) && data.categories.length) {
        setCategories(data.categories);
      }
      setDbProjects(Array.isArray(data.projects) ? data.projects : []);
    } catch (err) {
      setError(String(err?.message || '无法加载个人记忆'));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadTimeline = useCallback(async () => {
    setTimelineLoading(true);
    setTimelineError('');
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-web-nav/memory/timeline?limit=120'), {
        credentials: 'same-origin',
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.ok) {
        throw new Error((data && data.error) || `加载记忆时间线失败 (${resp.status})`);
      }
      setTimelineEvents(Array.isArray(data.events) ? data.events : []);
    } catch (err) {
      setTimelineError(String(err?.message || '无法加载记忆时间线'));
    } finally {
      setTimelineLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMemories();
    fetch(instanceApiUrl('api/dsh-web-market/runtime-state'), { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        const list = Array.isArray(d?.presets) ? d.presets : [];
        const names = list
          .map((p) => String(p?.title || '').trim())
          .filter(Boolean);
        setEmployeeNames(Array.from(new Set(names)));
      })
      .catch(() => {});
  }, [loadMemories]);

  useEffect(() => {
    if (subTab === 'timeline') {
      void loadTimeline();
    }
  }, [subTab, loadTimeline]);

  const scopeOptions = useMemo(() => {
    const merged = new Set([...employeeNames, ...dbProjects]);
    merged.delete('全局');
    return Array.from(merged);
  }, [employeeNames, dbProjects]);

  const filteredItems = useMemo(() => {
    const qLower = String(query || '').trim().toLowerCase();
    return items.filter((item) => {
      if (categoryFilter !== 'all' && item.category !== categoryFilter) return false;
      if (projectFilter === 'global' && item.project) return false;
      if (projectFilter !== 'all' && projectFilter !== 'global' && item.project !== projectFilter) {
        return false;
      }
      if (qLower) {
        const hay = `${item.title} ${item.content} ${item.project} ${item.goal} ${(item.keywords || []).join(' ')}`.toLowerCase();
        if (!hay.includes(qLower)) return false;
      }
      return true;
    });
  }, [items, categoryFilter, projectFilter, query]);

  const handleCreate = async (payload) => {
    if (inspectActive) return;
    setSaving(true);
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-web-nav/memory'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          category: payload.next_category || payload.category,
          title: payload.title,
          content: payload.content,
          project: payload.project,
          goal: payload.goal,
          importance: payload.importance,
          keywords: payload.keywords,
        }),
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.ok) {
        throw new Error((data && data.error) || `保存失败 (${resp.status})`);
      }
      setCreating(false);
      await loadMemories();
      if (subTab === 'timeline') void loadTimeline();
      if (toast) toast('已新增个人记忆', 'success');
    } catch (err) {
      if (toast) toast(String(err?.message || '新增记忆失败'), 'danger');
    } finally {
      setSaving(false);
    }
  };

  const handleUpdate = async (payload) => {
    if (inspectActive) return;
    setSaving(true);
    try {
      const resp = await fetch(instanceApiUrl('api/dsh-web-nav/memory'), {
        method: 'PATCH',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.ok) {
        throw new Error((data && data.error) || `更新失败 (${resp.status})`);
      }
      setEditingKey('');
      await loadMemories();
      if (subTab === 'timeline') void loadTimeline();
      if (toast) toast('记忆已更新', 'success');
    } catch (err) {
      if (toast) toast(String(err?.message || '更新记忆失败'), 'danger');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (item) => {
    const key = `${item.category}:${item.id}`;
    if (inspectActive || deletingKey) return;
    const ok = confirm
      ? await confirm({
          title: '删除这条长期记忆？',
          body: '删除后，后续对话将不再引用该记忆条目，此操作不可恢复。',
          confirmText: '确认删除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认删除这条长期记忆？');
    if (!ok) return;

    setDeletingKey(key);
    try {
      const qs = new URLSearchParams({ category: item.category, id: item.id }).toString();
      const resp = await fetch(instanceApiUrl(`api/dsh-web-nav/memory?${qs}`), {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      const data = await resp.json().catch(() => null);
      if (!resp.ok || !data || !data.ok) {
        throw new Error((data && data.error) || `删除失败 (${resp.status})`);
      }
      await loadMemories();
      if (subTab === 'timeline') void loadTimeline();
      if (toast) toast('已删除记忆', 'success');
    } catch (err) {
      if (toast) toast(String(err?.message || '删除记忆失败'), 'danger');
    } finally {
      setDeletingKey('');
    }
  };

  return (
    <div className="q-mem-root" data-testid="settings-memory-section">
      <div className="q-mem-subtitle">
        查看和编辑账号级跨会话长期记忆，对话结束后由后台自动静默蒸馏沉淀，不打断当前对话。
      </div>

      {inspectActive ? (
        <InlineNotice tone="warn">
          当前为管理员只读巡检模式，仅可查看成员个人记忆，不可新增、编辑或删除。
        </InlineNotice>
      ) : null}

      <div className="q-mem-tabs-bar">
        <div className="q-mem-tabs" role="tablist" aria-label="个人记忆视图">
          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'all'}
            data-testid="memory-tab-all"
            className={`q-mem-tab${subTab === 'all' ? ' active' : ''}`}
            onClick={() => setSubTab('all')}
          >
            <span>全部记忆</span>
            {total > 0 ? <span className="q-mem-tab__count">{total}</span> : null}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'timeline'}
            data-testid="memory-tab-timeline"
            className={`q-mem-tab${subTab === 'timeline' ? ' active' : ''}`}
            onClick={() => setSubTab('timeline')}
          >
            <span>记忆时间线</span>
          </button>
        </div>

        <div className="q-mem-tabs-actions">
          <IconButton
            icon="refresh"
            label="刷新记忆"
            size="sm"
            onClick={() => {
              void loadMemories();
              if (subTab === 'timeline') void loadTimeline();
            }}
          />
          {!inspectActive ? (
            <Button
              variant="primary"
              size="sm"
              icon="plus"
              data-testid="memory-add-btn"
              onClick={() => {
                setSubTab('all');
                setEditingKey('');
                setCreating(true);
              }}
            >
              新增记忆
            </Button>
          ) : null}
        </div>
      </div>

      {error ? <InlineNotice tone="danger">{error}</InlineNotice> : null}

      {subTab === 'all' ? (
        <div className="q-mem-panel" data-testid="memory-all-panel">
          {creating && !inspectActive ? (
            <MemoryEditorForm
              mode="create"
              initial={{ category: categoryFilter !== 'all' ? categoryFilter : 'rules', project: projectFilter !== 'all' && projectFilter !== 'global' ? projectFilter : '' }}
              categories={categories}
              scopeOptions={scopeOptions}
              saving={saving}
              onSave={handleCreate}
              onCancel={() => setCreating(false)}
            />
          ) : null}

          <div className="q-mem-toolbar">
            <div className="q-mem-search-wrap">
              <SearchInput
                value={query}
                onChange={setQuery}
                placeholder="搜索记忆标题、正文或关键词…"
                testId="memory-search-input"
              />
            </div>
            <select
              className="q-mem-filter-select"
              data-testid="memory-project-filter"
              aria-label="按适用范围筛选"
              value={projectFilter}
              onChange={(e) => setProjectFilter(e.target.value)}
            >
              <option value="all">全部范围</option>
              <option value="global">全局通用</option>
              {scopeOptions.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </div>

          <div className="q-mem-cat-pills" role="group" aria-label="记忆分类筛选">
            <button
              type="button"
              data-testid="memory-cat-all"
              className={`q-mem-cat-pill${categoryFilter === 'all' ? ' active' : ''}`}
              onClick={() => setCategoryFilter('all')}
            >
              全部 ({total})
            </button>
            {categories.map((cat) => {
              const cnt = Number(counts[cat.key] || 0);
              return (
                <button
                  key={cat.key}
                  type="button"
                  data-testid={`memory-cat-${cat.key}`}
                  className={`q-mem-cat-pill${categoryFilter === cat.key ? ' active' : ''}`}
                  onClick={() => setCategoryFilter(cat.key)}
                >
                  {cat.label}
                  {cnt > 0 ? ` (${cnt})` : ''}
                </button>
              );
            })}
          </div>

          {loading ? (
            <div className="q-mem-skeletons">
              <Skeleton height={86} />
              <Skeleton height={86} />
            </div>
          ) : filteredItems.length === 0 ? (
            <EmptyState
              icon="spark"
              title={total === 0 ? '暂无个人长期记忆' : '当前筛选条件下无匹配记忆'}
              description={
                total === 0
                  ? '正常对话结束后系统会在后台自动蒸馏沉淀您的偏好与常用事实，也可以手动添加固定口径或规范。'
                  : '尝试切换分类、适用范围或清空搜索关键词。'
              }
              action={
                total === 0 && !inspectActive ? (
                  <Button
                    variant="primary"
                    size="sm"
                    icon="plus"
                    onClick={() => setCreating(true)}
                  >
                    新增第一条记忆
                  </Button>
                ) : total > 0 ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      setCategoryFilter('all');
                      setProjectFilter('all');
                      setQuery('');
                    }}
                  >
                    重置筛选
                  </Button>
                ) : null
              }
            />
          ) : (
            <div className="q-mem-list" data-testid="memory-cards-list">
              {filteredItems.map((item) => {
                const rowKey = `${item.category}:${item.id}`;
                const isEditing = editingKey === rowKey;
                if (isEditing && !inspectActive) {
                  return (
                    <MemoryEditorForm
                      key={rowKey}
                      mode="edit"
                      initial={item}
                      categories={categories}
                      scopeOptions={scopeOptions}
                      saving={saving}
                      onSave={handleUpdate}
                      onCancel={() => setEditingKey('')}
                    />
                  );
                }
                return (
                  <article
                    key={rowKey}
                    className="q-mem-card"
                    data-testid={`memory-card-${item.id}`}
                  >
                    <header className="q-mem-card__head">
                      <div className="q-mem-card__tags">
                        <Tag tone="brand">{item.category_label}</Tag>
                        <Tag tone="neutral">{item.project || '全局'}</Tag>
                        {item.importance >= 3 ? <Tag tone="warn">核心</Tag> : null}
                      </div>
                      <div className="q-mem-card__meta-right">
                        <span className="q-mem-card__time">更新于 {formatMemTime(item.updated_at)}</span>
                        {!inspectActive ? (
                          <div className="q-mem-card__ops">
                            <Button
                              variant="secondary"
                              size="sm"
                              icon="pencil"
                              data-testid={`memory-edit-${item.id}`}
                              onClick={() => {
                                setCreating(false);
                                setEditingKey(rowKey);
                              }}
                            >
                              编辑
                            </Button>
                            <IconButton
                              icon="trash"
                              label="删除记忆"
                              size="sm"
                              disabled={Boolean(deletingKey)}
                              data-testid={`memory-delete-${item.id}`}
                              onClick={() => handleDelete(item)}
                            />
                          </div>
                        ) : null}
                      </div>
                    </header>

                    <div className="q-mem-card__body">
                      {item.title ? <div className="q-mem-card__title">{item.title}</div> : null}
                      <div className="q-mem-card__content">{item.content}</div>
                      {item.goal ? (
                        <div className="q-mem-card__goal">
                          <Icon name="compass" size={13} />
                          <span>目标：{item.goal}</span>
                        </div>
                      ) : null}
                      {Array.isArray(item.keywords) && item.keywords.length > 0 ? (
                        <div className="q-mem-card__kws">
                          {item.keywords.slice(0, 8).map((kw) => (
                            <span key={kw} className="q-mem-kw">
                              {kw}
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      ) : (
        <div className="q-mem-timeline-panel" data-testid="memory-timeline-panel">
          {timelineLoading ? (
            <div className="q-mem-skeletons">
              <Skeleton height={68} />
              <Skeleton height={68} />
            </div>
          ) : timelineError ? (
            <InlineNotice
              tone="danger"
              action={
                <Button size="sm" variant="secondary" onClick={() => void loadTimeline()}>
                  重试
                </Button>
              }
            >
              {timelineError}
            </InlineNotice>
          ) : timelineEvents.length === 0 ? (
            <EmptyState
              icon="history"
              title="暂无记忆变更记录"
              description="记忆在对话沉淀、后台整理或手动编辑后，都会按时间顺序记录在这里。"
            />
          ) : (
            <div className="q-mem-timeline" data-testid="memory-timeline-list">
              {timelineEvents.map((ev) => (
                <div key={ev.id} className="q-mem-tl-item" data-kind={ev.kind}>
                  <div className="q-mem-tl-dot" aria-hidden="true" />
                  <div className="q-mem-tl-card">
                    <div className="q-mem-tl-head">
                      <div className="q-mem-card__tags">
                        <Tag tone={ev.kind === 'dream' ? 'neutral' : 'brand'}>
                          {ev.kind === 'dream'
                            ? '后台蒸馏'
                            : ev.kind === 'create'
                              ? '新增记忆'
                              : '更新记忆'}
                        </Tag>
                        {ev.category !== 'dream' ? <Tag tone="neutral">{ev.category_label}</Tag> : null}
                        {ev.project ? <Tag tone="neutral">{ev.project}</Tag> : null}
                      </div>
                      <span className="q-mem-card__time">{formatMemTime(ev.at)}</span>
                    </div>
                    <div className="q-mem-tl-summary">{ev.summary}</div>
                    <div className="q-mem-tl-foot">{ev.source_label}</div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
