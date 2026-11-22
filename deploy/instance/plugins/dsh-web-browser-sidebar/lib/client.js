// 右侧栏浏览器页签：一对一顶替上游 ui-sidebar-browser。
// fork 自 @deepseek-ai/dsh-client-ui-sidebar-browser（随 dsh 0.2.2-rc.2
// 发行版内的实现），上游升级时对照该包再同步。
// 行为差异（即原 patch-sidebar-browser.py 的改动）：地址栏的目标网址
// 不直接进 iframe，统一包进实例内 Chromium 的 browser/view.html —
// 用户看到的是「实例里那个浏览器」的画面，不是另开一个内嵌站点。
window.__ModuleLoader__.load({
    id: 'dsh-web-browser-sidebar',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');
        const P = require('@deepseek-ai/dsh-client-ui-primitives');
        const { defineStore } = require('@deepseek-ai/dsh-client-store');

        const NS = 'dsh-web-browser-sidebar';
        const BROWSER_ID = 'dsh-web-browser-sidebar';

        // 每个页签一条地址状态（session 作用域 + persist，槽位框架经
        // store.create(scopeKey) 实例化——形状必须是 EngineStoreHandle，
        // 不是一个已实例化的 store，否则 resolveStore 直接抛错）
        const store = defineStore({
            init: () => ({ byTab: {} }),
            persist: 'dsh.web-browser-sidebar.v1',
            actions: {
                navigate: (draft, tabId, url) => {
                    draft.byTab[tabId] = { url };
                },
            },
        });

        const userPrefix = () => {
            const m = location.pathname.match(/^(\/user\/[^/]+\/)/);
            return m ? m[1] : '/';
        };
        // 目标网址 → 实例 Chromium 画面页；空/非 http(s) 原样放行
        const viewUrl = (u) => {
            if (!u || !/^https?:\/\//i.test(u)) return 'about:blank';
            return location.origin + userPrefix() +
                'browser/view.html?url=' + encodeURIComponent(u);
        };
        const navigate = (actions, tabId, raw) => {
            let u = String(raw || '').trim();
            if (!u) return;
            if (!/^[a-z]+:\/\//i.test(u)) u = 'http://' + u;
            actions.navigate(tabId, u);
        };

        function BrowserBody({ useStore, useTabInfo, actions }) {
            const { tab } = useTabInfo();
            const url = useStore((s) => s.byTab[tab.id]?.url || '');
            return jsxs('div', {
                style: { display: 'flex', flexDirection: 'column',
                         height: '100%' },
                children: [
                    jsxs('form', {
                        style: { display: 'flex', gap: 6, padding: 8,
                                 borderBottom:
                                     '1px solid var(--dsh-border, rgba(0,0,0,.1))' },
                        onSubmit: (e) => {
                            e.preventDefault();
                            navigate(actions, tab.id,
                                     e.target.elements.addr.value);
                        },
                        children: [
                            jsx('input', {
                                name: 'addr', key: url, defaultValue: url,
                                placeholder: 'http://…',
                                style: { flex: 1, padding: '4px 10px',
                                         borderRadius: 6,
                                         border: '1px solid var(--dsh-border, rgba(0,0,0,.15))',
                                         fontSize: 13 },
                            }),
                            jsx('button', { type: 'submit', style: {
                                padding: '4px 14px', borderRadius: 6,
                                border: 'none',
                                background: 'var(--dsh-accent, #3c6ef0)',
                                color: '#fff', cursor: 'pointer', fontSize: 13,
                            }, children: '→' }),
                        ],
                    }),
                    jsx('iframe', {
                        src: viewUrl(url),
                        style: { flex: 1, border: 'none',
                                 background: '#fff' },
                        title: 'browser',
                    }),
                ],
            });
        }

        function BrowserTitle({ useStore, useTabInfo }) {
            const { tab } = useTabInfo();
            const url = useStore((s) => s.byTab[tab.id]?.url || '');
            let host = '';
            try { host = url ? new URL(url).host : ''; } catch {}
            return jsx('span', {
                style: { overflow: 'hidden', textOverflow: 'ellipsis',
                         whiteSpace: 'nowrap', fontSize: 12 },
                children: host || '浏览器',
            });
        }

        exports.inject =
            ['slots', 'locale', 'sidebarRight', 'sidebarRightTabs'];
        exports.apply = (ctx) => {
            const t = ctx.locale.bind(NS);
            ctx.locale.register(NS, {
                zh: {
                    'type.label': '浏览器',
                    'guide.title': '新建浏览器页签',
                    'guide.description': '在实例浏览器里打开一个网址',
                    'shortcut.noSession': '当前没有可放置页签的区域',
                },
                en: {
                    'type.label': 'Browser',
                    'guide.title': 'New browser tab',
                    'guide.description': 'Open a URL in the instance browser',
                    'shortcut.noSession': 'No pane available for a tab',
                },
            });
            ctx.inject(['shortcuts'], (scope) => {
                scope.effect(() => scope.shortcuts.register({
                    id: 'browser.new',
                    label: () => t('guide.title'),
                    aliases: ['browser', 'new browser tab'],
                    defaults: {
                        'web:macos': { code: 'KeyT',
                                       modifiers: ['primary', 'alt'] },
                        'web:windows': { code: 'KeyT',
                                         modifiers: ['primary', 'alt'] },
                    },
                    regions: ['page', 'editable', 'terminal'], modals: [],
                    resolve: ({ target: element }) => {
                        const target =
                            ctx.sidebarRight.commandTarget(element);
                        if (target === undefined) return {
                            status: 'blocked',
                            reason: t('shortcut.noSession'),
                        };
                        return {
                            status: 'handled',
                            run: () => ctx.sidebarRight
                                .openTabFromTarget('browser', target),
                        };
                    },
                }), 'dsh-web-browser-sidebar: shortcut');
            });
            ctx.effect(() => ctx.sidebarRightTabs.register({
                id: BROWSER_ID,
                kind: 'browser',
                multiple: true,
                priority: 'builtin',
                title: () => t('type.label'),
                guide: [{
                    id: 'new', commandId: 'browser.new', order: 30,
                    title: () => t('guide.title'),
                    description: () => t('guide.description'),
                    icon: P.GuideArtworkBrowser,
                }],
            }), 'dsh-web-browser-sidebar: type');
            ctx.slots.inject('sidebar.right.pane.tab', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.right.pane.tab',
                        key: BROWSER_ID,
                        locale: NS,
                        store,
                        inject: (sessionId) => ({ sessionId }),
                    },
                    BrowserBody,
                ));
            ctx.slots.inject('sidebar.right.pane.tab.title', () =>
                ctx.slots.register(
                    { name: 'sidebar.right.pane.tab.title',
                      key: BROWSER_ID, locale: NS, store },
                    BrowserTitle,
                ));
        };
        return module.exports;
    },
});
