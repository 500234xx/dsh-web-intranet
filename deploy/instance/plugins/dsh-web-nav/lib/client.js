// 账户面板：显示当前登录身份，给管理员管理入口，给所有人退出登录。
// 账号体系插件在内网版禁用，界面里没有原生位置放这些链接，由此插件补齐。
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

        function Panel({ t }) {
            const [me, setMe] = React.useState(null);
            const [flags, setFlags] = React.useState(null);
            React.useEffect(() => {
                // 平台 OAuth 免确认：iframe 静默走一遍登录链，cookie 落好后再取数。
                const warm = () =>
                    new Promise((resolve) => {
                        const f = document.createElement('iframe');
                        f.style.display = 'none';
                        f.src =
                            '/services/platform/oauth_login?next=' +
                            encodeURIComponent(
                                '/services/platform/api/whoami',
                            );
                        f.onload = () => setTimeout(resolve, 300);
                        f.onerror = () => resolve();
                        document.body.appendChild(f);
                        setTimeout(resolve, 8000);
                    });
                const load = () => {
                    fetch('/services/platform/api/whoami', {
                        credentials: 'same-origin',
                    })
                        .then((r) => (r.ok ? r.json() : null))
                        .then(setMe)
                        .catch(() => {});
                    fetch('/services/platform/api/foundation/me', {
                        credentials: 'same-origin',
                    })
                        .then((r) => (r.ok ? r.json() : null))
                        .then(setFlags)
                        .catch(() => {});
                };
                warm().then(load);
            }, []);
            const manager =
                flags &&
                (flags.is_admin || flags.can_preset || flags.can_audit);
            return jsxs('div', {
                style: { padding: 24, maxWidth: 480 },
                children: [
                    jsx('h2', { children: t('title') }),
                    jsx('p', {
                        children:
                            me && me.username
                                ? `${t('signedInAs')}：${me.username}`
                                : t('loading'),
                    }),
                    manager
                        ? jsx('p', {
                              children: jsx('a', {
                                  href: '/services/platform/admin',
                                  target: '_blank',
                                  rel: 'noopener noreferrer',
                                  children: t('console'),
                              }),
                          })
                        : null,
                    jsx('p', {
                        children: jsx('a', {
                            href: '/hub/logout',
                            children: t('logout'),
                        }),
                    }),
                ],
            });
        }

        exports.inject = ['slots', 'locale'];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    panel: '账户',
                    title: '账户',
                    signedInAs: '当前登录',
                    loading: '读取中…',
                    console: '管理控制台',
                    logout: '退出登录',
                },
                en: {
                    panel: 'Account',
                    title: 'Account',
                    signedInAs: 'Signed in as',
                    loading: 'Loading…',
                    console: 'Admin console',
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
