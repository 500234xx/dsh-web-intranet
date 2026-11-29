// 实例宿主级平台身份令牌单点读取模块（host-token.mjs）：
// 统一从瞬态 0600 文件（/tmp/.dsh-host-hub.tok，读后即焚）或宿主启动环境读取 JUPYTERHUB_API_TOKEN，
// 并缓存于进程内不可枚举 Symbol（globalThis[Symbol.for('dsh.hostHubToken')]），防止向智能体子进程暴露实例令牌。
import fs from 'node:fs'

const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken')

export function readHostHubToken() {
  if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
    return globalThis[HOST_TOK_SYM]
  }
  let tok = ''
  const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok'
  try {
    if (fs.existsSync(tokFile)) {
      tok = fs.readFileSync(tokFile, 'utf8').trim()
      try {
        fs.unlinkSync(tokFile)
      } catch {}
    }
  } catch {}
  if (!tok && process.env.JUPYTERHUB_API_TOKEN) {
    tok = String(process.env.JUPYTERHUB_API_TOKEN).trim()
    delete process.env.JUPYTERHUB_API_TOKEN
  }
  if (tok) {
    Object.defineProperty(globalThis, HOST_TOK_SYM, {
      value: tok,
      writable: false,
      enumerable: false,
      configurable: false,
    })
  }
  return tok
}
