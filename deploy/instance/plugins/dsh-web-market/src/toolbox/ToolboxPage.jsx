import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as SlotsModule from '@deepseek-ai/dsh-client-ui-slots';
import {
  Button,
  HelpTip,
  Icon,
  InlineNotice,
  QinghengRoot,
  SearchInput,
  Segmented,
  StatusDot,
  Tabs,
  Tag,
  activatePanelById,
  deriveShortSlotKeys,
  expectedUrlUser,
  fmtTime,
  getInspectContext,
  mutateSwrCache,
  peekSwrCache,
  platformFetch,
  requestSelfInstanceRestart,
  swrFetch,
  useConfirm,
  useHostTheme,
  useToast,
  warmSession,
} from '@dsh-web/ui';
import pluginsManifest from '../../../../../plugins-manifest.json';
import { PBASE, resolveProductName, withSystemAssistant } from '../defaults.js';
import { runtimeBus } from '../runtimeBus.js';
import { WorkshopEditorPage } from '../workshop/WorkshopEditorPage.jsx';
import { CatalogGrid } from './CatalogGrid.jsx';
import { CatalogItemDrawer } from './CatalogItemDrawer.jsx';
import { IntranetMirrorsPanel } from './IntranetMirrorsPanel.jsx';

const DRAFT_KEY_PREFIX = 'dsh.ws.draft.';
const STARTER_KIT_HREF = `${PBASE}/api/public/extension-starter-kit.zip`;

const VALID_CAT_TABS = new Set(['app', 'preset', 'skill', 'mcp', 'plugin']);
const DIY_CATEGORIES = new Set(['preset', 'skill', 'mcp']);

const FOUNDATION_SKILL_IDS = new Set(['skill-platform-help', 'skill-multimodal-studio']);
const FOUNDATION_PLUGIN_IDS = new Set(
  (Array.isArray(pluginsManifest?.plugins) ? pluginsManifest.plugins : [])
    .filter((p) => p && p.foundation && p.id)
    .map((p) => p.id),
);

const WORKSHOP_CAT_LABELS = {
  preset: '数字员工',
  skill: '办公技能',
  mcp: '服务连接器',
};

const CREATE_ACTION_META = {
  preset: { label: '新建数字员工', testId: 'workshop-create-preset-btn' },
  skill: { label: '新建技能', testId: 'workshop-create-skill-btn' },
  mcp: { label: '接入连接器', testId: 'workshop-create-mcp-btn' },
};

const CATEGORY_HELP_TEXT = {
  app: '展示平台管理员已为您授权挂载的独立业务应用，可查阅演示视频、操作手册与随包数字员工，并点击「打开」直达对应工作台。',
  preset: '管理平台提供的全能与专项数字员工，也可点击右上角「新建数字员工」零代码组装个人专属助手并申报共享给同事。',
  skill: '按需启停确定性办公技能，或点击右上角「新建技能」上传/AI 生成标准 SKILL.md 技能包；平台默认基础技能收纳在底部折叠区。',
  mcp: '管理本地引擎与远程 MCP 服务连接器，也可点击右上角「接入连接器」通过 URL 或 cURL / OpenAPI 一键接入业务接口。',
  plugin: '管理工作台纯离线功能扩展插件（切换后点击提示条重启工作台生效）；平台默认基础组件收纳在底部折叠区，核心底座常驻开启。',
};

const PREFLIGHT_CHECKS_SPEC = [
  '1. 包结构与清单合法性',
  '2. 离线依赖闭包完备性',
  '3. 零公网请求与外链扫描',
  '4. 槽位/路由/工具防撞车校验',
  '5. 青衡 UI 设计规范扫描',
  '6. 客户端/宿主模块沙箱预加载',
  '7. 全栈服务健康契约核验',
  '8. Web 容器形态与统一回收站合规',
];

function readSidebarPanelEntries(slots) {
  if (!slots) return null;
  try {
    if (typeof slots.entriesOfSlot === 'function') {
      return Array.from(slots.entriesOfSlot('sidebar.panellist') || []);
    }
    if (typeof slots.entries === 'function') {
      return Array.from(slots.entries('sidebar.panellist') || []);
    }
  } catch {
    return null;
  }
  return null;
}

function resolveMountedAppPanelId(slots, appItem) {
  if (!appItem || !appItem.item) return '';
  const itemKey = String(appItem.item).trim();
  const normTitle = String(appItem.title || '').trim().toLowerCase();
  const aliases = deriveShortSlotKeys(itemKey);
  const entries = readSidebarPanelEntries(slots);
  if (!entries) return itemKey;
  for (const ent of entries) {
    const pid = String((ent && ent.options && ent.options.id) || '').trim();
    if (!pid) continue;
    if (pid === itemKey) return pid;
    const pidAliases = deriveShortSlotKeys(pid);
    for (const alias of aliases) {
      if (
        pid === alias ||
        pid.startsWith(`${alias}.`) ||
        pid.startsWith(`${alias}/`) ||
        pid.startsWith(`${alias}:`) ||
        pidAliases.includes(alias)
      ) {
        return pid;
      }
    }
    const rawLabel = String(
      (SlotsModule && SlotsModule.resolveSlotLabel
        ? SlotsModule.resolveSlotLabel(ent.options && ent.options.label)
        : typeof (ent.options && ent.options.label) === 'function'
          ? ent.options.label()
          : ent.options && ent.options.label) || '',
    )
      .trim()
      .toLowerCase();
    if (normTitle && rawLabel && rawLabel === normTitle) {
      return pid;
    }
  }
  return '';
}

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

function ToolboxPageInner({ layout, slots }) {
  const confirm = useConfirm();
  const toast = useToast();
  const hostTheme = useHostTheme();
  const productName = resolveProductName();

  const [devMode, setDevMode] = useState(false);
  const [catTab, setCatTab] = useState('preset'); // 'app' | 'preset' | 'skill' | 'mcp' | 'plugin'
  const [sourceFilter, setSourceFilter] = useState('all'); // 'all' | 'platform' | 'mine'
  const [devSection, setDevSection] = useState('openapi'); // 'openapi' | 'mirrors' | 'preflight'
  const [searchQ, setSearchQ] = useState('');
  const [foundationOpenByCat, setFoundationOpenByCat] = useState({ skill: false, plugin: false });
  const [docsReady, setDocsReady] = useState(false);
  const docsWarmStartedRef = useRef(false);
  const [loadError, setLoadError] = useState('');
  const [preflightBusy, setPreflightBusy] = useState(false);
  const [preflightResult, setPreflightResult] = useState(null);

  const openDevCenter = useCallback((section = 'openapi') => {
    setDevMode(true);
    setDevSection(section);
    if (!docsWarmStartedRef.current) {
      docsWarmStartedRef.current = true;
      void warmSession(PBASE).finally(() => setDocsReady(true));
    }
  }, []);

  const handleCatTabChange = useCallback((nextCat) => {
    if (!VALID_CAT_TABS.has(nextCat)) return;
    setDevMode(false);
    setCatTab(nextCat);
    setSourceFilter('all');
  }, []);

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
    if (!devMode && !editorState) {
      refreshLocalDrafts();
    }
  }, [devMode, editorState, catTab, refreshLocalDrafts]);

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
      setDevMode(false);
      setCatTab(draft.category);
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

  const handleDiscardAllDrafts = useCallback(
    (draftList) => {
      const targets = Array.isArray(draftList) ? draftList : localDrafts;
      if (getInspectContext().active || !targets.length) return;
      try {
        if (typeof window !== 'undefined' && window.localStorage) {
          for (const d of targets) {
            if (d && d.key) window.localStorage.removeItem(d.key);
          }
        }
      } catch {
        // ignore
      }
      refreshLocalDrafts();
      if (toast) toast('已清空本分类未提交本地草稿');
    },
    [localDrafts, refreshLocalDrafts, toast],
  );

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
      const errs = [];
      try {
        const [catRes, wsRes] = await Promise.all([
          swrFetch(
            'toolbox:catalog',
            () => platformFetch(PBASE, '/api/catalog'),
            25000,
            {
              force: silent,
              revalidateOnMount: true,
              onRevalidate: applyCatalogPayload,
            },
          ).catch((err) => {
            errs.push(err?.message || '能力目录加载失败');
            return null;
          }),
          swrFetch(
            'toolbox:workshop',
            () => platformFetch(PBASE, '/api/workshop/items'),
            25000,
            {
              force: silent,
              revalidateOnMount: true,
              onRevalidate: applyWorkshopPayload,
            },
          ).catch((err) => {
            errs.push(err?.message || '个人自建项加载失败');
            return null;
          }),
        ]);
        if (catRes) applyCatalogPayload(catRes);
        if (wsRes) applyWorkshopPayload(wsRes);
        setLoadError(errs.length ? errs.join('；') : '');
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
      setEditorState(null);
      if (detail.category === 'mirrors' || detail.devSection === 'mirrors') {
        openDevCenter('mirrors');
        return;
      }
      if (detail.devSection) {
        openDevCenter(detail.devSection);
        return;
      }
      if (detail.tab === 'service-center' || detail.tab === 'developer-center') {
        openDevCenter('openapi');
        return;
      }
      if (detail.tab === 'workshop') {
        setDevMode(false);
        setCatTab(DIY_CATEGORIES.has(detail.category) ? detail.category : 'preset');
        setSourceFilter('mine');
        return;
      }
      setDevMode(false);
      if (detail.category && VALID_CAT_TABS.has(detail.category)) {
        setCatTab(detail.category);
      }
      if (detail.sourceFilter && ['all', 'platform', 'mine'].includes(detail.sourceFilter)) {
        setSourceFilter(detail.sourceFilter);
      } else {
        setSourceFilter('all');
      }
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
  }, [loadAll, openDevCenter]);

  const handleOpenApp = useCallback(
    (appItem) => {
      if (!appItem || !appItem.item) return;
      const targetPanelId = resolveMountedAppPanelId(slots, appItem);
      const ok = Boolean(targetPanelId) && activatePanelById(layout, targetPanelId);
      if (!ok && toast) {
        toast(`「${appItem.title || appItem.item}」尚未完成工作台挂载，请点击「刷新」或稍后再试`, 'warn');
      }
    },
    [layout, slots, toast],
  );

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
      await requestSelfInstanceRestart(PBASE, {
        endpoint: '/api/instance/restart',
        username: expectedUrlUser(),
      });
    } catch (err) {
      setRestartingInstance(false);
      if (toast) toast(err.message || '重启请求失败，请稍后重试', 'danger');
    }
  }, [confirm, toast]);

  const handleToggleItem = useCallback(
    async (item, nextEnabled) => {
      if (
        !item ||
        item.category === 'app' ||
        item.systemAgent ||
        item.core_protected ||
        togglingSet.has(item.item)
      ) {
        return;
      }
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

      const prevEnabled = Boolean(item.enabled);
      const prevCount = Number.isFinite(Number(item.enabled_count))
        ? Number(item.enabled_count)
        : undefined;
      const nextCount =
        prevCount !== undefined ? Math.max(0, prevCount + (nextEnabled ? 1 : -1)) : undefined;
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

  const handleDeleteWorkshop = useCallback(
    async (ws) => {
      const ok = confirm
        ? await confirm({
            title: `删除「${ws.title}」？`,
            body: '删除后该个人自建能力将立即从您的工作台移除，且不可恢复。',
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
    },
    [confirm, loadAll, toast],
  );

  const visibleCatalog = useMemo(() => withSystemAssistant(catalogItems), [catalogItems]);

  const appTitleByItem = useMemo(() => {
    const map = new Map();
    for (const it of visibleCatalog) {
      if (it && it.category === 'app' && it.item) {
        map.set(it.item, String(it.title || it.item).trim());
      }
    }
    return map;
  }, [visibleCatalog]);

  const countsByCat = useMemo(() => {
    const catCount = (cat) => visibleCatalog.filter((x) => x.category === cat).length;
    const wsCount = (cat) => workshopItems.filter((x) => x.category === cat).length;
    return {
      app: catCount('app'),
      preset: catCount('preset') + wsCount('preset'),
      skill: catCount('skill') + wsCount('skill'),
      mcp: catCount('mcp') + wsCount('mcp'),
      plugin: catCount('plugin'),
    };
  }, [visibleCatalog, workshopItems]);

  const myCountInTab = useMemo(
    () => workshopItems.filter((x) => x.category === catTab).length,
    [workshopItems, catTab],
  );

  const filteredPlatform = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    return visibleCatalog.filter((it) => {
      if (it.category !== catTab) return false;
      if (!q) return true;
      return `${it.title || ''} ${it.description || ''} ${it.item || ''} ${it.owner_dept || ''}`
        .toLowerCase()
        .includes(q);
    });
  }, [visibleCatalog, catTab, searchQ]);

  const filteredWorkshop = useMemo(() => {
    if (!DIY_CATEGORIES.has(catTab)) return [];
    const q = searchQ.trim().toLowerCase();
    return workshopItems.filter((w) => {
      if (w.category !== catTab) return false;
      if (!q) return true;
      return `${w.title || ''} ${w.description || ''} ${w.slug || ''}`.toLowerCase().includes(q);
    });
  }, [workshopItems, catTab, searchQ]);

  const { mainPlatformItems, foldedFoundationItems, shownWorkshopItems } = useMemo(() => {
    const isDiy = DIY_CATEGORIES.has(catTab);
    const includePlatform = !isDiy || sourceFilter !== 'mine';
    const includeWorkshop = isDiy && sourceFilter !== 'platform';
    const rawPlatform = includePlatform ? filteredPlatform : [];
    const rawWorkshop = includeWorkshop ? filteredWorkshop : [];

    if (catTab === 'skill') {
      return {
        mainPlatformItems: rawPlatform.filter((it) => !FOUNDATION_SKILL_IDS.has(it.item)),
        foldedFoundationItems: rawPlatform.filter((it) => FOUNDATION_SKILL_IDS.has(it.item)),
        shownWorkshopItems: rawWorkshop,
      };
    }
    if (catTab === 'plugin') {
      return {
        mainPlatformItems: rawPlatform.filter((it) => !FOUNDATION_PLUGIN_IDS.has(it.item)),
        foldedFoundationItems: rawPlatform.filter((it) => FOUNDATION_PLUGIN_IDS.has(it.item)),
        shownWorkshopItems: [],
      };
    }
    return {
      mainPlatformItems: rawPlatform,
      foldedFoundationItems: [],
      shownWorkshopItems: rawWorkshop,
    };
  }, [catTab, sourceFilter, filteredPlatform, filteredWorkshop]);

  const enabledPluginStats = useMemo(() => {
    const allPlugins = visibleCatalog.filter((x) => x.category === 'plugin');
    const enabledCount = allPlugins.filter((x) => x.enabled).length;
    return { enabledCount, totalCount: allPlugins.length };
  }, [visibleCatalog]);

  const drawerItem = useMemo(
    () => (drawerItemId ? visibleCatalog.find((x) => x.item === drawerItemId) || null : null),
    [drawerItemId, visibleCatalog],
  );

  const pubStatusByWorkshopKey = useMemo(() => {
    const map = new Map();
    for (const r of pubRequests) {
      const k = r.workshop_item_id ? `id:${r.workshop_item_id}` : `${r.category}:${r.slug}`;
      if (!map.has(k)) map.set(k, r);
    }
    return map;
  }, [pubRequests]);

  const activePubRequestsInTab = useMemo(() => {
    if (!DIY_CATEGORIES.has(catTab) || sourceFilter === 'platform') return [];
    const wsIdSet = new Set(workshopItems.map((w) => String(w.id)));
    const wsSlugSet = new Set(
      workshopItems.map((w) => `${w.category}:${w.slug || w.item || ''}`),
    );
    return pubRequests.filter((r) => {
      if (!r || r.category !== catTab) return false;
      if (r.status === 'approved') return true;
      if (r.workshop_item_id) return wsIdSet.has(String(r.workshop_item_id));
      return wsSlugSet.has(`${r.category}:${r.slug || ''}`);
    });
  }, [pubRequests, workshopItems, catTab, sourceFilter]);

  const localDraftsInTab = useMemo(() => {
    if (!DIY_CATEGORIES.has(catTab) || sourceFilter === 'platform') return [];
    return localDrafts.filter((d) => d.category === catTab);
  }, [localDrafts, catTab, sourceFilter]);

  if (editorState) {
    return (
      <div style={{ height: '100%', overflowY: 'auto', overscrollBehavior: 'contain' }}>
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

  const createAction = CREATE_ACTION_META[catTab] || null;
  const hasSearch = Boolean(searchQ.trim());
  const isFoundationOpen =
    Boolean(foundationOpenByCat[catTab]) || (hasSearch && foldedFoundationItems.length > 0);
  const foundationEnabledCount = foldedFoundationItems.filter((it) => it.enabled).length;
  const foundationLabel =
    catTab === 'skill'
      ? `平台默认基础技能（已启用 ${foundationEnabledCount} / ${foldedFoundationItems.length} 项）`
      : `平台默认基础组件（已启用 ${foundationEnabledCount} / ${foldedFoundationItems.length} 项）`;

  return (
    <div className="q-tb-page" data-testid="dsh-toolbox-page">
      <div className="q-tb-inner">
        {devMode ? (
          <div data-testid="toolbox-developer-center-view" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <Button
                  variant="ghost"
                  size="sm"
                  icon="chevronLeft"
                  data-testid="toolbox-back-from-dev-btn"
                  onClick={() => setDevMode(false)}
                >
                  返回工具箱
                </Button>
                <h1 style={{ margin: 0, fontSize: 20, lineHeight: '28px', fontWeight: 600 }} data-testid="developer-center-title">
                  开发者中心
                </h1>
                <HelpTip text="面向脚本与扩展研发人员：查阅开放接口手册、拉取内网离线依赖包或执行扩展包 8 项离线与容器形态兼容性自测。" />
              </div>
              {devSection === 'openapi' ? (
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
            </div>

            <div className="q-tb-toolbar">
              <Segmented
                value={devSection}
                onChange={setDevSection}
                testId="developer-center-seg"
                items={[
                  { value: 'openapi', label: '开放接口手册', testId: 'dev-seg-openapi' },
                  { value: 'mirrors', label: '内网离线软件源', testId: 'toolbox-tab-mirrors' },
                  { value: 'preflight', label: '扩展包离线自测与脚手架', testId: 'dev-seg-preflight' },
                ]}
              />
            </div>

            {devSection === 'mirrors' ? (
              <IntranetMirrorsPanel />
            ) : devSection === 'preflight' ? (
              <section
                data-testid="developer-preflight-panel"
                style={{
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-lg)',
                  background: 'var(--q-surface-0)',
                  padding: '20px 24px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 16,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                  <div>
                    <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--q-text-1)' }}>
                      扩展脚手架下载与离线兼容性自测（零副作用内存沙箱）
                    </div>
                    <div className="q-muted" style={{ fontSize: 13, marginTop: 4, lineHeight: 1.6 }}>
                      {`支持下载${productName}标准扩展样板包，或上传原生 DSH 插件/业务应用包（.tgz）与技能包（.zip / .md），在内存沙箱一次性执行全部 8 项离线与容器形态准入核验（不写入平台数据库或内网软件源）。`}
                    </div>
                  </div>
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
                      data-testid="workshop-preflight-btn"
                      style={{ cursor: preflightBusy ? 'not-allowed' : 'pointer' }}
                    >
                      {preflightBusy ? '正在沙箱检测…' : '选择扩展包文件开始检测 (.tgz / .zip / .md)'}
                    </span>
                  </label>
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
              </section>
            ) : (
              <div data-testid="toolbox-service-center-panel" style={{ marginTop: 4 }}>
                {docsReady ? (
                  <iframe
                    src={`${PBASE}/api-docs?theme=${encodeURIComponent(hostTheme)}`}
                    title={`${productName}服务中心接口手册`}
                    data-testid="service-center-iframe"
                    style={{
                      width: '100%',
                      height: 'calc(100vh - var(--q-top-banner-h, 0px) - 230px)',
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
            )}
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <h1 style={{ margin: 0, fontSize: 20, lineHeight: '28px', fontWeight: 600 }} data-testid="toolbox-page-title">
                  工具箱
                </h1>
                <HelpTip text={CATEGORY_HELP_TEXT[catTab] || CATEGORY_HELP_TEXT.preset} />
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {createAction && !inspectActive ? (
                  <Button
                    variant="primary"
                    icon="plus"
                    data-testid={createAction.testId}
                    onClick={() => setEditorState({ category: catTab, item: null })}
                  >
                    {createAction.label}
                  </Button>
                ) : null}
                <Button
                  variant="secondary"
                  icon="code"
                  data-testid="toolbox-developer-center-btn"
                  onClick={() => openDevCenter('openapi')}
                >
                  开发者中心
                </Button>
              </div>
            </div>

            <Tabs
              value={catTab}
              onChange={handleCatTabChange}
              testId="toolbox-main-tabs"
              items={[
                { value: 'app', label: '业务应用', count: loading ? null : countsByCat.app, testId: 'tab-app' },
                { value: 'preset', label: '数字员工', count: loading ? null : countsByCat.preset, testId: 'tab-preset' },
                { value: 'skill', label: '办公技能', count: loading ? null : countsByCat.skill, testId: 'tab-skill' },
                { value: 'mcp', label: '服务连接器', count: loading ? null : countsByCat.mcp, testId: 'tab-mcp' },
                { value: 'plugin', label: '工作台插件', count: loading ? null : countsByCat.plugin, testId: 'tab-plugin' },
              ]}
            />

            <div className="q-tb-toolbar">
              {DIY_CATEGORIES.has(catTab) ? (
                <Segmented
                  value={sourceFilter}
                  onChange={setSourceFilter}
                  testId="toolbox-source-filter"
                  items={[
                    { value: 'all', label: '全部', testId: 'src-all' },
                    { value: 'platform', label: '平台提供', testId: 'src-platform' },
                    {
                      value: 'mine',
                      label: '我创建的',
                      count: loading ? null : myCountInTab,
                      testId: 'src-mine',
                    },
                  ]}
                />
              ) : catTab === 'app' ? (
                <span className="q-subtle" style={{ fontSize: 13 }}>
                  {loading ? '正在加载已授权业务应用…' : `已为您开通 ${countsByCat.app} 项独立业务应用`}
                </span>
              ) : (
                <span className="q-subtle" style={{ fontSize: 13 }}>
                  {loading
                    ? '正在加载工作台插件…'
                    : `已启用 ${enabledPluginStats.enabledCount} / ${enabledPluginStats.totalCount} 项离线工作台插件`}
                </span>
              )}

              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <SearchInput
                  value={searchQ}
                  onChange={setSearchQ}
                  placeholder="搜索名称、说明或归口部门…"
                  style={{ width: 260 }}
                  data-testid="toolbox-search-input"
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
            </div>

            {loadError ? (
              <InlineNotice
                tone="danger"
                testId="toolbox-load-error"
                title="加载工具箱数据失败"
                action={
                  <Button
                    size="sm"
                    variant="secondary"
                    icon="refresh"
                    onClick={() => {
                      void loadAll(true);
                    }}
                  >
                    重试
                  </Button>
                }
              >
                {loadError}
              </InlineNotice>
            ) : null}

            {catTab === 'plugin' && pluginPendingRestart ? (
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

            {localDraftsInTab.length > 0 ? (
              <section className="q-ws-drafts-card" data-testid="workshop-local-drafts-banner">
                <div className="q-ws-drafts-head">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <Icon name="penLine" size={16} />
                    <span className="q-ws-drafts-title">未提交本地草稿</span>
                    <Tag>{`${localDraftsInTab.length} 份`}</Tag>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                    <span className="q-subtle">
                      以下修改仅暂存于本地浏览器，点击「继续编辑」并保存后正式生效
                    </span>
                    {localDraftsInTab.length > 1 && !(inspectActive || getInspectContext().active) ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        icon="trash"
                        data-testid="workshop-draft-discard-all"
                        onClick={() => handleDiscardAllDrafts(localDraftsInTab)}
                      >
                        清空全部草稿
                      </Button>
                    ) : null}
                  </div>
                </div>
                <div className="q-ws-drafts-list">
                  {localDraftsInTab.map((d) => {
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

            <CatalogGrid
              items={mainPlatformItems}
              workshopItems={shownWorkshopItems}
              pubStatusByWorkshopKey={pubStatusByWorkshopKey}
              appTitleByItem={appTitleByItem}
              loading={loading}
              togglingSet={togglingSet}
              inspectActive={inspectActive}
              showEmpty={foldedFoundationItems.length === 0}
              emptyTitle={
                catTab === 'app'
                  ? '暂未授权独立业务应用'
                  : sourceFilter === 'mine'
                    ? `暂无自建${WORKSHOP_CAT_LABELS[catTab] || '能力'}`
                    : '暂无匹配能力'
              }
              emptyDesc={
                catTab === 'app'
                  ? '管理员为您开通独立业务应用权限后，将自动挂载至左侧栏并展示在此处。'
                  : sourceFilter === 'mine'
                    ? '点击右上角按钮创建个人专属能力，保存后在本人对话中立即可用；试用成熟后可申报共享给同事。'
                    : '您可以调整搜索关键字或切换来源筛选。'
              }
              emptyAction={
                createAction && sourceFilter === 'mine' && !inspectActive ? (
                  <Button
                    variant="primary"
                    icon="plus"
                    onClick={() => setEditorState({ category: catTab, item: null })}
                  >
                    {createAction.label}
                  </Button>
                ) : null
              }
              onSelectItem={(it) => setDrawerItemId(it.item)}
              onToggleItem={handleToggleItem}
              onOpenApp={handleOpenApp}
              onEditWorkshop={(ws) => setEditorState({ category: ws.category, item: ws })}
              onDeleteWorkshop={handleDeleteWorkshop}
            />

            {foldedFoundationItems.length > 0 ? (
              <div
                className="q-tb-fold"
                data-open={isFoundationOpen ? 'true' : 'false'}
                data-testid={`toolbox-foundation-fold-${catTab}`}
              >
                <button
                  type="button"
                  className="q-tb-fold__sum"
                  aria-expanded={isFoundationOpen ? 'true' : 'false'}
                  data-testid={`toolbox-foundation-summary-${catTab}`}
                  onClick={() => {
                    if (hasSearch) return;
                    setFoundationOpenByCat((prev) => ({ ...prev, [catTab]: !prev[catTab] }));
                  }}
                >
                  <span className="q-tb-fold__chev" aria-hidden="true">
                    <Icon name="chevronRight" size={14} />
                  </span>
                  <span>{foundationLabel}</span>
                </button>
                {isFoundationOpen ? (
                  <div className="q-tb-fold__body">
                    <CatalogGrid
                      items={foldedFoundationItems}
                      workshopItems={[]}
                      appTitleByItem={appTitleByItem}
                      loading={false}
                      togglingSet={togglingSet}
                      inspectActive={inspectActive}
                      showEmpty={false}
                      gridTestId={`catalog-foundation-grid-${catTab}`}
                      onSelectItem={(it) => setDrawerItemId(it.item)}
                      onToggleItem={handleToggleItem}
                      onOpenApp={handleOpenApp}
                    />
                  </div>
                ) : null}
              </div>
            ) : null}

            {activePubRequestsInTab.length > 0 ? (
              <section
                data-testid="toolbox-publish-requests"
                style={{ marginTop: 12, paddingTop: 16, borderTop: '1px solid var(--q-line)' }}
              >
                <div className="q-section-title" style={{ marginBottom: 10 }}>
                  上架审核记录
                </div>
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  {activePubRequestsInTab.map((r) => (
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
                          {r.target_scope === 'public' || r.target_scope === 'company'
                            ? '全员公开'
                            : '指定人员可用'}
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
        catalogItems={visibleCatalog}
        toggling={Boolean(drawerItem && togglingSet.has(drawerItem.item))}
        pluginPendingRestart={pluginPendingRestart}
        restartingInstance={restartingInstance}
        onRestartInstance={handleRestartInstance}
        onOpenApp={handleOpenApp}
        onClose={() => setDrawerItemId(null)}
        onToggle={handleToggleItem}
      />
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
