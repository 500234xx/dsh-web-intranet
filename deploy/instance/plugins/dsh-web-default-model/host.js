// dsh-web-default-model：一对一顶替上游 agent-default-model。
// 提供同名服务 ctx.agentDefaultModel；默认档来自平台配置中心
// （admin-patch 启动时拉取的 /tmp/dsh-platform-config.json，
// default_model 键），候选集合是 DSH_MODEL_LIST 下发的模型档位。
import fs from 'node:fs'
import path from 'node:path'

export const name = 'dsh-web-default-model'

const PROVIDER = 'intranet'

function userPrefPath() {
    const dshHome = process.env.DSH_HOME || '/home/dsh/.dsh'
    return path.join(dshHome, 'default-model.json')
}

function tiers() {
    try { return JSON.parse(process.env.DSH_MODEL_LIST || '[]') }
    catch { return [] }
}

function configuredDefault() {
    try {
        const userPref = JSON.parse(fs.readFileSync(userPrefPath(), 'utf8'))
        if (userPref && typeof userPref.model === 'string' && userPref.model.trim()) {
            return userPref.model.trim()
        }
    } catch {}
    try {
        const conf = JSON.parse(
            fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
        return conf.default_model || ''
    } catch { return '' }
}

const state = (() => {
    const list = tiers()
    const want = configuredDefault()
    const hasFast = list.some((m) => m && m.id === 'dsh-fast')
    const picked = want && list.some((m) => m && m.id === want)
        ? want
        : hasFast
            ? 'dsh-fast'
            : (list[0] && list[0].id) || 'dsh-fast'
    return { provider: PROVIDER, model: picked, reasoningEffort: undefined }
})()

const selection = () => ({
    provider: state.provider,
    model: state.model,
    ...(state.reasoningEffort === undefined
        ? {} : { reasoningEffort: state.reasoningEffort }),
})

export function apply(ctx) {
    // 与上游服务同形：currentSelection + saveSelection；
    // save 先落内存，再尽力写回插件配置项（configEditor 在时持久化）
    let saves = Promise.resolve()
    ctx.provide('agentDefaultModel', {
        currentSelection: () => selection(),
        async saveSelection(next) {
            state.provider = next.provider || state.provider
            state.model = next.model || state.model
            state.reasoningEffort = next.reasoningEffort
            try {
                const prefFile = userPrefPath()
                fs.mkdirSync(path.dirname(prefFile), { recursive: true })
                fs.writeFileSync(prefFile, JSON.stringify({
                    provider: state.provider,
                    model: state.model,
                    reasoningEffort: state.reasoningEffort,
                }) + '\n', 'utf8')
            } catch {}
            const entry = ctx.fiber && ctx.fiber.entry
            const editor = ctx.get && ctx.get('configEditor')
            if (!entry || !editor) return
            const saved = saves.then(() => editor.edit(entry, () => ({
                provider: state.provider, model: state.model,
                reasoningEffort: state.reasoningEffort,
            })))
            saves = saved.catch(() => {})
            try { await saved } catch {}
        },
    })
}
