// 个人身份、品牌槽位与精简设置壳层：一对一顶替上游 ui-settings-account 与 ui-settings-general。
// 1. 左侧栏左上角品牌位（sidebar.brand.name）与底部身份片（settings.launcher）：
//    品牌位原生渲染产品名（零 DOM 篡改闪烁）；底部身份片响应 wide 布尔值——
//    展开态显示「彩色首字头像 + 真实姓名」，52px 窄图标栏仅居中显示 28px 圆形头像（零文字截断）；
// 2. 设置弹窗壳层（sidebar.settings）：去除容器内无效的「打开配置文件」按钮、
//    去除「显示代码工作视图」与候选版本号，仅保留清晰的「账户」+「通用设置」双栏；
// 3. 「通用设置」按 Web 网页形态精准筛选 6 项真实用户偏好（外观、字号大小、语言、
//    工作步骤展示、繁忙时的发送行为、快捷键），剔除桌面端遗留的「网页链接默认打开方式」
//    （自动固定为浏览器新标签页打开）及底层沙箱「权限」「性能与用量」调试项。
window.__ModuleLoader__.load({
    id: 'dsh-web-nav',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const ReactDOM = require('react-dom');
        const { jsx, jsxs, Fragment } = require('react/jsx-runtime');
        const P = require('@deepseek-ai/dsh-client-ui-primitives');
        const Store = require('@deepseek-ai/dsh-client-store');
        const Slots = require('@deepseek-ai/dsh-client-ui-slots');

        const NS_NAV = 'dsh-web-nav';
        const NS_SETTINGS = 'settings';
        const PBASE = '/services/platform';

        const NAV_CSS = `
.dsh-nav-launcher {
    display: flex;
    align-items: center;
    gap: 8px;
    border: none;
    border-radius: var(--dsw-radius-md, 10px);
    background: transparent;
    cursor: pointer;
    padding: 0 10px;
    height: 40px;
    width: 100%;
    min-width: 0;
    box-sizing: border-box;
    color: var(--dsw-alias-label-primary, #111B19);
    font-family: inherit;
    transition: background-color .14s ease;
}
.dsh-nav-launcher:hover {
    background-color: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.045));
}
.dsh-nav-launcher.rail {
    width: 36px;
    height: 36px;
    padding: 0;
    justify-content: center;
    gap: 0;
    flex: none;
}
.dsh-nav-avatar {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    flex: 0 0 auto;
    color: #fff;
    font-size: 12.5px;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    line-height: 1;
    user-select: none;
}
.dsh-nav-launcher.rail .dsh-nav-avatar {
    width: 28px;
    height: 28px;
}
.dsh-nav-name {
    font-size: 13.5px;
    font-weight: 500;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
    flex: 1;
    text-align: left;
    color: var(--dsw-alias-label-primary, #182220);
}
.dsh-st-trigger-row {
    position: relative;
    flex: none;
    display: flex;
    align-items: center;
    gap: 6px;
    width: 100%;
    margin: 4px 0;
}
.dsh-st-trigger-row.rail {
    width: 36px;
    margin: 8px auto 10px;
    justify-content: center;
}
.dsh-st-overlay {
    position: fixed;
    inset: 0;
    z-index: 1000;
    display: flex;
    align-items: center;
    justify-content: center;
}
.dsh-st-mask {
    position: absolute;
    inset: var(--dsh-frame-chrome-top, 0px) 0 0;
    background: var(--dsw-alias-bg-mask-1, rgba(0, 0, 0, 0.28));
    backdrop-filter: var(--dsw-mask-blur, blur(2px));
}
.dsh-st-panel {
    position: relative;
    z-index: 1;
    display: grid;
    grid-template-columns: 184px minmax(0, 1fr);
    grid-template-rows: 56px minmax(0, 1fr);
    grid-template-areas:
        'title header'
        'nav options';
    width: 740px;
    height: min(620px, calc(100vh - 56px));
    max-width: calc(100vw - 40px);
    border-radius: var(--dsw-radius-panel, 14px);
    overflow: hidden;
    background: var(--dsw-alias-bg-layer-2, #FFFFFF);
    box-shadow: var(--dsw-elevation-prominent, 0 18px 48px rgba(0, 0, 0, 0.16));
    border: 1px solid var(--dsw-alias-border-l2, rgba(0, 0, 0, 0.08));
}
.dsh-st-panel:focus { outline: none; }
.dsh-st-nav-title {
    grid-area: title;
    display: flex;
    align-items: center;
    padding: 0 20px;
    font-size: 16px;
    font-weight: 600;
    color: var(--dsw-alias-label-primary, #111B19);
    background: var(--dsw-alias-bg-layer-1, #F7F8FA);
    border-right: 1px solid var(--dsw-alias-border-l2, rgba(0, 0, 0, 0.06));
}
.dsh-st-nav {
    grid-area: nav;
    padding: 6px 10px 16px;
    overflow-y: auto;
    background: var(--dsw-alias-bg-layer-1, #F7F8FA);
    border-right: 1px solid var(--dsw-alias-border-l2, rgba(0, 0, 0, 0.06));
}
.dsh-st-nav-list {
    display: flex;
    flex-direction: column;
    gap: 4px;
}
.dsh-st-nav-btn {
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
    height: 36px;
    padding: 0 12px;
    border: none;
    border-radius: var(--dsw-radius-md, 8px);
    background: transparent;
    color: var(--dsw-alias-label-secondary, #4E5E5B);
    font-family: inherit;
    font-size: 13.5px;
    font-weight: 500;
    cursor: pointer;
    text-align: left;
    transition: background-color .12s, color .12s;
}
.dsh-st-nav-btn:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.04));
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-st-nav-btn.active {
    background: var(--dsw-alias-interactive-bg-active, rgba(0, 107, 91, 0.09));
    color: var(--sgcc-green, #006B5B);
    font-weight: 600;
}
.dsh-st-header {
    grid-area: header;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 20px 0 28px;
    border-bottom: 0.5px solid var(--dsw-alias-border-l2, rgba(0, 0, 0, 0.07));
}
.dsh-st-sec-heading {
    font-size: 15px;
    font-weight: 600;
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-st-close {
    width: 30px;
    height: 30px;
    border: none;
    border-radius: var(--dsw-radius-md, 8px);
    background: transparent;
    color: var(--dsw-alias-label-secondary, #5A6966);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
}
.dsh-st-close:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.05));
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-st-options {
    grid-area: options;
    overflow-y: auto;
    padding: 18px 28px 28px;
    min-width: 0;
}
.dsh-st-general {
    display: flex;
    flex-direction: column;
    width: 100%;
}
/* 隐藏字号行右侧面向开发者的「正文字体/代码字体/终端字体」CSS 字体族展开箭头 */
.dsh-st-item-group[data-general-item='font-size'] button[aria-controls] {
    display: none !important;
}
/* 工作步骤展示仅保留第 1 行主模式选择，隐藏后续平级的「工作步骤收起时机」「收起后显示的回复」子项 */
.dsh-st-item-group[data-general-item='transcript-view'] div:has(> [class*='_rowText']) ~ div:has(> [class*='_rowText']) {
    display: none !important;
}
/* 消除最后一行底部分隔线 */
.dsh-st-item-group:last-child > div:last-child,
.dsh-st-item-group:last-child > div > div:last-child {
    border-bottom: none !important;
}
@media (max-width: 720px) {
    .dsh-st-panel {
        grid-template-columns: 1fr;
        grid-template-rows: auto auto minmax(0, 1fr);
        grid-template-areas: 'header' 'nav' 'options';
        width: calc(100vw - 24px);
        height: calc(100vh - 32px);
    }
    .dsh-st-nav-title { display: none; }
    .dsh-st-nav { border-right: none; border-bottom: 1px solid var(--dsw-alias-border-l2, rgba(0,0,0,.07)); padding: 8px 14px; }
    .dsh-st-nav-list { flex-direction: row; overflow-x: auto; }
    .dsh-st-nav-btn { width: auto; white-space: nowrap; }
}
`;

        function ensureNavStyle() {
            if (typeof document === 'undefined' || document.getElementById('dsh-web-nav-css')) return;
            const s = document.createElement('style');
            s.id = 'dsh-web-nav-css';
            s.textContent = NAV_CSS;
            document.head.appendChild(s);
        }

        function expectedUrlUser() {
            const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
            return m ? decodeURIComponent(m[1]) : '';
        }

        function fmtShanghaiTime(iso) {
            const raw = String(iso || '').trim();
            if (!raw) return '';
            const norm = raw.includes('T') || raw.endsWith('Z') ? raw : raw.replace(' ', 'T') + 'Z';
            const d = new Date(norm);
            if (Number.isNaN(d.getTime())) return raw.slice(0, 19).replace('T', ' ');
            const parts = new Intl.DateTimeFormat('zh-CN', {
                timeZone: 'Asia/Shanghai',
                year: 'numeric',
                month: '2-digit',
                day: '2-digit',
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit',
                hour12: false,
            }).formatToParts(d);
            const get = (t) => (parts.find((p) => p.type === t) || {}).value || '00';
            return `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}:${get('second')}`;
        }

        function warmPlatformSession() {
            const expected = expectedUrlUser();
            if (!window.__dshPlatformWarm) {
                window.__dshPlatformWarm = fetch(`${PBASE}/api/whoami`, {
                    credentials: 'same-origin',
                })
                    .then((r) => (r.ok ? r.json() : null))
                    .catch(() => null)
                    .then((me) => {
                        if (me && (!expected || me.username === expected)) {
                            return me;
                        }
                        cachedMe = null;
                        return new Promise((resolve) => {
                            let settled = false;
                            const f = document.createElement('iframe');
                            f.style.display = 'none';
                            const done = () => {
                                if (settled) return;
                                settled = true;
                                setTimeout(() => {
                                    try { f.remove(); } catch {}
                                    fetch(`${PBASE}/api/whoami`, { credentials: 'same-origin' })
                                        .then((r) => (r.ok ? r.json() : null))
                                        .catch(() => null)
                                        .then(resolve);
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
            const expected = expectedUrlUser();
            const validCached =
                cachedMe && (!expected || cachedMe.username === expected)
                    ? cachedMe
                    : null;
            const [state, setState] = React.useState({ me: validCached });
            React.useEffect(() => {
                let off = false;
                warmPlatformSession()
                    .then((first) => {
                        if (first && (!expected || first.username === expected)) {
                            return first;
                        }
                        return fetch(`${PBASE}/api/whoami`, {
                            credentials: 'same-origin',
                        }).then((r) => (r.ok ? r.json() : null));
                    })
                    .then((me) => {
                        if (me && (!expected || me.username === expected)) {
                            cachedMe = me;
                            if (!off) setState({ me });
                        }
                    })
                    .catch(() => {});
                return () => {
                    off = true;
                };
            }, []);
            return state;
        }

        function avatarColor(seed) {
            const palettes = [
                '#006B5B',
                '#2563eb',
                '#0d9488',
                '#b45309',
                '#7c3aed',
                '#be185d',
            ];
            let hash = 0;
            const s = String(seed || '');
            for (let i = 0; i < s.length; i++) {
                hash = (hash * 31 + s.charCodeAt(i)) | 0;
            }
            return palettes[Math.abs(hash) % palettes.length];
        }

        function Row({ label, value }) {
            return jsxs('div', {
                style: {
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    gap: 16,
                    padding: '12px 0',
                    borderBottom:
                        '0.5px solid var(--dsw-alias-border-l2, rgba(0,0,0,.08))',
                    fontSize: 13.5,
                },
                children: [
                    jsx('div', {
                        style: {
                            color: 'var(--dsw-alias-label-secondary, #5A6966)',
                            flexShrink: 0,
                        },
                        children: label,
                    }),
                    jsx('div', {
                        style: {
                            color: 'var(--dsw-alias-label-primary, #111B19)',
                            fontWeight: 500,
                            textAlign: 'right',
                            minWidth: 0,
                            overflowWrap: 'anywhere',
                        },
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
                const u = expectedUrlUser();
                location.href =
                    spawnUrl || (u ? `/hub/spawn/${encodeURIComponent(u)}` : '/hub/home');
            };

            const uname = (me && me.username) || expectedUrlUser() || '';
            const dname = (me && me.display_name) || uname || '—';
            const rawOrg = (me && (me.dept || me.company_name)) || '';
            const orgLine = rawOrg.replace(/\s*\/\s*/g, ' / ');
            const roleLine = Array.from(
                new Set([me && me.position, me && me.duty].filter(Boolean)),
            ).join(' · ');

            return jsxs('div', {
                style: {
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 16,
                },
                children: [
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            alignItems: 'center',
                            gap: 14,
                            padding: '14px 16px',
                            borderRadius: 10,
                            background: 'var(--dsw-alias-bg-module-platform, #F6F8F8)',
                            border: '1px solid var(--dsw-alias-border-l2, rgba(0,0,0,.06))',
                        },
                        children: [
                            jsx('span', {
                                className: 'dsh-nav-avatar',
                                style: {
                                    width: 42,
                                    height: 42,
                                    fontSize: 16,
                                    background: avatarColor(uname),
                                },
                                children: dname ? dname[0].toUpperCase() : '?',
                            }),
                            jsxs('div', {
                                style: { minWidth: 0, flex: 1 },
                                children: [
                                    jsxs('div', {
                                        style: {
                                            display: 'flex',
                                            alignItems: 'center',
                                            gap: 8,
                                            flexWrap: 'wrap',
                                        },
                                        children: [
                                            jsx('span', {
                                                style: {
                                                    fontSize: 15,
                                                    fontWeight: 600,
                                                    color: 'var(--dsw-alias-label-primary, #111B19)',
                                                },
                                                children: dname,
                                            }),
                                            me &&
                                                me.is_admin &&
                                                jsx('span', {
                                                    style: {
                                                        fontSize: 11,
                                                        fontWeight: 600,
                                                        padding: '1px 7px',
                                                        borderRadius: 999,
                                                        background: 'rgba(0, 107, 91, 0.12)',
                                                        color: 'var(--sgcc-green, #006B5B)',
                                                    },
                                                    children: '平台管理员',
                                                }),
                                        ],
                                    }),
                                    jsx('div', {
                                        style: {
                                            fontSize: 12.5,
                                            color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                            marginTop: 2,
                                        },
                                        children: orgLine || uname,
                                    }),
                                ],
                            }),
                        ],
                    }),
                    jsxs('div', {
                        children: [
                            jsx(Row, {
                                label: t('signedInAs'),
                                value: uname || t('loading'),
                            }),
                            jsx(Row, {
                                label: t('displayName'),
                                value: dname,
                            }),
                            orgLine &&
                                jsx(Row, {
                                    label: t('orgDept'),
                                    value: orgLine,
                                }),
                            roleLine &&
                                jsx(Row, {
                                    label: t('positionDuty'),
                                    value: roleLine,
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
                                            color: 'var(--sgcc-green, #006B5B)',
                                            textDecoration: 'none',
                                            fontWeight: 600,
                                            fontSize: 13,
                                        },
                                        children: t('openOps'),
                                    }),
                                }),
                        ],
                    }),
                    jsxs('div', {
                        style: {
                            paddingTop: 4,
                            display: 'flex',
                            gap: 10,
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
                                    height: 34,
                                    padding: '0 15px',
                                    borderRadius: 8,
                                    border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                    background: 'var(--dsw-alias-bg-layer-2, #FFFFFF)',
                                    color: 'var(--dsw-alias-label-primary, #243330)',
                                    cursor: 'pointer',
                                    fontSize: 13,
                                    fontWeight: 500,
                                    fontFamily: 'inherit',
                                },
                                children: restarting
                                    ? t('restarting')
                                    : t('restartInstance'),
                            }),
                            jsx('a', {
                                href: '/hub/logout',
                                style: {
                                    display: 'inline-flex',
                                    alignItems: 'center',
                                    height: 34,
                                    padding: '0 16px',
                                    borderRadius: 8,
                                    border: '1px solid rgba(220, 38, 38, 0.28)',
                                    background: 'rgba(220, 38, 38, 0.08)',
                                    color: '#DC2626',
                                    textDecoration: 'none',
                                    fontSize: 13,
                                    fontWeight: 500,
                                },
                                children: t('logout'),
                            }),
                        ],
                    }),
                ],
            });
        }

        function VaultSection({ t }) {
            const { me } = useIdentity();
            const defaultAccount = (me && me.username) || expectedUrlUser() || '';
            const [vaultState, setVaultState] = React.useState({
                loading: true,
                configured: false,
                isc_username: defaultAccount,
                updated_at: '',
            });
            const [iscUser, setIscUser] = React.useState(defaultAccount);
            const [password, setPassword] = React.useState('');
            const [saving, setSaving] = React.useState(false);
            const [msg, setMsg] = React.useState(null);

            const loadStatus = React.useCallback(async () => {
                try {
                    await warmPlatformSession();
                    const r = await fetch(`${PBASE}/api/me/vault/isc`, {
                        credentials: 'same-origin',
                    });
                    if (r.ok) {
                        const data = await r.json();
                        setVaultState({
                            loading: false,
                            configured: !!data.configured,
                            isc_username: data.isc_username || defaultAccount,
                            updated_at: data.updated_at || '',
                        });
                        setIscUser(data.isc_username || defaultAccount);
                        return;
                    }
                } catch {}
                setVaultState((prev) => ({ ...prev, loading: false }));
            }, [defaultAccount]);

            React.useEffect(() => {
                loadStatus();
            }, [loadStatus]);

            const onSave = async (e) => {
                e.preventDefault();
                if (!password.trim()) {
                    setMsg({ kind: 'err', text: '请输入需要加密托管的 ISC 口令' });
                    return;
                }
                setSaving(true);
                setMsg(null);
                try {
                    const r = await fetch(`${PBASE}/api/me/vault/isc`, {
                        method: 'PUT',
                        credentials: 'same-origin',
                        headers: { 'content-type': 'application/json' },
                        body: JSON.stringify({
                            isc_username: iscUser.trim() || defaultAccount,
                            password,
                        }),
                    });
                    const body = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        setMsg({ kind: 'err', text: body.error || `保存失败（HTTP ${r.status}）` });
                    } else {
                        setPassword('');
                        setMsg({ kind: 'ok', text: '托管凭据已采用 AES-256-GCM 加密入库，明文已销毁' });
                        await loadStatus();
                    }
                } catch {
                    setMsg({ kind: 'err', text: '网络请求失败，请稍后重试' });
                } finally {
                    setSaving(false);
                }
            };

            const onClear = async () => {
                setSaving(true);
                setMsg(null);
                try {
                    const r = await fetch(`${PBASE}/api/me/vault/isc`, {
                        method: 'DELETE',
                        credentials: 'same-origin',
                    });
                    if (r.ok) {
                        setPassword('');
                        setMsg({ kind: 'ok', text: '已彻底清除个人托管凭据' });
                        await loadStatus();
                    }
                } finally {
                    setSaving(false);
                }
            };

            return jsxs('div', {
                'data-testid': 'dsh-vault-settings',
                style: { display: 'flex', flexDirection: 'column', gap: 16 },
                children: [
                    jsxs('div', {
                        style: {
                            padding: '14px 16px',
                            borderRadius: 10,
                            background: 'var(--dsw-alias-bg-module-platform, #F6F8F8)',
                            border: '1px solid var(--dsw-alias-border-l2, rgba(0,0,0,.07))',
                            fontSize: 13,
                            lineHeight: 1.65,
                            color: 'var(--dsw-alias-label-secondary, #4A5956)',
                        },
                        children: [
                            jsxs('div', {
                                style: {
                                    display: 'flex',
                                    alignItems: 'center',
                                    justifyContent: 'space-between',
                                    gap: 10,
                                    marginBottom: 6,
                                },
                                children: [
                                    jsx('span', {
                                        style: {
                                            fontWeight: 600,
                                            fontSize: 14,
                                            color: 'var(--dsw-alias-label-primary, #111B19)',
                                        },
                                        children: 'ISC 统一认证自动化凭据保险箱',
                                    }),
                                    jsx('span', {
                                        'data-testid': 'vault-status-badge',
                                        style: {
                                            fontSize: 11.5,
                                            fontWeight: 600,
                                            padding: '2px 9px',
                                            borderRadius: 999,
                                            background: vaultState.configured
                                                ? 'rgba(0, 107, 91, 0.12)'
                                                : 'rgba(0, 0, 0, 0.06)',
                                            color: vaultState.configured
                                                ? 'var(--sgcc-green, #006B5B)'
                                                : 'var(--dsw-alias-label-tertiary, #64726F)',
                                        },
                                        children: vaultState.loading
                                            ? '读取中…'
                                            : vaultState.configured
                                              ? '已加密托管'
                                              : '未配置',
                                    }),
                                ],
                            }),
                            jsx('div', {
                                children:
                                    '保存后采用 AES-256-GCM 独立密钥加密存储，只写不回显；仅在您授权的受控自动化数字员工访问官方 ISC_SSO 登录页时由浏览器内核隔离代填，明文密码永不进入大模型上下文或截图。',
                            }),
                            vaultState.configured &&
                                vaultState.updated_at &&
                                jsx('div', {
                                    style: {
                                        marginTop: 6,
                                        fontSize: 12,
                                        color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                    },
                                    children: `最近更新时间：${fmtShanghaiTime(vaultState.updated_at)}`,
                                }),
                        ],
                    }),
                    jsxs('form', {
                        onSubmit: onSave,
                        style: { display: 'flex', flexDirection: 'column', gap: 12 },
                        children: [
                            jsxs('label', {
                                style: { display: 'flex', flexDirection: 'column', gap: 5, fontSize: 13 },
                                children: [
                                    jsx('span', {
                                        style: { fontWeight: 500, color: 'var(--dsw-alias-label-primary, #111B19)' },
                                        children: 'ISC 登录账号',
                                    }),
                                    jsx('input', {
                                        type: 'text',
                                        value: iscUser,
                                        onChange: (e) => setIscUser(e.target.value),
                                        'data-testid': 'vault-isc-username',
                                        placeholder: defaultAccount || '请输入本人 ISC 账号',
                                        style: {
                                            height: 36,
                                            padding: '0 12px',
                                            borderRadius: 8,
                                            border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                            background: 'var(--dsw-alias-bg-base, #FFFFFF)',
                                            color: 'var(--dsw-alias-label-primary, #111B19)',
                                            fontSize: 13.5,
                                            outline: 'none',
                                        },
                                    }),
                                ],
                            }),
                            jsxs('label', {
                                style: { display: 'flex', flexDirection: 'column', gap: 5, fontSize: 13 },
                                children: [
                                    jsx('span', {
                                        style: { fontWeight: 500, color: 'var(--dsw-alias-label-primary, #111B19)' },
                                        children: vaultState.configured ? '轮换 ISC 登录密码（只写不回显）' : 'ISC 登录密码（只写不回显）',
                                    }),
                                    jsx('input', {
                                        type: 'password',
                                        autoComplete: 'new-password',
                                        value: password,
                                        onChange: (e) => setPassword(e.target.value),
                                        'data-testid': 'vault-isc-password',
                                        placeholder: vaultState.configured
                                            ? '••••••••••••（已加密保存，输入新口令可覆盖轮换）'
                                            : '请输入本人 ISC 单点登录密码',
                                        style: {
                                            height: 36,
                                            padding: '0 12px',
                                            borderRadius: 8,
                                            border: '1px solid var(--dsw-alias-border-l2, #D5DFDC)',
                                            background: 'var(--dsw-alias-bg-base, #FFFFFF)',
                                            color: 'var(--dsw-alias-label-primary, #111B19)',
                                            fontSize: 13.5,
                                            outline: 'none',
                                        },
                                    }),
                                ],
                            }),
                            msg &&
                                jsx('div', {
                                    'data-testid': 'vault-feedback',
                                    style: {
                                        fontSize: 12.5,
                                        padding: '8px 12px',
                                        borderRadius: 8,
                                        background:
                                            msg.kind === 'ok'
                                                ? 'rgba(0, 107, 91, 0.09)'
                                                : 'rgba(220, 38, 38, 0.08)',
                                        color: msg.kind === 'ok' ? '#006B5B' : '#DC2626',
                                    },
                                    children: msg.text,
                                }),
                            jsxs('div', {
                                style: { display: 'flex', gap: 10, alignItems: 'center', paddingTop: 4 },
                                children: [
                                    jsx('button', {
                                        type: 'submit',
                                        disabled: saving,
                                        'data-testid': 'vault-save-btn',
                                        style: {
                                            height: 34,
                                            padding: '0 16px',
                                            borderRadius: 8,
                                            border: '1px solid #006B5B',
                                            background: '#006B5B',
                                            color: '#FFFFFF',
                                            cursor: 'pointer',
                                            fontSize: 13,
                                            fontWeight: 500,
                                            fontFamily: 'inherit',
                                        },
                                        children: saving ? '加密保存中…' : '加密保存凭据',
                                    }),
                                    vaultState.configured &&
                                        jsx('button', {
                                            type: 'button',
                                            disabled: saving,
                                            onClick: onClear,
                                            'data-testid': 'vault-clear-btn',
                                            style: {
                                                height: 34,
                                                padding: '0 14px',
                                                borderRadius: 8,
                                                border: '1px solid rgba(220, 38, 38, 0.30)',
                                                background: 'rgba(220, 38, 38, 0.06)',
                                                color: '#DC2626',
                                                cursor: 'pointer',
                                                fontSize: 13,
                                                fontWeight: 500,
                                                fontFamily: 'inherit',
                                            },
                                            children: '清除托管凭据',
                                        }),
                                ],
                            }),
                        ],
                    }),
                ],
            });
        }

        // Web 形态下保留的 6 项实用个人界面偏好（按清晰分组顺序排列）
        const ALLOWED_GENERAL_ITEMS = [
            'appearance',
            'font-size',
            'language',
            'transcript-view',
            'composer-enter',
            'shortcuts',
        ];

        function GeneralSection({ renderSlot }) {
            return jsx('div', {
                className: 'dsh-st-general',
                'data-testid': 'dsh-general-settings',
                children: ALLOWED_GENERAL_ITEMS.map((id) =>
                    jsx(
                        'div',
                        {
                            className: 'dsh-st-item-group',
                            'data-general-item': id,
                            children: renderSlot(
                                'settings.general.item',
                                {},
                                { only: id },
                            ),
                        },
                        id,
                    ),
                ),
            });
        }

        function AccountLauncher({ wide, settingsOpen, openSettings, t }) {
            const { me } = useIdentity();
            const fallbackUser = expectedUrlUser();
            const name = (me && me.username) || fallbackUser || '';
            const label = (me && me.display_name) || name || t('account');
            const bg = avatarColor(name);
            const isWide = wide !== false;
            const tipText =
                me && me.dept && name
                    ? `${label} · ${me.dept} · ${name}`
                    : name && label !== name
                      ? `${label} · ${name}`
                      : name || label;

            const btn = jsxs('button', {
                type: 'button',
                className: `dsh-nav-launcher${isWide ? '' : ' rail'}`,
                'data-testid': 'account-launcher-btn',
                onClick: () =>
                    openSettings ? openSettings('account') : undefined,
                'aria-label': t('account'),
                title: isWide ? tipText : undefined,
                children: [
                    jsx('span', {
                        'aria-hidden': 'true',
                        className: 'dsh-nav-avatar',
                        style: {
                            background: name
                                ? bg
                                : 'var(--dsw-alias-border-l2, rgba(0,0,0,.2))',
                        },
                        children: label ? label[0].toUpperCase() : '?',
                    }),
                    isWide &&
                        jsx('span', {
                            className: 'dsh-nav-name',
                            children: label,
                        }),
                ],
            });

            if (!isWide && P.Tooltip) {
                return jsx(P.Tooltip, {
                    disabled: Boolean(settingsOpen),
                    label: tipText,
                    side: 'right',
                    children: btn,
                });
            }
            return btn;
        }

        function navIcon(id) {
            if (id === 'account' && P.IconUserOutlineMedium) {
                return jsx(P.IconUserOutlineMedium, { size: 16 });
            }
            if (id === 'vault') {
                return jsxs('svg', {
                    width: 16,
                    height: 16,
                    viewBox: '0 0 16 16',
                    fill: 'none',
                    children: [
                        jsx('rect', {
                            x: 3,
                            y: 7,
                            width: 10,
                            height: 7,
                            rx: 1.5,
                            stroke: 'currentColor',
                            strokeWidth: 1.3,
                        }),
                        jsx('path', {
                            d: 'M5.5 7V5a2.5 2.5 0 0 1 5 0v2',
                            stroke: 'currentColor',
                            strokeWidth: 1.3,
                        }),
                    ],
                });
            }
            if (P.IconSettingsOutlineMedium) {
                return jsx(P.IconSettingsOutlineMedium, { size: 16 });
            }
            return null;
        }

        function createSettingsShellStore() {
            return Store.defineStore({
                init: () => ({ open: false, activeId: undefined }),
                actions: {
                    open: (d) => {
                        d.open = true;
                    },
                    close: (d) => {
                        d.open = false;
                        d.activeId = undefined;
                    },
                    select: (d, id) => {
                        d.activeId = id;
                    },
                    openSection: (d, id) => {
                        d.activeId = id;
                        d.open = true;
                    },
                },
            });
        }

        function SettingsPanel({ rows, renderSlot, activeId, onSelect, onClose, t }) {
            const activeRow = rows.find((r) => r.id === activeId) || rows[0];
            const active = activeRow ? activeRow.id : undefined;
            const titleId = React.useId();
            const panelRef = React.useRef(null);
            if (P.useModalLayer) {
                P.useModalLayer(panelRef, true, onClose);
            }

            return ReactDOM.createPortal(
                jsxs('div', {
                    className: 'dsh-st-overlay',
                    role: 'presentation',
                    children: [
                        jsx('div', {
                            className: 'dsh-st-mask',
                            'aria-hidden': 'true',
                            onClick: onClose,
                        }),
                        jsxs('div', {
                            ref: panelRef,
                            tabIndex: -1,
                            'data-shortcut-modal': 'settings',
                            'data-testid': 'dsh-settings-modal',
                            className: 'dsh-st-panel',
                            role: 'dialog',
                            'aria-modal': 'true',
                            'aria-labelledby': titleId,
                            children: [
                                jsx('div', {
                                    className: 'dsh-st-nav-title',
                                    id: titleId,
                                    children: t('title'),
                                }),
                                jsx('nav', {
                                    className: 'dsh-st-nav',
                                    children: jsx('div', {
                                        className: 'dsh-st-nav-list',
                                        children: rows.map((row) =>
                                            jsxs(
                                                'button',
                                                {
                                                    type: 'button',
                                                    className: `dsh-st-nav-btn${row.id === active ? ' active' : ''}`,
                                                    'data-testid': `settings-nav-${row.id}`,
                                                    'aria-current':
                                                        row.id === active ? 'true' : undefined,
                                                    onClick: () => onSelect(row.id),
                                                    children: [
                                                        jsx('span', {
                                                            'aria-hidden': 'true',
                                                            style: {
                                                                display: 'inline-flex',
                                                                alignItems: 'center',
                                                            },
                                                            children: renderSlot(
                                                                'settings.section.icon',
                                                                {
                                                                    size: 16,
                                                                    active: row.id === active,
                                                                },
                                                                {
                                                                    only: row.id,
                                                                    fallback: navIcon(row.id),
                                                                },
                                                            ),
                                                        }),
                                                        jsx('span', { children: row.label }),
                                                    ],
                                                },
                                                row.id,
                                            ),
                                        ),
                                    }),
                                }),
                                jsxs('div', {
                                    className: 'dsh-st-header',
                                    children: [
                                        jsx('span', {
                                            className: 'dsh-st-sec-heading',
                                            children: activeRow ? activeRow.label : t('title'),
                                        }),
                                        jsx('button', {
                                            type: 'button',
                                            className: 'dsh-st-close',
                                            'aria-label': t('close'),
                                            onClick: onClose,
                                            children: P.IconCloseOutlineRegular
                                                ? jsx(P.IconCloseOutlineRegular, { size: 15 })
                                                : '×',
                                        }),
                                    ],
                                }),
                                jsx('div', {
                                    className: 'dsh-st-options',
                                    children:
                                        active !== undefined &&
                                        renderSlot(
                                            'settings.section',
                                            { close: onClose },
                                            { only: active },
                                        ),
                                }),
                            ],
                        }),
                    ],
                }),
                document.body,
            );
        }

        function SettingsRoot(props) {
            const {
                wide,
                renderSlot,
                useSections,
                useConnectionState,
                reconnect,
                useStore,
                actions,
                t,
            } = props;
            const open = useStore((s) => s.open);
            const activeId = useStore((s) => s.activeId);
            const rows = useSections((v) => v);
            const connectionState = useConnectionState((v) => v);

            let connectionIndicator;
            if (connectionState === 'connecting') connectionIndicator = 'connecting';
            else if (connectionState === 'disconnected') connectionIndicator = 'disconnected';

            return jsxs(Fragment, {
                children: [
                    jsxs('div', {
                        className: `dsh-st-trigger-row${wide ? '' : ' rail'}`,
                        children: [
                            renderSlot('settings.launcher', {
                                wide,
                                settingsOpen: open,
                                openSettings: (sectionId) => {
                                    if (sectionId === undefined) actions.open();
                                    else actions.openSection(sectionId);
                                },
                                openOnboarding: () => {},
                            }),
                            wide &&
                                connectionIndicator &&
                                P.ConnectionIndicator &&
                                jsx(P.ConnectionIndicator, {
                                    state: connectionIndicator,
                                    disconnectedLabel: t('connection.error'),
                                    connectingLabel: t('connection.connecting'),
                                    recoveredLabel: t('connection.connected'),
                                    reconnectActionLabel: t('connection.reconnect'),
                                    restartActionLabel: t('connection.restart'),
                                    onReconnect: reconnect,
                                }),
                        ],
                    }),
                    open &&
                        jsx(SettingsPanel, {
                            rows,
                            renderSlot,
                            activeId,
                            onSelect: actions.select,
                            onClose: actions.close,
                            t,
                        }),
                ],
            });
        }

        exports.inject = {
            slots: { required: true },
            locale: { required: true },
            configForms: { required: false },
            connection: { required: false },
            shortcuts: { required: false },
            remoteAccess: { required: false },
            layout: { required: false },
            uiWorkspace: { required: false },
            workspaces: { required: false },
        };

        function BrandName() {
            const title =
                (typeof window !== 'undefined' && window.__DSH_PRODUCT_NAME__) ||
                '信通千问';
            return jsx('span', {
                className: 'sgcc-brand-pill',
                children: title,
            });
        }

        exports.apply = (ctx) => {
            ensureNavStyle();

            // Web 形态默认归一化：对话内网页链接直接在浏览器新标签页打开（避免误拉起隔离容器侧栏浏览器）；
            // 同时首次初始化默认隐藏每轮底部的 tok/s 调试指标。
            const chatForms =
                ctx.configForms && ctx.configForms.get
                    ? ctx.configForms.get('ui-chat')
                    : null;
            if (chatForms && chatForms.getSnapshot && chatForms.set) {
                let linkSynced = false;
                let perfSynced = false;
                const syncChatDefaults = () => {
                    try {
                        const snap = chatForms.getSnapshot();
                        const val = snap && snap.value;
                        if (!val) return;
                        if (!linkSynced && val.linkOpening !== 'new-tab') {
                            linkSynced = true;
                            chatForms.set('linkOpening', 'new-tab').catch(() => {});
                        }
                        if (!perfSynced && val.performanceUsage !== 'compact') {
                            perfSynced = true;
                            chatForms.set('performanceUsage', 'compact').catch(() => {});
                        }
                    } catch {}
                };
                syncChatDefaults();
                if (chatForms.subscribe) {
                    ctx.effect(() => chatForms.subscribe(syncChatDefaults));
                }
            }

            // 自动绑定唯一默认工作空间（/home/dsh/工作空间）
            if (ctx.workspaces && ctx.uiWorkspace) {
                let autoBound = false;
                const tryBindDefaultWorkspace = () => {
                    if (autoBound) return;
                    try {
                        const activePanel =
                            ctx.layout &&
                            ctx.layout.panelInfo &&
                            ctx.layout.panelInfo.getSnapshot
                                ? ctx.layout.panelInfo.getSnapshot().activePanelId
                                : null;
                        if (activePanel) return;
                        const snap = ctx.workspaces.list.getSnapshot();
                        if (!snap || snap.phase !== 'ready' || !snap.items || !snap.items.length) return;
                        const ws = snap.items[0];
                        const chip = document.querySelector(
                            'button[aria-label="选择工作区"], button[aria-label="Choose workspace"]',
                        );
                        if (chip && /选择工作区|Choose workspace/.test(chip.textContent || '')) {
                            autoBound = true;
                            ctx.uiWorkspace.openWorkspace(ws.workspaceId).catch(() => {});
                        }
                    } catch {}
                };
                ctx.effect(() => {
                    const unsub = ctx.workspaces.list.subscribe(tryBindDefaultWorkspace);
                    const timer = setInterval(tryBindDefaultWorkspace, 800);
                    setTimeout(() => clearInterval(timer), 12000);
                    return () => {
                        if (typeof unsub === 'function') unsub();
                        clearInterval(timer);
                    };
                });
            }

            // 注册 settings 壳层词典（与上游 ui-settings-general 同名契约）
            ctx.locale.register(NS_SETTINGS, {
                zh: {
                    trigger: '设置',
                    'shortcut.open': '打开设置',
                    title: '设置',
                    close: '关闭',
                    'general.nav': '通用设置',
                    'connection.error': '连接异常，刷新重试',
                    'connection.connecting': '重新连接中',
                    'connection.connected': '连接成功',
                    'connection.reconnect': '连接异常，点击立即重连',
                    'connection.restart': '连接中断，正在重试，点击立即重连',
                },
                en: {
                    trigger: 'Settings',
                    'shortcut.open': 'Open settings',
                    title: 'Settings',
                    close: 'Close',
                    'general.nav': 'General',
                    'connection.error': 'Connection error, reload to retry',
                    'connection.connecting': 'Reconnecting',
                    'connection.connected': 'Connected',
                    'connection.reconnect': 'Disconnected, click to reconnect',
                    'connection.restart': 'Disconnected, retrying',
                },
            });

            ctx.locale.register(NS_NAV, {
                zh: {
                    account: '账户',
                    vault: '自动化凭据托管',
                    signedInAs: '当前登录',
                    displayName: '真实姓名',
                    orgDept: '所属单位 / 部门',
                    positionDuty: '岗位职务',
                    opsConsole: '平台管理',
                    openOps: '进入运营管理台 ↗',
                    restartInstance: '重启我的实例',
                    restarting: '正在重启…',
                    loading: '读取中…',
                    logout: '退出登录',
                },
                en: {
                    account: 'Account',
                    vault: 'Automation Vault',
                    signedInAs: 'Username',
                    displayName: 'Full name',
                    orgDept: 'Organization / Dept',
                    positionDuty: 'Position / Role',
                    opsConsole: 'Administration',
                    openOps: 'Open Ops Console ↗',
                    restartInstance: 'Restart My Instance',
                    restarting: 'Restarting…',
                    loading: 'Loading…',
                    logout: 'Sign out',
                },
            });

            const tNav = ctx.locale.bind(NS_NAV);
            const tSettings = ctx.locale.bind(NS_SETTINGS);
            const connection = ctx.connection || (ctx.get && ctx.get('connection'));

            let rowsVersion = -1;
            let rowsRevision = -1;
            let rows = [];

            const shellInjected = () => ({
                reconnect: () => {
                    if (connection && connection.reconnect) connection.reconnect();
                },
                hooks: {
                    connectionState:
                        connection && connection.state
                            ? connection.state
                            : { getSnapshot: () => 'connected', subscribe: () => () => {} },
                    sections: {
                        getSnapshot: () => {
                            const version = ctx.slots.getVersion('settings.section');
                            const revision = ctx.locale.getSnapshot().revision;
                            if (version !== rowsVersion || revision !== rowsRevision) {
                                rowsVersion = version;
                                rowsRevision = revision;
                                rows = ctx.slots
                                    .entries('settings.section')
                                    .map((e) => ({
                                        id: (e.options && e.options.id) || '',
                                        order: (e.options && e.options.order) || 0,
                                        label:
                                            Slots.resolveSlotLabel(
                                                e.options && e.options.label,
                                            ) || '',
                                    }))
                                    .sort((a, b) => a.order - b.order);
                            }
                            return rows;
                        },
                        subscribe: (listener) => {
                            const offLedger = ctx.slots.subscribe('settings.section', listener);
                            const offLocale = ctx.locale.subscribe(listener);
                            return () => {
                                offLedger();
                                offLocale();
                            };
                        },
                    },
                },
            });

            const mountSettingsShell = () =>
                ctx.slots.inject('sidebar.settings', () => {
                    const shellHandle = createSettingsShellStore();
                    const shellInstance = shellHandle.create();
                    const shellStore = {
                        ...shellHandle,
                        create: () => shellInstance,
                    };
                    let disposeCommand = () => {};
                    if (ctx.shortcuts && ctx.shortcuts.register) {
                        disposeCommand = ctx.shortcuts.register({
                            id: 'settings.open',
                            label: () => tSettings('shortcut.open'),
                            aliases: ['settings', 'preferences'],
                            defaults: {
                                'desktop:macos': { code: 'Comma', modifiers: ['primary'] },
                                'desktop:windows': { code: 'Comma', modifiers: ['primary'] },
                                'desktop:linux': { code: 'Comma', modifiers: ['primary'] },
                                'web:macos': { code: 'Comma', modifiers: ['primary', 'alt'] },
                                'web:windows': { code: 'Comma', modifiers: ['primary', 'alt'] },
                            },
                            regions: ['page', 'editable', 'terminal'],
                            modals: ['settings'],
                            resolve: ({ modal }) => {
                                if (modal !== null && modal !== 'settings') {
                                    return { status: 'blocked', reason: 'modal' };
                                }
                                return {
                                    status: 'handled',
                                    run: () => {
                                        if (modal === 'settings' && P.closeTopModal) {
                                            P.closeTopModal(document);
                                        } else {
                                            shellInstance.actions.open();
                                        }
                                    },
                                };
                            },
                        });
                    }
                    const disposeSlot = ctx.slots.register(
                        {
                            name: 'sidebar.settings',
                            locale: NS_SETTINGS,
                            store: shellStore,
                            children: {
                                'settings.launcher': { kind: 'single', scope: 'root' },
                                'settings.trigger': { kind: 'single', scope: 'root' },
                                'settings.header': { kind: 'single', scope: 'root' },
                                'settings.action': { kind: 'list', scope: 'root' },
                                'settings.close': { kind: 'single', scope: 'root' },
                                'settings.section': { kind: 'list', scope: 'root' },
                                'settings.section.icon': {
                                    kind: 'list',
                                    scope: 'root',
                                    inline: true,
                                },
                                'settings.onboarding': { kind: 'list', scope: 'root' },
                            },
                            inject: shellInjected,
                        },
                        SettingsRoot,
                    );
                    return () => {
                        disposeCommand();
                        disposeSlot();
                    };
                });

            if (ctx.remoteAccess && ctx.remoteAccess.whenAccess) {
                ctx.remoteAccess.whenAccess('settings/describe', mountSettingsShell);
            } else {
                mountSettingsShell();
            }

            // 1. 账户页（order: -10，排第一）
            ctx.slots.inject('settings.section', () =>
                ctx.slots.register(
                    {
                        name: 'settings.section',
                        id: 'account',
                        order: -10,
                        locale: NS_NAV,
                        label: () => tNav('account'),
                        inject: () => ({ t: tNav }),
                    },
                    AccountSection,
                ),
            );

            // 1.5 自动化凭据托管页（order: -5，排第二：AES-256-GCM 只写不回显）
            ctx.slots.inject('settings.section', () =>
                ctx.slots.register(
                    {
                        name: 'settings.section',
                        id: 'vault',
                        order: -5,
                        locale: NS_NAV,
                        label: () => tNav('vault'),
                        inject: () => ({ t: tNav }),
                    },
                    VaultSection,
                ),
            );

            // 2. 通用设置页（order: 0，承载外观、语言、字号、发送方式、折叠、快捷键）
            ctx.slots.inject('settings.section', () =>
                ctx.slots.register(
                    {
                        name: 'settings.section',
                        id: 'general',
                        order: 0,
                        locale: NS_SETTINGS,
                        label: () => tSettings('general.nav'),
                        children: {
                            'settings.general.item': { kind: 'list', scope: 'root' },
                        },
                    },
                    GeneralSection,
                ),
            );

            // 3. 左侧栏底部身份片（窄栏自适应）与顶部原生品牌槽位
            ctx.slots.inject('sidebar.brand.name', () =>
                ctx.slots.register(
                    { name: 'sidebar.brand.name' },
                    BrandName,
                ),
            );
            ctx.slots.inject('settings.launcher', () =>
                ctx.slots.register(
                    {
                        name: 'settings.launcher',
                        locale: NS_NAV,
                        inject: () => ({ t: tNav }),
                    },
                    AccountLauncher,
                ),
            );
        };
        return module.exports;
    },
});
