// dsh-web-default-model：一对一顶替上游 agent-default-model。
// 提供同名服务 ctx.agentDefaultModel；候选集合动态合并 DSH_MODEL_LIST 与平台在线模型档位
// （/tmp/dsh-platform-config.json 中的 chat_model_tiers / all_enabled_model_tier_ids），支持热新增档位零重启切换。
import fs from 'node:fs'
import path from 'node:path'

const { deriveModelMaxTokens } = await import(
    fs.existsSync('/opt/dsh-web/compaction-policy.mjs')
        ? '/opt/dsh-web/compaction-policy.mjs'
        : new URL('../../compaction-policy.mjs', import.meta.url).href
)

export const name = 'dsh-web-default-model'

const PROVIDER = 'intranet'

function platformConfigPath() {
    return process.env.PLATFORM_CONFIG_PATH || '/tmp/dsh-platform-config.json'
}

function readPlatformConfig() {
    try {
        return JSON.parse(fs.readFileSync(platformConfigPath(), 'utf8')) || {}
    } catch {
        return {}
    }
}

function userPrefPath() {
    const dshHome = process.env.DSH_HOME || '/home/dsh/.dsh'
    return path.join(dshHome, 'default-model.json')
}

function tiers() {
    const seen = new Set()
    const merged = []
    const pushTier = (id, name = id, contextWindow = 128000) => {
        const cleanId = typeof id === 'string' ? id.trim() : ''
        if (!cleanId || seen.has(cleanId)) return
        seen.add(cleanId)
        merged.push({
            id: cleanId,
            name: String(name || cleanId),
            contextWindow,
            maxTokens: deriveModelMaxTokens(contextWindow),
        })
    }
    const conf = readPlatformConfig()
    if (Array.isArray(conf.chat_model_tiers)) {
        for (const t of conf.chat_model_tiers) {
            if (t && typeof t.id === 'string') {
                pushTier(t.id, t.full_name || t.name || t.id, Number(t.contextWindow || t.context_window) || 128000)
            }
        }
    }
    if (Array.isArray(conf.all_enabled_model_tiers)) {
        for (const t of conf.all_enabled_model_tiers) {
            if (t && typeof t.id === 'string') {
                pushTier(t.id, t.full_name || t.name || t.id, Number(t.contextWindow || t.context_window) || 128000)
            }
        }
    }
    try {
        for (const m of JSON.parse(process.env.DSH_MODEL_LIST || '[]')) {
            if (m && typeof m.id === 'string') {
                pushTier(m.id, m.name || m.id, Number(m.contextWindow) || 128000)
            }
        }
    } catch {}
    if (Array.isArray(conf.all_enabled_model_tier_ids)) {
        for (const tid of conf.all_enabled_model_tier_ids) {
            if (typeof tid === 'string') pushTier(tid, tid, 128000)
        }
    }
    return merged
}

function readSavedUserPrefModel() {
    try {
        const userPref = JSON.parse(fs.readFileSync(userPrefPath(), 'utf8'))
        if (userPref && typeof userPref.model === 'string' && userPref.model.trim()) {
            return userPref.model.trim()
        }
    } catch {}
    return ''
}

function resolveEffectiveModel(preferredModel = '') {
    const list = tiers()
    const conf = readPlatformConfig()
    const chatTiers = Array.isArray(conf.chat_model_tiers)
        ? conf.chat_model_tiers.filter((t) => t && typeof t.id === 'string' && t.id.trim())
        : []
    const allowedIds = chatTiers.length > 0
        ? new Set(chatTiers.map((t) => t.id.trim()))
        : new Set(list.map((m) => m.id))

    const userWant = preferredModel || readSavedUserPrefModel()
    if (userWant && (allowedIds.size === 0 || allowedIds.has(userWant))) {
        return userWant
    }
    const confDefault = typeof conf.default_model === 'string' ? conf.default_model.trim() : ''
    if (confDefault && (allowedIds.size === 0 || allowedIds.has(confDefault))) {
        return confDefault
    }
    const tierMarkedDefault = chatTiers.find((t) => t.is_default)?.id?.trim() || ''
    if (tierMarkedDefault) return tierMarkedDefault
    if (allowedIds.has('dsh-fast')) return 'dsh-fast'
    if (chatTiers[0]?.id) return chatTiers[0].id.trim()
    if (list[0]?.id) return list[0].id
    return 'dsh-fast'
}

const state = {
    provider: PROVIDER,
    model: resolveEffectiveModel(),
    reasoningEffort: undefined,
}

const selection = () => {
    const liveList = tiers()
    const conf = readPlatformConfig()
    const chatIds = Array.isArray(conf.chat_model_tiers) && conf.chat_model_tiers.length > 0
        ? new Set(conf.chat_model_tiers.map((t) => String(t?.id || '').trim()).filter(Boolean))
        : null
    if (chatIds && state.model && !chatIds.has(state.model)) {
        state.model = resolveEffectiveModel('')
    } else if (!chatIds && liveList.length > 0 && state.model && !liveList.some((m) => m.id === state.model)) {
        state.model = resolveEffectiveModel('')
    }
    return {
        provider: state.provider,
        model: state.model,
        ...(state.reasoningEffort === undefined
            ? {} : { reasoningEffort: state.reasoningEffort }),
    }
}

export function apply(ctx) {
    // 与上游服务同形：currentSelection + saveSelection；
    // save 先落内存，再尽力写回插件配置项（configEditor 在时持久化）
    let saves = Promise.resolve()
    ctx.provide('agentDefaultModel', {
        currentSelection: () => selection(),
        async saveSelection(next) {
            const input = typeof next === 'string' ? { model: next } : (next || {})
            state.provider = input.provider || state.provider
            state.model = input.model || state.model
            state.reasoningEffort = input.reasoningEffort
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
