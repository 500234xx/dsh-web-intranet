// PTC（Programmatic Tool Calling / run_code）TypeScript 语法纪律与异常自愈提示模块：
// 1. 仅在启用 PTC 的预设（*--ptc）中追加简洁 TypeScript 对象传参纪律，避免非 DeepSeek 内网模型
//    在 run_code 沙箱中漏写对象花括号（tools.read(filePath: "...")）或误用 Python 切片（arr[0:5]）；
// 2. 通过标准 Cordis `ptcRuntime` 服务接缝（零修改 node_modules）对常见 TypeScript/Python 语法手滑
//    异常追加一行精准中文修正提示，使模型下一轮一步自愈、绝不陷入重复报错死循环。

const GUARD_PATCHED_SYM = Symbol.for('dsh.ptcSyntaxGuardInstalled')
const CORDIS_ORIGINAL_SYM = Symbol.for('cordis.original')

export const name = 'dsh-web-ptc-guard'
export const inject = {
  ptcRuntime: { required: false },
}

export const PTC_PROMPT_SYNTAX_DISCIPLINE =
  '【代码编排（run_code）语法纪律】：1）启用代码编排时，run_code 是唯一可直接发起的工具调用，严禁直接调用 skill/read/write/bash/mcp_* 等底层工具，须在 run_code 代码块内统一通过 await tools.<工具名>({ ... }) 调度；2）run_code 运行在标准 TypeScript/JavaScript 异步函数环境中（非 Python），调用任何工具必须传入单个对象花括号（如 await tools.read({ filePath: "..." })，严禁漏掉花括号写成 tools.read(filePath: "...")），数组与字符串截取统一使用 .slice(a, b)（严禁 Python 切片 arr[a:b]、推导式或 True/False/None）；3）严禁在单次 run_code 参数中硬塞超过 6KB 的大段 HTML、长文本或完整报告源码（易触发 JSON 字符串截断导致 MALFORMED_RESPONSE），生成长文档或 HTML 可视化报告时应先落盘紧凑 JSON 数据再调用脚本渲染，或分片追加写入。'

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
  return msg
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
    // 始终绑定解包后的真实 provider 实例作为 receiver，确保含 ES #private 私有字段的运行时类正常访问
    const res = await origRun.call(provider, spec)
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
}
