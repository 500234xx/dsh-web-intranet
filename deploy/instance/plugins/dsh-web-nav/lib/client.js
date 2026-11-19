// 管理中心插件浏览器侧：侧栏入口 + 主区面板，集中放内网部署的系统
// 入口——账号管理、平台管理、退出登录。内网裁剪后 DSH 界面里没有
// 这些链接的原生位置（账号体系插件已禁用），由此插件补齐。
window.__ModuleLoader__.load({
    id: 'dsh-web-nav',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');

        const NS = 'dsh-web-nav';
        const PANEL_ID = 'dsh-web-nav';

        function PanelIcon() {
            return jsx('span', { 'aria-hidden': 'true', children: '⚙' });
        }

        // 三个入口都在 hub/平台侧：新标签打开管理页、整页跳转退出
        const LINKS = [
            {
                key: 'accounts',
                href: '/hub/authorize',
                newTab: true,
            },
            {
                key: 'platform',
                href: '/services/platform/admin',
                newTab: true,
            },
            {
                key: 'logout',
                href: '/hub/logout',
                newTab: false,
            },
        ];

        function Panel({ t }) {
            return jsxs('div', {
                style: { padding: 24, maxWidth: 480 },
                children: [
                    jsx('h2', { children: t('title') }),
                    jsx('ul', {
                        style: { listStyle: 'none', padding: 0 },
                        children: LINKS.map((l) =>
                            jsx('li', {
                                key: l.key,
                                style: { margin: '12px 0' },
                                children: jsx('a', {
                                    href: l.href,
                                    target: l.newTab ? '_blank' : undefined,
                                    rel: l.newTab
                                        ? 'noopener noreferrer'
                                        : undefined,
                                    children: t(l.key),
                                }),
                            }),
                        ),
                    }),
                ],
            });
        }

        exports.inject = ['slots', 'locale'];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    panel: '管理中心',
                    title: '管理中心',
                    accounts: '账号管理（建号 / 启停用 / 改密）',
                    platform: '平台管理（部门与角色）',
                    logout: '退出登录',
                },
                en: {
                    panel: 'Admin Center',
                    title: 'Admin Center',
                    accounts: 'Accounts (create / disable / password)',
                    platform: 'Platform (departments & roles)',
                    logout: 'Sign out',
                },
            });
            const t = ctx.locale.bind(NS);
            ctx.slots.register(
                {
                    name: 'main',
                    key: PANEL_ID,
                    locale: NS,
                    inject: () => ({ t }),
                },
                Panel,
            );
            ctx.slots.inject('sidebar.panellist', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.panellist',
                        id: PANEL_ID,
                        order: 95,
                        locale: NS,
                        label: () => t('panel'),
                    },
                    PanelIcon,
                ),
            );
        };
        return module.exports;
    },
});
