// 工具箱「发现」页：替换上游 ui-plugin-market 的 plugins.tab。
// 目录 = 平台 /plugin-index.json（管理台上架内容，见 docs/adr/0001），
// 按 dsh.kind 分组；卡片可点进详情页。
// 安装/卸载 = 用户级声明：插件类落声明并顺带热装（上游可热即即时
// 生效，不热则提示重启实例），技能/MCP「下次启动生效」——两种情形
// 都用 toast 明示；下架（管理台动作）= 目录与声明彻底回收。
window.__ModuleLoader__.load({
    id: 'dsh-web-market',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');
        const P = require('@deepseek-ai/dsh-client-ui-primitives');

        const NS = 'dsh-web-market';
        const PBASE = '/services/platform';
        const KINDS = ['plugin', 'skill', 'mcp'];
        const KIND_LABEL = {
            plugin: '插件', skill: '技能', mcp: 'MCP 服务',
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
                    background: 'var(--dsh-bg-card, #fff)',
                    cursor: 'pointer' },
            icon: { width: 36, height: 36, borderRadius: 8,
                    display: 'inline-flex', alignItems: 'center',
                    justifyContent: 'center', flexShrink: 0,
                    background: 'var(--dsh-accent-bg, rgba(60,110,240,.10))',
                    color: 'var(--dsh-accent, #3c6ef0)',
                    fontSize: 16, fontWeight: 600, overflow: 'hidden' },
            badge: { display: 'inline-block', fontSize: 11, padding: '1px 8px',
                     borderRadius: 99,
                     background: 'var(--dsh-accent-bg, rgba(60,110,240,.12))',
                     color: 'var(--dsh-accent, #3c6ef0)', marginRight: 6 },
            badgeWarn: { display: 'inline-block', fontSize: 11,
                         padding: '1px 8px', borderRadius: 99,
                         background: 'rgba(230,150,40,.14)',
                         color: '#a06a10', marginRight: 6 },
            ver: { fontSize: 11, opacity: 0.55, marginLeft: 6 },
            muted: { opacity: 0.65, fontSize: 12 },
            mono: { opacity: 0.55, fontSize: 12,
                    fontFamily: 'ui-monospace, monospace' },
            desc: { opacity: 0.65, fontSize: 12, marginTop: 8,
                    display: '-webkit-box', WebkitLineClamp: 2,
                    WebkitBoxOrient: 'vertical', overflow: 'hidden' },
            btn: { padding: '6px 14px', borderRadius: 8, border: 'none',
                   background: 'var(--dsh-accent, #3c6ef0)', color: '#fff',
                   cursor: 'pointer', fontSize: 13 },
            btnGhost: { padding: '6px 14px', borderRadius: 8,
                        border: '1px solid var(--dsh-border, rgba(0,0,0,.15))',
                        background: 'transparent', cursor: 'pointer',
                        fontSize: 13 },
            groupTitle: { fontSize: 14, fontWeight: 600,
                          margin: '20px 0 10px', opacity: 0.85 },
            back: { fontSize: 13, opacity: 0.7, cursor: 'pointer',
                    marginBottom: 16, display: 'inline-block' },
            hero: { borderRadius: 10, overflow: 'hidden', margin: '16px 0',
                    border: '1px solid var(--dsh-border, rgba(0,0,0,.08))' },
            secTitle: { fontSize: 13, fontWeight: 600,
                        margin: '22px 0 10px', opacity: 0.85 },
            compRow: { display: 'flex', gap: 10, alignItems: 'flex-start',
                       padding: '12px 0',
                       borderTop: '1px solid var(--dsh-border, rgba(0,0,0,.07))' },
            srcRow: { display: 'flex', justifyContent: 'space-between',
                      padding: '10px 0', fontSize: 13,
                      borderTop: '1px solid var(--dsh-border, rgba(0,0,0,.07))' },
        };

        function newest(entry) {
            const vs = entry.versions || [];
            return vs.length ? vs[vs.length - 1] : null;
        }

        function PkgIcon({ detail, title, size }) {
            const s = size || 36;
            if (detail && detail.icon)
                return jsx('span', {
                    style: { ...css.icon, width: s, height: s,
                             background: 'transparent' },
                    dangerouslySetInnerHTML: { __html: detail.icon } });
            return jsx('span', {
                style: { ...css.icon, width: s, height: s },
                children: (title || '?').slice(0, 1) });
        }

        // 轻提示：安装/卸载的生效方式明示（交互硬要求——热装与
        // 「下次启动生效」都必须让用户知道发生了什么）
        const toast = (text) => {
            let host = document.getElementById('dsh-web-market-toast');
            if (!host) {
                host = document.createElement('div');
                host.id = 'dsh-web-market-toast';
                host.style.cssText =
                    'position:fixed;bottom:24px;left:50%;'
                    + 'transform:translateX(-50%);z-index:99999;'
                    + 'display:flex;flex-direction:column;gap:8px;'
                    + 'align-items:center;pointer-events:none;';
                document.body.appendChild(host);
            }
            const el = document.createElement('div');
            el.textContent = text;
            el.style.cssText =
                'background:rgba(30,32,38,.92);color:#fff;font-size:13px;'
                + 'padding:9px 18px;border-radius:10px;'
                + 'box-shadow:0 4px 14px rgba(0,0,0,.25);opacity:0;'
                + 'transition:opacity .25s;max-width:70vw;';
            host.appendChild(el);
            requestAnimationFrame(() => { el.style.opacity = '1'; });
            setTimeout(() => {
                el.style.opacity = '0';
                setTimeout(() => el.remove(), 300);
            }, 4200);
        };

        // 安装/卸载按钮（docs/adr/0001：安装=用户声明）
        function ActionRow({ a, onAct, entry }) {
            if (a.busy)
                return jsx('span', { style: css.muted,
                    children: '处理中…' });
            return jsx('button', {
                style: a.mine ? css.btnGhost : css.btn,
                onClick: (e) => {
                    e.stopPropagation();
                    onAct(a.mine ? 'uninstall' : 'install', entry);
                },
                children: a.mine ? '卸载' : '安装' });
        }

        function Badges({ entry }) {
            const kind = entry.kind || 'plugin';
            const exp = entry.detail && entry.detail.experimental;
            return jsxs(React.Fragment, { children: [
                jsx('span', { style: css.badge,
                              children: KIND_LABEL[kind] || kind }),
                exp && jsx('span', { style: css.badgeWarn,
                                     children: '实验性' }),
            ] });
        }

        function EntryCard({ entry, a, onOpen, onAct }) {
            const v = newest(entry);
            const title = entry.title || entry.name;
            return jsxs('div', {
                style: css.card,
                onClick: onOpen,
                children: [
                    jsxs('div', { style: { display: 'flex', gap: 10,
                                           alignItems: 'flex-start' },
                                  children: [
                        jsx(PkgIcon, { detail: entry.detail, title }),
                        jsxs('div', { style: { minWidth: 0 }, children: [
                            jsxs('div', { children: [
                                jsx('b', { children: title }),
                                v && jsx('span', { style: css.ver,
                                    children: `v${v.version}` }),
                            ] }),
                            jsxs('div', { style: { marginTop: 4 },
                                          children: [
                                jsx(Badges, { entry }),
                            ] }),
                        ] }),
                    ] }),
                    jsx('div', { style: css.desc,
                                 children: entry.description || entry.name }),
                    jsx('div', { style: { marginTop: 10 },
                                 children: jsx(ActionRow,
                                     { a, onAct, entry }) }),
                ] });
        }

        function DetailView({ entry, a, onBack, onAct }) {
            const v = newest(entry);
            const d = entry.detail || {};
            const title = entry.title || entry.name;
            const comps = Array.isArray(d.components) ? d.components : [];
            const kind = entry.kind || 'plugin';
            const registry = v && v.source && v.source.registry;
            return jsxs('div', { style: { maxWidth: 760 }, children: [
                jsx('span', { style: css.back, onClick: onBack,
                              children: '‹ 插件' }),
                jsxs('div', { style: { display: 'flex', gap: 14,
                                       alignItems: 'flex-start' },
                              children: [
                    jsx(PkgIcon, { detail: d, title, size: 48 }),
                    jsxs('div', { style: { flex: 1, minWidth: 0 }, children: [
                        jsxs('div', { children: [
                            jsx('b', { style: { fontSize: 18 },
                                       children: title }),
                            v && jsx('span', { style: css.ver,
                                children: `v${v.version}` }),
                            jsx('span', { style: { marginLeft: 6 },
                                          children: jsx(Badges, { entry }) }),
                        ] }),
                        jsx('div', { style: { ...css.mono, marginTop: 4 },
                                     children: entry.name }),
                        jsx('div', { style: { ...css.muted, marginTop: 8,
                                              WebkitLineClamp: 'unset',
                                              display: 'block' },
                                     children: entry.description || '' }),
                    ] }),
                    jsx('div', { onClick: (e) => e.stopPropagation(),
                                 children: jsx(ActionRow,
                                     { a, onAct, entry }) }),
                ] }),
                d.preview && jsx('div', {
                    style: css.hero,
                    dangerouslySetInnerHTML: { __html: d.preview } }),
                comps.length > 0 && jsxs(React.Fragment, { children: [
                    jsxs('div', { style: css.secTitle, children: [
                        '包含的组件 ',
                        jsx('span', { style: css.muted,
                            children: `共 ${comps.length} 个` }),
                    ] }),
                    jsxs('div', { children: comps.map((c) =>
                        jsxs('div', { style: css.compRow, children: [
                            jsx('span', { style: { ...css.icon,
                                                   width: 28, height: 28,
                                                   fontSize: 13 },
                                children: (c.title || '?').slice(0, 1) }),
                            jsxs('div', { style: { minWidth: 0 }, children: [
                                jsxs('div', { children: [
                                    jsx('b', { style: { fontSize: 13 },
                                               children: c.title || c.id }),
                                    jsx('span', { style: { ...css.muted,
                                                           marginLeft: 8 },
                                                  children: c.id || '' }),
                                ] }),
                                jsx('div', { style: css.muted,
                                             children: c.description || '' }),
                                jsx('div', { style: css.mono,
                                             children: c.name }),
                            ] }),
                        ] }, c.name)) }),
                ] }),
                entry.mcp && jsxs(React.Fragment, { children: [
                    jsx('div', { style: css.secTitle, children: '连接规格' }),
                    jsxs('div', { style: { ...css.muted,
                        fontFamily: 'ui-monospace, monospace' }, children: [
                        entry.mcp.url && jsxs('div', { children: [
                            'URL: ', entry.mcp.url] }),
                        entry.mcp.command && jsxs('div', { children: [
                            '命令: ', entry.mcp.command, ' ',
                            (entry.mcp.args || []).join(' ')] }),
                    ] }),
                ] }),
                jsxs('div', { children: [
                    jsx('div', { style: css.secTitle, children: '来源信息' }),
                    jsxs('div', { style: css.srcRow, children: [
                        jsx('span', { style: css.muted, children: '代码来源' }),
                        jsx('span', { children: registry
                            ? `内网工具箱（${registry.replace(/^https?:\/\//, '')}）`
                            : '内网工具箱' }),
                    ] }),
                    jsxs('div', { style: css.srcRow, children: [
                        jsx('span', { style: css.muted, children: '当前版本' }),
                        jsx('span', { children: v ? v.version : '—' }),
                    ] }),
                    jsxs('div', { style: css.srcRow, children: [
                        jsx('span', { style: css.muted, children: '类型' }),
                        jsx('span', { children: KIND_LABEL[kind] || kind }),
                    ] }),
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
            const [busy, setBusy] = React.useState(null);
            const [selected, setSelected] = React.useState(null);

            const loadIndex = (off) =>
                fetch(`${PBASE}/plugin-index.json`,
                    { credentials: 'same-origin' })
                    .then((r) => (r.ok ? r.json() : null))
                    .then((idx) => {
                        if (off && off.current) return;
                        setState(idx
                            ? { status: 'ready', index: idx }
                            : { status: 'error' });
                    })
                    .catch(() => {
                        if (off && off.current) return;
                        setState({ status: 'error' });
                    });

            React.useEffect(() => {
                const off = { current: false };
                warmSession().then(() => loadIndex(off));
                return () => { off.current = true; };
            }, []);

            // 安装/卸载 = 用户级声明（docs/adr/0001）。插件类顺带热装/
            // 热卸——上游能热就即时生效，不能热或技能/MCP 就是「下次
            // 启动生效」，两种结果都 toast 明说。
            const act = async (op, entry) => {
                setBusy(entry.name);
                try {
                    const r = await api(`/toolbox/${op}`, {
                        method: 'POST',
                        body: JSON.stringify({ name: entry.name }),
                    });
                    if (r.status !== 200) {
                        toast(r.status === 404
                            ? '不在目录里（可能已下架），刷新页面看看'
                            : `${op === 'install' ? '安装' : '卸载'}失败（${r.status}）`);
                        return;
                    }
                    const kind = entry.kind || 'plugin';
                    const v = newest(entry);
                    const reg2 = (v && v.source && v.source.registry) || '';
                    if (op === 'install') {
                        if (kind === 'plugin' && v && reg2) {
                            try {
                                const res = await remote.pluginManager
                                    .installBundle(
                                        `${entry.name}@${v.version}`,
                                        { registry: reg2 });
                                const app = res && res.value
                                    && res.value.application;
                                toast(res && res.ok === true && app === 'done'
                                    ? '已安装并即时生效'
                                    : '已声明：重启实例后加载');
                            } catch {
                                toast('已声明：重启实例后加载');
                            }
                        } else {
                            toast('已声明：下次启动实例时装载');
                        }
                    } else if (kind === 'plugin') {
                        try {
                            const res = await remote.pluginManager
                                .removeBundle(entry.name);
                            toast(res && res.ok === true
                                ? '已卸载，即时生效'
                                : '已取消声明：重启实例后不再加载');
                        } catch {
                            toast('已取消声明：重启实例后不再加载');
                        }
                    } else {
                        toast('已取消声明：下次启动实例后不再加载');
                    }
                } finally {
                    setBusy(null);
                    loadIndex();
                }
            };

            if (state.status === 'loading')
                return jsx('div', { style: css.muted, children: t('loading') });
            if (state.status === 'error')
                return jsx('div', { style: css.muted, children: t('loadError') });

            const entries = state.index.plugins || [];

            if (selected) {
                const entry = entries.find((e) => e.name === selected);
                if (entry)
                    return jsx(DetailWrap, {
                        entry, busy, onAct: act,
                        onBack: () => setSelected(null) });
            }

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
                        jsx(EntryCardWrap, {
                            key: e.name, entry: e, busy, onAct: act,
                            onOpen: () => setSelected(e.name) })) }),
                ] }, kind)) });
        }

        function EntryCardWrap({ entry, busy, onOpen, onAct }) {
            return jsx(EntryCard,
                { entry, onOpen, onAct,
                  a: { mine: !!entry.mine, busy: busy === entry.name } });
        }

        function DetailWrap({ entry, busy, onBack, onAct }) {
            return jsx(DetailView,
                { entry, onBack, onAct,
                  a: { mine: !!entry.mine, busy: busy === entry.name } });
        }

        exports.inject = [
            'slots',
            'locale',
            'remote',
            'remote.pluginManager',
            'remote.pluginInventory',
        ];
        // 侧栏「插件」入口改名「工具箱」：同一 id 顶替上游词条
        // （与 plugins.tab 顶替同一机制），面板本体不动。
        function NavPanelIcon() {
            return jsx('span', { style: { display: 'inline-flex' },
                children: jsxs('svg', { 'aria-hidden': true, width: 16,
                    height: 16, viewBox: '0 0 16 16', fill: 'none',
                    children: [
                        jsx('rect', { x: 2.5, y: 6, width: 11, height: 8.5,
                                      rx: 1.5, stroke: 'currentColor' }),
                        jsx('path', { d: 'M5.5 6V4.5a2.5 2.5 0 0 1 5 0V6',
                                      stroke: 'currentColor' }),
                    ] }) });
        }

        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: { loading: '读取中…', loadError: '工具箱索引读取失败',
                      empty: '工具箱里还没有可安装的项',
                      title: '发现',
                      navPanel: '工具箱', ulError: '失败：' },
                en: { loading: 'Loading…', loadError: 'Index unavailable',
                      empty: 'Nothing to install yet', title: 'Discover',
                      navPanel: 'Toolbox', ulError: 'Failed: ' },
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
            ctx.slots.inject('sidebar.panellist', () =>
                ctx.slots.register(
                    {
                        name: 'sidebar.panellist',
                        id: 'plugins',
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
