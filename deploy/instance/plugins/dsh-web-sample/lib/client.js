// 示例插件浏览器侧：左栏入口 + 主区面板，面板打开时请求宿主侧路由和
// 平台 whoami。client 模块必须按 __ModuleLoader__.load 工厂协议打包
// （combo 服务只原样拼接文件，不会补包装）；apply(ctx) 用注入的服务
// 注册界面贡献，React 等外部模块经 require 取（见 package.json 的
// dsh.client.inject）。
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

        // 平台后端（P1）：经 hub 代理的同源地址；浏览器侧的身份由平台
        // OAuth 证明
        const PLATFORM_WHOAMI = '/services/platform/api/whoami';
        const PLATFORM_LOGIN = '/services/platform/oauth_login';

        function Panel({ t }) {
            const [browser, setBrowser] = React.useState(null);
            const [instance, setInstance] = React.useState(null);
            React.useEffect(() => {
                // "人在页面"：平台会话 cookie；401 时返回里带 login_url
                fetch(PLATFORM_WHOAMI, { credentials: 'same-origin' })
                    .then((r) =>
                        r.json().then((b) => ({ status: r.status, body: b })),
                    )
                    .then(({ status, body }) =>
                        setBrowser(
                            status === 200
                                ? body
                                : {
                                      error: body.error || `HTTP ${status}`,
                                      loginUrl: body.login_url,
                                  },
                        ),
                    )
                    .catch((e) => setBrowser({ error: String(e) }));
                // "实例内部"：插件宿主侧用实例令牌调平台的回显
                fetch('api/dsh-web-sample/whoami-instance', {
                    credentials: 'same-origin',
                })
                    .then((r) => r.json())
                    .then(setInstance)
                    .catch((e) => setInstance({ error: String(e) }));
            }, []);
            const loginUrl =
                browser && browser.loginUrl
                    ? `${PLATFORM_LOGIN}?next=${encodeURIComponent(
                          location.pathname + location.search,
                      )}`
                    : null;
            return jsxs('div', {
                style: { padding: 24 },
                children: [
                    jsx('h2', { children: t('title') }),
                    jsx('h3', { children: t('whoamiBrowser') }),
                    browser && browser.username
                        ? jsxs('p', {
                              'data-testid': 'browser-identity',
                              children: [
                                  jsx('strong', {
                                      children: browser.username,
                                  }),
                                  ` (${browser.source})`,
                              ],
                          })
                        : jsxs('p', {
                              children: [
                                  JSON.stringify(browser || t('loading')),
                                  loginUrl &&
                                      jsx('a', {
                                          href: loginUrl,
                                          children: ` ${t('loginPlatform')}`,
                                      }),
                              ],
                          }),
                    jsx('h3', { children: t('whoamiInstance') }),
                    jsx('pre', {
                        'data-testid': 'instance-identity',
                        children:
                            instance === null
                                ? t('loading')
                                : JSON.stringify(instance, null, 2),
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
                    whoamiBrowser: '页面身份（浏览器 → 平台）',
                    whoamiInstance: '实例身份（实例内部 → 平台）',
                    loginPlatform: '登录平台',
                },
                en: {
                    panel: 'Sample',
                    title: 'Sample plugin',
                    loading: 'Loading…',
                    whoamiBrowser: 'Page identity (browser → platform)',
                    whoamiInstance: 'Instance identity (in-instance → platform)',
                    loginPlatform: 'Sign in to platform',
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
