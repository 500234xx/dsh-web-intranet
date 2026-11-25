// 侧栏全局面板入口收敛：一对一顶替上游 entry-customization。
// 上游 entry-customization 会在左侧栏底部注入「更多」菜单（含跳往公网生态的
// 「浏览更多插件」、面向开发者的「创建你的插件」，以及刷新即失效的临时取消固定机制）；
// 当所有面板均处于默认固定态时，空菜单还会弹出空白浮层。
// 内网平台已将扩展入口统一收口至侧栏「工具箱」，此处不向 sidebar.panellist.actions
// 注册条目，使上游 SidebarRoot 自动隐藏冗余的「更多」按钮并直接平铺全部全局面板。
window.__ModuleLoader__.load({
    id: 'dsh-web-entry-menu',
    factory: () => {
        var module = { exports: {} };
        var exports = module.exports;
        exports.inject = [];
        exports.apply = () => {};
        return module.exports;
    },
});
