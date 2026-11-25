// 工具箱整页：一对一顶替上游 ui-plugin-manager 与 ui-plugin-market。
// 严格对齐 DSH 原生视觉语言（--dsw-alias-* 设计令牌、通栏轻量行列表、44px 细框图标、
// 下划线分类切换与原生搜索框），按「平台声明账 × 容器实际运行态」精确呈现三态：
//   1. 未安装 → 主按钮「安装」
//   2. 已安装 →「已安装」细态标记 + 轻量「卸载」按钮
//   3. 待重启生效 / 待重启卸载 → 顶部提示条 +「立即重启实例」闭环按钮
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

        const NATIVE_CSS = `
.dsh-mkt-page {
    padding: 24px 32px 48px;
    max-width: 840px;
    margin: 0 auto;
    width: 100%;
    box-sizing: border-box;
    overflow-y: auto;
    height: 100%;
    color: var(--dsw-alias-label-primary, #111B19);
    font-size: 14px;
    line-height: 20px;
}
.dsh-mkt-hd {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 14px;
}
.dsh-mkt-title {
    font-size: 20px;
    font-weight: 600;
    line-height: 28px;
    margin: 0;
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-mkt-sub {
    font-size: 13px;
    color: var(--dsw-alias-label-tertiary, #64726F);
    margin: 2px 0 0;
}
.dsh-mkt-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    border-bottom: 1px solid var(--dsw-alias-border-l3, #E6ECEA);
    margin-bottom: 12px;
}
.dsh-mkt-tabs {
    display: flex;
    align-items: center;
    gap: 4px;
}
.dsh-mkt-tab {
    position: relative;
    border: 0;
    background: transparent;
    color: var(--dsw-alias-label-secondary, #5A6966);
    padding: 8px 12px;
    font-size: 13.5px;
    font-weight: 500;
    cursor: pointer;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
    transition: color .12s, border-color .12s;
}
.dsh-mkt-tab:hover {
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-mkt-tab.on {
    color: var(--sgcc-green, #006B5B);
    border-bottom-color: var(--sgcc-green, #006B5B);
    font-weight: 600;
}
.dsh-mkt-tab-cnt {
    font-size: 11.5px;
    opacity: .65;
    margin-left: 4px;
    font-variant-numeric: tabular-nums;
}
.dsh-mkt-search-wrap {
    position: relative;
    margin-bottom: 6px;
}
.dsh-mkt-search {
    height: 32px;
    padding: 0 10px 0 30px;
    border-radius: var(--dsw-radius-md, 8px);
    border: 1px solid var(--dsw-alias-border-l3, #D5DFDC);
    background: var(--dsw-alias-bg-primary, transparent);
    color: inherit;
    font-size: 13px;
    width: 220px;
    box-sizing: border-box;
    outline: none;
    transition: border-color .12s;
}
.dsh-mkt-search:focus {
    border-color: var(--sgcc-green, #006B5B);
}
.dsh-mkt-search-ico {
    position: absolute;
    left: 9px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--dsw-alias-label-tertiary, #788783);
    pointer-events: none;
    display: inline-flex;
}
.dsh-mkt-notice {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    padding: 10px 14px;
    border-radius: var(--dsw-radius-md, 8px);
    background: var(--dsw-alias-state-warn-tertiary, rgba(217, 119, 6, 0.08));
    border: 1px solid rgba(217, 119, 6, 0.24);
    color: var(--dsw-alias-label-secondary, #6B4500);
    font-size: 13px;
    margin-bottom: 14px;
}
.dsh-mkt-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
}
.dsh-mkt-row {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 12px 12px;
    margin: 0 -12px;
    border-radius: var(--dsw-radius-xl, 12px);
    cursor: pointer;
    transition: background .12s;
}
.dsh-mkt-row:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.04));
}
.dsh-mkt-icon {
    width: 44px;
    height: 44px;
    border-radius: var(--dsw-radius-lg, 10px);
    border: 0.5px solid var(--dsw-alias-border-l3, rgba(0, 0, 0, 0.10));
    background: var(--dsw-alias-bg-primary, #fff);
    color: var(--dsw-alias-label-secondary, #4A5956);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: none;
    font-size: 16px;
    font-weight: 600;
    overflow: hidden;
}
.dsh-mkt-main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
}
.dsh-mkt-title-row {
    display: flex;
    align-items: center;
    gap: 7px;
    flex-wrap: wrap;
    min-width: 0;
}
.dsh-mkt-name {
    font-size: 14px;
    font-weight: 500;
    line-height: 20px;
    color: var(--dsw-alias-label-primary, #111B19);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.dsh-mkt-ver {
    font-size: 11.5px;
    color: var(--dsw-alias-label-tertiary, #788783);
    font-variant-numeric: tabular-nums;
}
.dsh-mkt-tag {
    display: inline-flex;
    align-items: center;
    font-size: 11px;
    line-height: 16px;
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--dsw-alias-bg-secondary, rgba(0, 0, 0, 0.05));
    color: var(--dsw-alias-label-secondary, #55625F);
}
.dsh-mkt-tag.ok {
    background: rgba(0, 107, 91, 0.10);
    color: var(--sgcc-green, #006B5B);
}
.dsh-mkt-tag.warn {
    background: rgba(217, 119, 6, 0.12);
    color: #9A5B00;
}
.dsh-mkt-desc {
    font-size: 13px;
    line-height: 18px;
    color: var(--dsw-alias-label-tertiary, #64726F);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.dsh-mkt-end {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 8px;
}
.dsh-mkt-btn {
    height: 30px;
    padding: 0 13px;
    border-radius: var(--dsw-radius-md, 7px);
    border: 1px solid transparent;
    font-size: 12.5px;
    font-weight: 500;
    cursor: pointer;
    font-family: inherit;
    transition: opacity .12s, background .12s, border-color .12s;
    display: inline-flex;
    align-items: center;
    gap: 4px;
}
.dsh-mkt-btn.pri {
    background: var(--sgcc-green, #006B5B);
    color: #fff;
}
.dsh-mkt-btn.pri:hover { opacity: .9; }
.dsh-mkt-btn.ghost {
    background: transparent;
    border-color: var(--dsw-alias-border-l3, #D5DFDC);
    color: var(--dsw-alias-label-secondary, #3A4946);
}
.dsh-mkt-btn.ghost:hover {
    background: var(--dsw-alias-interactive-bg-hover, rgba(0, 0, 0, 0.04));
    color: var(--dsw-alias-label-primary, #111B19);
}
.dsh-mkt-btn.warn {
    background: #C97A12;
    color: #fff;
}
.dsh-mkt-btn:disabled { opacity: .55; cursor: not-allowed; }
.dsh-mkt-back {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 13px;
    color: var(--dsw-alias-label-secondary, #5A6966);
    cursor: pointer;
    margin-bottom: 18px;
    border: 0;
    background: transparent;
    padding: 0;
}
.dsh-mkt-back:hover { color: var(--sgcc-green, #006B5B); }
.dsh-mkt-sec {
    font-size: 13px;
    font-weight: 600;
    color: var(--dsw-alias-label-primary, #111B19);
    margin: 22px 0 8px;
}
.dsh-mkt-kv-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 10px 0;
    font-size: 13px;
    border-top: 0.5px solid var(--dsw-alias-border-l3, rgba(0, 0, 0, 0.08));
}
.dsh-mkt-empty {
    text-align: center;
    padding: 56px 0;
    color: var(--dsw-alias-label-tertiary, #64726F);
    font-size: 13px;
}
`;

        function ensureStyle() {
            if (document.getElementById('dsh-web-market-css')) return;
            const s = document.createElement('style');
            s.id = 'dsh-web-market-css';
            s.textContent = NATIVE_CSS;
            document.head.appendChild(s);
        }

        function warmPlatformSession() {
            const m = location.pathname.match(/^\/user\/([^/]+)(?:\/|$)/);
            const expected = m ? decodeURIComponent(m[1]) : '';
            if (!window.__dshPlatformWarm) {
                window.__dshPlatformWarm = fetch(`${PBASE}/api/whoami`, {
                    credentials: 'same-origin',
                })
                    .then((r) => (r.ok ? r.json() : null))
                    .catch(() => null)
                    .then((me) => {
                        if (me && (!expected || me.username === expected)) return me;
                        return new Promise((resolve) => {
                            const f = document.createElement('iframe');
                            f.style.display = 'none';
                            const done = () => {
                                setTimeout(() => {
                                    try { f.remove(); } catch {}
                                    resolve(null);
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

        function newest(entry) {
            const vs = entry.versions || [];
            return vs.length ? vs[vs.length - 1] : null;
        }

        function PkgIcon({ detail, title, size }) {
            const s = size || 44;
            if (detail && detail.icon) {
                return jsx('span', {
                    className: 'dsh-mkt-icon',
                    style: { width: s, height: s },
                    dangerouslySetInnerHTML: { __html: detail.icon },
                });
            }
            return jsx('span', {
                className: 'dsh-mkt-icon',
                style: { width: s, height: s, fontSize: Math.round(s * 0.38) },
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
                'background:rgba(20,30,28,.94);color:#fff;font-size:13px;' +
                'padding:8px 16px;border-radius:8px;' +
                'box-shadow:0 4px 14px rgba(0,0,0,.20);opacity:0;' +
                'transition:opacity .2s;max-width:70vw;';
            host.appendChild(el);
            requestAnimationFrame(() => { el.style.opacity = '1'; });
            setTimeout(() => {
                el.style.opacity = '0';
                setTimeout(() => el.remove(), 250);
            }, 4000);
        };

        async function triggerInstanceRestart(setRestarting) {
            if (setRestarting) setRestarting(true);
            toast('正在重启实例，完成后将自动返回工作台…');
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
                        className: 'dsh-mkt-tag',
                        children: KIND_LABEL[kind] || kind,
                    }),
                    status === 'installed' &&
                        jsx('span', {
                            className: 'dsh-mkt-tag ok',
                            'data-testid': 'badge-installed',
                            children: '已安装',
                        }),
                    status === 'pending-install' &&
                        jsx('span', {
                            className: 'dsh-mkt-tag warn',
                            'data-testid': 'badge-pending',
                            children: '待重启生效',
                        }),
                    status === 'pending-uninstall' &&
                        jsx('span', {
                            className: 'dsh-mkt-tag warn',
                            'data-testid': 'badge-pending-rm',
                            children: '待重启卸载',
                        }),
                    exp &&
                        jsx('span', {
                            className: 'dsh-mkt-tag warn',
                            children: '实验性',
                        }),
                ],
            });
        }

        function ActionRow({ status, busy, onAct, onRestart, entry }) {
            if (busy) {
                return jsx('span', {
                    style: { fontSize: 12, color: 'var(--dsw-alias-label-tertiary, #64726F)' },
                    children: '处理中…',
                });
            }
            if (status === 'pending-install') {
                return jsxs('div', {
                    className: 'dsh-mkt-end',
                    onClick: (e) => e.stopPropagation(),
                    children: [
                        jsx('button', {
                            type: 'button',
                            className: 'dsh-mkt-btn warn',
                            onClick: () => onRestart(),
                            children: '重启生效',
                        }),
                        jsx('button', {
                            type: 'button',
                            className: 'dsh-mkt-btn ghost',
                            onClick: () => onAct('uninstall', entry),
                            children: '取消',
                        }),
                    ],
                });
            }
            if (status === 'pending-uninstall') {
                return jsxs('div', {
                    className: 'dsh-mkt-end',
                    onClick: (e) => e.stopPropagation(),
                    children: [
                        jsx('button', {
                            type: 'button',
                            className: 'dsh-mkt-btn warn',
                            onClick: () => onRestart(),
                            children: '重启卸载',
                        }),
                        jsx('button', {
                            type: 'button',
                            className: 'dsh-mkt-btn ghost',
                            onClick: () => onAct('install', entry),
                            children: '保留',
                        }),
                    ],
                });
            }
            const installed = status === 'installed';
            return jsx('div', {
                className: 'dsh-mkt-end',
                onClick: (e) => e.stopPropagation(),
                children: jsx('button', {
                    type: 'button',
                    className: installed ? 'dsh-mkt-btn ghost' : 'dsh-mkt-btn pri',
                    onClick: () => onAct(installed ? 'uninstall' : 'install', entry),
                    children: installed ? '卸载' : '安装',
                }),
            });
        }

        function EntryRow({ entry, status, busy, onOpen, onAct, onRestart }) {
            const v = newest(entry);
            const title = entry.title || entry.name;
            return jsxs('li', {
                className: 'dsh-mkt-row',
                'data-testid': `toolbox-card-${entry.name}`,
                onClick: onOpen,
                children: [
                    jsx(PkgIcon, { detail: entry.detail, title, size: 44 }),
                    jsxs('div', {
                        className: 'dsh-mkt-main',
                        children: [
                            jsxs('div', {
                                className: 'dsh-mkt-title-row',
                                children: [
                                    jsx('span', { className: 'dsh-mkt-name', children: title }),
                                    v && jsx('span', { className: 'dsh-mkt-ver', children: `v${v.version}` }),
                                    jsx(StatusBadges, { entry, status }),
                                ],
                            }),
                            jsx('div', {
                                className: 'dsh-mkt-desc',
                                title: entry.description || entry.name,
                                children: entry.description || entry.name,
                            }),
                        ],
                    }),
                    jsx(ActionRow, { status, busy, onAct, onRestart, entry }),
                ],
            });
        }

        function DetailView({ entry, status, busy, onBack, onAct, onRestart }) {
            const v = newest(entry);
            const d = entry.detail || {};
            const title = entry.title || entry.name;
            const comps = Array.isArray(d.components) ? d.components : [];
            const kind = entry.kind || 'plugin';
            const registry = v && v.source && v.source.registry;
            return jsxs('div', {
                children: [
                    jsx('button', {
                        type: 'button',
                        className: 'dsh-mkt-back',
                        onClick: onBack,
                        children: '‹ 工具箱',
                    }),
                    jsxs('div', {
                        style: {
                            display: 'flex',
                            gap: 16,
                            alignItems: 'center',
                            flexWrap: 'wrap',
                        },
                        children: [
                            jsx(PkgIcon, { detail: d, title, size: 52 }),
                            jsxs('div', {
                                style: { flex: 1, minWidth: 220 },
                                children: [
                                    jsxs('div', {
                                        className: 'dsh-mkt-title-row',
                                        children: [
                                            jsx('span', {
                                                style: { fontSize: 18, fontWeight: 600 },
                                                children: title,
                                            }),
                                            v && jsx('span', { className: 'dsh-mkt-ver', children: `v${v.version}` }),
                                            jsx(StatusBadges, { entry, status }),
                                        ],
                                    }),
                                    jsx('div', {
                                        style: {
                                            fontSize: 12,
                                            fontFamily: 'ui-monospace, monospace',
                                            color: 'var(--dsw-alias-label-tertiary, #788783)',
                                            marginTop: 3,
                                        },
                                        children: entry.name,
                                    }),
                                ],
                            }),
                            jsx(ActionRow, { status, busy, onAct, onRestart, entry }),
                        ],
                    }),
                    entry.description &&
                        jsx('p', {
                            style: {
                                margin: '14px 0 0',
                                fontSize: 13.5,
                                color: 'var(--dsw-alias-label-secondary, #4A5956)',
                                lineHeight: 1.65,
                            },
                            children: entry.description,
                        }),
                    d.preview &&
                        jsx('div', {
                            style: {
                                borderRadius: 10,
                                overflow: 'hidden',
                                margin: '16px 0',
                                border: '0.5px solid var(--dsw-alias-border-l3, #E2E8E6)',
                            },
                            dangerouslySetInnerHTML: { __html: d.preview },
                        }),
                    comps.length > 0 &&
                        jsxs(React.Fragment, {
                            children: [
                                jsx('div', {
                                    className: 'dsh-mkt-sec',
                                    children: `包含组件（${comps.length}）`,
                                }),
                                jsx('div', {
                                    children: comps.map((c) =>
                                        jsxs(
                                            'div',
                                            {
                                                className: 'dsh-mkt-kv-row',
                                                style: { justifyContent: 'flex-start', gap: 12, alignItems: 'flex-start' },
                                                children: [
                                                    jsx('span', {
                                                        className: 'dsh-mkt-icon',
                                                        style: { width: 30, height: 30, fontSize: 12.5, borderRadius: 7 },
                                                        children: (c.title || '?').slice(0, 1),
                                                    }),
                                                    jsxs('div', {
                                                        style: { minWidth: 0, flex: 1 },
                                                        children: [
                                                            jsx('div', {
                                                                style: { fontWeight: 500, fontSize: 13 },
                                                                children: c.title || c.id,
                                                            }),
                                                            c.description &&
                                                                jsx('div', {
                                                                    style: {
                                                                        fontSize: 12.5,
                                                                        color: 'var(--dsw-alias-label-tertiary, #64726F)',
                                                                    },
                                                                    children: c.description,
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
                                jsx('div', { className: 'dsh-mkt-sec', children: '连接规格' }),
                                jsxs('div', {
                                    className: 'dsh-mkt-kv-row',
                                    style: { fontFamily: 'ui-monospace, monospace', fontSize: 12 },
                                    children: [
                                        jsx('span', {
                                            style: { color: 'var(--dsw-alias-label-tertiary, #64726F)' },
                                            children: entry.mcp.url ? 'URL' : '命令',
                                        }),
                                        jsx('span', {
                                            children:
                                                entry.mcp.url ||
                                                [entry.mcp.command, ...(entry.mcp.args || [])].join(' '),
                                        }),
                                    ],
                                }),
                            ],
                        }),
                    jsx('div', { className: 'dsh-mkt-sec', children: '来源信息' }),
                    jsxs('div', {
                        className: 'dsh-mkt-kv-row',
                        children: [
                            jsx('span', { style: { color: 'var(--dsw-alias-label-tertiary, #64726F)' }, children: '分发来源' }),
                            jsx('span', {
                                children: registry
                                    ? `内网工具箱（${registry.replace(/^https?:\/\//, '')}）`
                                    : '内网工具箱',
                            }),
                        ],
                    }),
                    jsxs('div', {
                        className: 'dsh-mkt-kv-row',
                        children: [
                            jsx('span', { style: { color: 'var(--dsw-alias-label-tertiary, #64726F)' }, children: '当前版本' }),
                            jsx('span', { children: v ? v.version : '—' }),
                        ],
                    }),
                    jsxs('div', {
                        className: 'dsh-mkt-kv-row',
                        children: [
                            jsx('span', { style: { color: 'var(--dsw-alias-label-tertiary, #64726F)' }, children: '能力类型' }),
                            jsx('span', { children: KIND_LABEL[kind] || kind }),
                        ],
                    }),
                ],
            });
        }

        function ToolboxPage({ t, remote }) {
            ensureStyle();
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
                    for (const b of Array.isArray(bundlesResp) ? bundlesResp : []) {
                        if (b && b.name) plugSet.add(b.name);
                    }
                    if (rtResp && Array.isArray(rtResp.profilePlugins)) {
                        for (const p of rtResp.profilePlugins) plugSet.add(p);
                    }
                    const bootSet = new Set(
                        rtResp && Array.isArray(rtResp.booted) ? rtResp.booted : [],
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
                return () => { off.current = true; };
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
                                const res = await remote.pluginManager.installBundle(
                                    `${entry.name}@${v.version}`,
                                    { registry: reg },
                                );
                                const app = res && res.value && res.value.application;
                                if (res && res.ok === true && app === 'done') {
                                    setHotPending((prev) => {
                                        const next = { ...prev };
                                        delete next[entry.name];
                                        return next;
                                    });
                                    toast('已安装并生效');
                                } else {
                                    setHotPending((prev) => ({ ...prev, [entry.name]: 'pending-install' }));
                                    toast('已记录安装声明，重启实例后生效');
                                }
                            } catch {
                                setHotPending((prev) => ({ ...prev, [entry.name]: 'pending-install' }));
                                toast('已记录安装声明，重启实例后生效');
                            }
                        } else {
                            toast('已记录安装声明，重启实例后生效');
                        }
                    } else if (kind === 'plugin' && remote?.pluginManager?.removeBundle) {
                        try {
                            const res = await remote.pluginManager.removeBundle(entry.name);
                            const app = res && res.value && res.value.application;
                            if (res && res.ok === true && (!app || app === 'done')) {
                                setHotPending((prev) => {
                                    const next = { ...prev };
                                    delete next[entry.name];
                                    return next;
                                });
                                toast('已卸载');
                            } else {
                                setHotPending((prev) => ({ ...prev, [entry.name]: 'pending-uninstall' }));
                                toast('已取消声明，重启实例后卸载');
                            }
                        } catch {
                            setHotPending((prev) => ({ ...prev, [entry.name]: 'pending-uninstall' }));
                            toast('已取消声明，重启实例后卸载');
                        }
                    } else {
                        toast('已取消声明，重启实例后卸载');
                    }
                } finally {
                    setBusy(null);
                    await loadAll();
                }
            };

            const entries = state.status === 'ready' ? state.index.plugins || [] : [];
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
                        className: 'dsh-mkt-page',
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
                className: 'dsh-mkt-page',
                'data-testid': 'toolbox-page',
                children: [
                    jsxs('div', {
                        className: 'dsh-mkt-hd',
                        children: [
                            jsxs('div', {
                                children: [
                                    jsx('h2', {
                                        className: 'dsh-mkt-title',
                                        'data-testid': 'toolbox-page-title',
                                        children: t('navPanel'),
                                    }),
                                    jsx('div', {
                                        className: 'dsh-mkt-sub',
                                        children: t('subtitle'),
                                    }),
                                ],
                            }),
                            jsx('button', {
                                type: 'button',
                                className: 'dsh-mkt-btn ghost',
                                disabled: state.status === 'loading' || restarting,
                                onClick: () => loadAll(),
                                children: '刷新',
                            }),
                        ],
                    }),
                    pendingCount > 0 &&
                        jsxs('div', {
                            className: 'dsh-mkt-notice',
                            'data-testid': 'toolbox-restart-banner',
                            children: [
                                jsx('span', {
                                    children: `有 ${pendingCount} 项能力变更需重启实例后正式生效`,
                                }),
                                jsx('button', {
                                    type: 'button',
                                    className: 'dsh-mkt-btn warn',
                                    disabled: restarting,
                                    onClick: onRestart,
                                    children: restarting ? '正在重启…' : '立即重启实例',
                                }),
                            ],
                        }),
                    jsxs('div', {
                        className: 'dsh-mkt-bar',
                        children: [
                            jsxs('div', {
                                className: 'dsh-mkt-tabs',
                                'data-testid': 'toolbox-filters',
                                children: ['', ...KINDS].map((k) => {
                                    const count = k
                                        ? entries.filter((e) => (e.kind || 'plugin') === k).length
                                        : entries.length;
                                    const label = k ? KIND_LABEL[k] : '全部';
                                    const active = kindFilter === k;
                                    return jsxs(
                                        'button',
                                        {
                                            type: 'button',
                                            className: `dsh-mkt-tab ${active ? 'on' : ''}`,
                                            'data-kind': k || 'all',
                                            onClick: () => setKindFilter(k),
                                            children: [
                                                label,
                                                jsx('span', { className: 'dsh-mkt-tab-cnt', children: count }),
                                            ],
                                        },
                                        k || 'all',
                                    );
                                }),
                            }),
                            jsxs('div', {
                                className: 'dsh-mkt-search-wrap',
                                children: [
                                    jsx('span', {
                                        className: 'dsh-mkt-search-ico',
                                        children: jsxs('svg', {
                                            width: 14,
                                            height: 14,
                                            viewBox: '0 0 16 16',
                                            fill: 'none',
                                            children: [
                                                jsx('circle', { cx: 7, cy: 7, r: 4.5, stroke: 'currentColor', strokeWidth: 1.3 }),
                                                jsx('path', { d: 'M10.5 10.5L14 14', stroke: 'currentColor', strokeWidth: 1.3, strokeLinecap: 'round' }),
                                            ],
                                        }),
                                    }),
                                    jsx('input', {
                                        className: 'dsh-mkt-search',
                                        value: query,
                                        onChange: (e) => setQuery(e.target.value),
                                        placeholder: '搜索工具名称或说明',
                                    }),
                                ],
                            }),
                        ],
                    }),
                    state.status === 'loading' &&
                        jsx('div', { className: 'dsh-mkt-empty', children: t('loading') }),
                    state.status === 'error' &&
                        jsx('div', { className: 'dsh-mkt-empty', children: t('loadError') }),
                    state.status === 'ready' &&
                        (filtered.length === 0
                            ? jsx('div', {
                                  className: 'dsh-mkt-empty',
                                  children: entries.length ? '当前筛选条件下没有匹配项' : t('empty'),
                              })
                            : jsx('ul', {
                                  className: 'dsh-mkt-list',
                                  children: filtered.map((e) =>
                                      jsx(
                                          EntryRow,
                                          {
                                              entry: e,
                                              status: statusByName[e.name] || 'uninstalled',
                                              busy: busy === e.name || restarting,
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
