// 把右侧栏的浏览器打开到实例里那一个 Chromium。人和智能体看的是同一画面。
window.__ModuleLoader__.load({
    id: 'dsh-web-shared-browser',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;

        exports.inject = ['sidebarRight'];
        exports.apply = (ctx) => {
            const sidebar = ctx.sidebarRight || ctx.get?.('sidebarRight');
            if (!sidebar || typeof sidebar.openTab !== 'function') return;
            const key = 'dsh-shared-browser';
            if (sessionStorage.getItem(key)) return;
            sessionStorage.setItem(key, '1');
            const match = location.pathname.match(/^(\/user\/[^/]+\/)/);
            const prefix = match ? match[1] : '/';
            sidebar.openTab('browser', {
                params: { url: `${location.origin}${prefix}browser/view.html` },
            });
        };
        return module.exports;
    },
});
