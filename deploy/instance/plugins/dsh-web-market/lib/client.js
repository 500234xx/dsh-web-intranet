// 统一市场「发现」页：替换上游 ui-plugin-market 的 plugins.tab。
// 目录读平台 /plugin-index.json（内网 npm 源聚合），按 dsh.kind 分组：
//   插件/套件 → 实例内 pluginManager.installBundle 直装
//   技能/MCP → 平台记安装，实例下次启动由 dsh-web-market 宿主侧履约
window.__ModuleLoader__.load({
    id: 'dsh-web-market',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');

        const NS = 'dsh-web-market';
        const PBASE = '/services/platform';
        const KINDS = ['plugin', 'suite', 'skill', 'mcp'];
        const KIND_LABEL = {
            plugin: '插件', suite: '套件', skill: '技能', mcp: 'MCP 服务',
        };

        const api = (p, opts) =>
            fetch(`${PBASE}/api${p}`, {
                credentials: 'same-origin',
                headers: { 'content-type': 'application/json' },
                ...opts,
            }).then((r) => r.json().then((b) => ({ status: r.status, body: b })));

        const css = {
            grid: { display: 'grid', gap: 12,
                    gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))' },
            card: { border: '1px solid var(--dsh-border, rgba(0,0,0,.1))',
                    borderRadius: 10, padding: '14px 16px',
                    background: 'var(--dsh-bg-card, #fff)' },
            badge: { display: 'inline-block', fontSize: 11, padding: '1px 8px',
                     borderRadius: 99,
                     background: 'var(--dsh-accent-bg, rgba(60,110,240,.12))',
                     color: 'var(--dsh-accent, #3c6ef0)', marginRight: 8 },
            muted: { opacity: 0.65, fontSize: 12 },
            btn: { padding: '6px 14px', borderRadius: 8, border: 'none',
                   background: 'var(--dsh-accent, #3c6ef0)', color: '#fff',
                   cursor: 'pointer', fontSize: 13 },
            btnGhost: { padding: '6px 14px', borderRadius: 8,
                        border: '1px solid var(--dsh-border, rgba(0,0,0,.15))',
                        background: 'transparent', cursor: 'pointer',
                        fontSize: 13 },
            groupTitle: { fontSize: 14, fontWeight: 600,
                          margin: '20px 0 10px', opacity: 0.85 },
        };

        function newest(entry) {
            const vs = entry.versions || [];
            return vs.length ? vs[vs.length - 1] : null;
        }

        // installBundle 返回 Result<ChangeResult>：先判 ok，再看
        // value.application —— failed/cancelled 不能算装成功。
        const changeError = (cr) =>
            cr && cr.error
                ? (cr.error.message || cr.error.code || String(cr.error))
                : null;

        function EntryCard({ entry, mine, remote, installed, onChanged }) {
            const [busy, setBusy] = React.useState(false);
            const [msg, setMsg] = React.useState('');
            const kind = entry.kind || 'plugin';
            const v = newest(entry);
            const isBundle = kind === 'plugin' || kind === 'suite';
            const recorded = isBundle
                ? (installed || new Set()).has(entry.name)
                : (mine || []).some(
                    (m) => m.kind === kind && m.item === entry.name);

            const recordOnPlatform = () =>
                api('/market/install', {
                    method: 'POST',
                    body: JSON.stringify({
                        kind, item: entry.name,
                        spec: isBundle
                            ? { version: v && v.version,
                                registry: v && v.source && v.source.registry }
                            : kind === 'mcp'
                                ? { mcp: entry.mcp || {} }
                                : { version: v && v.version,
                                    registry: v && v.source &&
                                        v.source.registry } }) });

            const install = async () => {
                setBusy(true); setMsg('');
                try {
                    if (isBundle) {
                        const spec = `${entry.name}@${v ? v.version : 'latest'}`;
                        const r = await remote.pluginManager.installBundle(
                            spec,
                            { registry: v && v.source && v.source.registry });
                        const cr = r && r.value;
                        const app = cr && cr.application;
                        if (!r || r.ok !== true ||
                                !['done', 'restart-required'].includes(app)) {
                            const why = app === 'cancelled'
                                ? '已取消'
                                : (changeError(cr) ||
                                    JSON.stringify(cr || r).slice(0, 120));
                            setMsg(`安装失败：${String(why).slice(0, 120)}`);
                        } else {
                            setMsg(app === 'restart-required'
                                ? '已安装，重启实例后生效' : '已安装');
                            await recordOnPlatform().catch(() => {});
                            onChanged();
                        }
                    } else {
                        const r = await recordOnPlatform();
                        setMsg(r.status === 200 && r.body.ok
                            ? '已登记，实例下次启动生效'
                            : JSON.stringify(r.body).slice(0, 120));
                        if (r.body.ok) onChanged();
                    }
                } catch (e) { setMsg(String(e).slice(0, 120)); }
                setBusy(false);
            };

            const remove = async () => {
                setBusy(true); setMsg('');
                try {
                    if (isBundle) {
                        const r = await remote.pluginManager
                            .removeBundle(entry.name);
                        if (!r || r.ok !== true) {
                            setMsg('移除失败');
                            setBusy(false);
                            return;
                        }
                    }
                    const r = await api('/market/install', {
                        method: 'DELETE',
                        body: JSON.stringify({ kind, item: entry.name }) });
                    if (r.body && r.body.ok) {
                        setMsg(isBundle ? '已移除'
                            : '已移除，实例下次启动清理');
                        onChanged();
                    }
                } catch (e) { setMsg(String(e).slice(0, 120)); }
                setBusy(false);
            };

            return jsxs('div', { style: css.card, children: [
                jsxs('div', { style: { marginBottom: 6 }, children: [
                    jsx('span', { style: css.badge,
                                  children: KIND_LABEL[kind] || kind }),
                    jsx('b', { children: entry.title || entry.name }),
                    v && jsx('span', {
                        style: { ...css.muted, marginLeft: 8 },
                        children: v.version }),
                ] }),
                jsx('div', { style: { ...css.muted, marginBottom: 10 },
                             children: entry.description || entry.name }),
                jsxs('div', { style: { display: 'flex', gap: 8,
                                       alignItems: 'center' }, children: [
                    recorded
                        ? jsxs(React.Fragment, { children: [
                            jsx('span', { style: css.muted,
                                          children: '已安装' }),
                            jsx('button', { style: css.btnGhost,
                                disabled: busy, onClick: remove,
                                children: '移除' }),
                        ] })
                        : jsx('button', { style: css.btn, disabled: busy,
                            onClick: install, children: '安装' }),
                    msg && jsx('span', { style: css.muted, children: msg }),
                ] }),
            ] });
        }

        // 平台市场接口要浏览器会话；和 dsh-web-nav 一样先用隐藏 iframe
        // 静默走一遍平台 OAuth 把 cookie 暖上，再取索引和已装清单。
        const warmSession = () =>
            new Promise((resolve) => {
                const f = document.createElement('iframe');
                f.style.display = 'none';
                f.src = `${PBASE}/oauth_login?next=` +
                    encodeURIComponent(`${PBASE}/api/whoami`);
                f.onload = () => setTimeout(resolve, 300);
                f.onerror = () => resolve();
                document.body.appendChild(f);
                setTimeout(resolve, 8000);
            });

        function DiscoverSection({ t, remote }) {
            const [state, setState] = React.useState({ status: 'loading' });
            const [mine, setMine] = React.useState([]);
            const [installed, setInstalled] = React.useState(new Set());

            const loadMine = () =>
                api('/market/mine').then((r) => {
                    if (r.status === 200) setMine(r.body.items || []);
                }).catch(() => {});

            // listBundles 同时枚举官方目录里未安装的项
            // （availability: 'missing'）；只把真正落到实例的算已安装。
            const loadInstalled = () =>
                remote.pluginManager.listBundles()
                    .then((r) => {
                        if (r && r.ok && Array.isArray(r.value))
                            setInstalled(new Set(r.value
                                .filter((b) => b.availability !== 'missing')
                                .map((b) => b.name)));
                    }).catch(() => {});

            const refresh = () => { loadMine(); loadInstalled(); };

            React.useEffect(() => {
                let off = false;
                warmSession()
                    .then(() => fetch(`${PBASE}/plugin-index.json`,
                        { credentials: 'same-origin' }))
                    .then((r) => (r.ok ? r.json() : null))
                    .then((idx) => {
                        if (!off) setState(idx
                            ? { status: 'ready', index: idx }
                            : { status: 'error' });
                    })
                    .catch(() => { if (!off) setState({ status: 'error' }); });
                refresh();
                return () => { off = true; };
            }, []);

            if (state.status === 'loading')
                return jsx('div', { style: css.muted, children: t('loading') });
            if (state.status === 'error')
                return jsx('div', { style: css.muted, children: t('loadError') });

            const entries = state.index.plugins || [];
            const groups = KINDS
                .map((k) => [k, entries.filter((e) => (e.kind || 'plugin') === k)])
                .filter(([, list]) => list.length);
            if (!groups.length)
                return jsx('div', { style: css.muted, children: t('empty') });

            return jsx('div', { children: groups.map(([kind, list]) =>
                jsxs('div', { children: [
                    jsx('div', { style: css.groupTitle,
                                 children: KIND_LABEL[kind] || kind }),
                    jsx('div', { style: css.grid, children: list.map((e) =>
                        jsx(EntryCard, {
                            key: e.name, entry: e, mine, remote, installed,
                            onChanged: refresh })) }),
                ] }, kind)) });
        }

        exports.inject = [
            'slots',
            'locale',
            'remote',
            'remote.pluginManager',
            'remote.pluginInventory',
        ];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: { loading: '读取中…', loadError: '市场索引读取失败',
                      empty: '市场里还没有可安装的项',
                      title: '发现' },
                en: { loading: 'Loading…', loadError: 'Index unavailable',
                      empty: 'Nothing to install yet', title: 'Discover' },
            });
            const t = ctx.locale.bind(NS);
            ctx.slots.inject('plugins.tab', () =>
                ctx.slots.register(
                    {
                        name: 'plugins.tab',
                        id: 'discover',
                        label: () => t('title'),
                        locale: NS,
                        inject: () => ({ t, remote: ctx.remote }),
                    },
                    DiscoverSection,
                ),
            );
        };
        return module.exports;
    },
});
