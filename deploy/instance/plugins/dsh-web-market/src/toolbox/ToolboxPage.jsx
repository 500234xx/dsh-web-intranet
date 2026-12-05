import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Avatar,
  Button,
  DropdownMenu,
  EmptyState,
  Icon,
  InlineNotice,
  Modal,
  QinghengRoot,
  SearchInput,
  Segmented,
  StatusDot,
  Tabs,
  Tag,
  expectedUrlUser,
  fmtTime,
  getInspectContext,
  mutateSwrCache,
  peekSwrCache,
  platformFetch,
  swrFetch,
  useConfirm,
  useToast,
  warmSession,
} from '@dsh-web/ui';
import { PBASE, resolveCapabilityChar, resolveEmployeeChar, withSystemAssistant } from '../defaults.js';
import { armCapabilityInSession } from '../composer/citationBus.js';
import { runtimeBus } from '../runtimeBus.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';
import { WorkshopEditorPage } from '../workshop/WorkshopEditorPage.jsx';
import { CatalogGrid } from './CatalogGrid.jsx';
import { CatalogItemDrawer } from './CatalogItemDrawer.jsx';
import { IntranetMirrorsPanel } from './IntranetMirrorsPanel.jsx';

const DRAFT_KEY_PREFIX = 'dsh.ws.draft.';
const STARTER_KIT_HREF = `${PBASE}/api/public/extension-starter-kit.zip`;

const WORKSHOP_CAT_LABELS = {
  preset: '数字员工',
  skill: '办公技能',
  mcp: '扩展工具连接器',
};

const PREFLIGHT_CHECKS_SPEC = [
  '1. 包结构与清单合法性',
  '2. 离线依赖闭包完备性',
  '3. 零公网请求与外链扫描',
  '4. 槽位/路由/工具防撞车校验',
  '5. 青衡 UI 设计规范扫描',
  '6. 客户端/宿主模块沙箱预加载',
  '7. 全栈服务健康契约核验',
];

function scanWorkshopLocalDrafts() {
  if (typeof window === 'undefined' || !window.localStorage) return [];
  const list = [];
  try {
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i);
      if (!key || !key.startsWith(DRAFT_KEY_PREFIX)) continue;
      const rest = key.slice(DRAFT_KEY_PREFIX.length);
      const dotIdx = rest.indexOf('.');
      if (dotIdx <= 0) continue;
      const category = rest.slice(0, dotIdx);
      const targetId = rest.slice(dotIdx + 1);
      if (!WORKSHOP_CAT_LABELS[category] || !targetId) continue;
      const raw = window.localStorage.getItem(key);
      if (!raw) continue;
      let parsed = null;
      try {
        parsed = JSON.parse(raw);
      } catch {
        parsed = null;
      }
      if (!parsed || typeof parsed !== 'object') continue;
      list.push({
        key,
        category,
        targetId,
        title: String(parsed.title || '').trim(),
        desc: String(parsed.desc || '').trim(),
        updatedAt: parsed.updatedAt ? String(parsed.updatedAt) : '',
      });
    }
  } catch {
    return [];
  }
  return list.sort((a, b) => {
    const ta = a.updatedAt ? Date.parse(a.updatedAt) || 0 : 0;
    const tb = b.updatedAt ? Date.parse(b.updatedAt) || 0 : 0;
    return tb - ta || a.key.localeCompare(b.key);
  });
}

function ToolboxPageInner({ layout, uiWorkspace, sessions, remote }) {
  const confirm = useConfirm();
  const toast = useToast();

  const [tab, setTab] = useState('catalog'); // 'catalog' | 'service-center' | 'workshop'
  const [catFilter, setCatFilter] = useState('preset'); // 'preset' | 'skill' | 'mcp' | 'plugin' | 'mirrors'
  const [searchQ, setSearchQ] = useState('');
  const [docsReady, setDocsReady] = useState(false);
  const [preflightOpen, setPreflightOpen] = useState(false);
  const [preflightBusy, setPreflightBusy] = useState(false);
  const [preflightResult, setPreflightResult] = useState(null);

  const handleMainTabChange = useCallback((nextTab) => {
    setTab(nextTab);
    if (nextTab === 'workshop') {
      setCatFilter((prev) => (prev === 'mirrors' || prev === 'plugin' ? 'preset' : prev));
    }
    if (nextTab === 'service-center' && !docsReady) {
      void warmSession(PBASE).finally(() => setDocsReady(true));
    }
  }, [docsReady]);

  const handleRunPreflightFile = useCallback(
    async (e) => {
      const file = e.target && e.target.files && e.target.files[0];
      if (!file) return;
      e.target.value = '';
      setPreflightBusy(true);
      setPreflightResult(null);
      try {
        await warmSession(PBASE);
        const fd = new FormData();
        fd.append('file', file);
        const resp = await fetch(`${PBASE}/api/me/workshop/preflight`, {
          method: 'POST',
          credentials: 'same-origin',
          body: fd,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          throw new Error((data && data.error) || `预检请求失败（HTTP ${resp.status}）`);
        }
        setPreflightResult(data);
      } catch (err) {
        if (toast) toast(err.message || '执行离线兼容性检测失败', 'danger');
      } finally {
        setPreflightBusy(false);
      }
    },
    [toast],
  );

  const initialCat = peekSwrCache('toolbox:catalog');
  const initialWs = peekSwrCache('toolbox:workshop');

  const [catalogItems, setCatalogItems] = useState(() =>
    Array.isArray(initialCat?.items) ? initialCat.items : [],
  );
  const [workshopItems, setWorkshopItems] = useState(() =>
    Array.isArray(initialWs?.items) ? initialWs.items : [],
  );
  const [pubRequests, setPubRequests] = useState(() =>
    Array.isArray(initialWs?.publish_requests) ? initialWs.publish_requests : [],
  );
  const [loading, setLoading] = useState(() => !initialCat);

  const [drawerItemId, setDrawerItemId] = useState(null);
  const [editorState, setEditorState] = useState(null); // { category: 'preset'|'skill'|'mcp', item: obj|null }
  const [localDrafts, setLocalDrafts] = useState(() => scanWorkshopLocalDrafts());
  const [inspectActive, setInspectActive] = useState(() => Boolean(getInspectContext().active));
  const [togglingSet, setTogglingSet] = useState(() => new Set());
  const [pluginPendingRestart, setPluginPendingRestart] = useState(false);
  const [restartingInstance, setRestartingInstance] = useState(false);

  const refreshLocalDrafts = useCallback(() => {
    setLocalDrafts(scanWorkshopLocalDrafts());
  }, []);

  useEffect(() => {
    if (tab === 'workshop' && !editorState) {
      refreshLocalDrafts();
    }
  }, [tab, editorState, refreshLocalDrafts]);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const syncInspect = () => setInspectActive(Boolean(getInspectContext().active));
    syncInspect();
    window.addEventListener('dsh:inspect-context', syncInspect);
    window.addEventListener('storage', refreshLocalDrafts);
    return () => {
      window.removeEventListener('dsh:inspect-context', syncInspect);
      window.removeEventListener('storage', refreshLocalDrafts);
    };
  }, [refreshLocalDrafts]);

  const handleResumeDraft = useCallback(
    (draft) => {
      if (!draft || getInspectContext().active) return;
      const matched =
        draft.targetId === 'new'
          ? null
          : workshopItems.find((w) => String(w.id) === String(draft.targetId)) || {
              id: draft.targetId,
              category: draft.category,
              title: draft.title || '',
              description: draft.desc || '',
              spec: {},
            };
      setCatFilter(draft.category);
      setEditorState({ category: draft.category, item: matched });
    },
    [workshopItems],
  );

  const handleDiscardDraft = useCallback(
    (draft) => {
      if (!draft || getInspectContext().active) return;
      try {
        if (typeof window !== 'undefined' && window.localStorage) {
          window.localStorage.removeItem(draft.key);
        }
      } catch {
        // ignore
      }
      refreshLocalDrafts();
      if (toast) toast('已丢弃本地草稿');
    },
    [refreshLocalDrafts, toast],
  );

  const handleDiscardAllDrafts = useCallback(() => {
    if (getInspectContext().active || !localDrafts.length) return;
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        for (const d of localDrafts) {
          if (d && d.key) window.localStorage.removeItem(d.key);
        }
      }
    } catch {
      // ignore
    }
    refreshLocalDrafts();
    if (toast) toast('已清空全部未提交本地草稿');
  }, [localDrafts, refreshLocalDrafts, toast]);

  const applyCatalogPayload = useCallback((catRes) => {
    const items = Array.isArray(catRes?.items) ? catRes.items : [];
    setCatalogItems(items);
    runtimeBus.workbenchPluginIds = items
      .filter((x) => x && x.category === 'plugin' && x.item)
      .map((x) => x.item);
  }, []);

  const applyWorkshopPayload = useCallback((wsRes) => {
    if (!wsRes) return;
    setWorkshopItems(Array.isArray(wsRes.items) ? wsRes.items : []);
    setPubRequests(Array.isArray(wsRes.publish_requests) ? wsRes.publish_requests : []);
  }, []);

  const loadAll = useCallback(
    async (silent = false) => {
      const hasWarm = Boolean(peekSwrCache('toolbox:catalog'));
      if (!silent && !hasWarm) setLoading(true);
      try {
        const [catRes, wsRes] = await Promise.all([
          swrFetch(
            'toolbox:catalog',
            () => platformFetch(PBASE, '/api/catalog').catch(() => ({ items: [] })),
            25000,
            {
              force: silent,
              revalidateOnMount: true,
              onRevalidate: applyCatalogPayload,
            },
          ),
          swrFetch(
            'toolbox:workshop',
            () =>
              platformFetch(PBASE, '/api/workshop/items').catch(() => ({
                items: [],
                publish_requests: [],
              })),
            25000,
            {
              force: silent,
              revalidateOnMount: true,
              onRevalidate: applyWorkshopPayload,
            },
          ),
        ]);
        applyCatalogPayload(catRes);
        applyWorkshopPayload(wsRes);
      } finally {
        setLoading(false);
      }
    },
    [applyCatalogPayload, applyWorkshopPayload],
  );

  useEffect(() => {
    void loadAll(false);
    if (typeof window === 'undefined') return undefined;
    let lastRefreshAt = 0;
    const onFocusSync = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      const now = Date.now();
      if (now - lastRefreshAt < 1500) return;
      lastRefreshAt = now;
      void loadAll(true);
      void runtimeBus.refresh(true);
    };
    const onNavigateToolbox = (ev) => {
      const detail = (ev && ev.detail) || {};
      if (detail.tab) handleMainTabChange(detail.tab);
      if (detail.category) setCatFilter(detail.category);
      if (detail.itemId) setDrawerItemId(detail.itemId);
    };
    window.addEventListener('focus', onFocusSync);
    window.addEventListener('dsh:navigate-toolbox', onNavigateToolbox);
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onFocusSync);
    }
    return () => {
      window.removeEventListener('focus', onFocusSync);
      window.removeEventListener('dsh:navigate-toolbox', onNavigateToolbox);
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', onFocusSync);
      }
    };
  }, [loadAll, handleMainTabChange]);

  const handleRestartInstance = useCallback(async () => {
    const ok = confirm
      ? await confirm({
          title: '重启个人工作台？',
          body: '正在执行的临时任务将中断，已保存的历史会话与资料库文件不受影响。重启后最新勾选的工作台插件配置将立即加载生效。',
          confirmText: '确认重启',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm('确认重启个人工作台？');
    if (!ok) return;

    setRestartingInstance(true);
    try {
      const res = await platformFetch(PBASE, '/api/instance/restart', {
        method: 'POST',
        body: {},
      });
      const uname = expectedUrlUser();
      const spawnUrl = res && res.spawn_url;
      location.href = spawnUrl || (uname ? `/hub/spawn/${encodeURIComponent(uname)}` : '/hub/home');
    } catch (err) {
      setRestartingInstance(false);
      if (toast) toast(err.message || '重启请求失败，请稍后重试', 'danger');
    }
  }, [confirm, toast]);

  const handleToggleItem = useCallback(
    async (item, nextEnabled) => {
      if (!item || togglingSet.has(item.item)) return;
      if (!nextEnabled && item.default_enabled) {
        const ok = confirm
          ? await confirm({
              title: `停用「${item.title}」？`,
              body:
                item.category === 'plugin'
                  ? '该工作台插件为平台默认开启项。停用并重启工作台后将卸载该插件，您随时可以重新开启。'
                  : '该能力为平台默认开启项。停用后新会话将不再默认携带它，您随时可以重新开启。',
              confirmText: '确认停用',
              cancelText: '取消',
            })
          : window.confirm(`停用「${item.title}」？`);
        if (!ok) return;
      }

      // 乐观更新（<16ms 即刻翻转，同步更新启用人数缓存，失败回滚提示）
      const prevEnabled = Boolean(item.enabled);
      const prevCount = Number.isFinite(Number(item.enabled_count)) ? Number(item.enabled_count) : undefined;
      const nextCount =
        prevCount !== undefined
          ? Math.max(0, prevCount + (nextEnabled ? 1 : -1))
          : undefined;
      const patchRows = (rows, en, cnt) =>
        (rows || []).map((row) =>
          row.item === item.item
            ? {
                ...row,
                enabled: en,
                mine: en,
                ...(cnt !== undefined ? { enabled_count: cnt } : {}),
              }
            : row,
        );

      setTogglingSet((prev) => new Set(prev).add(item.item));
      setCatalogItems((prev) => {
        const updated = patchRows(prev, nextEnabled, nextCount);
        mutateSwrCache('toolbox:catalog', { items: updated });
        return updated;
      });

      try {
        await platformFetch(PBASE, '/api/catalog/toggle', {
          method: 'POST',
          body: { name: item.item, enabled: nextEnabled },
        });
        if (item.category === 'plugin') {
          setPluginPendingRestart(true);
        }
        void runtimeBus.refresh(true);
      } catch (err) {
        setCatalogItems((prev) => {
          const rolled = patchRows(prev, prevEnabled, prevCount);
          mutateSwrCache('toolbox:catalog', { items: rolled });
          return rolled;
        });
        if (toast) toast(err.message || '切换状态失败，已恢复原状态', 'danger');
      } finally {
        setTogglingSet((prev) => {
          const next = new Set(prev);
          next.delete(item.item);
          return next;
        });
      }
    },
    [confirm, toast, togglingSet],
  );

  const launchPresetChat = useCallback(
    async (presetId) => {
      await runtimeBus.refresh(false);
      try {
        await ensureBlankSessionWithPreset({ sessions, uiWorkspace, remote, layout }, presetId);
      } catch {
        // ignore
      }
    },
    [layout, uiWorkspace, sessions, remote],
  );

  const launchCapabilityInChat = useCallback(
    async (entry, { isWorkshop = false } = {}) => {
      if (!entry) return;
      const cat = entry.category;
      const capId = isWorkshop ? `custom-${entry.slug}` : entry.item;
      if (!capId) return;

      if (!isWorkshop && !entry.enabled) {
        setCatalogItems((prev) =>
          prev.map((row) => (row.item === capId ? { ...row, enabled: true, mine: true } : row)),
        );
        try {
          await platformFetch(PBASE, '/api/catalog/toggle', {
            method: 'POST',
            body: { name: capId, enabled: true },
          });
        } catch (err) {
          if (toast) toast(err.message || '启用能力失败，请稍后重试', 'danger');
          return;
        }
      }

      await runtimeBus.refresh(true);
      let sid = '';
      try {
        sid = await ensureBlankSessionWithPreset({ sessions, uiWorkspace, remote, layout }, 'standard');
      } catch {
        // fallback to draft session key
      }
      armCapabilityInSession(sid || 'draft', {
        skillId: cat === 'skill' ? capId : '',
        mcpId: cat === 'mcp' ? capId : '',
      });
      if (toast) toast(`已挂载「${entry.title || capId}」，可直接输入指令使用`);
    },
    [layout, uiWorkspace, sessions, remote, toast],
  );

  const handleClonePreset = useCallback((catItem) => {
    if (!catItem) return;
    const rawSpec = catItem.spec || {};
    const p = rawSpec.preset && typeof rawSpec.preset === 'object' ? { ...rawSpec, ...rawSpec.preset } : rawSpec;
    const char = resolveEmployeeChar({ ...p, presetId: p.presetId || catItem.item, title: catItem.title });
    const clonedSeed = {
      isCloneSeed: true,
      title: `${catItem.title}（副本）`,
      description: catItem.description || p.welcomePrompt || '',
      spec: {
        avatarChar: char,
        roleTitle: p.roleTitle || '业务协作专员',
        systemPrompt: p.systemPrompt || '',
        skills: Array.isArray(p.skills) ? p.skills : [],
        mcps: Array.isArray(p.mcps) && p.mcps.length > 0 ? p.mcps : ['platform'],
        playwright: Boolean(p.playwright),
        ptcEnabled: Boolean(p.ptcEnabled ?? p.ptc_enabled ?? catItem.ptc_enabled),
        starterPrompts: Array.isArray(p.starterPrompts) ? p.starterPrompts : [],
      },
    };
    setTab('workshop');
    setCatFilter('preset');
    setEditorState({ category: 'preset', item: clonedSeed });
  }, []);

  const handleDeleteWorkshop = async (ws) => {
    const ok = confirm
      ? await confirm({
          title: `删除「${ws.title}」？`,
          body: '删除后该个人工坊能力将立即从您的会话列表中移除，且不可恢复。',
          confirmText: '确认删除',
          cancelText: '取消',
          tone: 'danger',
        })
      : window.confirm(`确认删除「${ws.title}」？`);
    if (!ok) return;

    try {
      await platformFetch(PBASE, `/api/workshop/items/${ws.id}`, { method: 'DELETE' });
      await runtimeBus.refresh(true, ws.category === 'preset' ? { deleteSlug: ws.slug } : {});
      await loadAll(true);
      if (toast) toast(`已删除「${ws.title}」`);
    } catch (err) {
      if (toast) toast(err.message || '删除失败', 'danger');
    }
  };

  const visibleCatalog = useMemo(() => withSystemAssistant(catalogItems), [catalogItems]);

  const filteredCatalog = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    return visibleCatalog
      .filter((it) => {
        if (it.category !== catFilter) return false;
        if (!q) return true;
        return `${it.title || ''} ${it.description || ''} ${it.item || ''} ${it.owner_dept || ''}`
          .toLowerCase()
          .includes(q);
      })
      .sort((a, b) => Number(Boolean(b.featured)) - Number(Boolean(a.featured)));
  }, [visibleCatalog, catFilter, searchQ]);

  const filteredWorkshop = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    return workshopItems.filter((w) => {
      if (w.category !== catFilter) return false;
      if (!q) return true;
      return `${w.title || ''} ${w.description || ''}`.toLowerCase().includes(q);
    });
  }, [workshopItems, catFilter, searchQ]);

  const drawerItem = useMemo(
    () => (drawerItemId ? catalogItems.find((x) => x.item === drawerItemId) || null : null),
    [drawerItemId, catalogItems],
  );

  const countsByCat = useMemo(() => {
    const src = tab === 'catalog' ? visibleCatalog : workshopItems;
    return {
      preset: src.filter((x) => x.category === 'preset').length,
      skill: src.filter((x) => x.category === 'skill').length,
      mcp: src.filter((x) => x.category === 'mcp').length,
      plugin: src.filter((x) => x.category === 'plugin').length,
    };
  }, [tab, visibleCatalog, workshopItems]);

  const pubStatusByWorkshopKey = useMemo(() => {
    const map = new Map();
    for (const r of pubRequests) {
      const k = r.workshop_item_id ? `id:${r.workshop_item_id}` : `${r.category}:${r.slug}`;
      if (!map.has(k)) map.set(k, r);
    }
    return map;
  }, [pubRequests]);

  if (editorState) {
    return (
      <div style={{ height: '100%', overflowY: 'auto' }}>
        <WorkshopEditorPage
          category={editorState.category}
          initialItem={editorState.item}
          catalogItems={catalogItems}
          workshopItems={workshopItems}
          onBack={() => {
            setEditorState(null);
            refreshLocalDrafts();
          }}
          onSaved={async () => {
            refreshLocalDrafts();
            await runtimeBus.refresh(true);
            await loadAll(true);
          }}
        />
      </div>
    );
  }

  return (
    <div className="q-tb-page" data-testid="dsh-toolbox-page">
        <div className="q-tb-inner">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
            <h1 style={{ margin: 0, fontSize: 20, lineHeight: '28px', fontWeight: 600 }} data-testid="toolbox-page-title">
              工具箱
            </h1>
            {tab === 'service-center' ? (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <Button
                  variant="secondary"
                  icon="download"
                  data-testid="service-center-download-openapi-btn"
                  onClick={() => {
                    window.open(`${PBASE}/api/open/v1/openapi.json`, '_blank', 'noopener');
                  }}
                >
                  下载接口规范 (openapi.json)
                </Button>
                <Button
                  variant="primary"
                  icon="external"
                  data-testid="service-center-open-new-tab-btn"
                  onClick={() => {
                    window.open(`${PBASE}/api-docs`, '_blank', 'noopener');
                  }}
                >
                  新窗口全屏打开
                </Button>
              </div>
            ) : null}
            {tab === 'workshop' ? (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <a
                  href={STARTER_KIT_HREF}
                  download="extension-starter-kit.zip"
                  className="q-btn q-btn--secondary q-btn--md"
                  data-testid="workshop-starter-kit-btn"
                  style={{ textDecoration: 'none' }}
                >
                  <Icon name="download" size={16} />
                  <span>下载标准扩展脚手架包 (.zip)</span>
                </a>
                <Button
                  variant="secondary"
                  icon="shield"
                  data-testid="workshop-preflight-btn"
                  onClick={() => setPreflightOpen(true)}
                >
                  兼容性自测
                </Button>
                {!inspectActive ? (
                  <>
                    <Button
                      variant="primary"
                      icon="plus"
                      data-testid="workshop-create-preset-btn"
                      onClick={() => setEditorState({ category: 'preset', item: null })}
                    >
                      新建数字员工
                    </Button>
                    <Button
                      variant="secondary"
                      icon="plus"
                      data-testid="workshop-create-skill-btn"
                      onClick={() => setEditorState({ category: 'skill', item: null })}
                    >
                      新建技能
                    </Button>
                    <Button
                      variant="secondary"
                      icon="plus"
                      data-testid="workshop-create-mcp-btn"
                      onClick={() => setEditorState({ category: 'mcp', item: null })}
                    >
                      接入扩展工具连接器
                    </Button>
                  </>
                ) : null}
              </div>
            ) : null}
          </div>

          <Tabs
            value={tab}
            onChange={handleMainTabChange}
            testId="toolbox-main-tabs"
            items={[
              { value: 'catalog', label: '能力广场', count: loading ? null : visibleCatalog.length, testId: 'tab-catalog' },
              { value: 'service-center', label: '服务中心', testId: 'tab-service-center' },
              { value: 'workshop', label: '我的工坊', count: loading ? null : workshopItems.length, testId: 'tab-workshop' },
            ]}
          />

          {tab === 'service-center' ? null : (
          <div className="q-tb-toolbar">
            <Segmented
              value={catFilter}
              onChange={setCatFilter}
              testId="toolbox-category-seg"
              items={
                tab === 'catalog'
                  ? [
                      { value: 'preset', label: '数字员工', count: loading ? null : countsByCat.preset, testId: 'seg-preset' },
                      { value: 'skill', label: '技能', count: loading ? null : countsByCat.skill, testId: 'seg-skill' },
                      { value: 'mcp', label: '扩展工具连接器', count: loading ? null : countsByCat.mcp, testId: 'seg-mcp' },
                      { value: 'plugin', label: '工作台插件', count: loading ? null : countsByCat.plugin, testId: 'seg-plugin' },
                      { value: 'mirrors', label: '内网软件源', testId: 'toolbox-tab-mirrors' },
                    ]
                  : [
                      { value: 'preset', label: '数字员工', count: loading ? null : countsByCat.preset, testId: 'seg-preset' },
                      { value: 'skill', label: '技能', count: loading ? null : countsByCat.skill, testId: 'seg-skill' },
                      { value: 'mcp', label: '扩展工具连接器', count: loading ? null : countsByCat.mcp, testId: 'seg-mcp' },
                    ]
              }
            />
            {tab === 'catalog' && catFilter === 'mirrors' ? null : (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <SearchInput
                  value={searchQ}
                  onChange={setSearchQ}
                  placeholder="搜索名称或职责说明…"
                  style={{ width: 260 }}
                />
                <Button
                  size="sm"
                  variant="ghost"
                  icon="refresh"
                  data-testid="toolbox-refresh-btn"
                  onClick={() => {
                    void loadAll(false);
                    void runtimeBus.refresh(true);
                  }}
                >
                  刷新
                </Button>
              </div>
            )}
          </div>
          )}

          {tab === 'service-center' ? (
            <div data-testid="toolbox-service-center-panel" style={{ marginTop: 8 }}>
              {docsReady ? (
                <iframe
                  src={`${PBASE}/api-docs`}
                  title="渝电小信服务中心接口手册"
                  data-testid="service-center-iframe"
                  style={{
                    width: '100%',
                    height: 'calc(100vh - 190px)',
                    minHeight: 560,
                    border: '1px solid var(--q-line)',
                    borderRadius: 'var(--q-r-md)',
                    background: 'var(--q-surface-0)',
                  }}
                />
              ) : (
                <div className="q-muted" style={{ padding: '32px 0', textAlign: 'center', fontSize: 13 }}>
                  正在准备同源接口手册会话…
                </div>
              )}
            </div>
          ) : tab === 'catalog' ? (
            catFilter === 'mirrors' ? (
              <IntranetMirrorsPanel />
            ) : (
              <>
                {catFilter === 'plugin' && pluginPendingRestart ? (
                  <InlineNotice
                    tone="brand"
                    testId="plugin-restart-notice"
                    title="工作台底层插件启用状态已保存，将在重启工作台后加载或卸载生效"
                    action={
                      <Button
                        variant="primary"
                        size="sm"
                        icon="refresh"
                        busy={restartingInstance}
                        data-testid="plugin-restart-instance-btn"
                        onClick={handleRestartInstance}
                      >
                        {restartingInstance ? '正在重启…' : '立即重启工作台生效'}
                      </Button>
                    }
                  >
                    已保存的历史对话与资料库文档不受影响；您可按需继续勾选多项插件后统一重启。
                  </InlineNotice>
                ) : null}
                <CatalogGrid
                  items={filteredCatalog}
                  loading={loading}
                  togglingSet={togglingSet}
                  onSelectItem={(it) => setDrawerItemId(it.item)}
                  onToggleItem={handleToggleItem}
                />
              </>
            )
          ) : (
            <>
              {localDrafts.length > 0 ? (
                <section className="q-ws-drafts-card" data-testid="workshop-local-drafts-banner">
                  <div className="q-ws-drafts-head">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <Icon name="penLine" size={16} />
                      <span className="q-ws-drafts-title">未提交本地草稿</span>
                      <Tag>{`${localDrafts.length} 份`}</Tag>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <span className="q-subtle">
                        以下修改仅暂存于本地浏览器，点击「继续编辑」并保存后正式生效
                      </span>
                      {localDrafts.length > 1 && !(inspectActive || getInspectContext().active) ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          icon="trash"
                          data-testid="workshop-draft-discard-all"
                          onClick={handleDiscardAllDrafts}
                        >
                          清空全部草稿
                        </Button>
                      ) : null}
                    </div>
                  </div>
                  <div className="q-ws-drafts-list">
                    {localDrafts.map((d) => {
                      const matched =
                        d.targetId === 'new'
                          ? null
                          : workshopItems.find((w) => String(w.id) === String(d.targetId)) || null;
                      const catLabel = WORKSHOP_CAT_LABELS[d.category] || d.category;
                      const displayTitle =
                        d.title ||
                        (matched && matched.title) ||
                        (d.targetId === 'new' ? `未命名${catLabel}` : `${catLabel}草稿`);
                      const isReadOnlyInspect = Boolean(inspectActive || getInspectContext().active);
                      return (
                        <div
                          key={d.key}
                          className="q-ws-draft-row"
                          data-testid={`workshop-draft-row-${d.category}-${d.targetId}`}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0, flexWrap: 'wrap' }}>
                            <span className="q-ws-draft-name" title={displayTitle}>
                              {displayTitle}
                            </span>
                            <Tag>{catLabel}</Tag>
                            <span className="q-subtle">
                              {d.updatedAt ? `暂存时间：${fmtTime(d.updatedAt)}` : '本地自动暂存'}
                            </span>
                          </div>
                          {!isReadOnlyInspect ? (
                            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
                              <Button
                                size="sm"
                                variant="primary"
                                icon="pencil"
                                data-testid={`workshop-draft-resume-${d.category}-${d.targetId}`}
                                onClick={() => handleResumeDraft(d)}
                              >
                                继续编辑
                              </Button>
                              <Button
                                size="sm"
                                variant="secondary"
                                icon="trash"
                                data-testid={`workshop-draft-discard-${d.category}-${d.targetId}`}
                                onClick={() => handleDiscardDraft(d)}
                              >
                                丢弃草稿
                              </Button>
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </section>
              ) : null}

              {!loading && filteredWorkshop.length === 0 ? (
                <EmptyState
                  icon="toolbox"
                  title={`暂无自建${catFilter === 'preset' ? '数字员工' : catFilter === 'skill' ? '办公技能' : '扩展工具连接器'}`}
                  desc="点击右上角按钮创建个人专属数字员工、技能或扩展工具连接器，保存后在本人对话中立即可用；试用成熟后可申请上架共享给平台同事。"
                  action={
                    !inspectActive ? (
                      <Button
                        variant="primary"
                        icon="plus"
                        onClick={() => setEditorState({ category: catFilter, item: null })}
                      >
                        {catFilter === 'preset'
                          ? '新建数字员工'
                          : catFilter === 'skill'
                            ? '新建技能'
                            : '接入扩展工具连接器'}
                      </Button>
                    ) : null
                  }
                />
              ) : (
                <div className="q-tb-grid" data-testid="workshop-grid">
                  {filteredWorkshop.map((ws) => {
                    const banned = ws.status === 'banned';
                    const pid = (ws.spec && ws.spec.presetId) || `custom-${ws.slug}`;
                    const pubReq =
                      pubStatusByWorkshopKey.get(`id:${ws.id}`) ||
                      pubStatusByWorkshopKey.get(`${ws.category}:${ws.slug}`);
                    const char =
                      ws.category === 'preset'
                        ? resolveEmployeeChar({ ...(ws.spec || {}), title: ws.title })
                        : resolveCapabilityChar(ws.title, '工');

                    return (
                      <div
                        key={ws.id}
                        className="q-tb-item"
                        data-testid={`workshop-item-${ws.slug}`}
                        onClick={() => {
                          if (!banned) setEditorState({ category: ws.category, item: ws });
                        }}
                      >
                        <Avatar
                          kind={ws.category === 'preset' ? 'employee' : 'person'}
                          char={char}
                          seed={`ws-${ws.id}`}
                        />
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                            <span
                              style={{
                                fontSize: 14.5,
                                fontWeight: 600,
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {ws.title}
                            </span>
                            {banned ? (
                              <StatusDot tone="danger" label="已停用" />
                            ) : pubReq ? (
                              <StatusDot
                                tone={
                                  pubReq.status === 'approved'
                                    ? 'ok'
                                    : pubReq.status === 'rejected'
                                      ? 'danger'
                                      : 'warn'
                                }
                                label={
                                  pubReq.status === 'approved'
                                    ? '已上架'
                                    : pubReq.status === 'rejected'
                                      ? '已退回'
                                      : '待审核'
                                }
                              />
                            ) : null}
                          </div>
                          <div
                            className="q-muted"
                            style={{
                              fontSize: 13,
                              marginTop: 2,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {banned ? `原因：${ws.ban_reason || '合规管控'}` : ws.description || '点击进入编辑'}
                          </div>
                        </div>
                        <DropdownMenu
                          label="工坊条目操作"
                          items={[
                            ws.category === 'preset' && !banned
                              ? {
                                  key: 'chat',
                                  icon: 'message',
                                  label: '发起对话',
                                  onClick: () => launchPresetChat(pid),
                                }
                              : (ws.category === 'skill' || ws.category === 'mcp') && !banned
                                ? {
                                    key: 'use-chat',
                                    icon: 'message',
                                    label: '去对话使用',
                                    onClick: () => launchCapabilityInChat(ws, { isWorkshop: true }),
                                  }
                                : null,
                            !banned
                              ? {
                                  key: 'edit',
                                  icon: 'pencil',
                                  label: '编辑',
                                  onClick: () => setEditorState({ category: ws.category, item: ws }),
                                }
                              : null,
                            {
                              key: 'delete',
                              icon: 'trash',
                              label: '删除',
                              tone: 'danger',
                              onClick: () => handleDeleteWorkshop(ws),
                            },
                          ]}
                        />
                      </div>
                    );
                  })}
                </div>
              )}

              {pubRequests.length > 0 ? (
                <section style={{ marginTop: 12, paddingTop: 16, borderTop: '1px solid var(--q-line)' }}>
                  <div className="q-section-title" style={{ marginBottom: 10 }}>
                    上架审核记录
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column' }}>
                    {pubRequests.map((r) => (
                      <div
                        key={r.id}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: 12,
                          padding: '10px 4px',
                          borderBottom: '1px solid var(--q-line)',
                          fontSize: 13,
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                          <span style={{ fontWeight: 500 }} className="q-nowrap">
                            {r.title}
                          </span>
                          <Tag>
                            {r.target_scope === 'public' || r.target_scope === 'company' ? '全员公开' : '指定人员可用'}
                          </Tag>
                        </div>
                        <StatusDot
                          tone={
                            r.status === 'approved'
                              ? 'ok'
                              : r.status === 'rejected'
                                ? 'danger'
                                : 'warn'
                          }
                          label={
                            r.status === 'approved'
                              ? '已上架'
                              : r.status === 'rejected'
                                ? `已退回：${r.review_note || '请修改后重提'}`
                                : '待审核'
                          }
                        />
                      </div>
                    ))}
                  </div>
                </section>
              ) : null}
            </>
          )}
        </div>

        <CatalogItemDrawer
          item={drawerItem}
          toggling={Boolean(drawerItem && togglingSet.has(drawerItem.item))}
          pluginPendingRestart={pluginPendingRestart}
          restartingInstance={restartingInstance}
          onRestartInstance={handleRestartInstance}
          onClose={() => setDrawerItemId(null)}
          onToggle={handleToggleItem}
          onStartChat={launchPresetChat}
          onUseCapability={(it) => launchCapabilityInChat(it)}
          onClonePreset={handleClonePreset}
        />

        <Modal
          open={preflightOpen}
          size="m"
          title="扩展包离线兼容性测试台（零副作用内存沙箱）"
          testId="workshop-preflight-modal"
          onClose={() => setPreflightOpen(false)}
          footer={
            <Button variant="secondary" onClick={() => setPreflightOpen(false)}>
              关闭
            </Button>
          }
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="q-muted" style={{ fontSize: 13, lineHeight: 1.6 }}>
              支持上传原生 DSH 插件/业务应用包（.tgz）或技能包（.zip / .md），在零副作用内存沙箱一次性执行以下全部 7 项离线准入核验（不写入平台数据库或内网软件源）：
            </div>
            <div className="q-preflight-checks-grid" data-testid="workshop-preflight-7checks">
              {PREFLIGHT_CHECKS_SPEC.map((itemText) => (
                <div key={itemText} className="q-preflight-check-pill">
                  <Icon name="checkCircle" size={14} />
                  <span>{itemText}</span>
                </div>
              ))}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <label style={{ display: 'inline-block' }}>
                <input
                  type="file"
                  accept=".tgz,.gz,.zip,.md"
                  disabled={preflightBusy}
                  style={{ display: 'none' }}
                  onChange={handleRunPreflightFile}
                />
                <span
                  className="q-btn q-btn--primary q-btn--md"
                  style={{ cursor: preflightBusy ? 'not-allowed' : 'pointer' }}
                >
                  {preflightBusy ? '正在沙箱检测…' : '选择扩展包文件开始检测 (.tgz / .zip / .md)'}
                </span>
              </label>
              <a
                href={STARTER_KIT_HREF}
                download="extension-starter-kit.zip"
                className="q-btn q-btn--secondary q-btn--md"
                data-testid="preflight-starter-kit-btn"
                style={{ textDecoration: 'none' }}
              >
                <Icon name="download" size={16} />
                <span>下载标准扩展脚手架包 (.zip)</span>
              </a>
            </div>
            {preflightResult ? (
              <div
                data-testid="workshop-preflight-report"
                style={{
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-md)',
                  padding: 12,
                  background: 'var(--q-surface-1)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                  <span style={{ fontWeight: 600, fontSize: 13.5 }}>
                    {preflightResult.artifact_name || preflightResult.filename || '待检制品'}
                    {preflightResult.detected_kind ? ` · ${preflightResult.detected_kind}` : ''}
                  </span>
                  <StatusDot
                    tone={preflightResult.passed ? 'ok' : 'danger'}
                    label={preflightResult.passed ? '全部通过，可安全入库' : '存在阻断项，需按提示修复'}
                  />
                </div>
                {(preflightResult.checks || []).map((chk) => (
                  <div
                    key={chk.id}
                    style={{
                      padding: '8px 10px',
                      borderRadius: 'var(--q-r-sm)',
                      background: 'var(--q-surface-0)',
                      border: '1px solid var(--q-line)',
                      fontSize: 12.5,
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                      <span style={{ fontWeight: 500 }}>{chk.title}</span>
                      <StatusDot
                        tone={chk.status === 'pass' ? 'ok' : chk.status === 'warn' ? 'warn' : 'danger'}
                        label={chk.status === 'pass' ? '通过' : chk.status === 'warn' ? '提示' : '未通过'}
                      />
                    </div>
                    {chk.detail ? (
                      <div className="q-muted" style={{ marginTop: 4, lineHeight: 1.5 }}>
                        {chk.detail}
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        </Modal>
    </div>
  );
}

export function ToolboxPage(props) {
  return (
    <QinghengRoot style={{ height: '100%' }}>
      <ToolboxPageInner {...props} />
    </QinghengRoot>
  );
}
