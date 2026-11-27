// dsh-web-browser-sidebar 宿主侧：为右侧「自动化执行实况」只读面板提供受控无头 Playwright 实时步骤与关键帧接口。
import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'

export const name = 'dsh-web-browser-sidebar'
export const inject = {
  connection: { required: false },
}

const STATE_DIR = '/tmp/dsh-browser'
const FRAMES_DIR = path.join(STATE_DIR, 'frames')
const STEPS_FILE = path.join(STATE_DIR, 'steps.json')
const ACTIVE_SESSION_FILE = path.join(STATE_DIR, 'active-session.json')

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
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

export function apply(ctx) {
  if (!ctx.connection) return

  ctx.effect(
    () =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-browser/live',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const sid = (u.searchParams.get('session_id') || '').trim()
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
          const chromiumRunning = await portOpen(9223)
          return jsonResp({ chromiumRunning, steps })
        },
      }),
    'dsh-web-browser-sidebar: GET /api/dsh-web-browser/live',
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
