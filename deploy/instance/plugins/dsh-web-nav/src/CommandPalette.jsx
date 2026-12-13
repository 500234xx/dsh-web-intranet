import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as Slots from '@deepseek-ai/dsh-client-ui-slots';
import {
  Icon,
  QinghengRoot,
  activatePanelById,
  instanceApiUrl,
  peekSwrCache,
  platformFetch,
  stripPtcSuffix,
  swrFetch,
} from '@dsh-web/ui';
import { PBASE, useIdentity } from './identity.js';

const SWR_RUNTIME_KEY = 'cmdk:runtime-state';
const SWR_CATALOG_KEY = 'toolbox:catalog';
const SWR_RECENT_FILES_KEY = 'cmdk:recent-files';

const FORMAL_OFFICE_EXTS = new Set([
  '.docx',
  '.xlsx',
  '.pptx',
  '.pdf',
  '.ofd',
  '.doc',
  '.xls',
  '.ppt',
  '.csv',
  '.txt',
  '.md',
]);
const PROCESS_META_EXTS = new Set(['.json', '.jsonl', '.log']);
const HIDDEN_DATABASE_SUFFIXES = [
  '.db',
  '.sqlite',
  '.sqlite3',
  '.db-wal',
  '.db-shm',
  '.db-journal',
  '.sqlite-wal',
  '.sqlite-shm',
  '.sqlite-journal',
  '.sqlite3-wal',
  '.sqlite3-shm',
  '.sqlite3-journal',
];
const PROCESS_META_NAMES = new Set(['agents.md', 'claude.md']);

function isHiddenDatabaseFile(file) {
  const rel = String(file?.relPath || file?.name || file?.title || '').trim().toLowerCase();
  return Boolean(rel && HIDDEN_DATABASE_SUFFIXES.some((sfx) => rel.endsWith(sfx)));
}

function recentFilePriorityRank(file) {
  const nameLower = String(file?.name || file?.title || '').trim().toLowerCase();
  const ext = String(file?.ext || '').trim().toLowerCase();
  if (PROCESS_META_NAMES.has(nameLower) || PROCESS_META_EXTS.has(ext)) return 2;
  if (FORMAL_OFFICE_EXTS.has(ext)) return 0;
  return 1;
}

export function deriveShortSlotKeys(pkgKey) {
  if (!pkgKey) return [];
  const raw = String(pkgKey).trim();
  if (!raw) return [];
  const withoutSubpath = raw.replace(/\/.*$/, '');
  const out = new Set();
  for (const seed of [raw, withoutSubpath]) {
    if (!seed) continue;
    const unscoped = seed.replace(/^@[^/]+\//, '');
    const noWeb = unscoped.replace(/^dsh-web-/, '');
    const noDsh = noWeb.replace(/^dsh-/, '');
    for (const cand of [seed, unscoped, noWeb, noDsh]) {
      if (!cand) continue;
      out.add(cand);
      const strippedSuffix = cand.replace(/-(?:desktop|panel|app|workbench)$/i, '');
      if (strippedSuffix) out.add(strippedSuffix);
    }
  }
  return [...out];
}

function findNextEnabledIndex(items, fromIdx, step) {
  const n = items.length;
  if (!n) return 0;
  for (let k = 1; k <= n; k += 1) {
    const idx = (fromIdx + step * k + n * 2) % n;
    if (!items[idx]?.disabled) return idx;
  }
  return 0;
}

export function CommandPalette({ slots, layout, shortcuts }) {
  const { me, publicConfig, inspectCtx } = useIdentity();
  const inspectActive = Boolean(inspectCtx?.active);
  const isAdmin = Boolean(
    (me && (me.is_admin || (Array.isArray(me.roles) && me.roles.includes('platform-admin')))) ||
      (publicConfig && publicConfig.is_admin),
  );

  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const openRef = useRef(false);
  openRef.current = open;

  const [runtimeData, setRuntimeData] = useState(() => peekSwrCache(SWR_RUNTIME_KEY) || null);
  const [runtimeLoading, setRuntimeLoading] = useState(() => !peekSwrCache(SWR_RUNTIME_KEY));
  const [catalogData, setCatalogData] = useState(() => peekSwrCache(SWR_CATALOG_KEY) || null);
  const [recentFiles, setRecentFiles] = useState(() => peekSwrCache(SWR_RECENT_FILES_KEY) || []);

  const refreshData = useCallback(() => {
    if (!peekSwrCache(SWR_RUNTIME_KEY)) setRuntimeLoading(true);
    void swrFetch(
      SWR_RUNTIME_KEY,
      async () => {
        const r = await fetch(instanceApiUrl('api/dsh-web-market/runtime-state'), {
          credentials: 'same-origin',
        });
        if (!r.ok) throw new Error('runtime-state failed');
        return r.json();
      },
      20000,
      { onRevalidate: setRuntimeData },
    )
      .then((d) => {
        if (d) setRuntimeData(d);
      })
      .catch(() => {})
      .finally(() => {
        setRuntimeLoading(false);
      });

    void swrFetch(
      SWR_CATALOG_KEY,
      () => platformFetch(PBASE, '/api/catalog'),
      30000,
      { onRevalidate: setCatalogData },
    )
      .then((d) => {
        if (d) setCatalogData(d);
      })
      .catch(() => {});

    void swrFetch(
      SWR_RECENT_FILES_KEY,
      async () => {
        const r = await fetch(instanceApiUrl('api/dsh-web-library/files'), {
          credentials: 'same-origin',
        });
        if (!r.ok) throw new Error('library files failed');
        const body = await r.json();
        return Array.isArray(body?.items) ? body.items.slice(0, 30) : [];
      },
      15000,
      { onRevalidate: setRecentFiles },
    )
      .then((items) => {
        if (Array.isArray(items)) setRecentFiles(items);
      })
      .catch(() => {});
  }, []);

  // 注册原生快捷键 Ctrl/Cmd + K 并附 keydown 兜底（严格避开中文输入法 IME 组合态）
  useEffect(() => {
    let disposeShortcut = () => {};
    if (shortcuts && typeof shortcuts.register === 'function') {
      try {
        disposeShortcut = shortcuts.register({
          id: 'workbench.commandPalette',
          label: () => '全局指令面板',
          aliases: ['command palette', 'search', '指令面板'],
          defaults: {
            'desktop:macos': { code: 'KeyK', modifiers: ['primary'] },
            'desktop:windows': { code: 'KeyK', modifiers: ['primary'] },
            'desktop:linux': { code: 'KeyK', modifiers: ['primary'] },
            'web:macos': { code: 'KeyK', modifiers: ['primary'] },
            'web:windows': { code: 'KeyK', modifiers: ['primary'] },
          },
          regions: ['page', 'editable'],
          resolve: () => ({
            status: 'handled',
            run: () => {
              setOpen((prev) => !prev);
            },
          }),
        });
      } catch {
        // fallback handled by keydown listener below
      }
    }

    const onKeyDown = (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (
        (e.metaKey || e.ctrlKey) &&
        !e.altKey &&
        !e.shiftKey &&
        String(e.key || '').toLowerCase() === 'k'
      ) {
        e.preventDefault();
        e.stopPropagation();
        setOpen((prev) => !prev);
      } else if (e.key === 'Escape' && openRef.current) {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
      }
    };

    const onCustomOpen = () => setOpen(true);

    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('dsh:open-command-palette', onCustomOpen);
    return () => {
      disposeShortcut();
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('dsh:open-command-palette', onCustomOpen);
    };
  }, [shortcuts]);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    refreshData();
    const t = setTimeout(() => {
      if (inputRef.current) inputRef.current.focus();
    }, 20);
    return () => clearTimeout(t);
  }, [open, refreshData]);

  const allItems = useMemo(() => {
    const entries = [];

    // 1. 快捷办公指令与核心导航
    if (!inspectActive) {
      entries.push({
        id: 'act:meeting-minutes',
        group: '快捷动作',
        icon: 'recordCircle',
        title: '记录会议（实时防丢录音 / 上传音频 / 声纹分离转纪要）',
        subtitle: '现场分片防丢录音或上传会议音频，多人声纹分离并一键生成可编辑 .docx 正式会议纪要',
        keywords: '记录会议 会议纪要 录音 转写 声纹 音频 minutes audio',
        run: async () => {
          activatePanelById(layout, null);
          if (typeof window.__dshStartPresetSession === 'function') {
            await window.__dshStartPresetSession('standard').catch(() => {});
          }
          setTimeout(() => {
            window.dispatchEvent(new CustomEvent('dsh:open-meeting-minutes'));
          }, 80);
        },
      });
      entries.push({
        id: 'act:feedback',
        group: '快捷动作',
        icon: 'feedback',
        title: '提交问题反馈 / 查看历史回复',
        subtitle: '自动附带当前会话与数字员工上下文，直达平台运维团队',
        keywords: '问题反馈 报错 建议 回复 feedback bug',
        run: () => {
          window.dispatchEvent(new CustomEvent('dsh:open-feedback'));
        },
      });
    }

    entries.push(
      {
        id: 'nav:library',
        group: '工作台导航',
        icon: 'book',
        title: '打开个人资料库',
        subtitle: '多级文件夹、Word/Excel 实时在线编辑、PPT/PDF/OFD 高保真逐页版式预览与 7 天回收站',
        keywords: '资料库 文件 文档 回收站 ofd word excel ppt library',
        run: () => activatePanelById(layout, 'dsh-web-library'),
      },
      {
        id: 'nav:schedules',
        group: '工作台导航',
        icon: 'clock',
        title: '打开定时任务',
        subtitle: '查看、创建与管理自动化定时执行任务，支持实例休眠期按时唤醒执行',
        keywords: '定时任务 计划任务 自动化 定时执行 schedule cron',
        run: () => activatePanelById(layout, 'schedules'),
      },
      {
        id: 'nav:memory',
        group: '工作台导航',
        icon: 'spark',
        title: '管理个人记忆',
        subtitle: '查看、新增与编辑跨会话个人长期记忆及记忆时间线',
        keywords: '个人记忆 长期记忆 记忆时间线 偏好 memory',
        run: () => {
          window.dispatchEvent(new CustomEvent('dsh:open-settings', { detail: { section: 'memory' } }));
        },
      },
      ...(isAdmin
        ? [
            {
              id: 'nav:ops-admin',
              group: '工作台导航',
              icon: 'sliders',
              title: '打开运营管理台',
              subtitle: '进入平台运营管理台：模型路由配置、能力目录与上架审批、用户与权限及会话巡检审计',
              keywords: '运营管理台 管理后台 运维 模型路由 审计 用户权限 ops admin',
              run: () => {
                window.open('/services/platform/ops', '_blank', 'noopener,noreferrer');
              },
            },
          ]
        : []),
      {
        id: 'nav:toolbox-catalog',
        group: '工具箱',
        icon: 'toolbox',
        title: '打开工具箱 · 能力目录',
        subtitle: '集中管理数字员工、通用技能、连接器与 16 款工作台插件开关及演示文档',
        keywords: '工具箱 能力目录 插件 技能 连接器 toolbox catalog',
        run: () => {
          activatePanelById(layout, 'dsh-web-market');
          setTimeout(() => {
            window.dispatchEvent(
              new CustomEvent('dsh:navigate-toolbox', { detail: { tab: 'catalog' } }),
            );
          }, 40);
        },
      },
      {
        id: 'nav:workshop',
        group: '工具箱',
        icon: 'spark',
        title: '打开工具箱 · 我的工坊',
        subtitle: '零代码组装个人专属数字员工、编写技能与申报共享',
        keywords: '我的工坊 自建数字员工 技能 workshop',
        run: () => {
          activatePanelById(layout, 'dsh-web-market');
          setTimeout(() => {
            window.dispatchEvent(
              new CustomEvent('dsh:navigate-toolbox', { detail: { tab: 'workshop' } }),
            );
          }, 40);
        },
      },
      {
        id: 'nav:service-center',
        group: '工具箱',
        icon: 'code',
        title: '打开工具箱 · 开发者中心（开放接口 / 软件源 / 扩展自测）',
        subtitle: '查看 OpenAPI 3.1 开放接口、离线 pip/npm 软件源与扩展包 7 项离线兼容性自测',
        keywords: '开发者中心 服务中心 开放接口 api 内网软件源 脚手架 preflight developer center',
        run: () => {
          activatePanelById(layout, 'dsh-web-market');
          setTimeout(() => {
            window.dispatchEvent(
              new CustomEvent('dsh:navigate-toolbox', { detail: { tab: 'service-center' } }),
            );
          }, 40);
        },
      },
    );

    // 2. 已安装业务应用（与左侧栏槽位键及标题同源去重，确保每个业务应用仅出现一次且回车精准打开真实面板）
    const seenPanelIds = new Set(['library', 'dsh-web-library', 'dsh-web-market', 'schedules', 'ppt-studio', 'dsh-ppt']);
    const seenAppTitles = new Set();
    const runtimeApps = Array.isArray(runtimeData?.apps) ? runtimeData.apps : [];
    const runtimeAppByAlias = new Map();
    const runtimeAppByTitle = new Map();
    for (const app of runtimeApps) {
      const itemKey = String(app?.item || '').trim();
      if (!itemKey) continue;
      for (const alias of deriveShortSlotKeys(itemKey)) {
        if (!runtimeAppByAlias.has(alias)) {
          runtimeAppByAlias.set(alias, app);
        }
      }
      const normAppTitle = String(app?.title || '').trim().toLowerCase();
      if (normAppTitle && !runtimeAppByTitle.has(normAppTitle)) {
        runtimeAppByTitle.set(normAppTitle, app);
      }
    }

    const matchedAppItems = new Set();
    try {
      const slotEntries = (slots && typeof slots.entries === 'function' && slots.entries('sidebar.panellist')) || [];
      for (const s of slotEntries) {
        const pid = String((s.options && s.options.id) || '').trim();
        if (!pid || seenPanelIds.has(pid)) continue;
        seenPanelIds.add(pid);
        for (const alias of deriveShortSlotKeys(pid)) {
          seenPanelIds.add(alias);
        }
        const rawLabel = String(Slots.resolveSlotLabel(s.options && s.options.label) || pid).trim();
        const matchedApp =
          runtimeAppByAlias.get(pid) ||
          deriveShortSlotKeys(pid).map((k) => runtimeAppByAlias.get(k)).find(Boolean) ||
          runtimeAppByTitle.get(rawLabel.toLowerCase()) ||
          null;
        if (matchedApp?.item) {
          matchedAppItems.add(String(matchedApp.item));
          for (const alias of deriveShortSlotKeys(matchedApp.item)) {
            seenPanelIds.add(alias);
          }
        }
        const label = String(matchedApp?.title || rawLabel).trim();
        const normLabel = label.toLowerCase();
        if (normLabel && seenAppTitles.has(normLabel)) continue;
        if (normLabel) seenAppTitles.add(normLabel);
        const desc = String(matchedApp?.description || '进入已授权挂载的独立业务工作台').trim();
        entries.push({
          id: `app:${pid}`,
          group: '已安装业务应用',
          icon: 'grid',
          title: label,
          subtitle: desc,
          keywords: `${label} ${pid} ${matchedApp?.item || ''} ${desc} 业务应用 工作台 app`,
          run: () => activatePanelById(layout, pid),
        });
      }
    } catch {
      // ignore slot query errors
    }

    for (const app of runtimeApps) {
      const itemKey = String(app?.item || '').trim();
      if (!itemKey || matchedAppItems.has(itemKey) || seenPanelIds.has(itemKey)) continue;
      const aliases = deriveShortSlotKeys(itemKey);
      if (aliases.some((a) => seenPanelIds.has(a))) continue;
      const title = String(app.title || itemKey).trim();
      const normTitle = title.toLowerCase();
      if (normTitle && seenAppTitles.has(normTitle)) continue;
      for (const a of aliases) seenPanelIds.add(a);
      if (normTitle) seenAppTitles.add(normTitle);
      entries.push({
        id: `app-rt:${itemKey}`,
        group: '已安装业务应用',
        icon: 'grid',
        title,
        subtitle: String(app.description || '打开已授权业务应用面板'),
        keywords: `${title} ${itemKey} ${app.description || ''} 业务应用 工作台 app`,
        run: () => activatePanelById(layout, itemKey),
      });
    }

    // 3. 全部已授权数字员工（完全依赖运行时花名册与能力目录，不写死兜底专员）
    const basePresets = Array.isArray(runtimeData?.presets || runtimeData?.roster)
      ? runtimeData.presets || runtimeData.roster
      : [];
    const catPresets = (Array.isArray(catalogData?.items) ? catalogData.items : [])
      .filter((c) => c && c.category === 'preset' && c.enabled !== false && (c.item || c.id))
      .map((c) => ({
        presetId: String((c.spec && c.spec.presetId) || c.item || c.id).replace(/^preset-/, ''),
        title: c.title || c.item || c.id,
        roleTitle: c.description || '',
      }));
    const presets = [...basePresets, ...catPresets];
    const seenPresets = new Set();
    if (presets.length === 0 && runtimeLoading) {
      entries.push({
        id: 'preset:__loading__',
        group: '已授权数字员工（直接新建对话）',
        icon: 'user',
        title: '正在加载已授权数字员工…',
        subtitle: '花名册就绪后自动展示',
        keywords: '数字员工 加载',
        disabled: true,
        run: () => {},
      });
    } else {
      for (const p of presets) {
        const rawPid = String(p?.presetId || '').trim();
        if (!rawPid) continue;
        const baseId = stripPtcSuffix(rawPid);
        if (!baseId || seenPresets.has(baseId)) continue;
        seenPresets.add(baseId);
        const title = String(p.title || (baseId === 'standard' ? '通用助手' : baseId));
        const sub = String(p.roleTitle || p.description || '新建专属数字员工对话');
        entries.push({
          id: `preset:${baseId}`,
          group: '已授权数字员工（直接新建对话）',
          icon: 'user',
          title: `${title}`,
          subtitle: inspectActive ? `${sub}（只读巡检态不可发起新对话）` : `新建对话 · ${sub}`,
          keywords: `${title} ${baseId} ${sub} 数字员工 对话`,
          disabled: inspectActive,
          run: async () => {
            if (inspectActive) return;
            if (typeof window.__dshStartPresetSession === 'function') {
              await window.__dshStartPresetSession(baseId);
            } else {
              activatePanelById(layout, null);
            }
          },
        });
      }
    }

    // 4. 工具箱能力目录项
    const catItems = Array.isArray(catalogData?.items) ? catalogData.items : [];
    for (const c of catItems) {
      const cid = String((c && (c.item || c.id)) || '').trim();
      if (!c || !cid || c.category === 'preset' || c.category === 'app') continue;
      const title = String(c.title || cid);
      const dept = c.owner_dept ? ` · ${c.owner_dept}` : '';
      entries.push({
        id: `cat:${cid}`,
        group: '工具箱能力目录',
        icon: 'toolbox',
        title,
        subtitle: `${c.enabled ? '已启用' : '可启用'}${dept} · ${String(c.description || '').slice(0, 64)}`,
        keywords: `${title} ${cid} ${c.description || ''} ${c.owner_dept || ''}`,
        run: () => {
          activatePanelById(layout, 'dsh-web-market');
          setTimeout(() => {
            window.dispatchEvent(
              new CustomEvent('dsh:navigate-toolbox', {
                detail: { tab: 'catalog', category: c.category, itemId: cid },
              }),
            );
          }, 50);
        },
      });
    }

    // 5. 个人资料库近期文件（正式办公成果排前，过程元数据文件完整保留在后，回车侧栏预览编辑）
    if (Array.isArray(recentFiles)) {
      const orderedFiles = recentFiles
        .filter((f) => !isHiddenDatabaseFile(f))
        .sort((a, b) => {
        const ra = recentFilePriorityRank(a);
        const rb = recentFilePriorityRank(b);
        if (ra !== rb) return ra - rb;
        return Number(b?.updated_ms || 0) - Number(a?.updated_ms || 0);
      });
      for (const f of orderedFiles.slice(0, 24)) {
        const rel = String(f?.relPath || f?.id || '').trim();
        if (!rel) continue;
        const name = String(f.title || f.name || rel.split('/').pop() || rel);
        const ext = String(f.ext || '').toLowerCase();
        entries.push({
          id: `file:${rel}`,
          group: '个人资料库近期文件（侧栏预览编辑）',
          icon: 'file',
          title: name,
          subtitle: `在右侧栏打开 · ${rel}`,
          keywords: `${name} ${rel} ${ext} 文件 预览 编辑`,
          run: async () => {
            if (ext === '.ofd' && typeof window.__dshPreviewOfdInSidebar === 'function') {
              await window.__dshPreviewOfdInSidebar(rel);
              return;
            }
            if (typeof window.__dshOpenNativeFilePreview === 'function') {
              const ok = await window.__dshOpenNativeFilePreview(rel);
              if (ok) return;
            }
            activatePanelById(layout, 'dsh-web-library');
          },
        });
      }
    }

    return entries;
  }, [runtimeData, runtimeLoading, catalogData, recentFiles, slots, layout, inspectActive, isAdmin]);

  const filtered = useMemo(() => {
    const q = String(query || '').trim().toLowerCase();
    if (!q) return allItems.slice(0, 28);
    const terms = q.split(/\s+/).filter(Boolean);
    return allItems
      .filter((item) => {
        const hay = `${item.title} ${item.subtitle} ${item.group} ${item.keywords || ''}`.toLowerCase();
        return terms.every((term) => hay.includes(term));
      })
      .slice(0, 36);
  }, [allItems, query]);

  const navSourceRef = useRef('keyboard');

  useEffect(() => {
    navSourceRef.current = 'keyboard';
    const firstEnabled = filtered.findIndex((item) => !item?.disabled);
    setActiveIndex(firstEnabled >= 0 ? firstEnabled : 0);
  }, [query, filtered]);

  useEffect(() => {
    if (open && listRef.current) {
      listRef.current.scrollTop = 0;
    }
  }, [open, query]);

  useEffect(() => {
    const container = listRef.current;
    if (!open || !container || navSourceRef.current !== 'keyboard') return;
    const firstEnabled = filtered.findIndex((item) => !item?.disabled);
    if (activeIndex <= 0 || activeIndex === firstEnabled) {
      container.scrollTop = 0;
      return;
    }
    const activeEl = container.querySelector(`[data-cmdk-idx="${activeIndex}"]`);
    if (activeEl) {
      const cRect = container.getBoundingClientRect();
      const eRect = activeEl.getBoundingClientRect();
      if (eRect.top < cRect.top + 8) {
        container.scrollTop += eRect.top - cRect.top - 8;
      } else if (eRect.bottom > cRect.bottom - 8) {
        container.scrollTop += eRect.bottom - cRect.bottom + 8;
      }
    }
  }, [open, activeIndex, filtered]);

  const executeItem = useCallback((item) => {
    if (!item || item.disabled) return;
    setOpen(false);
    Promise.resolve(item.run()).catch(() => {});
  }, []);

  const handleInputKeyDown = (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      navSourceRef.current = 'keyboard';
      setActiveIndex((i) => findNextEnabledIndex(filtered, i, 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      navSourceRef.current = 'keyboard';
      setActiveIndex((i) => findNextEnabledIndex(filtered, i, -1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const target = filtered[activeIndex];
      if (target) executeItem(target);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    }
  };

  if (!open) return null;

  // 按分组聚合渲染，同时保持全局索引精确对齐键盘上下键
  const grouped = [];
  const groupMap = new Map();
  filtered.forEach((item, flatIdx) => {
    let bucket = groupMap.get(item.group);
    if (!bucket) {
      bucket = { group: item.group, rows: [] };
      groupMap.set(item.group, bucket);
      grouped.push(bucket);
    }
    bucket.rows.push({ item, flatIdx });
  });

  return (
    <QinghengRoot overlay>
      <div
        className="q-cmdk-scrim"
        data-testid="command-palette-overlay"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget) setOpen(false);
        }}
      >
        <div className="q-cmdk-dialog" role="dialog" aria-modal="true" aria-label="极速指令面板">
          <div className="q-cmdk-search">
            <Icon name="search" size={18} className="q-cmdk-search__icon" />
            <input
              ref={inputRef}
              type="text"
              className="q-cmdk-search__input"
              data-testid="command-palette-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleInputKeyDown}
              placeholder="搜索数字员工、业务应用、工具箱能力、资料库近期文件或快捷动作…"
            />
            <span className="q-cmdk-kbd">ESC</span>
          </div>

          <div ref={listRef} className="q-cmdk-list" role="listbox">
            {grouped.length === 0 ? (
              <div className="q-cmdk-empty">未找到匹配的员工、应用、能力或资料库文件</div>
            ) : (
              grouped.map((g) => (
                <div key={g.group} className="q-cmdk-group">
                  <div className="q-cmdk-group__title">{g.group}</div>
                  {g.rows.map(({ item, flatIdx }) => {
                    const active = flatIdx === activeIndex;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        role="option"
                        aria-selected={active}
                        disabled={item.disabled}
                        className={`q-cmdk-item${active ? ' active' : ''}`}
                        data-cmdk-idx={flatIdx}
                        data-testid={`cmdk-item-${item.id}`}
                        onMouseEnter={() => {
                          if (!item.disabled) {
                            navSourceRef.current = 'pointer';
                            setActiveIndex(flatIdx);
                          }
                        }}
                        onClick={() => executeItem(item)}
                      >
                        <span className="q-cmdk-item__icon">
                          <Icon name={item.icon || 'spark'} size={16} />
                        </span>
                        <span className="q-cmdk-item__body">
                          <span className="q-cmdk-item__title">{item.title}</span>
                          {item.subtitle ? (
                            <span className="q-cmdk-item__sub">{item.subtitle}</span>
                          ) : null}
                        </span>
                        <span className="q-cmdk-item__enter">回车直达</span>
                      </button>
                    );
                  })}
                </div>
              ))
            )}
          </div>

          <div className="q-cmdk-foot">
            <span>上下方向键选择 · 回车立即执行</span>
            <span>快捷键 Ctrl + K / Cmd + K</span>
          </div>
        </div>
      </div>
    </QinghengRoot>
  );
}
