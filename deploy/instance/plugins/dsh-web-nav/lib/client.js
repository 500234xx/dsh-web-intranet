// 账户与入口：原生账号体系插件在内网版禁用，这里用原生槽位补上同一位置
// 的内容——settings.section 是设置弹窗里的「账户」页，settings.launcher
// 是左侧栏齿轮旁的入口按钮，点开设置直接落到账户页。
window.__ModuleLoader__.load({
    id: 'dsh-web-nav',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');

        const NS = 'dsh-web-nav';

        function useIdentity() {
            const [state, setState] = React.useState({ me: null, flags: null });
            React.useEffect(() => {
                let off = false;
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
                warm()
                    .then(() =>
                        Promise.all([
                            fetch('/services/platform/api/whoami', {
                                credentials: 'same-origin',
                            }).then((r) => (r.ok ? r.json() : null)),
                            fetch('/services/platform/api/foundation/me', {
                                credentials: 'same-origin',
                            }).then((r) => (r.ok ? r.json() : null)),
                        ]),
                    )
                    .then(([me, flags]) => {
                        if (!off) setState({ me, flags });
                    })
                    .catch(() => {});
                return () => {
                    off = true;
                };
            }, []);
            return state;
        }

        function Row({ label, value }) {
            return jsxs('div', {
                style: {
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '12px 0',
                    borderBottom: '1px solid var(--dsh-border, rgba(0,0,0,.08))',
                },
                children: [
                    jsx('div', {
                        style: { fontWeight: 500 },
                        children: label,
                    }),
                    jsx('div', {
                        style: { opacity: 0.75 },
                        children: value,
                    }),
                ],
            });
        }

        function AccountSection({ close, t }) {
            const { me, flags } = useIdentity();
            const manager =
                flags && (flags.is_admin || flags.can_preset || flags.can_audit);
            return jsxs('div', {
                style: { maxWidth: 520 },
                children: [
                    jsx(Row, {
                        label: t('signedInAs'),
                        value: me && me.username ? me.username : t('loading'),
                    }),
                    manager
                        ? jsx('div', {
                              style: { padding: '16px 0' },
                              children: jsx('a', {
                                  href: '/services/platform/admin',
                                  target: '_blank',
                                  rel: 'noopener noreferrer',
                                  children: t('console'),
                              }),
                          })
                        : null,
                    jsx('div', {
                        style: { paddingTop: 24 },
                        children: jsx('a', {
                            href: '/hub/logout',
                            style: {
                                display: 'inline-block',
                                padding: '8px 20px',
                                borderRadius: 8,
                                background:
                                    'var(--dsh-danger-bg, rgba(220,60,60,.12))',
                                color: 'var(--dsh-danger, #c0392b)',
                                textDecoration: 'none',
                            },
                            children: t('logout'),
                        }),
                    }),
                ],
            });
        }

        function AccountLauncher({ openSettings, t }) {
            return jsx('button', {
                type: 'button',
                onClick: () =>
                    openSettings ? openSettings('account') : undefined,
                'aria-label': t('account'),
                title: t('account'),
                style: {
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: 36,
                    height: 36,
                    border: 'none',
                    borderRadius: 8,
                    background: 'transparent',
                    cursor: 'pointer',
                    fontSize: 17,
                    lineHeight: 1,
                },
                children: jsx('span', {
                    'aria-hidden': 'true',
                    children: '👤',
                }),
            });
        }

        exports.inject = ['slots', 'locale'];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    account: '账户',
                    signedInAs: '当前登录',
                    loading: '读取中…',
                    console: '管理控制台',
                    logout: '退出登录',
                },
                en: {
                    account: 'Account',
                    signedInAs: 'Signed in as',
                    loading: 'Loading…',
                    console: 'Admin console',
                    logout: 'Sign out',
                },
            });
            const t = ctx.locale.bind(NS);
            ctx.slots.inject('settings.section', () =>
                ctx.slots.register(
                    {
                        name: 'settings.section',
                        id: 'account',
                        order: -10,
                        locale: NS,
                        label: () => t('account'),
                        inject: () => ({ t }),
                    },
                    AccountSection,
                ),
            );
            ctx.slots.inject('settings.launcher', () =>
                ctx.slots.register(
                    {
                        name: 'settings.launcher',
                        locale: NS,
                        inject: () => ({ t }),
                    },
                    AccountLauncher,
                ),
            );
        };
        return module.exports;
    },
});
