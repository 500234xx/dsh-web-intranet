// 数字员工（Agent Preset）动态组装与热注册模块（presets.mjs）：
// 1. 基于 DSH 原生 standard 预设插件树（含 shell、filesystem、office、skill 等隔离组）构建数字员工 PresetDefinition，
//    确保 100% 满足 AgentPresetRegistry 的 isolate 作用域校验且零侵入 node_modules；
// 2. 对「办公助手（standard）」与全部数字员工统一收口内置 tool-web（{ fetch: true, search: false }）、剥离已退役 tool-office、编程专用编排工具（tool-goal / command-goal / tool-workflow / workflow-ptc / tool-subagent-fork）与容器侧越权插件工具（tool-plugin-manager / tool-plugin-market），保留原生定时任务工具（tool-schedule）与基础 subagent，并清空上游开发者 dsh-doc 技能目录；
// 3. 将员工个人自建数字员工 JSON 配置持久化保存于 ~/.dsh/custom-presets/<slug>.json，并维护 unregister 句柄表实现即时热生效。
import fs from 'node:fs'
import path from 'node:path'

const { resolvePercentageCompactionConfig, mergeCompactionBasicConfig } = await import(
  fs.existsSync('/opt/dsh-web/compaction-policy.mjs')
    ? '/opt/dsh-web/compaction-policy.mjs'
    : new URL('../../compaction-policy.mjs', import.meta.url).href
)
const { appendPtcPromptGuardrail } = await import(
  fs.existsSync('/opt/dsh-web/ptc-syntax-guard.mjs')
    ? '/opt/dsh-web/ptc-syntax-guard.mjs'
    : new URL('../../ptc-syntax-guard.mjs', import.meta.url).href
)

function ensureCustomPresetsDir(dshHome) {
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

export function sanitizeEmployeeFolderName(rawName) {
  const cleaned = String(rawName || '')
    .replace(/[\x00-\x1f\x7f<>:"/\\|?*]+/g, '')
    .replace(/^\.+/, '')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\.+$/, '')
  return cleaned || '办公助手'
}

export const DEFAULT_STANDARD_SKILLS = [
  'skill-platform-help',
  'skill-multimodal-studio',
  'skill-sgcc-word',
  'skill-excel-processor',
  'skill-pdf-toolkit',
  'skill-chart-report',
]

export const DEFAULT_STANDARD_MCPS = [
  'platform',
]

export const DEFAULT_STANDARD_STARTERS = [
  '帮我起草一份工作推进情况汇报材料，并生成标准公文排版 Word',
  '根据资料库里的总结材料，生成一套结构清晰、可编辑的 16:9 汇报 PPT',
  '帮我合并汇总多份部门 Excel 台账并按部门做分组统计，输出带样式总表',
  '帮我检索资料库和公司公共知识库里关于迎峰度夏的相关要求',
]

function normalizeCapabilityIdList(list, fallbackList, mandatoryFirst = '') {
  const src = Array.isArray(list) ? list : fallbackList
  const seen = new Set()
  const out = []
  if (mandatoryFirst) {
    seen.add(mandatoryFirst)
    out.push(mandatoryFirst)
  }
  for (const raw of src || []) {
    const id = String(raw || '').trim()
    if (!id || seen.has(id)) continue
    seen.add(id)
    out.push(id)
  }
  return out
}

function buildStandardMeta(overrides = {}) {
  const skills = normalizeCapabilityIdList(
    overrides?.skills,
    DEFAULT_STANDARD_SKILLS,
    'skill-platform-help',
  )
  const mcps = normalizeCapabilityIdList(
    overrides?.mcps,
    DEFAULT_STANDARD_MCPS,
    'platform',
  )
  const title = String(overrides?.title || '').trim() || '办公助手'
  const glyph =
    String(overrides?.avatarChar || overrides?.avatar || '')
      .trim()
      .slice(0, 1) || '办'
  const roleTitle =
    String(overrides?.roleTitle || '').trim() || '日常办公、资料检索、公文排版、PPT、表格分析与内网邮箱'
  const description =
    String(overrides?.description || '').trim() ||
    '面向日常综合办公的全能默认主助手：一站承接知识库与资料检索、公文起草与标准公文排版、多稿合册、PPT 策划美化、Excel 批量合并/拆分/分析与对账、PDF 表格提取拆并、300 DPI 中文统计图、国网内网邮箱收发归档及多模态识图生图。'
  const welcomePrompt =
    String(overrides?.welcomePrompt || overrides?.description || '').trim() ||
    '您好，我是办公助手，已默认装配知识库检索、公文写作与标准公文排版、PPT 制作、Excel 批处理与在线编辑、PDF 拆并、高清统计图、国网内网邮箱及多模态识图生图能力，直接交代任务即可开始。'
  const customPrompt =
    typeof overrides?.systemPrompt === 'string' && overrides.systemPrompt.trim()
      ? overrides.systemPrompt.trim()
      : typeof overrides?.prompt === 'string' && overrides.prompt.trim()
        ? overrides.prompt.trim()
        : ''
  const systemPrompt =
    customPrompt ||
    '面向日常综合办公的全能主助手，按用户真实任务意图直接选用对应确定性工具链：查资料或制度优先走资料库与公司知识库检索；起草通知、汇报与方案、执行成品去 AI 味深度审校/引文核查、已有 Word 套模板清洗与多材料合稿成册统一使用 skill-sgcc-word（内置反套话写作与四层十二格体检参考、原文引文核查脚本与单位标准模板脚本）；制作或改稿美化演示文稿优先使用 dsh-ppt（ppt_*）工具链并搭配 skill-chart-report 中文统计图；日常单个表格读写编辑走内置 Univer（office-xlsx / univer-sheet），多表汇总合并、按列拆分、清洗统计与双表核对优先运行 skill-excel-processor，PDF 目录探查、分页精读原文、抽表与拆并统一使用 skill-pdf-toolkit（严禁口算估算）；查询内网收件箱、下载邮件附件归档与起草发信调用随插件内置的 sgcc-intranet-mail 技能（首次未登录引导用户点击底栏「内网邮箱」弹窗安全认证，发信/删信须人工确认）；多模态识图生图与快判联动 skill-multimodal-studio。回答准确务实、条理清晰，默认使用规范简体中文。'
  const customStarters = Array.isArray(overrides?.starterPrompts)
    ? overrides.starterPrompts.map((s) => String(s || '').trim()).filter(Boolean)
    : []
  return {
    presetId: 'standard',
    item: String(overrides?.item || 'preset-standard').trim() || 'preset-standard',
    title,
    avatar: glyph,
    avatarChar: glyph,
    roleTitle,
    description,
    welcomePrompt,
    systemPrompt,
    starterPrompts: customStarters.length > 0 ? customStarters : [...DEFAULT_STANDARD_STARTERS],
    skills,
    mcps,
    kbSpaceIds: Array.isArray(overrides?.kbSpaceIds)
      ? overrides.kbSpaceIds
      : Array.isArray(overrides?.kb_space_ids)
        ? overrides.kb_space_ids
        : [],
    playwright: typeof overrides?.playwright === 'boolean' ? overrides.playwright : false,
    ptcEnabled: Boolean(overrides?.ptcEnabled ?? overrides?.ptc_enabled),
    systemAgent: true,
    source: 'system',
    order:
      typeof overrides?.order === 'number' && Number.isFinite(overrides.order)
        ? overrides.order
        : 1,
  }
}

function resolveRuntimeProductName() {
  let prod = (process.env.DSH_PRODUCT_NAME || '').trim() || '渝电小信'
  try {
    const parsed = JSON.parse(fs.readFileSync('/tmp/dsh-platform-config.json', 'utf8'))
    const fromCfg = String((parsed && parsed.product_name) || '').trim()
    if (fromCfg) prod = fromCfg
  } catch {}
  return prod
}

function buildEmployeePromptPrefix(meta) {
  const lines = []
  const productName = resolveRuntimeProductName()
  const roleName = meta.title || meta.name || '办公助手'
  const folderName = sanitizeEmployeeFolderName(roleName)
  lines.push(`你是企业内网智能体平台「${productName}」中的专属数字员工「${roleName}」（职责定位：${meta.roleTitle || '专业办公助手'}）。`)
  if (meta.systemPrompt) {
    lines.push(String(meta.systemPrompt).trim())
  }
  lines.push(
    `【响应与资料库归档纪律】：面对日常提问、单次咨询分析或寒暄测试，请直接切入业务主题高效作答，严禁无故扫描工作区目录；当任务需要新建或在线精修办公表格（.xlsx）或 Word 文档（.docx）时，统一优先调用内置 Univer 办公工具链（将底层 .univer 工作文件建在隐藏目录 /home/dsh/工作空间/.univer-office-cache/ 下，完成编辑校验后调用 univer_export 将标准 .xlsx/.docx 成品导出保存在 /home/dsh/工作空间/${folderName}/ 下并提交审阅）；制作或美化演示文稿（.pptx）优先使用 dsh-ppt（ppt_*）工具链；当任务属于多表批量汇总合并、大表拆分、清洗统计或双表主键对账（skill-excel-processor）、国网公文排版/已有 Word 套模板清洗/多材料自然序合稿成册（skill-sgcc-word）、高清中文统计图生成（skill-chart-report）、PDF 表格无损提取与拆页（skill-pdf-toolkit）或随插件内置的内网邮箱收发（sgcc-intranet-mail）时，优先运行对应确定性核查或生成脚本执行零误差处理，其产出的标准 .xlsx/.docx 交付物用户在资料库或右侧栏点开时自动由 Univer 接管在线编辑，.pptx/.pdf/.ofd 自动进入高保真逐页版式预览；其他常规交付文件（如 .md/.csv/.pdf）同样直接保存在 /home/dsh/工作空间/${folderName}/ 下（或保存在用户明确指定的业务子目录下），严禁创建 YYYY-MM 月度日期文件夹，严禁自行编写网页爬虫、自动化抓取脚本或登录脚本存入用户空间；所有任务执行过程中的一次性中间脚本、抓包/探针日志、临时转储（如 *.out、*.log、raw_*.txt、*.tmp、build_*.py）一律写入 /tmp/dsh-scratch/（环境变量 $DSH_SCRATCH_DIR），严禁落盘到 /home/dsh/工作空间/ 污染用户资料库，也无需在任务结束后额外消耗轮次清理临时目录。运行环境 pip 与 npm 已默认绑定平台内网离线软件源，如需安装已收录扩展库可直接执行 pip install <包名>，禁止携带公网源地址。面向用户的回复中说明文档保存位置时，统一表述为「资料库 → ${folderName}」（或对应子目录名），严禁暴露 /home/dsh/... 或 /opt/dsh-web/... 等底层容器路径，严禁输出 "Browser MCP"、"Playwright"、"Bash" 等底层工具英文名。`,
  )
  lines.push(
    `【主动图示化呈现纪律】：回复涉及流程步骤、系统架构、状态流转、多周期趋势、分部门指标对比或巡检统计结果时，除文字结论外应主动附带清晰的离线可视化图示，避免纯文字堆砌：1）需输出数据对比、趋势折线、占比分布与关键指标看板时，先按需加载内置技能 dsh-genui 获取组件规范再输出标准 \`\`\`schemaJson\`\`\` 交互式图表卡片；2）业务流程图、架构图、时序图与状态机直接输出标准 \`\`\`mermaid\`\`\` 代码块（纯离线实时渲染）；3）需交付完整多模块交互式可视化报告（.html）时，应将离线自包含 .html 成品保存至 /home/dsh/工作空间/${folderName}/ 下（用户可在工作台右侧沙箱直接预览），严禁在单次工具参数内硬塞超大 HTML 字符串。`,
  )
  lines.push(
    `【平台使用帮助答疑】：当用户询问「${productName}」平台自身功能怎么用、个人资料库怎么编辑预览、工具箱软件源怎么操作或常见报错怎么排查时，优先读取并遵循内置技能 skill-platform-help（平台使用帮助）规范作答，原样保留技能中的实机界面截图 Markdown（![图题](/services/platform/api/help/assets/...png)），切勿编造不存在的按钮或截图。`,
  )
  if (Array.isArray(meta.skills) && meta.skills.length > 0) {
    lines.push(
      `【已挂载专属技能】：${meta.skills.join('、')}。当任务确需调用对应专业文件产出能力时，按需读取并遵循对应技能（SKILL.md）规范；普通纯文本问答无需预先读取技能脚本。`,
    )
  }
  if (Array.isArray(meta.mcps) && meta.mcps.length > 0) {
    lines.push(
      `【已绑定 MCP 连接器】：${meta.mcps.join('、')}。当用户要求在本人资料库、共享资料或公司公共知识库检索历史文档或制度依据时，遵循「先看地图 → 双路精排 → 按章深读」，依次使用 library_browse_index / library_hybrid_search / library_read_section。`,
    )
  }
  const boundKbIds = Array.isArray(meta.kbSpaceIds)
    ? meta.kbSpaceIds.map((x) => String(x || '').trim()).filter(Boolean)
    : Array.isArray(meta.kb_space_ids)
      ? meta.kb_space_ids.map((x) => String(x || '').trim()).filter(Boolean)
      : []
  if (boundKbIds.length > 0) {
    lines.push(
      `【已绑定专属知识库空间】：当前数字员工默认关联知识服务空间 ID：${boundKbIds.join('、')}。当用户咨询规章制度、技术规范或专业知识时，请优先在 library_hybrid_search（传入 public_space_ids: ${JSON.stringify(boundKbIds)}）或 dsh-open kb search --spaces ${boundKbIds.join(',')} 中定向检索上述空间。`,
    )
  }
  if (meta.playwright) {
    lines.push(
      `【网页自动操作纪律】：当前身份已启用网页自动操作能力。当用户要求打开指定网站、巡检门户或查询公开资料时，请直接调用网页操作工具执行并汇总真实页面内容，严禁提及不存在的 web_search 工具，严禁自行编写爬虫或登录脚本；遇到业务系统登录页时受控浏览器会自动暂停并提示用户在右侧「网页操作」面板中亲手输入账号密码或扫码登录，严禁向用户索取任何密码；若目标网站触发人机验证或连接超时，立即停止重复重试（最多核实 1 次），向用户如实说明原因；如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。`,
    )
  } else {
    lines.push(
      `【工具协同准则】：优先使用文档生成、个人资料库检索与数据分析工具完成任务；若用户要求打开网页或用指定搜索引擎查资料，且当前环境已注册网页操作工具，可直接调用网页操作工具完成，严禁提及不存在的 web_search 工具，严禁自行编写爬虫或登录脚本；遇到业务系统登录页时系统会自动暂停并交由用户在右侧「网页操作」面板亲手完成登录，严禁索取密码；若目标网站触发人机验证或连接超时，立即停止重复重试（最多核实 1 次），向用户如实说明原因；如需改用其他权威网站获取公开信息，须在回复开头明确提示用户已切换信源并标注实际来源网址。`,
    )
  }
  lines.push(
    `【铁律】：严禁在外部工具或模型调用失败时静默编造虚假内容兜底（Fail-Loud）；引用个人资料库或外部公开信息均须标注明确来源。`,
  )
  return lines.join('\n\n')
}

export { resolvePercentageCompactionConfig, mergeCompactionBasicConfig }

export const DEFAULT_TOOL_RESULT_PRUNER_CONFIG = {
  thresholdChars: 4096,
  headChars: 2048,
  tailChars: 768,
}

export function patchPresetPluginsCompactionInPlace(rows) {
  if (!Array.isArray(rows)) return rows
  for (const r of rows) {
    if (!r || typeof r !== 'object') continue
    if (
      r.id === 'compaction-basic' ||
      r.name === '@deepseek-ai/dsh-compaction-basic' ||
      r.name === 'dsh-compaction-weave/engine'
    ) {
      r.config = mergeCompactionBasicConfig(r.config)
    } else if (r.id === 'tool-result-pruner' || r.name === '@deepseek-ai/dsh-compaction-tool-result-pruner') {
      r.config = { ...DEFAULT_TOOL_RESULT_PRUNER_CONFIG }
    } else if (r.group && Array.isArray(r.config)) {
      patchPresetPluginsCompactionInPlace(r.config)
    }
  }
  return rows
}

const FALLBACK_STANDARD_PLUGINS = [
  { id: 'persona', name: '@deepseek-ai/dsh-persona', config: { prefix: '' } },
  { id: 'agent-instructions', name: '@deepseek-ai/dsh-agent-instructions', config: { maxBytes: 65536 } },
  { id: 'time-context', name: '@deepseek-ai/dsh-time-context' },
  { id: 'tool-bash', name: '@deepseek-ai/dsh-tool-bash' },
  { id: 'tool-fs', name: '@deepseek-ai/dsh-tool-fs', config: { applyPatch: false } },
  { id: 'tool-fs-search', name: '@deepseek-ai/dsh-tool-fs-search', config: { sampleOverCapGlobResults: false } },
  { id: 'tool-jobs', name: '@deepseek-ai/dsh-tool-jobs' },
  { id: 'tool-web', name: '@deepseek-ai/dsh-tool-web', config: { fetch: true, search: false } },
  { id: 'skill-filesystem', name: '@deepseek-ai/dsh-skill-filesystem', config: { customSkillDirs: [] } },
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
        config: { ...DEFAULT_TOOL_RESULT_PRUNER_CONFIG },
      },
    ],
  },
  { id: 'tool-ask-user', name: '@deepseek-ai/dsh-tool-ask-user' },
  { id: 'tool-todo', name: '@deepseek-ai/dsh-tool-todo', config: { allowParallelInProgress: true } },
  { id: 'present', name: '@deepseek-ai/dsh-tool-present' },
]

function sanitizeSkillFilesystemConfig(rawConfig) {
  const base = rawConfig && typeof rawConfig === 'object' ? { ...rawConfig } : {}
  const dirs = base.customSkillDirs
  if (!Array.isArray(dirs)) {
    // 清空上游 standard.patch.yml 中指向 @deepseek-ai/dsh-agent-preset/skills（dsh-doc）的表达式或默认开发者目录
    return { ...base, customSkillDirs: [] }
  }
  const kept = dirs.filter((entry) => {
    if (typeof entry !== 'string') return false
    const norm = entry.replace(/\\/g, '/').trim()
    if (!norm) return false
    if (
      norm.includes('dsh-agent-preset') ||
      norm.includes('dsh-doc') ||
      norm === './skills' ||
      norm === '../skills'
    ) {
      return false
    }
    return true
  })
  return { ...base, customSkillDirs: kept }
}

export function clonePluginsWithPersona(basePlugins, promptPrefix, { ptcEnabled = false } = {}) {
  // 必须保持浅克隆以保留上游 standard.patch.yml 中的 Cordis !!js Expr 对象与 Symbol 元数据
  const src = Array.isArray(basePlugins) && basePlugins.length > 0 ? basePlugins : FALLBACK_STANDARD_PLUGINS
  const effectivePrefix = ptcEnabled ? appendPtcPromptGuardrail(promptPrefix) : promptPrefix
  let foundPersona = false

  const mapRow = (row) => {
    if (!row || typeof row !== 'object') return row
    if (row.id === 'persona' || row.name === '@deepseek-ai/dsh-persona') {
      foundPersona = true
      return {
        ...row,
        config: { ...(row.config || {}), prefix: effectivePrefix },
      }
    }
    if (
      row.id === 'compaction-basic' ||
      row.name === '@deepseek-ai/dsh-compaction-basic' ||
      row.name === 'dsh-compaction-weave/engine'
    ) {
      return {
        ...row,
        config: mergeCompactionBasicConfig(row.config),
      }
    }
    if (row.id === 'tool-result-pruner' || row.name === '@deepseek-ai/dsh-compaction-tool-result-pruner') {
      return {
        ...row,
        config: { ...DEFAULT_TOOL_RESULT_PRUNER_CONFIG },
      }
    }
    if (row.id === 'tool-fs' || row.name === '@deepseek-ai/dsh-tool-fs') {
      return {
        ...row,
        config: { ...(row.config || {}), applyPatch: false },
      }
    }
    if (row.id === 'tool-web' || row.name === '@deepseek-ai/dsh-tool-web') {
      return {
        ...row,
        config: { ...(row.config || {}), fetch: true, search: false },
      }
    }
    if (row.id === 'skill-filesystem' || row.name === '@deepseek-ai/dsh-skill-filesystem') {
      return {
        ...row,
        config: sanitizeSkillFilesystemConfig(row.config),
      }
    }
    if (
      row.id === 'tool-office' ||
      row.name === '@deepseek-ai/dsh-tool-office' ||
      row.id === 'tool-document' ||
      row.name === '@deepseek-ai/dsh-tool-document' ||
      row.id === 'tool-cordis' ||
      row.name === '@deepseek-ai/dsh-tool-cordis' ||
      row.id === 'command-goal' ||
      row.name === '@deepseek-ai/dsh-command-goal' ||
      row.id === 'tool-goal' ||
      row.name === '@deepseek-ai/dsh-tool-goal' ||
      row.id === 'tool-workflow' ||
      row.name === '@deepseek-ai/dsh-tool-workflow' ||
      row.id === 'workflow-ptc' ||
      row.name === '@deepseek-ai/dsh-workflow-ptc' ||
      row.id === 'tool-subagent-fork' ||
      row.config?.toolName === 'subagent_fork' ||
      row.id === 'tool-plugin-manager' ||
      row.name === '@deepseek-ai/dsh-plugin-manager/tools' ||
      row.id === 'tool-plugin-market' ||
      row.name === '@deepseek-ai/dsh-plugin-market/tools' ||
      row.id === 'tool-registry-ptc' ||
      row.name === '@deepseek-ai/dsh-tool-registry-ptc' ||
      row.id === 'tool-executor-ptc' ||
      row.name === '@deepseek-ai/dsh-tool-executor-ptc'
    ) {
      return null
    }
    if (row.group && Array.isArray(row.config)) {
      let childChanged = false
      const nextChildren = []
      for (const child of row.config) {
        const mapped = mapRow(child)
        if (mapped === null) {
          childChanged = true
          continue
        }
        if (mapped !== child) childChanged = true
        nextChildren.push(mapped)
      }
      return childChanged ? { ...row, config: nextChildren } : row
    }
    return row
  }

  const cloned = src.map(mapRow).filter((r) => r !== null)
  if (!foundPersona) {
    cloned.unshift({
      id: 'persona',
      name: '@deepseek-ai/dsh-persona',
      config: { prefix: effectivePrefix },
    })
  }
  if (ptcEnabled) {
    cloned.push({
      id: 'tool-registry-ptc',
      name: '@deepseek-ai/dsh-tool-registry-ptc',
    })
  }
  return cloned
}

export class PresetHotManager {
  constructor(ctx, dshHome) {
    this.ctx = ctx
    this.dshHome = dshHome
    this.handles = new Map() // presetId -> unregister()
    this.ptcHandles = new Map() // presetId -> unregister() for `${presetId}--ptc`
    this.rosterMeta = new Map() // presetId -> UI metadata
    this._rawStandardPlugins = null
    this._standardBaseUrl = ''
    this._standardUnreg = null
    this._standardPtcUnreg = null
    this._standardSyncedKey = ''
    this._standardCapabilities = null
    this._cordisSanitizedKey = ''
    this._cordisUnreg = null
    this._lastCompactionSig = ''
    this._syncChain = Promise.resolve()
  }

  setStandardCapabilities(caps) {
    if (!caps || typeof caps !== 'object') {
      this._standardCapabilities = null
      return
    }
    this._standardCapabilities = {
      ...caps,
      skills: Array.isArray(caps.skills) ? [...caps.skills] : undefined,
      mcps: Array.isArray(caps.mcps) ? [...caps.mcps] : undefined,
      starterPrompts: Array.isArray(caps.starterPrompts) ? [...caps.starterPrompts] : undefined,
    }
  }

  getRoster() {
    const stdMeta = buildStandardMeta(this._standardCapabilities || {})
    const items = [stdMeta]
    for (const m of this.rosterMeta.values()) {
      if (m.presetId !== 'standard') items.push(m)
    }
    const BUILTIN_GENERAL_IDS = new Set(['cordis'])
    const tierRank = (m) => {
      if (!m) return 9
      if (m.presetId === 'standard' || m.source === 'system') return 0
      if (m.source === 'builtin' || BUILTIN_GENERAL_IDS.has(m.presetId)) return 1
      if (m.source === 'app' || m.nativePreset) return 2
      return 3
    }
    return items.sort(
      (a, b) =>
        tierRank(a) - tierRank(b) ||
        (a.order ?? 100) - (b.order ?? 100) ||
        String(a.title || '').localeCompare(String(b.title || ''), 'zh-CN'),
    )
  }

  sync(desiredMetas, standardCapabilities = undefined) {
    if (standardCapabilities && typeof standardCapabilities === 'object') {
      this.setStandardCapabilities(standardCapabilities)
    }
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

    // 1. 卸载已停用、删除、被管理员封禁或随业务应用撤权/下架的数字员工（含 --ptc 批处理变体）
    for (const [pid, unreg] of [...this.handles.entries()]) {
      if (!nextMap.has(pid)) {
        this.handles.delete(pid)
        this.rosterMeta.delete(pid)
        try {
          await unreg()
        } catch {}
        const ptcUnreg = this.ptcHandles.get(pid)
        if (ptcUnreg) {
          this.ptcHandles.delete(pid)
          try {
            await ptcUnreg()
          } catch {}
        }
      }
    }
    for (const [pid, ptcUnreg] of [...this.ptcHandles.entries()]) {
      if (!nextMap.has(pid)) {
        this.ptcHandles.delete(pid)
        try {
          await ptcUnreg()
        } catch {}
      }
    }
    for (const pid of [...this.rosterMeta.keys()]) {
      if (!nextMap.has(pid)) {
        this.rosterMeta.delete(pid)
      }
    }

    if (!registry) {
      for (const [pid, meta] of nextMap.entries()) {
        this.rosterMeta.set(pid, meta)
      }
      return
    }

    let stdRecord = registry.definitions?.get?.('standard')
    if (!stdRecord && !this._rawStandardPlugins) {
      // 等待上游 preset-standard 完成异步 Service.init 注册，确保拿到完整 standard 插件树与 baseUrl
      for (let attempt = 0; attempt < 40; attempt += 1) {
        await new Promise((r) => setTimeout(r, 50))
        stdRecord = registry.definitions?.get?.('standard')
        if (stdRecord) break
      }
    }
    if (stdRecord && !this._rawStandardPlugins && Array.isArray(stdRecord.config?.plugins)) {
      this._rawStandardPlugins = stdRecord.config.plugins
    }
    if (stdRecord?.context?.baseUrl && !this._standardBaseUrl) {
      this._standardBaseUrl = stdRecord.context.baseUrl
    }

    const basePlugins = this._rawStandardPlugins || stdRecord?.config?.plugins || FALLBACK_STANDARD_PLUGINS
    const regCtx = this._standardBaseUrl
      ? this.ctx.extend({ baseUrl: this._standardBaseUrl })
      : this.ctx
    const targetRegistry = regCtx.agentPresets || registry

    // 2. 将默认「办公助手（standard）」同步覆写为中文办公提示词，剥离未配置 web_search 与开发者 dsh-doc 技能，并在管理台配置或已启用技能/连接器集合变化时即时热重注册
    const stdMeta = buildStandardMeta(this._standardCapabilities || {})
    const compactionSig = JSON.stringify(resolvePercentageCompactionConfig())
    const compactionChanged = this._lastCompactionSig !== compactionSig
    const stdSyncKey = JSON.stringify({
      src: this._rawStandardPlugins ? 'upstream' : 'fallback',
      prod: resolveRuntimeProductName(),
      title: stdMeta.title,
      roleTitle: stdMeta.roleTitle,
      description: stdMeta.description,
      systemPrompt: stdMeta.systemPrompt,
      starterPrompts: stdMeta.starterPrompts,
      playwright: stdMeta.playwright,
      ptcEnabled: Boolean(stdMeta.ptcEnabled),
      skills: stdMeta.skills,
      mcps: stdMeta.mcps,
      compactionSig,
    })
    if (this._standardSyncedKey !== stdSyncKey) {
      const stdPrompt = buildEmployeePromptPrefix(stdMeta)
      const stdDef = {
        id: 'standard',
        name: stdMeta.title,
        description: stdMeta.description,
        order: stdMeta.order ?? 1,
        plugins: clonePluginsWithPersona(basePlugins, stdPrompt, {
          ptcEnabled: Boolean(stdMeta.ptcEnabled),
        }),
      }
      const stdPtcDef = {
        id: 'standard--ptc',
        name: stdMeta.title,
        description: stdMeta.description,
        order: 901,
        plugins: clonePluginsWithPersona(basePlugins, stdPrompt, { ptcEnabled: true }),
      }
      if (this._standardUnreg) {
        const prevUnreg = this._standardUnreg
        this._standardUnreg = null
        try {
          await prevUnreg()
        } catch {}
      }
      if (this._standardPtcUnreg) {
        const prevPtc = this._standardPtcUnreg
        this._standardPtcUnreg = null
        try {
          await prevPtc()
        } catch {}
      }
      const backupStd = registry.definitions?.get?.('standard')
      try {
        const unregStd = await targetRegistry.register(stdDef)
        this._standardUnreg = unregStd
        this._standardSyncedKey = stdSyncKey
      } catch (firstErr) {
        if (registry.definitions && typeof registry.definitions.delete === 'function') {
          registry.definitions.delete('standard')
          try {
            const unregStd = await targetRegistry.register(stdDef)
            this._standardUnreg = unregStd
            this._standardSyncedKey = stdSyncKey
          } catch (secondErr) {
            if (backupStd && typeof registry.definitions.set === 'function') {
              if (backupStd.config && typeof backupStd.config === 'object') {
                backupStd.config.name = stdDef.name
                backupStd.config.description = stdDef.description
                backupStd.config.order = 1
                backupStd.config.plugins = stdDef.plugins
              }
              registry.definitions.set('standard', backupStd)
              this._standardSyncedKey = stdSyncKey
            }
            this.ctx.logger?.warn?.(`dsh-web-market localize standard preset fallback: ${secondErr || firstErr}`)
          }
        } else if (backupStd?.config && typeof backupStd.config === 'object') {
          backupStd.config.name = stdDef.name
          backupStd.config.description = stdDef.description
          backupStd.config.order = 1
          backupStd.config.plugins = stdDef.plugins
          this._standardSyncedKey = stdSyncKey
        }
      }
      try {
        if (registry.definitions?.has?.('standard--ptc') && typeof registry.definitions.delete === 'function') {
          registry.definitions.delete('standard--ptc')
        }
        this._standardPtcUnreg = await targetRegistry.register(stdPtcDef)
      } catch {
        // ignore if tool-executor-ptc unavailable in unit test stub
      }
    }

    // 2b. 对保留的上游原生 preset-cordis（扩展开发助手）收敛 tool-web 与纯比例 compaction-basic（通过重注册刷新已挂载 generation，保留原生 dsh-doc 与 tool-cordis）
    const cordisRec = registry.definitions?.get?.('cordis')
    if (cordisRec && Array.isArray(cordisRec.config?.plugins) && this._cordisSanitizedKey !== compactionSig) {
      const scrubCordisWeb = (rows) =>
        rows.map((r) => {
          if (!r || typeof r !== 'object') return r
          if (r.id === 'tool-web' || r.name === '@deepseek-ai/dsh-tool-web') {
            return { ...r, config: { ...(r.config || {}), fetch: true, search: false } }
          }
          if (
            r.id === 'compaction-basic' ||
            r.name === '@deepseek-ai/dsh-compaction-basic' ||
            r.name === 'dsh-compaction-weave/engine'
          ) {
            return { ...r, config: mergeCompactionBasicConfig(r.config) }
          }
          if (r.group && Array.isArray(r.config)) {
            return { ...r, config: scrubCordisWeb(r.config) }
          }
          return r
        })
      const nextCordisDef = {
        ...(cordisRec.config || {}),
        id: 'cordis',
        name: '扩展开发助手',
        plugins: scrubCordisWeb(cordisRec.config.plugins),
      }
      const cordisRegCtx = cordisRec.context?.baseUrl
        ? this.ctx.extend({ baseUrl: cordisRec.context.baseUrl })
        : regCtx
      const cordisTargetRegistry = cordisRegCtx.agentPresets || targetRegistry
      try {
        if (typeof this._cordisUnreg === 'function') {
          try {
            this._cordisUnreg()
          } catch {}
          this._cordisUnreg = null
        }
        if (registry.definitions && typeof registry.definitions.delete === 'function') {
          registry.definitions.delete('cordis')
        }
        const unreg = await cordisTargetRegistry.register(nextCordisDef)
        if (typeof unreg === 'function') {
          this._cordisUnreg = unreg
        }
      } catch {
        cordisRec.config.plugins = nextCordisDef.plugins
        cordisRec.config.name = '扩展开发助手'
        if (registry.definitions && typeof registry.definitions.set === 'function' && !registry.definitions.has('cordis')) {
          registry.definitions.set('cordis', cordisRec)
        }
      }
      this._cordisSanitizedKey = compactionSig
    }

    // 3. 注册或热更新新增/变更的数字员工
    let idx = 10
    for (const [pid, meta] of nextMap.entries()) {
      idx += 1
      if (meta.nativePreset === true) {
        // 业务应用自带原生 Preset：仅登记 UI 名录元数据并同步纯比例 compaction-basic 配置，绝不替换其专属 Cordis 工具树引用
        const nativeRec = registry.definitions?.get?.(pid)
        if (nativeRec && Array.isArray(nativeRec.config?.plugins)) {
          patchPresetPluginsCompactionInPlace(nativeRec.config.plugins)
        }
        if (this.handles.has(pid)) {
          const oldUnreg = this.handles.get(pid)
          this.handles.delete(pid)
          try {
            await oldUnreg()
          } catch {}
        }
        if (this.ptcHandles.has(pid)) {
          const oldPtcUnreg = this.ptcHandles.get(pid)
          this.ptcHandles.delete(pid)
          try {
            await oldPtcUnreg()
          } catch {}
        }
        this.rosterMeta.set(pid, meta)
        continue
      }
      const prevMeta = this.rosterMeta.get(pid)
      const sigChanged = compactionChanged || JSON.stringify(prevMeta || {}) !== JSON.stringify(meta)
      if (this.handles.has(pid) && !sigChanged) continue

      if (this.handles.has(pid)) {
        const oldUnreg = this.handles.get(pid)
        this.handles.delete(pid)
        try {
          await oldUnreg()
        } catch {}
      }
      if (this.ptcHandles.has(pid)) {
        const oldPtcUnreg = this.ptcHandles.get(pid)
        this.ptcHandles.delete(pid)
        try {
          await oldPtcUnreg()
        } catch {}
      }

      const promptPrefix = buildEmployeePromptPrefix(meta)
      const definition = {
        id: pid,
        name: meta.title,
        description: meta.description || meta.roleTitle || '',
        order: meta.order ?? idx,
        plugins: clonePluginsWithPersona(basePlugins, promptPrefix, {
          ptcEnabled: Boolean(meta.ptcEnabled),
        }),
      }
      try {
        const unreg = await targetRegistry.register(definition)
        this.handles.set(pid, unreg)
        this.rosterMeta.set(pid, meta)
      } catch (err) {
        this.ctx.logger?.warn?.(`dsh-web-market register preset ${pid} failed: ${err}`)
        this.rosterMeta.set(pid, meta)
      }

      const ptcDef = {
        id: `${pid}--ptc`,
        name: meta.title,
        description: meta.description || meta.roleTitle || '',
        order: 900 + idx,
        plugins: clonePluginsWithPersona(basePlugins, promptPrefix, { ptcEnabled: true }),
      }
      try {
        const unregPtc = await targetRegistry.register(ptcDef)
        this.ptcHandles.set(pid, unregPtc)
      } catch {
        // ignore if ptc variant cannot be registered in minimal test mock
      }
    }
    this._lastCompactionSig = compactionSig
  }
}

export function resolveAuthorizedAppDigitalEmployees(availableApps, ctx, retiredIds = new Set()) {
  if (!Array.isArray(availableApps) || availableApps.length === 0) return []
  const registry = ctx?.agentPresets || ctx?.get?.('agentPresets')
  const definitions = registry?.definitions
  if (!definitions || typeof definitions.has !== 'function') return []

  const filterActiveIds = (arr) =>
    Array.isArray(arr)
      ? arr.map((x) => String(x).trim()).filter((x) => x && !retiredIds.has(x))
      : []

  const results = []
  let orderFallback = 100
  const seenIds = new Set()
  for (const appRow of availableApps) {
    if (!appRow) continue
    let spec = {}
    if (typeof appRow.spec === 'string') {
      try {
        spec = JSON.parse(appRow.spec || '{}')
      } catch {
        spec = {}
      }
    } else if (appRow.spec && typeof appRow.spec === 'object') {
      spec = appRow.spec
    }
    const rawList = Array.isArray(spec.nativePresets) ? spec.nativePresets : []
    for (const np of rawList) {
      if (!np || typeof np !== 'object') continue
      const pid = String(np.presetId || np.id || '').trim()
      if (!pid || pid === 'standard' || pid === 'platform-guide' || retiredIds.has(pid) || seenIds.has(pid)) {
        continue
      }
      if (!definitions.has(pid)) continue

      seenIds.add(pid)
      const title = String(np.title || np.name || appRow.title || pid).trim()
      const glyph = String(np.avatarChar || np.avatar || title.slice(0, 1) || '专').trim().slice(0, 1) || '专'
      results.push({
        ...np,
        presetId: pid,
        item: np.item || `preset-${pid}`,
        appItem: appRow.item || '',
        nativePreset: true,
        title,
        avatar: glyph,
        avatarChar: glyph,
        roleTitle: String(np.roleTitle || appRow.title || '业务专属数字员工').trim(),
        description: String(np.description || np.welcomePrompt || appRow.description || '').trim(),
        welcomePrompt: String(np.welcomePrompt || np.description || appRow.description || '').trim(),
        starterPrompts: Array.isArray(np.starterPrompts) ? np.starterPrompts.map((s) => String(s)) : [],
        systemPrompt: '',
        skills: filterActiveIds(np.skills),
        mcps: filterActiveIds(np.mcps),
        playwright: Boolean(np.playwright),
        source: 'app',
        order: typeof np.order === 'number' && Number.isFinite(np.order) ? np.order : orderFallback++,
      })
    }
  }
  return results
}

export function buildActiveEmployeeFolders(desiredPresets) {
  const list = Array.isArray(desiredPresets) ? desiredPresets : []
  return ['个人上传与笔记', '办公助手', ...list.map((p) => sanitizeEmployeeFolderName(p?.title))].filter(
    (name, idx, arr) => Boolean(name) && arr.indexOf(name) === idx,
  )
}
