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
            const storedUrl = useStore((s) => s.byTab[tab.id]?.url || '');
            const paramUrl =
                (tab &&
                    tab.navigation &&
                    tab.navigation.params &&
                    tab.navigation.params.url) ||
                (tab && tab.params && tab.params.url) ||
                '';
            const url = storedUrl || paramUrl;

            React.useEffect(() => {
                if (!storedUrl && paramUrl) {
                    navigate(actions, tab.id, paramUrl);
                }
            }, [actions, tab.id, storedUrl, paramUrl]);

            return jsxs('div', {
                style: {
                    display: 'flex',
                    flexDirection: 'column',
                    height: '100%',
                    background: 'var(--dsw-alias-bg-base, #FFFFFF)',
                    color: 'var(--dsw-alias-label-primary, #182220)',
                },
                children: [
                    jsxs('form', {
                        style: {
                            display: 'flex',
                            gap: 6,
                            padding: '8px 10px',
                            background: 'var(--dsw-alias-bg-layer-1, #F7F8FA)',
                            borderBottom:
                                '0.5px solid var(--dsw-alias-border-l3, #E6ECEA)',
                        },
                        onSubmit: (e) => {
                            e.preventDefault();
                            navigate(
                                actions,
                                tab.id,
                                e.target.elements.addr.value,
                            );
                        },
                        children: [
                            jsx('input', {
                                name: 'addr',
                                key: url,
                                defaultValue: url,
                                placeholder: '输入内网地址，如 http://…',
                                style: {
                                    flex: 1,
                                    height: 30,
                                    padding: '0 10px',
                                    borderRadius: 7,
                                    border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                    background:
                                        'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                    fontSize: 12.5,
                                    color: 'var(--dsw-alias-label-primary, #182220)',
                                    outline: 'none',
                                },
                            }),
                            jsx('button', {
                                type: 'submit',
                                style: {
                                    height: 30,
                                    padding: '0 13px',
                                    borderRadius: 7,
                                    border: '1px solid var(--sgcc-green, #006B5B)',
                                    background: 'var(--sgcc-green, #006B5B)',
                                    color: '#fff',
                                    cursor: 'pointer',
                                    fontSize: 12.5,
                                    fontWeight: 500,
                                    flexShrink: 0,
                                },
                                children: '前往',
                            }),
                        ],
                    }),
                    url
                        ? jsx('iframe', {
                              src: viewUrl(url),
                              style: {
                                  flex: 1,
                                  border: 'none',
                                  background:
                                      'var(--dsw-alias-bg-base, #FFFFFF)',
                              },
                              title: 'browser',
                          })
                        : jsxs('div', {
                              style: {
                                  flex: 1,
                                  display: 'flex',
                                  flexDirection: 'column',
                                  alignItems: 'center',
                                  justifyContent: 'center',
                                  gap: 8,
                                  padding: 28,
                                  textAlign: 'center',
                                  color: 'var(--dsw-alias-label-tertiary, #64726F)',
                              },
                              children: [
                                  jsx('div', {
                                      style: {
                                          fontSize: 13.5,
                                          fontWeight: 500,
                                          color: 'var(--dsw-alias-label-secondary, #3F4E4B)',
                                      },
                                      children: '实例内共享浏览器',
                                  }),
                                  jsx('div', {
                                      style: {
                                          fontSize: 12,
                                          lineHeight: '18px',
                                          maxWidth: 260,
                                      },
                                      children:
                                          '在上方地址栏输入内网网址前往浏览，可与智能体共享同一浏览器画面协同操作。',
                                  }),
                              ],
                          }),
                ],
            });
        }

        function BrowserTitle({ useStore, useTabInfo }) {
            const { tab } = useTabInfo();
            const storedUrl = useStore((s) => s.byTab[tab.id]?.url || '');
            const url =
                storedUrl ||
                (tab &&
                    tab.navigation &&
                    tab.navigation.params &&
                    tab.navigation.params.url) ||
                '';
            let host = '';
            try {
                host = url ? new URL(url).host : '';
            } catch {}
            return jsx('span', {
                style: {
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    fontSize: 12,
                },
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
