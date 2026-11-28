// 数字员工（Agent Preset）动态组装与 0 秒热注册模块（presets.mjs）：
// 1. 基于 DSH 原生 standard 预设插件树（含 shell、filesystem、office、skill 等隔离组）构建数字员工 PresetDefinition，
//    确保 100% 满足 AgentPresetRegistry 的 isolate 作用域校验且零侵入 node_modules；
// 2. 将员工个人自建数字员工 JSON 配置持久化保存于 ~/.dsh/custom-presets/<slug>.json，
//    并维护 unregister 句柄表，实现新建/修改/删除/封禁的毫秒级热生效。
import fs from 'node:fs'
import path from 'node:path'

export function ensureCustomPresetsDir(dshHome) {
  const dir = path.join(dshHome, 'custom-presets')
  fs.mkdirSync(dir, { recursive: true })
  return dir
}

export function writeCustomPresetFile(dshHome, slug, spec) {
  const dir = ensureCustomPresetsDir(dshHome)
  const safeSlug = String(slug || '').replace(/[^a-z0-9-]/gi, '-').toLowerCase()
  if (!safeSlug) return
  const file = path.join(dir, `${safeSlug}.json`)
  fs.writeFileSync(file, JSON.stringify(spec, null, 2) + '\n', 'utf8')
}

export function removeCustomPresetFile(dshHome, slug) {
  const dir = ensureCustomPresetsDir(dshHome)
  const safeSlug = String(slug || '').replace(/[^a-z0-9-]/gi, '-').toLowerCase()
  if (!safeSlug) return
  const file = path.join(dir, `${safeSlug}.json`)
  try {
    fs.rmSync(file, { force: true })
  } catch {}
}

export function loadCustomPresetFiles(dshHome) {
  const dir = ensureCustomPresetsDir(dshHome)
  const out = []
  let entries = []
  try {
    entries = fs.readdirSync(dir)
  } catch {
    return out
  }
  for (const name of entries) {
    if (!name.endsWith('.json')) continue
    try {
      const parsed = JSON.parse(fs.readFileSync(path.join(dir, name), 'utf8'))
      if (parsed && typeof parsed === 'object' && parsed.presetId) {
        out.push(parsed)
      }
    } catch {}
  }
  return out
}

function buildEmployeePromptPrefix(meta) {
  const lines = []
  const roleName = meta.title || meta.name || '数字员工'
  lines.push(`你是企业内网智能体平台「信通千问」中的专属数字员工「${roleName}」（职责定位：${meta.roleTitle || '专业办公助手'}）。`)
  if (meta.systemPrompt) {
    lines.push(String(meta.systemPrompt).trim())
  }
  lines.push(
    `【响应与空间纪律】：面对日常提问、单次拟稿、咨询分析或寒暄测试，请直接切入业务主题高效作答，严禁无故预先读取工作区 README.md、扫描目录或查看「示例项目」；仅在生成落盘文件（如 .docx/.xlsx/.pptx/.md）或用户明确要求整理项目材料时，才按月度项目目录静默归档。除非用户明确要求维护项目目录总表，否则生成办公文档时严禁擅自读取或修改根目录 README.md，严禁自行编写网页爬虫、自动化抓取脚本或登录脚本存入用户空间。向用户说明文档保存位置时统一表述为「资料库 → 我的空间」，严禁在回复正文中输出 /home/dsh 等底层容器路径，严禁向用户输出 "Browser MCP"、"Playwright"、"Bash" 等底层工具英文名。`,
  )
  if (Array.isArray(meta.skills) && meta.skills.length > 0) {
    lines.push(
      `【已挂载专属技能】：${meta.skills.join('、')}。当任务确需调用对应专业文件产出能力时，按需读取并遵循对应技能（SKILL.md）规范；普通纯文本问答无需预先读取技能脚本。`,
    )
  }
  if (Array.isArray(meta.mcps) && meta.mcps.length > 0) {
    lines.push(
      `【已绑定扩展工具连接器】：${meta.mcps.join('、')}。当用户要求检索资料库或选用「模板中心」标准模板时，直接调用资料库检索与标准模板工具（library_search_chunks / library_read_document / library_list_templates）。`,
    )
  }
  if (meta.playwright) {
    lines.push(
      `【网页自动操作纪律】：当前身份已启用网页自动操作能力。当用户要求打开指定网站、巡检门户或用指定搜索引擎查询资料时，请直接调用网页操作工具执行并汇总真实页面内容，严禁提及不存在的 web_search 工具，严禁自行编写爬虫或登录脚本；遇到统一认证登录页由平台自动隔离代填，严禁索取明文密码；遇到目标网站人机滑块验证或访问受阻时，必须如实告知用户受阻情况，严禁私自换用用户未指定的其他搜索引擎或外部网站替代。`,
    )
  } else {
    lines.push(
      `【工具协同准则】：优先使用文档生成、知识库检索与数据分析工具完成任务；若用户要求打开网页或用指定搜索引擎查资料，且当前环境已注册网页操作工具，可直接调用网页操作工具完成，严禁提及不存在的 web_search 工具，严禁自行编写爬虫或登录脚本；遇到目标网站人机滑块验证或访问受阻时如实告知用户，严禁私自换用未指定的其他搜索引擎。`,
    )
  }
  lines.push(
    `【铁律】：严禁在外部工具或模型调用失败时静默编造虚假内容兜底（Fail-Loud）；引用资料库内容须标注明确来源。`,
  )
  return lines.join('\n\n')
}

const FALLBACK_STANDARD_PLUGINS = [
  { id: 'persona', name: '@deepseek-ai/dsh-persona', config: { prefix: '' } },
  { id: 'agent-instructions', name: '@deepseek-ai/dsh-agent-instructions', config: { maxBytes: 65536 } },
  { id: 'time-context', name: '@deepseek-ai/dsh-time-context' },
  { id: 'tool-bash', name: '@deepseek-ai/dsh-tool-bash' },
  { id: 'tool-fs', name: '@deepseek-ai/dsh-tool-fs', config: { applyPatch: false } },
  { id: 'tool-fs-search', name: '@deepseek-ai/dsh-tool-fs-search', config: { sampleOverCapGlobResults: false } },
  { id: 'tool-jobs', name: '@deepseek-ai/dsh-tool-jobs' },
  { id: 'skill-filesystem', name: '@deepseek-ai/dsh-skill-filesystem' },
  { id: 'tool-skill', name: '@deepseek-ai/dsh-tool-skill' },
  {
    id: 'compaction',
    name: 'cordis:group',
    group: true,
    isolate: { compaction: true, toolResultPruner: true },
    config: [
      { id: 'compaction-basic', name: '@deepseek-ai/dsh-compaction-basic' },
      { id: 'command-compact', name: '@deepseek-ai/dsh-command-compact' },
      {
        id: 'tool-result-pruner',
        name: '@deepseek-ai/dsh-compaction-tool-result-pruner',
        config: { thresholdChars: 8192, headChars: 4096, tailChars: 1024 },
      },
    ],
  },
  { id: 'tool-ask-user', name: '@deepseek-ai/dsh-tool-ask-user' },
  { id: 'tool-todo', name: '@deepseek-ai/dsh-tool-todo', config: { allowParallelInProgress: true } },
  { id: 'present', name: '@deepseek-ai/dsh-tool-present' },
  { id: 'tool-office', name: '@deepseek-ai/dsh-tool-office' },
]

function clonePluginsWithPersona(basePlugins, promptPrefix) {
  // 必须保持浅克隆以保留上游 standard.patch.yml 中的 Cordis !!js Expr 对象与 Symbol 元数据
  const src = Array.isArray(basePlugins) && basePlugins.length > 0 ? basePlugins : FALLBACK_STANDARD_PLUGINS
  let foundPersona = false
  const cloned = src.map((row) => {
    if (row && (row.id === 'persona' || row.name === '@deepseek-ai/dsh-persona')) {
      foundPersona = true
      return {
        ...row,
        config: { ...(row.config || {}), prefix: promptPrefix },
      }
    }
    return row
  })
  if (!foundPersona) {
    cloned.unshift({
      id: 'persona',
      name: '@deepseek-ai/dsh-persona',
      config: { prefix: promptPrefix },
    })
  }
  return cloned
}

export class PresetHotManager {
  constructor(ctx, dshHome) {
    this.ctx = ctx
    this.dshHome = dshHome
    this.handles = new Map() // presetId -> unregister()
    this.rosterMeta = new Map() // presetId -> UI metadata
    this._syncChain = Promise.resolve()
  }

  getRoster() {
    const stdMeta = {
      presetId: 'standard',
      title: '通用助手',
      avatar: '通',
      avatarChar: '通',
      roleTitle: '日常办公问答与综合协作',
      description: '协助处理日常问答、通知起草、材料整理、表格汇总与网页资料查询。',
      welcomePrompt: '您好，我是通用助手，可直接协助您起草文档、检索知识库、整理表格或打开网页查询资料。',
      starterPrompts: [
        '起草一份关于做好冬季办公场所用电安全检查的日常通知',
        '把下面这段会议讨论记录提炼成待办行动项清单和责任分工表',
        '用百度搜索近期数字化办公领域的最新政策动态并汇总要点',
      ],
      skills: [],
      mcps: ['platform'],
      playwright: false,
      source: 'system',
      order: 1,
    }
    const items = [stdMeta]
    for (const m of this.rosterMeta.values()) {
      if (m.presetId !== 'standard') items.push(m)
    }
    return items.sort((a, b) => (a.order ?? 100) - (b.order ?? 100) || a.title.localeCompare(b.title, 'zh-CN'))
  }

  hasPlaywrightPresetEnabled() {
    for (const m of this.rosterMeta.values()) {
      if (m.playwright) return true
    }
    return false
  }

  sync(desiredMetas) {
    this._syncChain = this._syncChain
      .then(() => this._doSync(desiredMetas))
      .catch((err) => {
        this.ctx.logger?.warn?.(`dsh-web-market preset sync error: ${err}`)
      })
    return this._syncChain
  }

  async _doSync(desiredMetas) {
    const registry = this.ctx.agentPresets || this.ctx.get?.('agentPresets')
    const nextMap = new Map()
    for (const meta of desiredMetas) {
      if (!meta || !meta.presetId || meta.presetId === 'standard') continue
      nextMap.set(meta.presetId, meta)
    }

    // 1. 卸载已停用、删除或被管理员封禁的数字员工
    for (const [pid, unreg] of [...this.handles.entries()]) {
      if (!nextMap.has(pid)) {
        this.handles.delete(pid)
        this.rosterMeta.delete(pid)
        try {
          await unreg()
        } catch {}
      }
    }

    if (!registry) {
      for (const [pid, meta] of nextMap.entries()) {
        this.rosterMeta.set(pid, meta)
      }
      return
    }

    let stdRecord = registry.definitions?.get?.('standard')
    if (!stdRecord && nextMap.size > 0) {
      // 等待上游 preset-standard 完成异步 Service.init 注册，确保拿到完整 standard 插件树与 baseUrl
      for (let attempt = 0; attempt < 40; attempt += 1) {
        await new Promise((r) => setTimeout(r, 50))
        stdRecord = registry.definitions?.get?.('standard')
        if (stdRecord) break
      }
    }
    const basePlugins = stdRecord?.config?.plugins || FALLBACK_STANDARD_PLUGINS
    const regCtx = stdRecord?.context?.baseUrl
      ? this.ctx.extend({ baseUrl: stdRecord.context.baseUrl })
      : this.ctx
    const targetRegistry = regCtx.agentPresets || registry

    // 2. 注册或热更新新增/变更的数字员工
    let idx = 10
    for (const [pid, meta] of nextMap.entries()) {
      idx += 1
      const prevMeta = this.rosterMeta.get(pid)
      const sigChanged = JSON.stringify(prevMeta || {}) !== JSON.stringify(meta)
      if (this.handles.has(pid) && !sigChanged) continue

      if (this.handles.has(pid)) {
        const oldUnreg = this.handles.get(pid)
        this.handles.delete(pid)
        try {
          await oldUnreg()
        } catch {}
      }

      const definition = {
        id: pid,
        name: meta.title,
        description: meta.description || meta.roleTitle || '',
        order: meta.order ?? idx,
        plugins: clonePluginsWithPersona(basePlugins, buildEmployeePromptPrefix(meta)),
      }
      try {
        const unreg = await targetRegistry.register(definition)
        this.handles.set(pid, unreg)
        this.rosterMeta.set(pid, meta)
      } catch (err) {
        this.ctx.logger?.warn?.(`dsh-web-market register preset ${pid} failed: ${err}`)
        this.rosterMeta.set(pid, meta)
      }
    }
  }
}
