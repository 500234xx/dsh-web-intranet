// 「更多」菜单行：顶替上游 ui-entry-customization（一对一替换）。
// 与上游同一形状：折叠入口行 + pin + 创建插件；唯一行为改动 =
// 不渲染「浏览更多插件」——插件发现统一走 dsh-web-market 的发现页。
window.__ModuleLoader__.load({
    id: 'dsh-web-entry-menu',
    factory: (require) => {
        var module = { exports: {} };
        var exports = module.exports;
        const React = require('react');
        const { jsx, jsxs } = require('react/jsx-runtime');
        const P = require('@deepseek-ai/dsh-client-ui-primitives');

        const NS = 'dsh-web-entry-menu';

        function EntryMenuContent({
            entries, onOpen, onPinnedChange, region, onDismiss,
            createPlugin, t, renderFactorySlot,
        }) {
            const moreEntries = region === 'sidebar'
                ? (entries || []).filter((e) => !e.pinned)
                : region === 'conversation' ? (entries || []) : [];
            return jsxs(React.Fragment, { children: [
                ...(moreEntries.map((entry) =>
                    jsxs('div', {
                        children: [
                            jsx(P.MenuItemButton, {
                                current: entry.active === true,
                                icon: region === 'sidebar'
                                    ? jsx('span', {
                                        'aria-hidden': 'true',
                                        style: { display: 'inline-flex',
                                                 width: 16 },
                                        children: renderFactorySlot(
                                            'sidebar.panel.icon',
                                            { id: entry.id, size: 16,
                                              active: entry.active === true }),
                                    })
                                    : undefined,
                                onSelect: () => { onDismiss(); onOpen(entry.id); },
                                children: jsxs('span', {
                                    style: { display: 'flex', gap: 8,
                                             alignItems: 'center' },
                                    children: [
                                        jsx('span', {
                                            style: { overflowWrap: 'anywhere',
                                                     minWidth: 0 },
                                            children: entry.label }),
                                        entry.active === true && jsx(
                                            P.IconCheckOutlineRegular,
                                            { size: 16 }),
                                    ],
                                }),
                            }),
                            region === 'sidebar' && jsx(P.Tooltip, {
                                label: t('pinTooltip'), side: 'bottom',
                                align: 'end', delayMs: 500, portal: true,
                                children: jsx(P.Button, {
                                    size: 'sm', role: 'menuitem',
                                    'aria-label': t('pin',
                                                    { name: entry.label }),
                                    onClick: () => {
                                        onDismiss();
                                        onPinnedChange(entry.id, true);
                                    },
                                    children: jsx(
                                        P.IconPinOutlineRegular,
                                        { size: 14 }),
                                }),
                            }),
                        ],
                    }, entry.id))),
                jsx(P.MenuItemButton, {
                    icon: jsx(P.IconPlusOutlineRegular, { size: 16 }),
                    separatorBefore: moreEntries.length > 0,
                    onSelect: () => { onDismiss(); createPlugin(); },
                    children: t('create'),
                }),
            ] });
        }

        exports.inject = ['slots', 'locale', 'uiWorkspace'];
        exports.apply = (ctx) => {
            ctx.locale.register(NS, {
                zh: {
                    pinTooltip: '固定到左侧栏',
                    pin: '将{name}固定到侧边栏',
                    create: '创建你的插件',
                    'createPrompt.sidebar':
                        '创建一个带左侧栏入口的 DSH 插件。',
                    'createPrompt.conversation':
                        '创建一个 DSH 会话视图插件。',
                    'createPrompt.rightbar':
                        '创建一个带右侧栏入口的 DSH 插件。',
                },
                en: {
                    pinTooltip: 'Pin to left sidebar',
                    pin: 'Pin {name} to sidebar',
                    create: 'Create your plugin',
                    'createPrompt.sidebar':
                        'Create a DSH plugin with a left sidebar entry.',
                    'createPrompt.conversation':
                        'Create a DSH conversation view plugin.',
                    'createPrompt.rightbar':
                        'Create a DSH plugin with a right sidebar entry.',
                },
            });
            const t = ctx.locale.bind(NS);
            const injected = (region) => ({
                region,
                createPlugin: () => {
                    ctx.uiWorkspace.startSession(undefined, {
                        agentPreset: 'cordis',
                        prompt: t(`createPrompt.${region}`),
                        whenDraftExists: 'append',
                    });
                },
            });
            const mount = (slot, region) =>
                ctx.slots.inject(slot, () =>
                    ctx.slots.register(
                        {
                            name: slot,
                            id: 'dsh-web-entry-menu',
                            locale: NS,
                            inject: () => injected(region),
                        },
                        EntryMenuContent,
                    ));
            mount('sidebar.panellist.actions', 'sidebar');
            mount('conversation.session.header.views.actions',
                  'conversation');
            mount('sidebar.right.tab.guide.actions', 'rightbar');
        };
        return module.exports;
    },
});
