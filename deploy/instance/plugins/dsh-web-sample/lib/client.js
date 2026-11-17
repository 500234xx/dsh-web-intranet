// 示例插件浏览器侧：左栏入口 + 主区面板，面板打开时请求宿主侧路由。
// client 模块必须按 __ModuleLoader__.load 工厂协议打包（combo 服务只
// 原样拼接文件，不会补包装）；apply(ctx) 用注入的服务注册界面贡献，
// React 等外部模块经 require 取（见 package.json 的 dsh.client.inject）。
window.__ModuleLoader__.load({
    id: 'dsh-web-sample',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');

        const NS = 'dsh-web-sample';
        const PANEL_ID = 'dsh-web-sample';

        function PanelIcon() {
            return jsx('span', { 'aria-hidden': 'true', children: '◈' });
        }

        function Panel({ t }) {
            const [result, setResult] = React.useState(null);
            React.useEffect(() => {
                fetch('api/dsh-web-sample/ping', { credentials: 'same-origin' })
                    .then((r) =>
                        r.ok
                            ? r.json()
                            : Promise.reject(new Error(`HTTP ${r.status}`)),
                    )
                    .then(setResult)
                    .catch((e) => setResult({ error: String(e) }));
            }, []);
            return jsxs('div', {
                style: { padding: 24 },
                children: [
                    jsx('h2', { children: t('title') }),
                    jsx('pre', {
                        children:
                            result === null
                                ? t('loading')
                                : JSON.stringify(result, null, 2),
                    }),
                ],
            });
        }

        exports.inject = ['slots', 'locale'];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    panel: '示例插件',
                    title: '示例插件',
                    loading: '加载中…',
                },
                en: {
                    panel: 'Sample',
                    title: 'Sample plugin',
                    loading: 'Loading…',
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
                        order: 90,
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
