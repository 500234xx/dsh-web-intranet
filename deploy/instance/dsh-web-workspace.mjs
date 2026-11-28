// dsh-web-workspace: 固定单一工作空间（/home/dsh/工作空间）文件接口与扁平会话视图初始化。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：
//   1. 宿主侧经 ctx.connection.fetch.register 暴露受限于 /home/dsh/工作空间 的目录浏览、预览、新建目录、上传与会话删除登记接口；
//   2. 客户端经 webserver/index-inject 在挂载前预设扁平会话列表（宿主侧清理样式统一归口 dsh-web-nav/src/hostCleanupCss.js）。
import fs from 'node:fs'
import path from 'node:path'

export const name = 'dsh-web-workspace'
export const inject = {
  connection: { required: false },
  webServer: { required: false },
}

const WS_ROOT = path.resolve(process.env.DSH_WORKSPACE_ROOT || '/home/dsh/工作空间')
const AUDIT_URL = `${(process.env.DSH_PLATFORM_URL || '').replace(/\/$/, '')}/api/audit`
const HOST_TOK_SYM = Symbol.for('dsh.hostHubToken')

function readHostHubToken() {
  if (typeof globalThis[HOST_TOK_SYM] === 'string' && globalThis[HOST_TOK_SYM]) {
    return globalThis[HOST_TOK_SYM]
  }
  let tok = ''
  const tokFile = process.env.DSH_HOST_HUB_TOKEN_FILE || '/tmp/.dsh-host-hub.tok'
  try {
    if (fs.existsSync(tokFile)) {
      tok = fs.readFileSync(tokFile, 'utf8').trim()
      try { fs.unlinkSync(tokFile) } catch {}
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

const AUDIT_TOKEN = readHostHubToken()

function recordWorkspaceAudit(action, target, detail = {}) {
  if (!AUDIT_TOKEN || !AUDIT_URL.startsWith('http')) return
  fetch(AUDIT_URL, {
    method: 'POST',
    headers: {
      Authorization: `token ${AUDIT_TOKEN}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ action, target, detail }),
    signal: AbortSignal.timeout(5000),
  }).catch(() => {})
}

const TEXT_EXTS = new Set([
  '.md', '.txt', '.json', '.yml', '.yaml', '.csv', '.tsv', '.xml',
  '.html', '.css', '.js', '.mjs', '.cjs', '.ts', '.jsx', '.tsx',
  '.py', '.sh', '.sql', '.log', '.ini', '.conf', '.env',
])

function resolveSafe(rel) {
  const cleaned = String(rel || '').replace(/^\/+/, '').replace(/\\/g, '/')
  const abs = path.resolve(WS_ROOT, cleaned)
  if (abs !== WS_ROOT && !abs.startsWith(WS_ROOT + path.sep)) return null
  return abs
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

const WORKSPACE_CLIENT_JS = `(function(){
  // 在 React 挂载前把原生会话列表视图固定为扁平单列表（groupBy: 'flat'），
  // 消除底层「工作空间」目录套娃；文档与项目沉淀统一归口左侧一级入口「资料库」。
  try {
    var raw = localStorage.getItem('dsh.workspace.view.v5');
    var st = raw ? JSON.parse(raw) : {};
    if (!st || typeof st !== 'object') st = {};
    if (st.groupBy !== 'flat') {
      st.groupBy = 'flat';
      if (!st.orderBy) st.orderBy = 'updated';
      if (!st.groupExpansion) st.groupExpansion = {};
      if (!st.sessionOrderByAccount) st.sessionOrderByAccount = {};
      if (!st.archivedFilter) st.archivedFilter = 'default';
      localStorage.setItem('dsh.workspace.view.v5', JSON.stringify(st));
    }
  } catch (e) {}
})();`

export function apply(ctx) {
  if (ctx.connection) {
    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/files',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const rel = u.searchParams.get('path') || ''
          const abs = resolveSafe(rel)
          if (!abs) return jsonResp({ error: 'invalid path' }, 400)
          try {
            if (!fs.existsSync(abs)) fs.mkdirSync(WS_ROOT, { recursive: true })
            const entries = fs.readdirSync(abs, { withFileTypes: true })
            const items = []
            for (const ent of entries) {
              if (ent.name.startsWith('.')) continue
              const full = path.join(abs, ent.name)
              const st = fs.statSync(full)
              items.push({
                name: ent.name,
                path: path.relative(WS_ROOT, full).replace(/\\/g, '/'),
                kind: ent.isDirectory() ? 'dir' : 'file',
                size: ent.isDirectory() ? null : st.size,
                mtime: st.mtime.toISOString(),
              })
            }
            items.sort((a, b) => {
              if (a.kind !== b.kind) return a.kind === 'dir' ? -1 : 1
              return a.name.localeCompare(b.name, 'zh-CN')
            })
            return jsonResp({ root: WS_ROOT, path: rel, items })
          } catch (e) {
            return jsonResp({ error: String(e) }, 500)
          }
        },
      }),
      'dsh-web-workspace: GET /api/dsh-web-workspace/files',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/file',
        methods: ['GET'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const rel = u.searchParams.get('path') || ''
          const dl = u.searchParams.get('download') === '1'
          const abs = resolveSafe(rel)
          if (!abs || !fs.existsSync(abs) || fs.statSync(abs).isDirectory()) {
            return jsonResp({ error: 'file not found' }, 404)
          }
          const base = path.basename(abs)
          if (dl) {
            const buf = fs.readFileSync(abs)
            recordWorkspaceAudit('workspace_download', rel || base, {
              path: rel || base,
              bytes: buf.length,
            })
            return new Response(buf, {
              status: 200,
              headers: {
                'content-type': 'application/octet-stream',
                'content-disposition': `attachment; filename*=UTF-8''${encodeURIComponent(base)}`,
              },
            })
          }
          const ext = path.extname(base).toLowerCase()
          if (!TEXT_EXTS.has(ext) && ext !== '') {
            return jsonResp({ path: rel, name: base, binary: true })
          }
          const buf = fs.readFileSync(abs)
          const truncated = buf.length > 200_000
          const content = buf.subarray(0, 200_000).toString('utf8')
          return jsonResp({ path: rel, name: base, binary: false, truncated, content })
        },
      }),
      'dsh-web-workspace: GET /api/dsh-web-workspace/file',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/mkdir',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try { body = await req.json() } catch {}
          const rel = String(body.path || '').trim().replace(/^\/+|\/+$/g, '')
          const abs = resolveSafe(rel)
          if (!rel || !abs || abs === WS_ROOT) return jsonResp({ error: 'invalid path' }, 400)
          fs.mkdirSync(abs, { recursive: true })
          recordWorkspaceAudit('workspace_mkdir', rel, { path: rel })
          const m = rel.match(/^(\d{4}-\d{2})\/([^/]+)$/)
          if (m) {
            const projReadme = path.join(abs, 'README.md')
            if (!fs.existsSync(projReadme)) {
              fs.writeFileSync(projReadme, `# ${m[2]}\n\n- **启动月份**：${m[1]}\n- **进展与交付物**：在此维护项目记录与成果链接。\n`, 'utf8')
            }
            const rootReadme = path.join(WS_ROOT, 'README.md')
            if (fs.existsSync(rootReadme)) {
              const cur = fs.readFileSync(rootReadme, 'utf8')
              const link = `(${m[1]}/${m[2]}/README.md)`
              if (!cur.includes(link)) {
                fs.appendFileSync(rootReadme, `| ${m[1]} | [${m[2]}]${link} | 新建项目 |\n`, 'utf8')
              }
            }
          }
          return jsonResp({ ok: true, path: rel })
        },
      }),
      'dsh-web-workspace: POST /api/dsh-web-workspace/mkdir',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/upload',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          const u = new URL(req.url, 'http://localhost')
          const dirRel = String(u.searchParams.get('path') || '知识收件箱').trim()
          const fileName = path.basename(String(u.searchParams.get('name') || '').trim())
          if (!fileName || fileName.startsWith('.')) return jsonResp({ error: 'invalid filename' }, 400)
          const dirAbs = resolveSafe(dirRel)
          if (!dirAbs) return jsonResp({ error: 'invalid dir' }, 400)
          fs.mkdirSync(dirAbs, { recursive: true })
          const target = resolveSafe(path.join(dirRel, fileName))
          if (!target) return jsonResp({ error: 'invalid target' }, 400)
          const buf = Buffer.from(await req.arrayBuffer())
          fs.writeFileSync(target, buf)
          const savedRel = path.relative(WS_ROOT, target).replace(/\\/g, '/')
          recordWorkspaceAudit('workspace_upload', savedRel, {
            path: savedRel,
            bytes: buf.length,
          })
          return jsonResp({ ok: true, path: savedRel, size: buf.length })
        },
      }),
      'dsh-web-workspace: POST /api/dsh-web-workspace/upload',
    )

    ctx.effect(() =>
      ctx.connection.fetch.register({
        path: '/api/dsh-web-workspace/delete-session',
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: async (req) => {
          let body = {}
          try { body = await req.json() } catch {}
          const sid = String(body.sessionId || '').trim()
          const title = String(body.title || '').trim()
          if (!sid || !/^[a-zA-Z0-9._-]+$/.test(sid)) {
            return jsonResp({ error: 'invalid sessionId' }, 400)
          }
          const dshHome = process.env.DSH_HOME || '/home/dsh/.dsh'
          const delFile = path.join(dshHome, 'storages', 'deleted-sessions.json')
          try {
            fs.mkdirSync(path.dirname(delFile), { recursive: true })
            let cur = []
            if (fs.existsSync(delFile)) {
              const parsed = JSON.parse(fs.readFileSync(delFile, 'utf8'))
              if (Array.isArray(parsed)) cur = parsed
            }
            if (!cur.includes(sid)) cur.push(sid)
            fs.writeFileSync(delFile, JSON.stringify(cur.slice(-500), null, 2) + '\n', 'utf8')
          } catch {}
          recordWorkspaceAudit('session_delete', sid, {
            session_id: sid,
            title: title.slice(0, 120),
          })
          return jsonResp({ ok: true, sessionId: sid })
        },
      }),
      'dsh-web-workspace: POST /api/dsh-web-workspace/delete-session',
    )
  }

  if (ctx.webServer) {
    ctx.on('webserver/index-inject', (table) => {
      table.push({ kind: 'script', placement: 'head', text: WORKSPACE_CLIENT_JS })
    })
  }
}
