// 工具箱「发现」页：替换上游 ui-plugin-market 的 plugins.tab。
// 目录读平台 /plugin-index.json（内网 npm 源聚合），按 dsh.kind 分组；
// 卡片可点进详情页（标题/版本/徽标/描述/头图/组件/来源）。
//   插件/套件 → 实例内 pluginManager.installBundle 直装
//   技能/MCP → 平台记安装，实例下次启动由 dsh-web-market 宿主侧履约
// 另有「添加插件」菜单项（plugins.add.actions 槽位）：只收 .tgz
// 上传，经宿主 /api/dsh-web-market/upload 落盘后 file: spec 直装——
// 内网唯一正确的「装自己的插件」形态。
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

        // installBundle 返回 Result<ChangeResult>：先判 ok，再看
        // value.application —— failed/cancelled 不能算装成功。
        const changeError = (cr) =>
            cr && cr.error
                ? (cr.error.message || cr.error.code || String(cr.error))
                : null;

        // ---- 「添加插件」上传通路：菜单项 → 文件选择 → 上传 → file: 直装。
        // 状态是模块级小仓：菜单项（下拉里）和进度浮层（shell.overlay）
        // 不在一棵树上，经订阅通知。
        const upload = {
            state: { phase: 'idle' },
            listeners: new Set(),
            set(patch) {
                this.state = { ...this.state, ...patch };
                this.listeners.forEach((f) => f());
            },
            sub(f) {
                this.listeners.add(f);
                return () => this.listeners.delete(f);
            },
        };
        const useUpload = () =>
            React.useSyncExternalStore(
                (f) => upload.sub(f),
                () => upload.state);

        async function startUpload(remote, file) {
            upload.set({ phase: 'uploading', name: file.name, msg: '' });
            // 实例前置 standaloneproxy 是 jupyter 系：POST 要 XSRF 配对。
            const xsrf = decodeURIComponent(
                (document.cookie.match(/(?:^|;\s*)_xsrf=([^;]*)/) ||
                    [])[1] || '');
            // 实例内端点：应用 <base href="/"> 让相对地址解析到根，
            // 会丢 /user/<u>/ 前缀打到 Hub 上；按路径自己取前缀，
            // standalone（无前缀）时 /api 就是 dsh 自身。
            const prefix =
                (location.pathname.match(/^\/user\/[^/]+\//) || ['/'])[0];
            try {
                const res = await fetch(
                    `${prefix}api/dsh-web-market/upload?name=` +
                        encodeURIComponent(file.name),
                    { method: 'POST', credentials: 'same-origin',
                      headers: { 'x-xsrf-token': xsrf },
                      body: file });
                const body = await res.json().catch(() => ({}));
                if (!res.ok || !body.spec)
                    throw new Error(body.error || `HTTP ${res.status}`);
                upload.set({ phase: 'installing' });
                const r = await remote.pluginManager.installBundle(
                    body.spec, {});
                const cr = r && r.value;
                const app = cr && cr.application;
                if (!r || r.ok !== true ||
                        !['done', 'restart-required'].includes(app)) {
                    const why = app === 'cancelled'
                        ? '已取消'
                        : (changeError(cr) || '安装失败');
                    upload.set({ phase: 'error', msg: String(why) });
                } else {
                    upload.set({ phase: 'done',
                        msg: app === 'restart-required'
                            ? '已安装，重启实例后生效' : '已安装' });
                }
            } catch (e) {
                upload.set({ phase: 'error', msg: String(e).slice(0, 160) });
            }
        }

        // plugins.add.actions 槽位项：一行菜单按钮，点开文件选择器。
        function UploadMenuItem({ t, remote, onDismiss }) {
            return jsx(P.MenuItemButton, {
                icon: jsx(P.IconPlusOutlineRegular, { size: 14 }),
                onSelect: () => {
                    onDismiss();
                    pickFile(remote);
                },
                children: jsxs('span', {
                    style: { display: 'flex', flexDirection: 'column',
                             gap: 2, minWidth: 0 },
                    children: [
                        jsx('span', { children: t('uploadTitle') }),
                        jsx('span', {
                            style: { opacity: 0.6, fontSize: 12,
                                     overflowWrap: 'anywhere' },
                            children: t('uploadDesc') }),
                    ] }) });
        }
        function pickFile(remote) {
            const input = document.createElement('input');
            input.type = 'file';
            input.accept = '.tgz,.tar.gz';
            input.onchange = () => {
                const f = input.files && input.files[0];
                if (f) startUpload(remote, f);
            };
            input.click();
        }

        // 上传/安装进度浮层：shell.overlay 常驻，无任务时渲染 null。
        function UploadOverlay({ t }) {
            const s = useUpload();
            if (s.phase === 'idle') return null;
            const label = {
                uploading: t('ulUploading'),
                installing: t('ulInstalling'),
                done: s.msg || t('ulDone'),
                error: `${t('ulError')}${s.msg || ''}`,
            }[s.phase];
            const done = s.phase === 'done' || s.phase === 'error';
            return jsx('div', {
                style: { position: 'fixed', right: 20, bottom: 20,
                         zIndex: 1000, minWidth: 260, maxWidth: 380,
                         padding: '12px 14px', borderRadius: 10,
                         background: 'var(--dsh-bg-card, #fff)',
                         border: '1px solid var(--dsh-border, rgba(0,0,0,.12))',
                         boxShadow: '0 6px 24px rgba(0,0,0,.15)',
                         fontSize: 13 },
                children: jsxs('div', {
                    style: { display: 'flex', gap: 10,
                             alignItems: 'flex-start' },
                    children: [
                        jsxs('div', { style: { flex: 1, minWidth: 0 },
                            children: [
                                jsx('div', {
                                    style: { fontWeight: 600,
                                             overflowWrap: 'anywhere' },
                                    children: s.name }),
                                jsx('div', {
                                    style: { opacity: 0.7, marginTop: 4,
                                             color: s.phase === 'error'
                                                 ? '#c0392b' : undefined },
                                    children: label }),
                            ] }),
                        done && jsx('button', {
                            onClick: () => upload.set({ phase: 'idle' }),
                            style: { border: 'none', background: 'none',
                                     cursor: 'pointer', fontSize: 15,
                                     opacity: 0.6, padding: 0 },
                            children: '✕' }),
                    ] }) });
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

        function useActions(entry, mine, remote, installed, onChanged) {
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

            return { busy, msg, recorded, install, remove };
        }

        function ActionRow({ a }) {
            return jsxs('div', { style: { display: 'flex', gap: 8,
                                          alignItems: 'center' }, children: [
                a.recorded
                    ? jsxs(React.Fragment, { children: [
                        jsx('span', { style: css.muted,
                                      children: '已安装' }),
                        jsx('button', { style: css.btnGhost,
                            disabled: a.busy,
                            onClick: (e) => { e.stopPropagation(); a.remove(); },
                            children: '移除' }),
                    ] })
                    : jsx('button', { style: css.btn, disabled: a.busy,
                        onClick: (e) => { e.stopPropagation(); a.install(); },
                        children: '安装' }),
                a.msg && jsx('span', { style: css.muted, children: a.msg }),
            ] });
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

        function EntryCard({ entry, a, onOpen }) {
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
                                 children: jsx(ActionRow, { a }) }),
                ] });
        }

        function DetailView({ entry, a, onBack }) {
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
                                 children: jsx(ActionRow, { a }) }),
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
            const [mine, setMine] = React.useState([]);
            const [installed, setInstalled] = React.useState(new Set());
            const [selected, setSelected] = React.useState(null);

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

            if (selected) {
                const entry = entries.find((e) => e.name === selected);
                if (entry)
                    return jsx(DetailWrap, {
                        entry, mine, remote, installed,
                        onBack: () => setSelected(null),
                        onChanged: refresh });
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
                            key: e.name, entry: e, mine, remote, installed,
                            onOpen: () => setSelected(e.name),
                            onChanged: refresh })) }),
                ] }, kind)) });
        }

        function EntryCardWrap({ entry, mine, remote, installed,
                                onOpen, onChanged }) {
            const a = useActions(entry, mine, remote, installed, onChanged);
            return jsx(EntryCard, { entry, a, onOpen });
        }

        function DetailWrap({ entry, mine, remote, installed,
                             onBack, onChanged }) {
            const a = useActions(entry, mine, remote, installed, onChanged);
            return jsx(DetailView, { entry, a, onBack });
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
                zh: { loading: '读取中…', loadError: '工具箱索引读取失败',
                      empty: '工具箱里还没有可安装的项',
                      title: '发现',
                      uploadTitle: '上传插件包',
                      uploadDesc: '安装 .tgz 格式的 npm 插件包',
                      ulUploading: '正在上传…',
                      ulInstalling: '正在安装…',
                      ulDone: '已安装',
                      ulError: '失败：' },
                en: { loading: 'Loading…', loadError: 'Index unavailable',
                      empty: 'Nothing to install yet', title: 'Discover',
                      uploadTitle: 'Upload plugin package',
                      uploadDesc: 'Install an npm plugin tarball (.tgz)',
                      ulUploading: 'Uploading…',
                      ulInstalling: 'Installing…',
                      ulDone: 'Installed',
                      ulError: 'Failed: ' },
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
            ctx.slots.inject('plugins.add.actions', () =>
                ctx.slots.register(
                    {
                        name: 'plugins.add.actions',
                        id: 'upload-package',
                        locale: NS,
                        inject: () => ({ t, remote: ctx.remote }),
                    },
                    UploadMenuItem,
                ),
            );
            ctx.slots.inject('shell.overlay', () =>
                ctx.slots.register(
                    {
                        name: 'shell.overlay',
                        id: 'dsh-web-market-upload',
                        locale: NS,
                        inject: () => ({ t }),
                    },
                    UploadOverlay,
                ),
            );
        };
        return module.exports;
    },
});
