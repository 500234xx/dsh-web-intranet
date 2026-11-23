// 账户与入口：原生账号体系插件在内网版禁用，这里用原生槽位补上同一位置
// 的内容——settings.section 是设置弹窗里的「账户」页（含身份信息、重启实例、
// 退出登录、兼任管理员进入运营台入口），settings.launcher 是左侧栏底部身份片。
window.__ModuleLoader__.load({
    id: 'dsh-web-nav',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');

        const NS = 'dsh-web-nav';
        const PBASE = '/services/platform';

        function warmPlatformSession() {
            if (!window.__dshPlatformWarm) {
                window.__dshPlatformWarm = fetch(`${PBASE}/api/whoami`, {
                    credentials: 'same-origin',
                })
                    .then((r) => (r.ok ? true : null))
                    .catch(() => null)
                    .then((ok) => {
                        if (ok) return;
                        return new Promise((resolve) => {
                            const f = document.createElement('iframe');
                            f.style.display = 'none';
                            const done = () => {
                                setTimeout(() => {
                                    try { f.remove(); } catch {}
                                    resolve();
                                }, 250);
                            };
                            f.onload = done;
                            f.onerror = done;
                            f.src =
                                `${PBASE}/oauth_login?next=` +
                                encodeURIComponent(`${PBASE}/api/whoami`);
                            document.body.appendChild(f);
                            setTimeout(done, 8000);
                        });
                    })
                    .finally(() => {
                        setTimeout(() => {
                            window.__dshPlatformWarm = null;
                        }, 15000);
                    });
            }
            return window.__dshPlatformWarm;
        }

        let cachedMe = null;

        function useIdentity() {
            const [state, setState] = React.useState({ me: cachedMe });
            React.useEffect(() => {
                let off = false;
                warmPlatformSession()
                    .then(() =>
                        fetch(`${PBASE}/api/whoami`, {
                            credentials: 'same-origin',
                        }).then((r) => (r.ok ? r.json() : null)),
                    )
                    .then((me) => {
                        if (me) cachedMe = me;
                        if (!off) setState({ me: me || cachedMe });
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
                    borderBottom:
                        '1px solid var(--dsh-border, rgba(0,0,0,.08))',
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

        function AccountSection({ t }) {
            const { me } = useIdentity();
            const [restarting, setRestarting] = React.useState(false);

            const onRestart = async () => {
                setRestarting(true);
                let spawnUrl = '';
                try {
                    const r = await fetch(`${PBASE}/api/instance/restart`, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: '{}',
                    });
                    if (r.ok) {
                        const b = await r.json();
                        spawnUrl = (b && b.spawn_url) || '';
                    }
                } catch {}
                const m = location.pathname.match(/^\/user\/([^/]+)\//);
                location.href =
                    spawnUrl || (m ? `/hub/spawn/${m[1]}` : '/hub/home');
            };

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
                    me &&
                        me.is_admin &&
                        jsx(Row, {
                            label: t('opsConsole'),
                            value: jsx('a', {
                                href: `${PBASE}/ops`,
                                target: '_blank',
                                rel: 'noopener noreferrer',
                                style: {
                                    color: 'var(--dsh-accent, #3c6ef0)',
                                    textDecoration: 'none',
                                    fontWeight: 500,
                                },
                                children: t('openOps'),
                            }),
                        }),
                    jsxs('div', {
                        style: {
                            paddingTop: 24,
                            display: 'flex',
                            gap: 12,
                            flexWrap: 'wrap',
                            alignItems: 'center',
                        },
                        children: [
                            jsx('button', {
                                type: 'button',
                                disabled: restarting,
                                onClick: onRestart,
                                'data-testid': 'restart-instance-btn',
                                style: {
                                    padding: '8px 18px',
                                    borderRadius: 8,
                                    border: '1px solid var(--dsh-border, rgba(0,0,0,.18))',
                                    background: 'transparent',
                                    color: 'inherit',
                                    cursor: 'pointer',
                                    fontSize: 13,
                                },
                                children: restarting
                                    ? t('restarting')
                                    : t('restartInstance'),
                            }),
                            jsx('a', {
                                href: '/hub/logout',
                                style: {
                                    display: 'inline-block',
                                    padding: '8px 20px',
                                    borderRadius: 8,
                                    background:
                                        'var(--dsh-danger-bg, rgba(220,60,60,.12))',
                                    color: 'var(--dsh-danger, #c0392b)',
                                    textDecoration: 'none',
                                    fontSize: 13,
                                },
                                children: t('logout'),
                            }),
                        ],
                    }),
                ],
            });
        }

        function AccountLauncher({ openSettings, t }) {
            const { me } = useIdentity();
            const name = (me && me.username) || '';
            const label = (me && me.display_name) || name || t('account');
            const palettes = [
                '#2563eb',
                '#0d9488',
                '#b45309',
                '#7c3aed',
                '#be185d',
                '#374151',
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
                    opsConsole: '平台管理',
                    openOps: '进入运营管理台 ↗',
                    restartInstance: '重启我的实例',
                    restarting: '正在重启…',
                    loading: '读取中…',
                    logout: '退出登录',
                },
                en: {
                    account: 'Account',
                    signedInAs: 'Signed in as',
                    displayName: 'Name',
                    opsConsole: 'Administration',
                    openOps: 'Open Ops Console ↗',
                    restartInstance: 'Restart My Instance',
                    restarting: 'Restarting…',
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
