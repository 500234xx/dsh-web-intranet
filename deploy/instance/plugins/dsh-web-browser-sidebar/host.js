// dsh-web-browser-sidebar 宿主侧：在本人认证工作台会话保护下暴露网页操作状态、只读关键帧及登录页暂停期本机实时交互接口。
// 网安红线：严禁在任何日志、控制台或状态文件中打印或记录 /interact/event 的输入载荷！
import fs from 'node:fs'
import http from 'node:http'
import net from 'node:net'
import path from 'node:path'

export const name = 'dsh-web-browser-sidebar'
export const inject = {
  connection: { required: false },
}

const STATE_DIR = process.env.DSH_BROWSER_STATE_DIR || '/tmp/dsh-browser'
const FRAMES_DIR = path.join(STATE_DIR, 'frames')
const STEPS_FILE = path.join(STATE_DIR, 'steps.json')
const ACTIVE_SESSION_FILE = path.join(STATE_DIR, 'active-session.json')
const GATE_PORT = Number(process.env.DSH_BROWSER_MCP_LISTEN_PORT || 8931)
const CDP_UPSTREAM_PORT = Number(process.env.DSH_BROWSER_CDP_UPSTREAM_PORT || 9223)

function portOpen(port) {
  return new Promise((resolve) => {
    const sock = net.connect(port, '127.0.0.1')
    sock.once('connect', () => {
      sock.destroy()
      resolve(true)
    })
    sock.once('error', () => {
      sock.destroy()
      resolve(false)
    })
  })
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store',
    },
  })
}

const { isCrossSiteWrite } = await import(
  fs.existsSync('/opt/dsh-web/host-csrf.mjs')
    ? '/opt/dsh-web/host-csrf.mjs'
    : new URL('../../host-csrf.mjs', import.meta.url).href
)

export { isCrossSiteWrite }

function fallbackStatusPayload(sid, chromiumRunning) {
  let steps = []
  try {
    if (fs.existsSync(STEPS_FILE)) {
      const raw = JSON.parse(fs.readFileSync(STEPS_FILE, 'utf8'))
      if (Array.isArray(raw)) steps = raw
    }
  } catch {}
  if (sid) {
    const matched = steps.filter((s) => s && s.session_id === sid)
    steps = matched.length > 0 ? matched : steps.filter((s) => s && !s.session_id)
  }
  return {
    status: chromiumRunning ? 'running' : 'idle',
    chromiumRunning,
    steps,
    login_pause: {
      active: false,
      url: '',
      title: '',
      since: '',
      viewport: { width: 1280, height: 800 },
    },
  }
}

function forwardGateJson(gatePath, { method = 'GET', bodyText = undefined, timeoutMs = 6000 } = {}) {
  return new Promise((resolve, reject) => {
    const bodyBuf = bodyText !== undefined ? Buffer.from(bodyText, 'utf8') : null
    const headers = bodyBuf
      ? { 'content-type': 'application/json', 'content-length': String(bodyBuf.length) }
      : {}
    const req = http.request(
      {
        hostname: '127.0.0.1',
        port: GATE_PORT,
        path: gatePath,
        method,
        headers,
      },
      (res) => {
        const chunks = []
        res.on('data', (c) => chunks.push(c))
        res.on('end', () => {
          resolve(
            new Response(Buffer.concat(chunks).toString('utf8'), {
              status: res.statusCode || 200,
              headers: {
                'content-type': 'application/json; charset=utf-8',
                'cache-control': 'no-store',
              },
            }),
          )
        })
        res.on('error', reject)
      },
    )
    req.setTimeout(timeoutMs, () => {
      req.destroy(new Error('gate timeout'))
    })
    req.on('error', reject)
    if (bodyBuf && bodyBuf.length > 0) req.write(bodyBuf)
    req.end()
  })
}

export function apply(ctx) {
  if (!ctx.connection) return

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/status',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const sid = (u.searchParams.get('session_id') || '').trim()
          const qs = sid ? `?session_id=${encodeURIComponent(sid)}` : ''
          try {
            return await forwardGateJson(`/api/dsh-web-browser/status${qs}`, {
              method: 'GET',
              timeoutMs: 4000,
            })
          } catch {
            const chromiumRunning = await portOpen(CDP_UPSTREAM_PORT)
            return jsonResp(fallbackStatusPayload(sid, chromiumRunning))
          }
        },
      }),
    'dsh-web-browser-sidebar: GET /api/dsh-web-browser/status',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/interact/frame',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async () => {
          try {
            return await forwardGateJson('/api/dsh-web-browser/interact/frame', {
              method: 'GET',
              timeoutMs: 5000,
            })
          } catch {
            return jsonResp({ error: '实时画面服务暂不可用' }, 503)
          }
        },
      }),
    'dsh-web-browser-sidebar: GET /api/dsh-web-browser/interact/frame',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/interact/event',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          if (isCrossSiteWrite(req)) {
            return jsonResp({ error: '禁止跨站调用交互接口' }, 403)
          }
          let bodyText = ''
          try {
            bodyText = await req.text()
          } catch {
            return jsonResp({ error: '请求体读取失败' }, 400)
          }
          if (bodyText.length > 8192) {
            return jsonResp({ error: '输入载荷超出限制' }, 413)
          }
          try {
            return await forwardGateJson('/api/dsh-web-browser/interact/event', {
              method: 'POST',
              bodyText,
              timeoutMs: 5000,
            })
          } catch {
            return jsonResp({ error: '浏览器交互通道暂不可用' }, 503)
          }
        },
      }),
    'dsh-web-browser-sidebar: POST /api/dsh-web-browser/interact/event',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/interact/takeover',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          if (isCrossSiteWrite(req)) {
            return jsonResp({ error: '禁止跨站调用手动接管接口' }, 403)
          }
          let bodyText = '{}'
          try {
            bodyText = (await req.text()) || '{}'
          } catch {}
          if (bodyText.length > 4096) {
            return jsonResp({ error: '请求载荷超出限制' }, 413)
          }
          try {
            return await forwardGateJson('/api/dsh-web-browser/interact/takeover', {
              method: 'POST',
              bodyText,
              timeoutMs: 12000,
            })
          } catch {
            return jsonResp({ error: '手动接管服务暂不可用' }, 503)
          }
        },
      }),
    'dsh-web-browser-sidebar: POST /api/dsh-web-browser/interact/takeover',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/interact/resume',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          if (isCrossSiteWrite(req)) {
            return jsonResp({ error: '禁止跨站调用恢复接口' }, 403)
          }
          let bodyText = '{}'
          try {
            bodyText = (await req.text()) || '{}'
          } catch {}
          if (bodyText.length > 2048) {
            return jsonResp({ error: '请求载荷超出限制' }, 413)
          }
          try {
            return await forwardGateJson('/api/dsh-web-browser/interact/resume', {
              method: 'POST',
              bodyText,
              timeoutMs: 8000,
            })
          } catch {
            return jsonResp({ error: '恢复任务请求失败，请稍后重试' }, 503)
          }
        },
      }),
    'dsh-web-browser-sidebar: POST /api/dsh-web-browser/interact/resume',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/frame',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const fname = path.basename(String(u.searchParams.get('file') || ''))
          if (!/^frame-\d+-\d+\.png$/.test(fname)) {
            return jsonResp({ error: 'invalid frame file' }, 400)
          }
          const full = path.join(FRAMES_DIR, fname)
          if (!fs.existsSync(full)) {
            return jsonResp({ error: 'frame not found' }, 404)
          }
          const buf = fs.readFileSync(full)
          return new Response(buf, {
            status: 200,
            headers: {
              'content-type': 'image/png',
              'cache-control': 'private, max-age=3600',
            },
          })
        },
      }),
    'dsh-web-browser-sidebar: GET /api/dsh-web-browser/frame',
  )

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/active-session',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          if (isCrossSiteWrite(req)) {
            return jsonResp({ error: '禁止跨站同步会话' }, 403)
          }
          let body = {}
          try {
            body = await req.json()
          } catch {}
          const sessionId = String(body.sessionId || '').trim().slice(0, 120)
          try {
            fs.mkdirSync(STATE_DIR, { recursive: true })
            fs.writeFileSync(
              ACTIVE_SESSION_FILE,
              JSON.stringify({ sessionId, updatedAt: new Date().toISOString() }),
              'utf8',
            )
          } catch {}
          return jsonResp({ ok: true })
        },
      }),
    'dsh-web-browser-sidebar: POST /api/dsh-web-browser/active-session',
  )
}
