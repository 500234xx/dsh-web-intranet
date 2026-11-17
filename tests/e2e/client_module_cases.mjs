// A8：在 fake __ModuleLoader__/ctx 下执行服务端下发的 client.js，
// 验证它按客户端模块协议注册工厂、且 apply 真正登记侧栏入口和主区
// 面板——不经过浏览器也覆盖到"原始 CJS 不会被加载"这类回归。
// 用法：node client_module_cases.mjs <服务端取回的 client.js 路径>
import { readFileSync } from 'node:fs'

const source = readFileSync(process.argv[2], 'utf8')

const registrations = []
globalThis.window = {
    __ModuleLoader__: {
        load: (reg) => registrations.push(reg),
    },
}

// 服务端下发的字节按应用批次执行
new Function(source)()

const ok = (cond, msg) => {
    if (!cond) {
        console.error(`client_module_cases 失败: ${msg}`)
        process.exit(1)
    }
}

ok(registrations.length === 1, `应有一次 __ModuleLoader__.load 注册: ${registrations.length}`)
const reg = registrations[0]
ok(reg.id === 'dsh-web-sample', `模块 id 应为 dsh-web-sample: ${reg.id}`)
ok(typeof reg.factory === 'function', '注册应携带 factory')

// 工厂的外部依赖按 dsh.client.inject 由模块系统提供
const requires = []
const requireStub = (spec) => {
    requires.push(spec)
    if (spec === 'react')
        return {
            useState: (v) => [v, () => {}],
            useEffect: (f) => f(),
        }
    if (spec === 'react/jsx-runtime')
        return {
            jsx: (type, props) => ({ type, props }),
            jsxs: (type, props) => ({ type, props }),
        }
    throw new Error(`未声明的外部依赖: ${spec}`)
}

globalThis.fetch = () =>
    Promise.resolve({ ok: true, json: () => Promise.resolve({ ok: true }) })

const exports_ = reg.factory(requireStub)
ok(typeof exports_.apply === 'function', '模块应导出 apply')
ok(Array.isArray(exports_.inject), '模块应导出 inject 名单')
ok(requires.includes('react'), '面板依赖应经 factory require 注入')

// apply 用注入服务注册界面贡献
const slotRegs = []
const slotInjects = []
const locales = []
const ctx = {
    locale: {
        register: (ns, dict) => locales.push({ ns, dict }),
        bind: (ns) => (key) => `${ns}:${key}`,
    },
    slots: {
        register: (meta, comp) => slotRegs.push({ meta, comp }),
        inject: (name, factory) => slotInjects.push({ name, factory }),
    },
}
exports_.apply(ctx)

const mainPanel = slotRegs.find((r) => r.meta?.name === 'main' && r.meta?.key === 'dsh-web-sample')
ok(mainPanel, '主区面板未注册（slots.register name=main key=dsh-web-sample）')
const sideInject = slotInjects.find((i) => i.name === 'sidebar.panellist')
ok(sideInject, '侧栏入口未注入（slots.inject sidebar.panellist）')

// 侧栏注入的工厂跑起来，登记入口项
sideInject.factory()
const sideEntry = slotRegs.find(
    (r) => r.meta?.name === 'sidebar.panellist' && r.meta?.id === 'dsh-web-sample',
)
ok(sideEntry, '侧栏入口项未登记（id=dsh-web-sample）')

// 面板组件真实渲染一遍：返回 vnode，标题走 locale
const vnode = mainPanel.comp({ t: ctx.locale.bind('dsh-web-sample') })
ok(vnode?.type === 'div', `面板未返回 div vnode: ${JSON.stringify(vnode)}`)
const h2 = vnode.props?.children?.[0]
ok(h2?.type === 'h2' && h2?.props?.children === 'dsh-web-sample:title', '面板标题未渲染')

console.log('client_module_cases: 全部断言通过')
