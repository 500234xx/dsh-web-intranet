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
            const [state, setState] = React.useState({ me: null });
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
                        fetch('/services/platform/api/whoami', {
                            credentials: 'same-origin',
                        }).then((r) => (r.ok ? r.json() : null)),
                    )
                    .then((me) => {
                        if (!off) setState({ me });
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
            const { me } = useIdentity();
            return jsxs('div', {
                style: { maxWidth: 520 },
                children: [
                    jsx(Row, {
                        label: t('signedInAs'),
                        value: me && me.username ? me.username : t('loading'),
                    }),
                    jsx(Row, {
                        label: t('displayName'),
                        value:
                            me && me.display_name ? me.display_name : '—',
                    }),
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

        // 身份片：头像圆（首字符，底色按用户名哈希取固定六色）+
        // 姓名/用户名，点开账户设置。登录后身份要一眼可见，
        // 不藏在通用图标后面。
        function AccountLauncher({ openSettings, t }) {
            const { me } = useIdentity();
            const name = (me && me.username) || '';
            const label = (me && me.display_name) || name || t('account');
            const palettes = [
                '#2563eb', '#0d9488', '#b45309',
                '#7c3aed', '#be185d', '#374151',
            ];
            let hash = 0;
            for (let i = 0; i < name.length; i++) {
                hash = (hash * 31 + name.charCodeAt(i)) | 0;
            }
            const bg = palettes[Math.abs(hash) % palettes.length];
            return jsxs('button', {
                type: 'button',
                onClick: () =>
                    openSettings ? openSettings('account') : undefined,
                'aria-label': t('account'),
                title: name || t('account'),
                style: {
                    display: 'flex',
                    alignItems: 'center',
                    gap: 7,
                    border: 'none',
                    borderRadius: 10,
                    background: 'transparent',
                    cursor: 'pointer',
                    padding: '4px 6px',
                    maxWidth: 150,
                },
                children: [
                    jsx('span', {
                        'aria-hidden': 'true',
                        style: {
                            width: 26,
                            height: 26,
                            borderRadius: '50%',
                            flex: '0 0 auto',
                            background: name
                                ? bg
                                : 'var(--dsh-border, rgba(0,0,0,.15))',
                            color: '#fff',
                            fontSize: 13,
                            fontWeight: 600,
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                        },
                        children: label ? label[0].toUpperCase() : '?',
                    }),
                    jsx('span', {
                        style: {
                            fontSize: 13,
                            maxWidth: 96,
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            opacity: 0.85,
                        },
                        children: label,
                    }),
                ],
            });
        }

        exports.inject = ['slots', 'locale'];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    account: '账户',
                    signedInAs: '当前登录',
                    displayName: '姓名',
                    loading: '读取中…',
                    logout: '退出登录',
                },
                en: {
                    account: 'Account',
                    signedInAs: 'Signed in as',
                    displayName: 'Name',
                    loading: 'Loading…',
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
