// PTC（Programmatic Tool Calling / run_code）TypeScript 语法纪律、直接工具兼容桥与异常自愈模块：
// 1. 仅在启用 PTC 的预设（*--ptc）中追加简洁 TypeScript 对象传参纪律，避免非 DeepSeek 内网模型
//    在 run_code 沙箱中漏写对象花括号（tools.read(file_path: "...")）或误用 Python 切片（arr[0:5]）；
// 2. 通过标准 Cordis `tools` 服务接缝拦截 PtcExecutor 挂载（零修改 node_modules）：
//    - 允许模型偶然直调已注册的合法工具（如 present / skill / read / bash），自动免除
//      `only run_code is callable directly` 报错并透传至既有工具管线；
//    - 自动解包非 DeepSeek 模型偶发的双重 JSON 字符串化数组/对象参数（如 present({ files: "[{...}]" })）；
// 3. 通过标准 Cordis `ptcRuntime` 服务接缝对常见 TypeScript/Python 语法手滑及 `r.stdout.slice`
//    返回值结构误判追加精准中文修正提示，并注入可配置的运行超时预算（默认 300s）。
import { resolvePtcTimeoutMs } from './compaction-policy.mjs'

const GUARD_PATCHED_SYM = Symbol.for('dsh.ptcSyntaxGuardInstalled')
const TOOLS_PATCHED_SYM = Symbol.for('dsh.ptcToolsBridgeInstalled')
const CORDIS_ORIGINAL_SYM = Symbol.for('cordis.original')

export const name = 'dsh-web-ptc-guard'
export const inject = {
  ptcRuntime: { required: false },
  tools: { required: false },
}

export const PTC_PROMPT_SYNTAX_DISCIPLINE =
  '【代码编排（run_code）语法纪律】：1）启用代码编排时，优先使用 run_code 在一次调用中并行编排多个工具（await Promise.all(...)），在 run_code 代码块内统一通过 await tools.<工具名>({ ... }) 调度；2）run_code 运行在标准 TypeScript/JavaScript 异步函数环境中（非 Python），调用任何工具必须传入单个对象花括号（如 await tools.read({ file_path: "..." })，严禁漏掉花括号写成 tools.read(file_path: "...")），数组与字符串截取统一使用 .slice(a, b)（严禁 Python 切片 arr[a:b]、推导式或 True/False/None）；3）tools.bash/tools.read 等工具返回结果可能为字符串或含 text/output 字段的对象（切勿盲目假定 r.stdout 为字符串，应先用 const txt = typeof r === "string" ? r : (r?.text ?? r?.stdout ?? JSON.stringify(r))）；4）严禁在单次 run_code 参数中硬塞超过 6KB 的大段 HTML、长文本或完整报告源码（易触发 JSON 字符串截断导致 MALFORMED_RESPONSE），生成长文档或 HTML 可视化报告时应先落盘紧凑 JSON 数据再调用脚本渲染，或分片追加写入；5）run_code 的最终返回值（return）必须为严格无损 JSON 可序列化数据（严禁含 undefined、NaN、Infinity、函数、Map/Set 或循环引用，缺省字段统一用 null 或省略）。'

export function appendPtcPromptGuardrail(promptPrefix) {
  const base = String(promptPrefix || '').trim()
  if (base.includes('【代码编排（run_code）语法')) {
    return base
  }
  return base ? `${base}\n\n${PTC_PROMPT_SYNTAX_DISCIPLINE}` : PTC_PROMPT_SYNTAX_DISCIPLINE
}

export function enrichPtcSyntaxErrorMessage(rawMessage) {
  const msg = String(rawMessage ?? '')
  if (!msg || msg.includes('[语法修正提示]')) {
    return msg
  }
  if (/only\s+['"]?run_code['"]?\s+is\s+callable\s+directly/i.test(msg)) {
    return `${msg}\n[语法修正提示] 当前会话处于代码编排（PTC）模式，仅允许直接调用 run_code 工具；请把 skill/read/write/bash/mcp_* 等调用统一放进 run_code 中以 await tools.<工具名>({ ... }) 方式执行。`
  }
  if (/Unterminated\s+string\s+in\s+JSON|MALFORMED_RESPONSE|Unexpected\s+end\s+of\s+JSON/i.test(msg)) {
    return `${msg}\n[语法修正提示] 单次工具参数载荷过长导致 JSON 截断（请勿在 run_code 参数中直接内联超过 6KB 的 HTML 或长报告源码）：请改为先写入精简 JSON 数据，再调用 Python 模板脚本渲染目标文件或分片追加写入。`
  }
  if (/Expected\s*['"],['"]\s*,\s*got\s*['"]:['"]/i.test(msg)) {
    return `${msg}\n[语法修正提示] run_code 运行在 TypeScript/JavaScript 环境（非 Python）：调用工具必须传入单个对象花括号（请改为 await tools.xxx({ key: value })，严禁漏掉 {} 写成 tools.xxx(key: value) 或 [key: value]）。`
  }
  if (/Expected\s*['"]\]['"]\s*,\s*got\s*['"]:['"]/i.test(msg)) {
    return `${msg}\n[语法修正提示] TypeScript/JavaScript 不支持 Python 切片 arr[a:b] 或 text[:n]，请改用 .slice(a, b)。`
  }
  if (
    /Expected\s*['"],['"]\s*,\s*got\s*['"]for['"]/i.test(msg) ||
    /\b(?:True|False|None)\s+is\s+not\s+defined\b/.test(msg) ||
    /The left-hand side of a 'for\.\.\.of' statement cannot use a type annotation/i.test(msg)
  ) {
    return `${msg}\n[语法修正提示] run_code 运行在可擦除 TypeScript/JavaScript 环境：请用 .map()/.filter() 替代 Python 推导式，用 true/false/null 替代 True/False/None，for...of 循环变量勿加类型注解。`
  }
  if (/\.stdout\b[\s\S]{0,40}is\s+not\s+a\s+function|Cannot\s+read\s+properties\s+of\s+undefined\s+\(reading\s+['"]slice['"]\)/i.test(msg)) {
    return `${msg}\n[语法修正提示] run_code 中 tools.bash/tools.read 的返回对象不一定含字符串字段 .stdout（通常为 { text } 或纯字符串）：请改用 const txt = typeof r === "string" ? r : (r?.text ?? r?.output ?? r?.stdout ?? JSON.stringify(r)) 后再做字符串处理。`
  }
  if (/missing\s+required\s+property\s+["']file_path["']/i.test(msg)) {
    return `${msg}\n[语法修正提示] tools.read / tools.write / tools.edit 的路径参数名为 snake_case 的 file_path（不是 filePath），例如 await tools.read({ file_path: "资料库引用/文件名.xlsx" })。`
  }
  if (/program\s+completion\s+must\s+be\s+lossless\s+JSON|invalid[-_ ]output/i.test(msg)) {
    return `${msg}\n[语法修正提示] run_code 最终 return 返回值必须为严格无损 JSON（不能含 undefined、NaN、Infinity、函数、Map/Set 或循环引用）：请改为 return JSON.parse(JSON.stringify(result)) 或直接返回纯字符串/纯对象（缺省字段用 null 或省略）。`
  }
  if (/timed\s+out\s+during\s+execution|execution\s+timed\s+out/i.test(msg)) {
    return `${msg}\n[语法修正提示] 单次代码编排脚本执行超时：请勿原样重复提交同一段耗时脚本，应先检查已有中间产物或把大批量循环/重模型调用拆分为分批短步骤（必要时在脚本中设置明确超时与进度输出）后再继续。`
  }
  return msg
}

export function coerceDoubleEncodedToolArgs(args, parameterSchema) {
  if (!args || typeof args !== 'object' || Array.isArray(args)) {
    return args
  }
  const props = parameterSchema && typeof parameterSchema === 'object' ? parameterSchema.properties : null
  let changed = false
  const next = { ...args }
  for (const [key, val] of Object.entries(args)) {
    if (typeof val !== 'string') continue
    const trimmed = val.trim()
    if (!trimmed) continue
    const propSchema = props && typeof props === 'object' ? props[key] : null
    const expectedType = propSchema && typeof propSchema === 'object' ? propSchema.type : null
    const expectsStructured =
      expectedType === 'array' ||
      expectedType === 'object' ||
      (Array.isArray(expectedType) && (expectedType.includes('array') || expectedType.includes('object')))
    const looksStructured =
      (trimmed.startsWith('[') && trimmed.endsWith(']')) ||
      (trimmed.startsWith('{') && trimmed.endsWith('}'))
    if (!expectsStructured || !looksStructured) continue
    try {
      const parsed = JSON.parse(trimmed)
      const okType =
        (expectedType === 'array' && Array.isArray(parsed)) ||
        (expectedType === 'object' && parsed && typeof parsed === 'object' && !Array.isArray(parsed)) ||
        (Array.isArray(expectedType) && typeof parsed === 'object' && parsed !== null)
      if (okType) {
        next[key] = parsed
        changed = true
      }
    } catch {
      // 非合法 JSON 字符串则保持原样，让后续 Schema 校验 Fail-Loud
    }
  }
  return changed ? next : args
}

function getToolParameterSchema(toolsService, toolName, scope) {
  if (!toolsService || typeof toolsService !== 'object') return null
  try {
    const def =
      typeof toolsService.registered === 'function'
        ? toolsService.registered(toolName, scope)
        : typeof toolsService.get === 'function'
          ? toolsService.get(toolName, scope)
          : null
    return def && typeof def === 'object' ? def.parameters || def.inputSchema || null : null
  } catch {
    return null
  }
}

/**
 * 适配 @deepseek-ai/dsh-tools@0.3.0-rc.4（ToolsService + PtcToolRegistry / tools.setRoot）：
 * 1. 对非 run_code 工具调用自动解包非 DeepSeek 内网模型偶发的双重 JSON 字符串化数组/对象参数；
 * 2. 当模型在 PTC 模式下偶发直接调用已注册工具（如 present / skill / read / bash）时，
 *    通过单次调用级代理根安全透传至已注册定义，免除 `UNKNOWN_TOOL` 报错且零并发竞态。
 */
export function patchToolsServiceExecute(tools) {
  if (
    !tools ||
    typeof tools !== 'object' ||
    typeof tools.execute !== 'function' ||
    typeof tools.selectRoot !== 'function' ||
    typeof tools.registered !== 'function'
  ) {
    return () => {}
  }
  if (tools[TOOLS_PATCHED_SYM]) {
    return () => {}
  }

  const origExecute = tools.execute
  const hasOwnExecute = Object.prototype.hasOwnProperty.call(tools, 'execute')

  const wrappedExecute = function patchedToolsServiceExecute(input) {
    if (!input || !Array.isArray(input.calls) || input.calls.length === 0) {
      return origExecute.call(this, input)
    }

    let anyNormalized = false
    const normalizedCalls = input.calls.map((call) => {
      if (!call || typeof call !== 'object' || !call.name || call.name === 'run_code') {
        return call
      }
      const isStrArgs = typeof call.arguments === 'string'
      let parsedObj = null
      if (isStrArgs) {
        try {
          const tmp = JSON.parse(call.arguments)
          if (tmp && typeof tmp === 'object' && !Array.isArray(tmp)) {
            parsedObj = tmp
          }
        } catch {
          // 非法 JSON 字符串保持原样交由下游 Fail-Loud
        }
      } else if (call.arguments && typeof call.arguments === 'object' && !Array.isArray(call.arguments)) {
        parsedObj = call.arguments
      }
      if (!parsedObj) {
        return call
      }
      const schema = getToolParameterSchema(this, call.name, input.agent)
      const coerced = coerceDoubleEncodedToolArgs(parsedObj, schema)
      if (coerced !== parsedObj) {
        anyNormalized = true
        return { ...call, arguments: isStrArgs ? JSON.stringify(coerced) : coerced }
      }
      return call
    })

    const nextInput = anyNormalized ? { ...input, calls: normalizedCalls } : input

    let baseRoot = null
    try {
      baseRoot = this.selectRoot(nextInput.agent)
    } catch {
      return origExecute.call(this, nextInput)
    }

    // 仅当当前根为 PTC 根（暴露 run_code）且存在「未在根暴露但已在作用域注册」的直调工具时启用单次透明桥接
    let isPtcRoot = false
    try {
      isPtcRoot = Boolean(baseRoot && typeof baseRoot.get === 'function' && baseRoot.get('run_code', nextInput.agent) !== undefined)
    } catch {
      isPtcRoot = false
    }
    if (!isPtcRoot) {
      return origExecute.call(this, nextInput)
    }

    const bridgedDefs = new Map()
    const bridgedSet = new Set()
    for (const call of normalizedCalls) {
      if (!call || typeof call !== 'object' || !call.name || call.name === 'run_code') continue
      let rootHit = undefined
      try {
        rootHit = baseRoot.get(call.name, nextInput.agent)
      } catch {
        rootHit = undefined
      }
      if (rootHit !== undefined) continue
      let regDef = undefined
      try {
        regDef = this.registered(call.name, nextInput.agent)
      } catch {
        regDef = undefined
      }
      if (regDef !== undefined) {
        bridgedDefs.set(call.name, regDef)
        bridgedSet.add(regDef)
      }
    }

    if (bridgedDefs.size === 0) {
      return origExecute.call(this, nextInput)
    }

    const bridgedRoot = {
      get: (toolName, scope) => {
        const direct = baseRoot.get(toolName, scope)
        return direct !== undefined ? direct : bridgedDefs.get(toolName)
      },
      getAll: (scope) => baseRoot.getAll(scope),
    }

    let finalInput = nextInput
    if (nextInput.toolStep && typeof nextInput.toolStep.declares === 'function') {
      const origStep = nextInput.toolStep
      const wrappedStep = Object.create(origStep)
      wrappedStep.declares = (entry) => bridgedSet.has(entry) || origStep.declares(entry)
      finalInput = { ...nextInput, toolStep: wrappedStep }
    }

    // ToolsService.execute 首行同步调用 this.selectRoot(input.agent)，在同步入口刻临时替换并立即恢复，零并发竞态
    const origSelectRoot = this.selectRoot
    const hasOwnSelectRoot = Object.prototype.hasOwnProperty.call(this, 'selectRoot')
    let consumed = false
    this.selectRoot = (scope) => {
      if (!consumed) {
        consumed = true
        return bridgedRoot
      }
      return origSelectRoot.call(this, scope)
    }
    try {
      return origExecute.call(this, finalInput)
    } finally {
      if (hasOwnSelectRoot) this.selectRoot = origSelectRoot
      else delete this.selectRoot
    }
  }

  tools[TOOLS_PATCHED_SYM] = true
  tools.execute = wrappedExecute

  return () => {
    if (tools.execute === wrappedExecute) {
      if (hasOwnExecute) tools.execute = origExecute
      else delete tools.execute
    }
    delete tools[TOOLS_PATCHED_SYM]
  }
}

function unwrapToolsService(tools, cordisOriginalSym = null) {
  if (!tools || (typeof tools !== 'object' && typeof tools !== 'function')) return null
  let cur = tools
  const seen = new Set()
  for (let hop = 0; hop < 8; hop += 1) {
    if (!cur || seen.has(cur)) break
    if (typeof cur === 'function' && typeof cur.execute === 'function' && typeof cur.selectRoot === 'function') {
      return null
    }
    seen.add(cur)
    const syms = [
      ...(cordisOriginalSym ? [cordisOriginalSym] : []),
      CORDIS_ORIGINAL_SYM,
      ...Object.getOwnPropertySymbols(cur).filter((s) => String(s).includes('original')),
    ]
    let next = undefined
    for (const sym of syms) {
      const val = cur[sym]
      if (val !== undefined && val !== cur && !(typeof val === 'function' && typeof val.execute === 'function')) {
        next = val
        break
      }
    }
    if (next === undefined) break
    cur = next
  }
  if (
    !cur ||
    typeof cur !== 'object' ||
    typeof cur.execute !== 'function' ||
    typeof cur.selectRoot !== 'function' ||
    typeof cur.registered !== 'function'
  ) {
    return null
  }
  return cur
}

export function installPtcDirectToolBridge(ctx, cordisOriginalSym = null) {
  if (!ctx || typeof ctx.inject !== 'function') return
  ctx.inject(['tools'], (toolsCtx) => {
    const svc = toolsCtx.tools || (typeof toolsCtx.get === 'function' ? toolsCtx.get('tools') : null)
    const tools = unwrapToolsService(svc, cordisOriginalSym)
    if (!tools || tools[TOOLS_PATCHED_SYM]) return

    const restore = patchToolsServiceExecute(tools)
    if (typeof toolsCtx.effect === 'function') {
      toolsCtx.effect(() => restore, 'dsh-web: ptc direct-tool compatibility bridge')
    }
  })
}

export function unwrapPtcProvider(runtime, cordisOriginalSym = null) {
  if (!runtime || (typeof runtime !== 'object' && typeof runtime !== 'function')) {
    return null
  }
  let cur = runtime
  const seen = new Set()
  for (let hop = 0; hop < 8; hop += 1) {
    if (!cur || seen.has(cur)) break
    // 跳过 js-check 严格挂载冒烟中的可调用无状态 Proxy 桩（其任意属性均为 function）
    if (typeof cur === 'function' && typeof cur.language === 'function') {
      return null
    }
    seen.add(cur)
    const candidateSyms = [
      ...(cordisOriginalSym ? [cordisOriginalSym] : []),
      CORDIS_ORIGINAL_SYM,
      ...Object.getOwnPropertySymbols(cur).filter((s) => String(s).includes('original')),
    ]
    let next = undefined
    for (const sym of candidateSyms) {
      const val = cur[sym]
      if (val !== undefined && val !== cur && !(typeof val === 'function' && typeof val.language === 'function')) {
        next = val
        break
      }
    }
    if (next === undefined) break
    cur = next
  }
  if (!cur || typeof cur !== 'object' || typeof cur.language !== 'string' || typeof cur.run !== 'function') {
    return null
  }
  return cur
}

export function patchPtcProviderRun(provider) {
  if (!provider || typeof provider !== 'object' || typeof provider.language !== 'string' || typeof provider.run !== 'function') {
    return () => {}
  }
  if (provider.language !== 'typescript') {
    return () => {}
  }
  if (provider[GUARD_PATCHED_SYM]) {
    return () => {}
  }
  const hasOwnRun = Object.prototype.hasOwnProperty.call(provider, 'run')
  const origRun = provider.run
  const wrappedRun = async function patchedPtcRun(spec) {
    // 始终绑定解包后的真实 provider 实例作为 receiver，确保含 ES #private 私有字段的运行时类正常访问；
    // 当上游 run_code 省略 timeoutMs 或传入较低默认上限（如 120000ms）时，统一抬升至 /ops 与环境配置的 resolvePtcTimeoutMs()
    const configuredTimeoutMs = resolvePtcTimeoutMs()
    const needsConfiguredTimeout =
      spec &&
      typeof spec === 'object' &&
      (spec.timeoutMs === undefined ||
        (typeof spec.timeoutMs === 'number' &&
          (!Number.isFinite(spec.timeoutMs) || spec.timeoutMs <= 0 || spec.timeoutMs < configuredTimeoutMs)))
    const effectiveSpec = needsConfiguredTimeout ? { ...spec, timeoutMs: configuredTimeoutMs } : spec
    const res = await origRun.call(provider, effectiveSpec)
    if (res && typeof res === 'object' && res.error && typeof res.error.message === 'string') {
      const enriched = enrichPtcSyntaxErrorMessage(res.error.message)
      if (enriched !== res.error.message) {
        return {
          ...res,
          error: {
            ...res.error,
            message: enriched,
          },
        }
      }
    }
    return res
  }
  provider[GUARD_PATCHED_SYM] = true
  provider.run = wrappedRun
  return () => {
    if (provider.run === wrappedRun) {
      if (hasOwnRun) {
        provider.run = origRun
      } else {
        delete provider.run
      }
    }
    delete provider[GUARD_PATCHED_SYM]
  }
}

export function installPtcRuntimeSyntaxGuard(ctx, cordisOriginalSym = null) {
  if (!ctx || typeof ctx.inject !== 'function') {
    return
  }
  ctx.inject(['ptcRuntime'], (ptcCtx) => {
    const runtime = ptcCtx.ptcRuntime || (typeof ptcCtx.get === 'function' ? ptcCtx.get('ptcRuntime') : null)
    const provider = unwrapPtcProvider(runtime, cordisOriginalSym)
    if (!provider) return
    const restore = patchPtcProviderRun(provider)
    if (typeof ptcCtx.effect === 'function') {
      ptcCtx.effect(() => restore, 'dsh-web: ptc typescript syntax self-healing guard')
    }
  })
}

export function apply(ctx) {
  installPtcRuntimeSyntaxGuard(ctx)
  installPtcDirectToolBridge(ctx)
}
