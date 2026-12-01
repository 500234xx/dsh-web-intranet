import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Avatar,
  Button,
  DropdownMenu,
  EmptyState,
  InlineNotice,
  QinghengRoot,
  SearchInput,
  Segmented,
  StatusDot,
  Tabs,
  Tag,
  platformFetch,
  useConfirm,
  useToast,
} from '@dsh-web/ui';
import { PBASE, resolveCapabilityChar, resolveEmployeeChar } from '../defaults.js';
import { armCapabilityInSession } from '../composer/citationBus.js';
import { runtimeBus } from '../runtimeBus.js';
import { ensureBlankSessionWithPreset } from '../session/startPresetSession.js';
import { WorkshopEditorPage } from '../workshop/WorkshopEditorPage.jsx';
import { CatalogGrid } from './CatalogGrid.jsx';
import { CatalogItemDrawer } from './CatalogItemDrawer.jsx';
import { IntranetMirrorsPanel } from './IntranetMirrorsPanel.jsx';

function expectedUrlUser() {
  if (typeof location === 'undefined') return '';
  const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
  return m ? decodeURIComponent(m[1]) : '';
}

function ToolboxPageInner({ layout, uiWorkspace, sessions, remote }) {
  const confirm = useConfirm();
  const toast = useToast();

  const [tab, setTab] = useState('catalog'); // 'catalog' | 'workshop'
  const [catFilter, setCatFilter] = useState('preset'); // 'preset' | 'skill' | 'mcp' | 'plugin' | 'mirrors'
  const [searchQ, setSearchQ] = useState('');

  const handleMainTabChange = useCallback((nextTab) => {
    setTab(nextTab);
    if (nextTab === 'workshop') {
      setCatFilter((prev) => (prev === 'mirrors' || prev === 'plugin' ? 'preset' : prev));
    }
  }, []);

  const [catalogItems, setCatalogItems] = useState([]);
  const [workshopItems, setWorkshopItems] = useState([]);
  const [pubRequests, setPubRequests] = useState([]);
  const [myOrg, setMyOrg] = useState({});
  const [loading, setLoading] = useState(true);

  const [drawerItemId, setDrawerItemId] = useState(null);
  const [editorState, setEditorState] = useState(null); // { category: 'preset'|'skill'|'mcp', item: obj|null }
  const [togglingSet, setTogglingSet] = useState(() => new Set());
  const [pluginPendingRestart, setPluginPendingRestart] = useState(false);
  const [restartingInstance, setRestartingInstance] = useState(false);

  const loadAll = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [catRes, wsRes] = await Promise.all([
        platformFetch(PBASE, '/api/catalog').catch(() => ({ items: [] })),
        platformFetch(PBASE, '/api/workshop/items').catch(() => ({ items: [], publish_requests: [] })),
      ]);
      const items = Array.isArray(catRes.items) ? catRes.items : [];
      setCatalogItems(items);
      runtimeBus.workbenchPluginIds = items
        .filter((x) => x && x.category === 'plugin' && x.item)
        .map((x) => x.item);
      setWorkshopItems(Array.isArray(wsRes.items) ? wsRes.items : []);
      setPubRequests(Array.isArray(wsRes.publish_requests) ? wsRes.publish_requests : []);
      if (wsRes.my_org) setMyOrg(wsRes.my_org);
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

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
    window.addEventListener('focus', onFocusSync);
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onFocusSync);
    }
    return () => {
      window.removeEventListener('focus', onFocusSync);
      if (typeof document !== 'undefined') {
        document.removeEventListener('visibilitychange', onFocusSync);
      }
    };
  }, [loadAll]);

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

      // 乐观更新，零全页闪烁
      const prevEnabled = Boolean(item.enabled);
      setTogglingSet((prev) => new Set(prev).add(item.item));
      setCatalogItems((prev) =>
        prev.map((row) => (row.item === item.item ? { ...row, enabled: nextEnabled, mine: nextEnabled } : row)),
      );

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
        setCatalogItems((prev) =>
          prev.map((row) => (row.item === item.item ? { ...row, enabled: prevEnabled, mine: prevEnabled } : row)),
        );
        if (toast) toast(err.message || '切换状态失败，请重试', 'danger');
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

  const filteredCatalog = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    return catalogItems.filter((it) => {
      if (it.category !== catFilter) return false;
      if (!q) return true;
      return `${it.title || ''} ${it.description || ''} ${it.item || ''}`.toLowerCase().includes(q);
    });
  }, [catalogItems, catFilter, searchQ]);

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
    const src = tab === 'catalog' ? catalogItems : workshopItems;
    return {
      preset: src.filter((x) => x.category === 'preset').length,
      skill: src.filter((x) => x.category === 'skill').length,
      mcp: src.filter((x) => x.category === 'mcp').length,
      plugin: src.filter((x) => x.category === 'plugin').length,
    };
  }, [tab, catalogItems, workshopItems]);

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
          myOrg={myOrg}
          onBack={() => setEditorState(null)}
          onSaved={async () => {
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
            {tab === 'workshop' ? (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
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
              </div>
            ) : null}
          </div>

          <Tabs
            value={tab}
            onChange={handleMainTabChange}
            testId="toolbox-main-tabs"
            items={[
              { value: 'catalog', label: '能力广场', count: catalogItems.length, testId: 'tab-catalog' },
              { value: 'workshop', label: '我的工坊', count: workshopItems.length, testId: 'tab-workshop' },
            ]}
          />

          <div className="q-tb-toolbar">
            <Segmented
              value={catFilter}
              onChange={setCatFilter}
              testId="toolbox-category-seg"
              items={
                tab === 'catalog'
                  ? [
                      { value: 'preset', label: '数字员工', count: countsByCat.preset, testId: 'seg-preset' },
                      { value: 'skill', label: '技能', count: countsByCat.skill, testId: 'seg-skill' },
                      { value: 'mcp', label: '扩展工具连接器', count: countsByCat.mcp, testId: 'seg-mcp' },
                      { value: 'plugin', label: '工作台插件', count: countsByCat.plugin, testId: 'seg-plugin' },
                      { value: 'mirrors', label: '内网软件源', testId: 'toolbox-tab-mirrors' },
                    ]
                  : [
                      { value: 'preset', label: '数字员工', count: countsByCat.preset, testId: 'seg-preset' },
                      { value: 'skill', label: '技能', count: countsByCat.skill, testId: 'seg-skill' },
                      { value: 'mcp', label: '扩展工具连接器', count: countsByCat.mcp, testId: 'seg-mcp' },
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

          {tab === 'catalog' ? (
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
              {filteredWorkshop.length === 0 ? (
                <EmptyState
                  icon="toolbox"
                  title={`暂无自建${catFilter === 'preset' ? '数字员工' : catFilter === 'skill' ? '办公技能' : '扩展工具连接器'}`}
                  desc="点击右上角按钮创建个人专属数字员工、技能或扩展工具连接器，保存后在本人对话中立即可用；试用成熟后可申请上架共享给部门同事。"
                  action={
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
                          <Tag>{r.target_scope === 'company' ? '本单位' : '本部门'}</Tag>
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
