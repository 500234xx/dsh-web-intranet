// 工具箱整页：一对一顶替上游 ui-plugin-manager 与 ui-plugin-market。
// 单一页面标题「工具箱」，不设「已安装/发现」双页签，不展示系统必须件与内置配置；
// 顶部提供「全部 / 插件 / 技能 / MCP 服务」类型筛选与搜索；
// 卡片按「平台声明账（mine）× 当前容器实际运行态」精确呈现三态：
//   1. 未安装 → 主按钮「安装」
//   2. 已安装 →「已安装」徽标 + 线框按钮「卸载」
//   3. 待重启生效 / 待重启卸载 → 琥珀徽标 +「立即重启实例」闭环按钮
window.__ModuleLoader__.load({
    id: 'dsh-web-market',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');

        const NS = 'dsh-web-market';
        const PANEL_ID = 'plugins';
        const PBASE = '/services/platform';
        const KINDS = ['plugin', 'skill', 'mcp'];
        const KIND_LABEL = {
            plugin: '插件',
            skill: '技能',
            mcp: 'MCP 服务',
        };

        // 全实例共享的单例会话预热：先探测 /api/whoami，已有会话直接过；
        // 未建会话时仅创建一个隐藏 iframe 走 OAuth，避免与 dsh-web-nav 并发覆写 state cookie。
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

        const api = (p, opts) =>
            fetch(`${PBASE}/api${p}`, {
                credentials: 'same-origin',
                headers: { 'content-type': 'application/json' },
                ...opts,
            }).then((r) =>
                r.json().then((b) => ({ status: r.status, body: b })),
            );

        const css = {
            page: {
                padding: '24px 28px 40px',
                maxWidth: 1080,
                margin: '0 auto',
                width: '100%',
                boxSizing: 'border-box',
                overflowY: 'auto',
                height: '100%',
            },
            header: {
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'flex-start',
                gap: 16,
                flexWrap: 'wrap',
                marginBottom: 16,
            },
            h2: { fontSize: 20, fontWeight: 600, margin: 0 },
            sub: { fontSize: 13, opacity: 0.65, marginTop: 4 },
            banner: {
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 12,
                flexWrap: 'wrap',
                padding: '10px 14px',
                borderRadius: 10,
                marginBottom: 16,
                background: 'rgba(230,150,40,.12)',
                border: '1px solid rgba(230,150,40,.32)',
                fontSize: 13,
            },
            toolbar: {
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                gap: 10,
                flexWrap: 'wrap',
                marginBottom: 18,
            },
            chips: { display: 'flex', gap: 8, flexWrap: 'wrap' },
            chip: {
                padding: '5px 14px',
                borderRadius: 99,
                border: '1px solid var(--dsh-border, rgba(0,0,0,.14))',
                background: 'transparent',
                color: 'inherit',
                cursor: 'pointer',
                fontSize: 13,
            },
            chipOn: {
                padding: '5px 14px',
                borderRadius: 99,
                border: '1px solid var(--dsh-accent, #3c6ef0)',
                background: 'var(--dsh-accent, #3c6ef0)',
                color: '#fff',
                cursor: 'pointer',
                fontSize: 13,
                fontWeight: 500,
            },
            search: {
                padding: '6px 12px',
                borderRadius: 8,
                border: '1px solid var(--dsh-border, rgba(0,0,0,.15))',
                background: 'transparent',
                color: 'inherit',
                fontSize: 13,
                minWidth: 200,
            },
            grid: {
                display: 'grid',
                gap: 14,
                gridTemplateColumns: 'repeat(auto-fill, minmax(290px, 1fr))',
            },
            card: {
                border: '1px solid var(--dsh-border, rgba(0,0,0,.10))',
                borderRadius: 12,
                padding: '16px 18px',
                background: 'var(--dsh-bg-card, rgba(255,255,255,.02))',
                cursor: 'pointer',
                display: 'flex',
                flexDirection: 'column',
                justifyContent: 'space-between',
            },
            cardInstalled: {
                border: '1px solid rgba(39,174,96,.38)',
            },
            cardPending: {
                border: '1px solid rgba(230,150,40,.45)',
            },
            icon: {
                width: 38,
                height: 38,
                borderRadius: 9,
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0,
                background: 'var(--dsh-accent-bg, rgba(60,110,240,.10))',
                color: 'var(--dsh-accent, #3c6ef0)',
                fontSize: 16,
                fontWeight: 600,
                overflow: 'hidden',
            },
            badge: {
                display: 'inline-block',
                fontSize: 11,
                padding: '1px 8px',
                borderRadius: 99,
                background: 'var(--dsh-accent-bg, rgba(60,110,240,.12))',
                color: 'var(--dsh-accent, #3c6ef0)',
                marginRight: 6,
            },
            badgeOk: {
                display: 'inline-block',
                fontSize: 11,
                padding: '1px 8px',
                borderRadius: 99,
                background: 'rgba(39,174,96,.14)',
                color: '#1e874b',
                marginRight: 6,
                fontWeight: 500,
            },
            badgeWarn: {
                display: 'inline-block',
                fontSize: 11,
                padding: '1px 8px',
                borderRadius: 99,
                background: 'rgba(230,150,40,.16)',
                color: '#a06a10',
                marginRight: 6,
                fontWeight: 500,
            },
            ver: { fontSize: 11, opacity: 0.55, marginLeft: 6 },
            muted: { opacity: 0.65, fontSize: 12 },
            mono: {
                opacity: 0.55,
                fontSize: 12,
                fontFamily: 'ui-monospace, monospace',
            },
            desc: {
                opacity: 0.7,
                fontSize: 12.5,
                marginTop: 10,
                lineHeight: 1.5,
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
                minHeight: 37,
            },
            btn: {
                padding: '6px 14px',
                borderRadius: 8,
                border: 'none',
                background: 'var(--dsh-accent, #3c6ef0)',
                color: '#fff',
                cursor: 'pointer',
                fontSize: 13,
            },
            btnWarn: {
                padding: '6px 12px',
                borderRadius: 8,
                border: 'none',
                background: '#d48217',
                color: '#fff',
                cursor: 'pointer',
                fontSize: 12.5,
            },
            btnGhost: {
                padding: '6px 13px',
                borderRadius: 8,
                border: '1px solid var(--dsh-border, rgba(0,0,0,.18))',
                background: 'transparent',
                color: 'inherit',
                cursor: 'pointer',
                fontSize: 13,
            },
            back: {
                fontSize: 13,
                opacity: 0.75,
                cursor: 'pointer',
                marginBottom: 16,
                display: 'inline-block',
            },
            hero: {
                borderRadius: 10,
                overflow: 'hidden',
                margin: '16px 0',
                border: '1px solid var(--dsh-border, rgba(0,0,0,.08))',
            },
            secTitle: {
                fontSize: 13,
                fontWeight: 600,
                margin: '22px 0 10px',
                opacity: 0.85,
            },
            compRow: {
                display: 'flex',
                gap: 10,
                alignItems: 'flex-start',
                padding: '12px 0',
                borderTop: '1px solid var(--dsh-border, rgba(0,0,0,.07))',
            },
            srcRow: {
                display: 'flex',
                justifyContent: 'space-between',
                padding: '10px 0',
                fontSize: 13,
                borderTop: '1px solid var(--dsh-border, rgba(0,0,0,.07))',
            },
        };

        function newest(entry) {
            const vs = entry.versions || [];
            return vs.length ? vs[vs.length - 1] : null;
        }

        function PkgIcon({ detail, title, size }) {
            const s = size || 38;
            if (detail && detail.icon)
                return jsx('span', {
                    style: {
                        ...css.icon,
                        width: s,
                        height: s,
                        background: 'transparent',
                    },
                    dangerouslySetInnerHTML: { __html: detail.icon },
                });
            return jsx('span', {
                style: { ...css.icon, width: s, height: s },
                children: (title || '?').slice(0, 1),
            });
        }

        const toast = (text) => {
            let host = document.getElementById('dsh-web-market-toast');
            if (!host) {
                host = document.createElement('div');
                host.id = 'dsh-web-market-toast';
                host.style.cssText =
                    'position:fixed;bottom:24px;left:50%;' +
                    'transform:translateX(-50%);z-index:99999;' +
                    'display:flex;flex-direction:column;gap:8px;' +
                    'align-items:center;pointer-events:none;';
                document.body.appendChild(host);
            }
            const el = document.createElement('div');
            el.textContent = text;
            el.style.cssText =
                'background:rgba(30,32,38,.94);color:#fff;font-size:13px;' +
                'padding:9px 18px;border-radius:10px;' +
                'box-shadow:0 4px 14px rgba(0,0,0,.25);opacity:0;' +
                'transition:opacity .25s;max-width:70vw;';
            host.appendChild(el);
            requestAnimationFrame(() => {
                el.style.opacity = '1';
            });
            setTimeout(() => {
                el.style.opacity = '0';
                setTimeout(() => el.remove(), 300);
            }, 4200);
        };

        async function triggerInstanceRestart(setRestarting) {
            if (setRestarting) setRestarting(true);
            toast('正在重启实例，完成后将自动重新进入工作区…');
            let spawnUrl = '';
            try {
                const r = await api('/instance/restart', {
                    method: 'POST',
                    body: '{}',
                });
                if (r.status === 200 && r.body && r.body.spawn_url) {
                    spawnUrl = r.body.spawn_url;
                }
            } catch {}
            const m = location.pathname.match(/^\/user\/([^/]+)\//);
            location.href = spawnUrl || (m ? `/hub/spawn/${m[1]}` : '/hub/home');
        }

        // 计算单张卡片的精确状态：
        // - installed: 已声明且当前实例已生效
        // - uninstalled: 未声明且当前实例未加载
        // - pending-install: 已声明但需重启实例才加载
        // - pending-uninstall: 已取消声明但当前实例尚未重启卸除
        function itemStatus(entry, runtime, hotPending) {
            const name = entry.name;
            const kind = entry.kind || 'plugin';
            const declared = !!entry.mine;
            const flag = hotPending[name];
            if (flag === 'pending-install') return 'pending-install';
            if (flag === 'pending-uninstall') return 'pending-uninstall';
            const activeNow =
                kind === 'plugin'
                    ? runtime.plugins.has(name)
                    : runtime.booted.has(name);
            if (declared && activeNow) return 'installed';
            if (!declared && !activeNow) return 'uninstalled';
            return declared ? 'pending-install' : 'pending-uninstall';
        }

        function StatusBadges({ entry, status }) {
            const kind = entry.kind || 'plugin';
            const exp = entry.detail && entry.detail.experimental;
            return jsxs(React.Fragment, {
                children: [
                    jsx('span', {
                        style: css.badge,
                        children: KIND_LABEL[kind] || kind,
                    }),
                    status === 'installed' &&
                        jsx('span', {
                            style: css.badgeOk,
                            'data-testid': 'badge-installed',
                            children: '已安装',
                        }),
                    status === 'pending-install' &&
                        jsx('span', {
                            style: css.badgeWarn,
                            'data-testid': 'badge-pending',
                            children: '待重启生效',
                        }),
                    status === 'pending-uninstall' &&
                        jsx('span', {
                            style: css.badgeWarn,
                            'data-testid': 'badge-pending-rm',
                            children: '待重启卸载',
                        }),
                    exp &&
                        jsx('span', {
                            style: css.badgeWarn,
                            children: '实验性',
                        }),
                ],
            });
        }

        function ActionRow({ status, busy, onAct, onRestart, entry }) {
            if (busy)
                return jsx('span', { style: css.muted, children: '处理中…' });
            if (status === 'pending-install') {
                return jsxs('div', {
                    style: { display: 'flex', gap: 8, flexWrap: 'wrap' },
                    onClick: (e) => e.stopPropagation(),
                    children: [
                        jsx('button', {
                            style: css.btnWarn,
                            onClick: () => onRestart(),
                            children: '立即重启实例',
                        }),
                        jsx('button', {
                            style: css.btnGhost,
                            onClick: () => onAct('uninstall', entry),
                            children: '取消安装',
                        }),
                    ],
                });
            }
            if (status === 'pending-uninstall') {
                return jsxs('div', {
                    style: { display: 'flex', gap: 8, flexWrap: 'wrap' },
                    onClick: (e) => e.stopPropagation(),
                    children: [
                        jsx('button', {
                            style: css.btnWarn,
                            onClick: () => onRestart(),
                            children: '立即重启实例',
                        }),
                        jsx('button', {
                            style: css.btnGhost,
                            onClick: () => onAct('install', entry),
                            children: '保留安装',
                        }),
                    ],
                });
            }
            const installed = status === 'installed';
            return jsx('button', {
                style: installed ? css.btnGhost : css.btn,
                onClick: (e) => {
                    e.stopPropagation();
                    onAct(installed ? 'uninstall' : 'install', entry);
                },
                children: installed ? '卸载' : '安装',
            });
        }

        function EntryCard({ entry, status, busy, onOpen, onAct, onRestart }) {
            const v = newest(entry);
            const title = entry.title || entry.name;
            const extraBorder =
                status === 'installed'
                    ? css.cardInstalled
                    : status.startsWith('pending')
                      ? css.cardPending
                      : {};
            return jsxs('div', {
                style: { ...css.card, ...extraBorder },
                'data-testid': `toolbox-card-${entry.name}`,
                onClick: onOpen,
                children: [
                    jsxs('div', {
                        children: [
                            jsxs('div', {
                                style: {
                                    display: 'flex',
                                    gap: 10,
                                    alignItems: 'flex-start',
                                },
                                children: [
                                    jsx(PkgIcon, {
                                        detail: entry.detail,
                                        title,
                                    }),
                                    jsxs('div', {
                                        style: { minWidth: 0, flex: 1 },
                                        children: [
                                            jsxs('div', {
                                                children: [
                                                    jsx('b', {
                                                        children: title,
                                                    }),
                                                    v &&
                                                        jsx('span', {
                                                            style: css.ver,
                                                            children: `v${v.version}`,
                                                        }),
                                                ],
                                            }),
                                            jsx('div', {
                                                style: { marginTop: 5 },
                                                children: jsx(StatusBadges, {
                                                    entry,
                                                    status,
                                                }),
                                            }),
                                        ],
                                    }),
                                ],
                            }),
                            jsx('div', {
                                style: css.desc,
                                children: entry.description || entry.name,
                            }),
                        ],
                    }),
                    jsx('div', {
                        style: { marginTop: 14 },
                        children: jsx(ActionRow, {
                            status,
                            busy,
                            onAct,
                            onRestart,
                            entry,
                        }),
                    }),
                ],
            });
        }

        function DetailView({
            entry,
            status,
            busy,
            onBack,
            onAct,
            onRestart,
        }) {
            const v = newest(entry);
            const d = entry.detail || {};
            const title = entry.title || entry.name;
            const comps = Array.isArray(d.components) ? d.components : [];
            const kind = entry.kind || 'plugin';
            const registry = v && v.source && v.source.registry;
            return jsxs('div', {
                style: { maxWidth: 780 },
                children: [
                    jsx('span', {
                        style: css.back,
                        onClick: onBack,
                        children: '‹ 返回工具箱',
                    }),
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            gap: 14,
                            alignItems: 'flex-start',
                            flexWrap: 'wrap',
                        },
                        children: [
                            jsx(PkgIcon, { detail: d, title, size: 48 }),
                            jsxs('div', {
                                style: { flex: 1, minWidth: 220 },
                                children: [
                                    jsxs('div', {
                                        children: [
                                            jsx('b', {
                                                style: { fontSize: 18 },
                                                children: title,
                                            }),
                                            v &&
                                                jsx('span', {
                                                    style: css.ver,
                                                    children: `v${v.version}`,
                                                }),
                                            jsx('span', {
                                                style: { marginLeft: 6 },
                                                children: jsx(StatusBadges, {
                                                    entry,
                                                    status,
                                                }),
                                            }),
                                        ],
                                    }),
                                    jsx('div', {
                                        style: { ...css.mono, marginTop: 4 },
                                        children: entry.name,
                                    }),
                                    jsx('div', {
                                        style: {
                                            ...css.muted,
                                            marginTop: 8,
                                            fontSize: 13,
                                        },
                                        children: entry.description || '',
                                    }),
                                ],
                            }),
                            jsx('div', {
                                onClick: (e) => e.stopPropagation(),
                                children: jsx(ActionRow, {
                                    status,
                                    busy,
                                    onAct,
                                    onRestart,
                                    entry,
                                }),
                            }),
                        ],
                    }),
                    d.preview &&
                        jsx('div', {
                            style: css.hero,
                            dangerouslySetInnerHTML: { __html: d.preview },
                        }),
                    comps.length > 0 &&
                        jsxs(React.Fragment, {
                            children: [
                                jsxs('div', {
                                    style: css.secTitle,
                                    children: [
                                        '包含的组件 ',
                                        jsx('span', {
                                            style: css.muted,
                                            children: `共 ${comps.length} 个`,
                                        }),
                                    ],
                                }),
                                jsxs('div', {
                                    children: comps.map((c) =>
                                        jsxs(
                                            'div',
                                            {
                                                style: css.compRow,
                                                children: [
                                                    jsx('span', {
                                                        style: {
                                                            ...css.icon,
                                                            width: 28,
                                                            height: 28,
                                                            fontSize: 13,
                                                        },
                                                        children: (
                                                            c.title || '?'
                                                        ).slice(0, 1),
                                                    }),
                                                    jsxs('div', {
                                                        style: { minWidth: 0 },
                                                        children: [
                                                            jsxs('div', {
                                                                children: [
                                                                    jsx('b', {
                                                                        style: {
                                                                            fontSize: 13,
                                                                        },
                                                                        children:
                                                                            c.title ||
                                                                            c.id,
                                                                    }),
                                                                    jsx('span', {
                                                                        style: {
                                                                            ...css.muted,
                                                                            marginLeft: 8,
                                                                        },
                                                                        children:
                                                                            c.id ||
                                                                            '',
                                                                    }),
                                                                ],
                                                            }),
                                                            jsx('div', {
                                                                style: css.muted,
                                                                children:
                                                                    c.description ||
                                                                    '',
                                                            }),
                                                            jsx('div', {
                                                                style: css.mono,
                                                                children: c.name,
                                                            }),
                                                        ],
                                                    }),
                                                ],
                                            },
                                            c.name,
                                        ),
                                    ),
                                }),
                            ],
                        }),
                    entry.mcp &&
                        jsxs(React.Fragment, {
                            children: [
                                jsx('div', {
                                    style: css.secTitle,
                                    children: '连接规格',
                                }),
                                jsxs('div', {
                                    style: {
                                        ...css.muted,
                                        fontFamily: 'ui-monospace, monospace',
                                    },
                                    children: [
                                        entry.mcp.url &&
                                            jsxs('div', {
                                                children: [
                                                    'URL: ',
                                                    entry.mcp.url,
                                                ],
                                            }),
                                        entry.mcp.command &&
                                            jsxs('div', {
                                                children: [
                                                    '命令: ',
                                                    entry.mcp.command,
                                                    ' ',
                                                    (entry.mcp.args || []).join(
                                                        ' ',
                                                    ),
                                                ],
                                            }),
                                    ],
                                }),
                            ],
                        }),
                    jsxs('div', {
                        children: [
                            jsx('div', {
                                style: css.secTitle,
                                children: '来源信息',
                            }),
                            jsxs('div', {
                                style: css.srcRow,
                                children: [
                                    jsx('span', {
                                        style: css.muted,
                                        children: '分发来源',
                                    }),
                                    jsx('span', {
                                        children: registry
                                            ? `内网工具箱（${registry.replace(/^https?:\/\//, '')}）`
                                            : '内网工具箱',
                                    }),
                                ],
                            }),
                            jsxs('div', {
                                style: css.srcRow,
                                children: [
                                    jsx('span', {
                                        style: css.muted,
                                        children: '当前版本',
                                    }),
                                    jsx('span', {
                                        children: v ? v.version : '—',
                                    }),
                                ],
                            }),
                            jsxs('div', {
                                style: css.srcRow,
                                children: [
                                    jsx('span', {
                                        style: css.muted,
                                        children: '能力类型',
                                    }),
                                    jsx('span', {
                                        children: KIND_LABEL[kind] || kind,
                                    }),
                                ],
                            }),
                        ],
                    }),
                ],
            });
        }

        function ToolboxPage({ t, remote }) {
            const [state, setState] = React.useState({ status: 'loading' });
            const [runtime, setRuntime] = React.useState({
                plugins: new Set(),
                booted: new Set(),
            });
            const [hotPending, setHotPending] = React.useState({});
            const [kindFilter, setKindFilter] = React.useState('');
            const [query, setQuery] = React.useState('');
            const [busy, setBusy] = React.useState(null);
            const [restarting, setRestarting] = React.useState(false);
            const [selected, setSelected] = React.useState(null);

            const loadAll = async (off) => {
                try {
                    const [idxResp, bundlesResp, rtResp] = await Promise.all([
                        fetch(`${PBASE}/plugin-index.json`, {
                            credentials: 'same-origin',
                        }).then((r) => (r.ok ? r.json() : null)),
                        remote &&
                        remote.pluginManager &&
                        remote.pluginManager.listBundles
                            ? remote.pluginManager
                                  .listBundles()
                                  .catch(() => [])
                            : Promise.resolve([]),
                        fetch('api/dsh-web-market/runtime-state', {
                            credentials: 'same-origin',
                        })
                            .then((r) => (r.ok ? r.json() : null))
                            .catch(() => null),
                    ]);
                    if (off && off.current) return;
                    const plugSet = new Set();
                    for (const b of Array.isArray(bundlesResp)
                        ? bundlesResp
                        : []) {
                        if (b && b.name) plugSet.add(b.name);
                    }
                    if (rtResp && Array.isArray(rtResp.profilePlugins)) {
                        for (const p of rtResp.profilePlugins) plugSet.add(p);
                    }
                    const bootSet = new Set(
                        rtResp && Array.isArray(rtResp.booted)
                            ? rtResp.booted
                            : [],
                    );
                    setRuntime({ plugins: plugSet, booted: bootSet });
                    setState(
                        idxResp
                            ? { status: 'ready', index: idxResp }
                            : { status: 'error' },
                    );
                } catch {
                    if (off && off.current) return;
                    setState({ status: 'error' });
                }
            };

            React.useEffect(() => {
                const off = { current: false };
                warmPlatformSession().then(() => loadAll(off));
                return () => {
                    off.current = true;
                };
            }, []);

            const onRestart = () => triggerInstanceRestart(setRestarting);

            const act = async (op, entry) => {
                setBusy(entry.name);
                try {
                    const r = await api(`/toolbox/${op}`, {
                        method: 'POST',
                        body: JSON.stringify({ name: entry.name }),
                    });
                    if (r.status !== 200) {
                        toast(
                            r.status === 404
                                ? '该能力不在目录中（可能已下架），请刷新页面'
                                : `${op === 'install' ? '安装' : '卸载'}失败（HTTP ${r.status}）`,
                        );
                        return;
                    }
                    const kind = entry.kind || 'plugin';
                    const v = newest(entry);
                    const reg = (v && v.source && v.source.registry) || '';
                    if (op === 'install') {
                        if (kind === 'plugin' && v && reg && remote?.pluginManager?.installBundle) {
                            try {
                                const res =
                                    await remote.pluginManager.installBundle(
                                        `${entry.name}@${v.version}`,
                                        { registry: reg },
                                    );
                                const app =
                                    res && res.value && res.value.application;
                                if (res && res.ok === true && app === 'done') {
                                    setHotPending((prev) => {
                                        const next = { ...prev };
                                        delete next[entry.name];
                                        return next;
                                    });
                                    toast('已安装并即时生效');
                                } else {
                                    setHotPending((prev) => ({
                                        ...prev,
                                        [entry.name]: 'pending-install',
                                    }));
                                    toast('已记录安装声明：点击「立即重启实例」即可加载生效');
                                }
                            } catch {
                                setHotPending((prev) => ({
                                    ...prev,
                                    [entry.name]: 'pending-install',
                                }));
                                toast('已记录安装声明：点击「立即重启实例」即可加载生效');
                            }
                        } else {
                            toast('已记录安装声明：点击「立即重启实例」即可装载生效');
                        }
                    } else if (kind === 'plugin' && remote?.pluginManager?.removeBundle) {
                        try {
                            const res =
                                await remote.pluginManager.removeBundle(
                                    entry.name,
                                );
                            const app =
                                res && res.value && res.value.application;
                            if (
                                res &&
                                res.ok === true &&
                                (!app || app === 'done')
                            ) {
                                setHotPending((prev) => {
                                    const next = { ...prev };
                                    delete next[entry.name];
                                    return next;
                                });
                                toast('已卸载并即时生效');
                            } else {
                                setHotPending((prev) => ({
                                    ...prev,
                                    [entry.name]: 'pending-uninstall',
                                }));
                                toast('已取消安装声明：点击「立即重启实例」完成卸载');
                            }
                        } catch {
                            setHotPending((prev) => ({
                                ...prev,
                                [entry.name]: 'pending-uninstall',
                            }));
                            toast('已取消安装声明：点击「立即重启实例」完成卸载');
                        }
                    } else {
                        toast('已取消安装声明：点击「立即重启实例」后不再加载');
                    }
                } finally {
                    setBusy(null);
                    await loadAll();
                }
            };

            const entries =
                state.status === 'ready'
                    ? state.index.plugins || []
                    : [];
            const statusByName = {};
            let pendingCount = 0;
            for (const e of entries) {
                const st = itemStatus(e, runtime, hotPending);
                statusByName[e.name] = st;
                if (st === 'pending-install' || st === 'pending-uninstall') {
                    pendingCount += 1;
                }
            }

            if (selected && state.status === 'ready') {
                const entry = entries.find((e) => e.name === selected);
                if (entry) {
                    return jsx('div', {
                        style: css.page,
                        children: jsx(DetailView, {
                            entry,
                            status: statusByName[entry.name] || 'uninstalled',
                            busy: busy === entry.name || restarting,
                            onAct: act,
                            onRestart,
                            onBack: () => setSelected(null),
                        }),
                    });
                }
            }

            const q = query.trim().toLowerCase();
            const filtered = entries.filter((e) => {
                const k = e.kind || 'plugin';
                if (kindFilter && k !== kindFilter) return false;
                if (!q) return true;
                return (
                    (e.title || '').toLowerCase().includes(q) ||
                    (e.name || '').toLowerCase().includes(q) ||
                    (e.description || '').toLowerCase().includes(q)
                );
            });

            return jsxs('div', {
                style: css.page,
                'data-testid': 'toolbox-page',
                children: [
                    jsxs('div', {
                        style: css.header,
                        children: [
                            jsxs('div', {
                                children: [
                                    jsx('h2', {
                                        style: css.h2,
                                        'data-testid': 'toolbox-page-title',
                                        children: t('navPanel'),
                                    }),
                                    jsx('div', {
                                        style: css.sub,
                                        children: t('subtitle'),
                                    }),
                                ],
                            }),
                            jsx('button', {
                                style: css.btnGhost,
                                disabled: state.status === 'loading' || restarting,
                                onClick: () => loadAll(),
                                children: '刷新目录',
                            }),
                        ],
                    }),
                    pendingCount > 0 &&
                        jsxs('div', {
                            style: css.banner,
                            'data-testid': 'toolbox-restart-banner',
                            children: [
                                jsx('span', {
                                    children: `有 ${pendingCount} 项能力变更需重启实例后正式生效`,
                                }),
                                jsx('button', {
                                    style: css.btnWarn,
                                    disabled: restarting,
                                    onClick: onRestart,
                                    children: restarting
                                        ? '正在重启…'
                                        : '立即重启实例',
                                }),
                            ],
                        }),
                    jsxs('div', {
                        style: css.toolbar,
                        children: [
                            jsxs('div', {
                                style: css.chips,
                                'data-testid': 'toolbox-filters',
                                children: ['', ...KINDS].map((k) => {
                                    const count = k
                                        ? entries.filter(
                                              (e) => (e.kind || 'plugin') === k,
                                          ).length
                                        : entries.length;
                                    const label = k
                                        ? KIND_LABEL[k]
                                        : '全部';
                                    const active = kindFilter === k;
                                    return jsx(
                                        'button',
                                        {
                                            type: 'button',
                                            style: active
                                                ? css.chipOn
                                                : css.chip,
                                            'data-kind': k || 'all',
                                            onClick: () => setKindFilter(k),
                                            children: `${label} ${count}`,
                                        },
                                        k || 'all',
                                    );
                                }),
                            }),
                            jsx('input', {
                                style: css.search,
                                value: query,
                                onChange: (e) => setQuery(e.target.value),
                                placeholder: '搜索工具名称或说明…',
                            }),
                        ],
                    }),
                    state.status === 'loading' &&
                        jsx('div', {
                            style: css.muted,
                            children: t('loading'),
                        }),
                    state.status === 'error' &&
                        jsx('div', {
                            style: css.muted,
                            children: t('loadError'),
                        }),
                    state.status === 'ready' &&
                        (filtered.length === 0
                            ? jsx('div', {
                                  style: { ...css.muted, padding: '24px 0' },
                                  children: entries.length
                                      ? '当前筛选条件下没有匹配项'
                                      : t('empty'),
                              })
                            : jsx('div', {
                                  style: css.grid,
                                  children: filtered.map((e) =>
                                      jsx(
                                          EntryCard,
                                          {
                                              entry: e,
                                              status:
                                                  statusByName[e.name] ||
                                                  'uninstalled',
                                              busy:
                                                  busy === e.name || restarting,
                                              onAct: act,
                                              onRestart,
                                              onOpen: () => setSelected(e.name),
                                          },
                                          e.name,
                                      ),
                                  ),
                              })),
                ],
            });
        }

        function NavPanelIcon() {
            return jsx('span', {
                style: { display: 'inline-flex' },
                children: jsxs('svg', {
                    'aria-hidden': true,
                    width: 16,
                    height: 16,
                    viewBox: '0 0 16 16',
                    fill: 'none',
                    children: [
                        jsx('rect', {
                            x: 2.5,
                            y: 6,
                            width: 11,
                            height: 8.5,
                            rx: 1.5,
                            stroke: 'currentColor',
                        }),
                        jsx('path', {
                            d: 'M5.5 6V4.5a2.5 2.5 0 0 1 5 0V6',
                            stroke: 'currentColor',
                        }),
                    ],
                }),
            });
        }

        exports.inject = [
            'slots',
            'locale',
            'remote',
            'remote.pluginManager',
        ];

        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    loading: '读取中…',
                    loadError: '工具箱目录读取失败，请点击右上角刷新重试',
                    empty: '工具箱目录暂无已上架的可安装项',
                    navPanel: '工具箱',
                    subtitle: '按需安装或卸载单位提供的插件、技能与 MCP 服务',
                },
                en: {
                    loading: 'Loading…',
                    loadError: 'Failed to load toolbox catalog',
                    empty: 'No items published in toolbox yet',
                    navPanel: 'Toolbox',
                    subtitle:
                        'Install or remove plugins, skills, and MCP services on demand',
                },
            });
            const t = ctx.locale.bind(NS);
            ctx.slots.register(
                {
                    name: 'main',
                    key: PANEL_ID,
                    locale: NS,
                    inject: () => ({ t, remote: ctx.remote }),
                },
                ToolboxPage,
            );
            ctx.slots.inject('sidebar.panellist', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.panellist',
                        id: PANEL_ID,
                        order: 0,
                        label: () => t('navPanel'),
                        locale: NS,
                    },
                    NavPanelIcon,
                ),
            );
        };
        return module.exports;
    },
});
