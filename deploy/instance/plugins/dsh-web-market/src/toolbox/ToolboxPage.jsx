import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as SlotsModule from '@deepseek-ai/dsh-client-ui-slots';
import {
  Button,
  Combobox,
  Field,
  HelpTip,
  Icon,
  InlineNotice,
  Input,
  Modal,
  QinghengRoot,
  SearchInput,
  Segmented,
  StatusDot,
  Tabs,
  Tag,
  Textarea,
  activatePanelById,
  consumePendingToolboxNav,
  deriveShortSlotKeys,
  expectedUrlUser,
  fmtTime,
  getInspectContext,
  matchesPanelIdPrefix,
  mutateSwrCache,
  peekSwrCache,
  platformFetch,
  readSidebarPanelEntries,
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
const EDITOR_DRAFT_CATEGORIES = new Set(['preset', 'skill', 'mcp']);

const FOUNDATION_SKILL_IDS = new Set(['skill-platform-help', 'skill-multimodal-studio']);
const FOUNDATION_PLUGIN_IDS = new Set(
  (Array.isArray(pluginsManifest?.plugins) ? pluginsManifest.plugins : [])
    .filter((p) => p && p.foundation && p.id)
    .map((p) => p.id),
);

const WORKSHOP_CAT_LABELS = {
  app: '业务应用',
  preset: '数字员工',
  skill: '技能',
  mcp: 'MCP 连接器',
  plugin: '工作台插件',
};

const CREATE_ACTION_META = {
  app: { label: '上传业务应用 (.tgz)', testId: 'workshop-upload-app-btn', kind: 'bundle', icon: 'upload' },
  preset: { label: '新建数字员工', testId: 'workshop-create-preset-btn', kind: 'editor', icon: 'plus' },
  skill: { label: '新建技能', testId: 'workshop-create-skill-btn', kind: 'editor', icon: 'plus' },
  mcp: { label: '接入 MCP', testId: 'workshop-create-mcp-btn', kind: 'editor', icon: 'plus' },
  plugin: { label: '上传工作台插件 (.tgz)', testId: 'workshop-upload-plugin-btn', kind: 'bundle', icon: 'upload' },
};

const PUBLISH_SCOPE_OPTIONS = [
  { value: 'public', label: '全员公开（所有员工可见）' },
  { value: 'assigned', label: '指定人员可用（由管理员定向授权）' },
];

const CATEGORY_HELP_TEXT = {
  app: '展示已获授权挂载的独立业务应用，也可点击右上角上传个人标准 .tgz 业务应用包在本人工作台试用或申报共享。',
  preset: '管理平台提供的全能与专项数字员工，也可点击右上角「新建数字员工」零代码组装个人专属助手并申报共享给同事。',
  skill: '按需启停确定性技能，或点击右上角「新建技能」按 agentskills.io 规范编写或导入导出标准技能包；平台默认基础技能收纳在底部折叠区。',
  mcp: '管理平台预置与个人自配的 MCP 连接器（支持 Streamable HTTP / SSE / stdio 与 HTTP 转 MCP），也可点击右上角一键接入并在线联调。',
  plugin: '管理工作台纯离线功能扩展插件，也可点击右上角上传个人 .tgz 插件在本人隔离容器私有安装试用或申报共享（切换或安装后重启工作台生效）。',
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

function resolveMountedAppPanelId(slots, appItem) {
  if (!appItem || !appItem.item) return '';
  const itemKey = String(appItem.item).trim();
  const normTitle = String(appItem.title || '').trim().toLowerCase();
  const aliases = deriveShortSlotKeys(itemKey);
  if (!slots) return itemKey;
  const entries = readSidebarPanelEntries(slots);
  for (const ent of entries) {
    const pid = String((ent && ent.options && ent.options.id) || '').trim();
    if (!pid) continue;
    if (pid === itemKey) return pid;
    const pidAliases = deriveShortSlotKeys(pid);
    for (const alias of aliases) {
      if (matchesPanelIdPrefix(pid, alias) || pidAliases.includes(alias)) {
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
      if (!EDITOR_DRAFT_CATEGORIES.has(category) || !targetId) continue;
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

  // 个人 .tgz 业务应用 / 工作台插件上传、详情查阅与直接上架审批状态
  const [bundleModalCat, setBundleModalCat] = useState(null); // null | 'app' | 'plugin'
  const [bundleFile, setBundleFile] = useState(null);
  const [bundleTitle, setBundleTitle] = useState('');
  const [bundleDesc, setBundleDesc] = useState('');
  const [bundleUploading, setBundleUploading] = useState(false);
  const [bundleError, setBundleError] = useState('');
  const [bundlePreflight, setBundlePreflight] = useState(null);
  const [bundleUploadedItem, setBundleUploadedItem] = useState(null);
  const [inspectBundleItem, setInspectBundleItem] = useState(null);
  const [publishTarget, setPublishTarget] = useState(null);
  const [publishScope, setPublishScope] = useState('public');
  const [publishNote, setPublishNote] = useState('');
  const [publishing, setPublishing] = useState(false);

  const openBundleUpload = useCallback((targetCat, seedItem = null) => {
    setBundleModalCat(targetCat === 'plugin' ? 'plugin' : 'app');
    setBundleFile(null);
    setBundleTitle((seedItem && seedItem.title) || '');
    setBundleDesc((seedItem && seedItem.description) || '');
    setBundleUploading(false);
    setBundleError('');
    setBundlePreflight(null);
    setBundleUploadedItem(null);
  }, []);

  const closeBundleUpload = useCallback(() => {
    setBundleModalCat(null);
    setBundleFile(null);
    setBundleError('');
    setBundlePreflight(null);
    setBundleUploadedItem(null);
  }, []);

  const openPublishModal = useCallback((wsItem) => {
    if (!wsItem || !wsItem.id) return;
    setPublishTarget(wsItem);
    setPublishScope('public');
    setPublishNote('');
    setPublishing(false);
  }, []);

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
      .filter((x) => x && x.category === 'plugin' && x.item && x.enabled !== false)
      .map((x) => x.item);
  }, []);

  const applyWorkshopPayload = useCallback((wsRes) => {
    if (!wsRes) return;
    setWorkshopItems(Array.isArray(wsRes.items) ? wsRes.items : []);
    setPubRequests(Array.isArray(wsRes.publish_requests) ? wsRes.publish_requests : []);
  }, []);

  const loadAll = useCallback(
    async (silent = false, forceNetwork = silent) => {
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
              force: Boolean(forceNetwork),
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
              force: Boolean(forceNetwork),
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
        const errMsg = errs.length ? errs.join('；') : '';
        setLoadError(errMsg);
        if (errMsg && !silent && forceNetwork && toast) {
          toast(errMsg, 'danger');
        }
      } finally {
        setLoading(false);
      }
    },
    [applyCatalogPayload, applyWorkshopPayload, toast],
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
    const applyNavigateDetail = (detail) => {
      if (!detail || typeof detail !== 'object') return;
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
        setCatTab(VALID_CAT_TABS.has(detail.category) ? detail.category : 'preset');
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
    const onNavigateToolbox = (ev) => {
      consumePendingToolboxNav();
      applyNavigateDetail((ev && ev.detail) || {});
    };
    const pendingNav = consumePendingToolboxNav();
    if (pendingNav) {
      applyNavigateDetail(pendingNav);
    }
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
        inspectActive ||
        !item ||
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
                  : item.category === 'app'
                    ? '该业务应用为默认开启项。停用后将从左侧「工具箱 ›」菜单隐藏，您的授权保留不变，随时可在此重新开启。'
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
        if (
          item.category === 'plugin' ||
          (item.category === 'app' &&
            Boolean(item.spec && (item.spec.hasHostService || item.spec.requiresHostBoot)))
        ) {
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
        const sp = (ws && ws.spec) || {};
        const needsRestart =
          ws.category === 'plugin' ||
          (ws.category === 'app' && Boolean(sp.has_host_service || sp.requires_host_boot));
        if (needsRestart) {
          setPluginPendingRestart(true);
        }
        if (inspectBundleItem && inspectBundleItem.id === ws.id) {
          setInspectBundleItem(null);
        }
        await runtimeBus.refresh(true, ws.category === 'preset' ? { deleteSlug: ws.slug } : {});
        await loadAll(true);
        if (toast) {
          toast(
            needsRestart
              ? `已删除「${ws.title}」，点击顶部重启工作台后将彻底卸载本地包`
              : `已删除「${ws.title}」`,
          );
        }
      } catch (err) {
        if (toast) toast(err.message || '删除失败', 'danger');
      }
    },
    [confirm, inspectBundleItem, loadAll, toast],
  );

  const handleUploadPersonalBundle = useCallback(async () => {
    if (!bundleModalCat) return;
    if (!bundleFile) {
      setBundleError('请先选择标准 .tgz 扩展包文件');
      return;
    }
    setBundleUploading(true);
    setBundleError('');
    setBundlePreflight(null);
    setBundleUploadedItem(null);
    try {
      await warmSession(PBASE);
      const fd = new FormData();
      fd.append('file', bundleFile);
      fd.append('category', bundleModalCat);
      if (bundleTitle.trim()) fd.append('title', bundleTitle.trim());
      if (bundleDesc.trim()) fd.append('description', bundleDesc.trim());
      const resp = await fetch(`${PBASE}/api/workshop/bundles`, {
        method: 'POST',
        credentials: 'same-origin',
        body: fd,
      });
      const data = await resp.json().catch(() => ({}));
      if (data && data.preflight) {
        setBundlePreflight(data.preflight);
      }
      if (!resp.ok) {
        throw new Error((data && data.error) || `上传失败（HTTP ${resp.status}）`);
      }
      const created = data && data.item ? data.item : null;
      setBundleUploadedItem(created);
      const sp = (created && created.spec) || {};
      const needsRestart =
        !sp.has_service &&
        (bundleModalCat === 'plugin' || Boolean(sp.has_host_service || sp.requires_host_boot));
      if (needsRestart) {
        setPluginPendingRestart(true);
      }
      await runtimeBus.refresh(true);
      await loadAll(true);
      if (toast && created) {
        toast(
          sp.has_service
            ? `「${created.title}」已通过 8 项预检，含独立后端服务，请点击申请上架由管理员审批启动`
            : needsRestart
              ? `「${created.title}」已通过 8 项预检并写入个人隔离空间，重启工作台后生效`
              : `「${created.title}」已通过 8 项预检并热挂载至您的个人工作台`,
        );
      }
    } catch (err) {
      setBundleError((err && err.message) || '上传或预检失败');
    } finally {
      setBundleUploading(false);
    }
  }, [bundleDesc, bundleFile, bundleModalCat, bundleTitle, loadAll, toast]);

  const handleSubmitDirectPublish = useCallback(async () => {
    if (!publishTarget || !publishTarget.id) return;
    setPublishing(true);
    try {
      await platformFetch(PBASE, '/api/workshop/publish-requests', {
        method: 'POST',
        body: {
          workshop_item_id: publishTarget.id,
          target_scope: publishScope || 'public',
          note: publishNote.trim(),
        },
      });
      const titleText = publishTarget.title || publishTarget.slug;
      setPublishTarget(null);
      await loadAll(true);
      if (toast) toast(`已提交「${titleText}」的上架审核申请`);
    } catch (err) {
      if (toast) toast((err && err.message) || '提交审核失败', 'danger');
    } finally {
      setPublishing(false);
    }
  }, [loadAll, publishNote, publishScope, publishTarget, toast]);

  const triggerCreateAction = useCallback(
    (targetCat) => {
      const meta = CREATE_ACTION_META[targetCat];
      if (!meta) return;
      if (meta.kind === 'bundle') {
        openBundleUpload(targetCat);
      } else {
        setEditorState({ category: targetCat, item: null });
      }
    },
    [openBundleUpload],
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
      app: catCount('app') + wsCount('app'),
      preset: catCount('preset') + wsCount('preset'),
      skill: catCount('skill') + wsCount('skill'),
      mcp: catCount('mcp') + wsCount('mcp'),
      plugin: catCount('plugin') + wsCount('plugin'),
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
    const q = searchQ.trim().toLowerCase();
    return workshopItems.filter((w) => {
      if (w.category !== catTab) return false;
      if (!q) return true;
      return `${w.title || ''} ${w.description || ''} ${w.slug || ''}`.toLowerCase().includes(q);
    });
  }, [workshopItems, catTab, searchQ]);

  const { mainPlatformItems, foldedFoundationItems, shownWorkshopItems } = useMemo(() => {
    const rawPlatform = sourceFilter !== 'mine' ? filteredPlatform : [];
    const rawWorkshop = sourceFilter !== 'platform' ? filteredWorkshop : [];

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
        shownWorkshopItems: rawWorkshop,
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
    if (sourceFilter === 'platform') return [];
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
    if (!EDITOR_DRAFT_CATEGORIES.has(catTab) || sourceFilter === 'platform') return [];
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
                <div className="q-preflight-checks-grid" data-testid="workshop-preflight-8checks">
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
                    icon={createAction.icon || 'plus'}
                    data-testid={createAction.testId}
                    onClick={() => triggerCreateAction(catTab)}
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
                { value: 'skill', label: '技能', count: loading ? null : countsByCat.skill, testId: 'tab-skill' },
                { value: 'mcp', label: 'MCP 连接器', count: loading ? null : countsByCat.mcp, testId: 'tab-mcp' },
                { value: 'plugin', label: '工作台插件', count: loading ? null : countsByCat.plugin, testId: 'tab-plugin' },
              ]}
            />

            <div className="q-tb-toolbar">
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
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
                {catTab === 'plugin' && !loading ? (
                  <span className="q-subtle" style={{ fontSize: 12.5 }}>
                    {`平台插件已启用 ${enabledPluginStats.enabledCount} / ${enabledPluginStats.totalCount}`}
                  </span>
                ) : null}
              </div>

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
                    void loadAll(false, true);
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

            {(catTab === 'plugin' || catTab === 'app') && pluginPendingRestart ? (
              <InlineNotice
                tone="brand"
                testId="plugin-restart-notice"
                title="工作台扩展插件变更已保存，将在重启工作台后加载或卸载生效"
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
                已保存的历史对话与资料库文档不受影响；您可按需继续调整扩展后再统一重启。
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
                sourceFilter === 'mine'
                  ? `暂无自建${WORKSHOP_CAT_LABELS[catTab] || '能力'}`
                  : catTab === 'app'
                    ? '暂未授权独立业务应用'
                    : '暂无匹配能力'
              }
              emptyDesc={
                sourceFilter === 'mine'
                  ? catTab === 'app' || catTab === 'plugin'
                    ? '点击右上角上传符合 8 项离线预检的标准 .tgz 扩展包，纯实例包可立即在本人工作台试用，成熟后可申请上架共享。'
                    : '点击右上角按钮创建个人专属能力，保存后在本人对话中立即可用；试用成熟后可申报共享给同事。'
                  : catTab === 'app'
                    ? '管理员在运营管理台为您授权业务应用后将展示在此处；您也可点击右上角上传个人 .tgz 应用包试用。'
                    : '您可以调整搜索关键字或切换来源筛选。'
              }
              emptyAction={
                createAction && sourceFilter === 'mine' && !inspectActive ? (
                  <Button
                    variant="primary"
                    icon={createAction.icon || 'plus'}
                    onClick={() => triggerCreateAction(catTab)}
                  >
                    {createAction.label}
                  </Button>
                ) : null
              }
              onSelectItem={(it) => setDrawerItemId(it.item)}
              onToggleItem={handleToggleItem}
              onOpenApp={handleOpenApp}
              onEditWorkshop={(ws) => {
                if (ws.category === 'app' || ws.category === 'plugin') {
                  setInspectBundleItem(ws);
                } else {
                  setEditorState({ category: ws.category, item: ws });
                }
              }}
              onInspectBundle={(ws) => setInspectBundleItem(ws)}
              onPublishWorkshop={openPublishModal}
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
        inspectActive={inspectActive}
        pluginPendingRestart={pluginPendingRestart}
        restartingInstance={restartingInstance}
        onRestartInstance={handleRestartInstance}
        onOpenApp={handleOpenApp}
        onClose={() => setDrawerItemId(null)}
        onToggle={handleToggleItem}
      />

      <Modal
        open={Boolean(bundleModalCat)}
        size="m"
        title={bundleModalCat === 'plugin' ? '上传个人工作台插件 (.tgz)' : '上传个人业务应用 (.tgz)'}
        onClose={closeBundleUpload}
        testId="ws-bundle-upload-modal"
        footer={
          bundleUploadedItem ? (
            <>
              <Button variant="ghost" onClick={closeBundleUpload}>
                完成关闭
              </Button>
              {bundleModalCat === 'app' &&
              bundleUploadedItem.spec &&
              !bundleUploadedItem.spec.has_service &&
              !bundleUploadedItem.spec.has_host_service &&
              !bundleUploadedItem.spec.requires_host_boot ? (
                <Button
                  variant="secondary"
                  icon="external"
                  data-testid="ws-bundle-open-now-btn"
                  onClick={() => {
                    const target = bundleUploadedItem;
                    closeBundleUpload();
                    handleOpenApp({
                      item: (target.spec && target.spec.package_name) || target.slug,
                      title: target.title,
                      category: 'app',
                    });
                  }}
                >
                  立即打开试用
                </Button>
              ) : null}
              <Button
                variant="primary"
                icon="send"
                data-testid="ws-bundle-submit-publish-btn"
                onClick={() => {
                  const target = bundleUploadedItem;
                  closeBundleUpload();
                  openPublishModal(target);
                }}
              >
                立即申请上架
              </Button>
            </>
          ) : (
            <>
              <Button variant="ghost" onClick={closeBundleUpload}>
                取消
              </Button>
              <Button
                variant="primary"
                icon="upload"
                busy={bundleUploading}
                disabled={!bundleFile || bundleUploading}
                data-testid="ws-bundle-upload-submit"
                onClick={() => void handleUploadPersonalBundle()}
              >
                {bundleUploading ? '正在执行 8 项预检…' : '执行 8 项预检并上传'}
              </Button>
            </>
          )
        }
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <Field
            label="标准 DSH 扩展包 (.tgz)"
            required
            helpTip="必须遵循标准 package.json（dsh.kind='plugin'）与 cordis.patch.yml 规范，并一次性通过全部 8 项离线与容器形态预检。纯前端/纯实例包立即在本人工作台隔离私有使用；含独立后端容器（service/）的全栈应用需管理员审批上架后启动。"
          >
            <div
              style={{
                border: '1px solid var(--q-line-strong)',
                borderRadius: 'var(--q-r-md)',
                padding: '14px 16px',
                background: 'var(--q-surface-1)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 12,
                flexWrap: 'wrap',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                <Icon name="file" size={16} />
                <span style={{ fontSize: 13, fontWeight: 500 }} className="q-nowrap">
                  {bundleFile ? bundleFile.name : '请选择标准 .tgz / .tar.gz 压缩包'}
                </span>
              </div>
              <label style={{ display: 'inline-block' }}>
                <input
                  type="file"
                  accept=".tgz,.tar.gz,.gz"
                  disabled={bundleUploading}
                  style={{ display: 'none' }}
                  data-testid="ws-bundle-file-input"
                  onChange={(e) => {
                    const f = e.target && e.target.files && e.target.files[0];
                    if (f) {
                      setBundleFile(f);
                      setBundleError('');
                      setBundlePreflight(null);
                      setBundleUploadedItem(null);
                    }
                    e.target.value = '';
                  }}
                />
                <span className="q-btn q-btn--secondary q-btn--sm" style={{ cursor: 'pointer' }}>
                  {bundleFile ? '重新选择' : '选择文件'}
                </span>
              </label>
            </div>
          </Field>

          <div className="q-form-grid" style={{ gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' }}>
            <Field label="自定义展示名称（选填）" helpTip="留空将自动读取包内 package.json / dsh.market.title。">
              <Input
                value={bundleTitle}
                onChange={(e) => setBundleTitle(e.target.value)}
                placeholder="留空自动读取包名"
                data-testid="ws-bundle-title-input"
              />
            </Field>
            <Field label="简介说明（选填）">
              <Input
                value={bundleDesc}
                onChange={(e) => setBundleDesc(e.target.value)}
                placeholder="留空自动读取包内描述"
                data-testid="ws-bundle-desc-input"
              />
            </Field>
          </div>

          {bundleError ? (
            <InlineNotice tone="danger" title="上传校验未通过" testId="ws-bundle-error">
              {bundleError}
            </InlineNotice>
          ) : null}

          {bundleUploadedItem ? (
            <InlineNotice
              tone={bundleUploadedItem.spec && bundleUploadedItem.spec.has_service ? 'warn' : 'brand'}
              title={
                bundleUploadedItem.spec && bundleUploadedItem.spec.has_service
                  ? '已通过 8 项预检（含独立后端服务，需管理员审批启动）'
                  : bundleModalCat === 'plugin' ||
                      (bundleUploadedItem.spec &&
                        (bundleUploadedItem.spec.has_host_service ||
                          bundleUploadedItem.spec.requires_host_boot))
                    ? '已通过 8 项预检并保存至个人隔离空间（重启工作台后加载）'
                    : '已通过 8 项预检并热挂载至您的个人工作台'
              }
              testId="ws-bundle-success"
            >
              {bundleUploadedItem.spec && bundleUploadedItem.spec.has_service
                ? '为保障宿主机容器隔离安全，普通员工不直接启动全栈后端容器。请点击下方「立即申请上架」，由管理员在运营管理台一键审批发布。'
                : '该扩展包当前仅在您本人的隔离工作台可见，不写入平台共享软件源；试用验证满意后可随时申请上架共享给同事。'}
            </InlineNotice>
          ) : null}

          {bundlePreflight && Array.isArray(bundlePreflight.checks) ? (
            <div
              data-testid="ws-bundle-preflight-report"
              style={{
                border: '1px solid var(--q-line)',
                borderRadius: 'var(--q-r-md)',
                padding: 10,
                background: 'var(--q-surface-1)',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
                maxHeight: 240,
                overflowY: 'auto',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 12.5 }}>
                <span style={{ fontWeight: 600 }}>8 项离线与容器形态预检诊断</span>
                <StatusDot
                  tone={bundlePreflight.passed ? 'ok' : 'danger'}
                  label={bundlePreflight.passed ? '全部通过' : '存在阻断项'}
                />
              </div>
              {bundlePreflight.checks.map((chk) => (
                <div
                  key={chk.id}
                  style={{
                    padding: '6px 8px',
                    borderRadius: 'var(--q-r-sm)',
                    background: 'var(--q-surface-0)',
                    border: '1px solid var(--q-line)',
                    fontSize: 12,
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
                    <div className="q-muted" style={{ marginTop: 3, lineHeight: 1.45 }}>
                      {chk.detail}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </Modal>

      <Modal
        open={Boolean(inspectBundleItem)}
        size="m"
        title={(inspectBundleItem && inspectBundleItem.title) || '个人扩展包详情'}
        onClose={() => setInspectBundleItem(null)}
        testId="ws-bundle-detail-modal"
        footer={
          inspectBundleItem ? (
            <>
              <Button variant="ghost" onClick={() => setInspectBundleItem(null)}>
                关闭
              </Button>
              <Button
                variant="secondary"
                icon="upload"
                onClick={() => {
                  const target = inspectBundleItem;
                  setInspectBundleItem(null);
                  openBundleUpload(target.category, target);
                }}
              >
                重新上传新版本
              </Button>
              {inspectBundleItem.category === 'app' &&
              inspectBundleItem.status !== 'banned' &&
              inspectBundleItem.spec &&
              !inspectBundleItem.spec.has_service &&
              !inspectBundleItem.spec.has_host_service &&
              !inspectBundleItem.spec.requires_host_boot ? (
                <Button
                  variant="secondary"
                  icon="external"
                  onClick={() => {
                    const target = inspectBundleItem;
                    setInspectBundleItem(null);
                    handleOpenApp({
                      item: (target.spec && target.spec.package_name) || target.slug,
                      title: target.title,
                      category: 'app',
                    });
                  }}
                >
                  打开工作台
                </Button>
              ) : null}
              {inspectBundleItem.status !== 'banned' ? (
                <Button
                  variant="primary"
                  icon="send"
                  onClick={() => {
                    const target = inspectBundleItem;
                    setInspectBundleItem(null);
                    openPublishModal(target);
                  }}
                >
                  申请上架
                </Button>
              ) : null}
            </>
          ) : null
        }
      >
        {inspectBundleItem ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <Tag>{WORKSHOP_CAT_LABELS[inspectBundleItem.category] || '扩展包'}</Tag>
              {inspectBundleItem.spec && inspectBundleItem.spec.package_name ? (
                <Tag>{inspectBundleItem.spec.package_name}</Tag>
              ) : null}
              {inspectBundleItem.spec && inspectBundleItem.spec.version ? (
                <Tag>{`v${inspectBundleItem.spec.version}`}</Tag>
              ) : null}
              <Tag>
                {inspectBundleItem.spec && inspectBundleItem.spec.has_service
                  ? '含独立后端 · 需审批上架'
                  : inspectBundleItem.category === 'plugin' ||
                      (inspectBundleItem.spec &&
                        (inspectBundleItem.spec.has_host_service ||
                          inspectBundleItem.spec.requires_host_boot))
                    ? '隔离容器私有安装 · 重启生效'
                    : '纯前端热挂载 · 仅本人可用'}
              </Tag>
            </div>
            <div className="q-prose" style={{ fontSize: 13 }}>
              <p style={{ margin: 0 }}>{inspectBundleItem.description || '暂无简介说明。'}</p>
            </div>
            {Array.isArray(inspectBundleItem.spec && inspectBundleItem.spec.preflight_summary) &&
            inspectBundleItem.spec.preflight_summary.length > 0 ? (
              <div
                style={{
                  border: '1px solid var(--q-line)',
                  borderRadius: 'var(--q-r-md)',
                  padding: 10,
                  background: 'var(--q-surface-1)',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 6,
                  maxHeight: 240,
                  overflowY: 'auto',
                }}
              >
                <div style={{ fontWeight: 600, fontSize: 12.5 }}>上传时 8 项预检摘要</div>
                {inspectBundleItem.spec.preflight_summary.map((chk, idx) => (
                  <div
                    key={chk.id || idx}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 8,
                      padding: '5px 8px',
                      borderRadius: 'var(--q-r-sm)',
                      background: 'var(--q-surface-0)',
                      border: '1px solid var(--q-line)',
                      fontSize: 12,
                    }}
                  >
                    <span>{chk.title}</span>
                    <StatusDot
                      tone={chk.status === 'pass' ? 'ok' : chk.status === 'warn' ? 'warn' : 'danger'}
                      label={chk.status === 'pass' ? '通过' : chk.status === 'warn' ? '提示' : '未通过'}
                    />
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
      </Modal>

      <Modal
        open={Boolean(publishTarget)}
        size="s"
        title="申请上架至平台工具箱"
        onClose={() => setPublishTarget(null)}
        testId="toolbox-publish-modal"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPublishTarget(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              busy={publishing}
              onClick={() => void handleSubmitDirectPublish()}
              data-testid="toolbox-publish-submit"
            >
              提交审核
            </Button>
          </>
        }
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {publishTarget ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span style={{ fontWeight: 600, fontSize: 13.5 }}>{publishTarget.title}</span>
              <Tag>{WORKSHOP_CAT_LABELS[publishTarget.category] || publishTarget.category}</Tag>
            </div>
          ) : null}
          <Field label="拟发布可见范围" required helpTip="管理员审批通过后，将按所选可见范围发布至平台工具箱。">
            <Combobox
              value={publishScope}
              onChange={(v) => setPublishScope(v || 'public')}
              options={PUBLISH_SCOPE_OPTIONS}
              placeholder="选择拟发布可见范围"
              testId="toolbox-publish-scope"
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

export function ToolboxPage(props) {
  return (
    <QinghengRoot style={{ height: '100%' }}>
      <ToolboxPageInner {...props} />
    </QinghengRoot>
  );
}
