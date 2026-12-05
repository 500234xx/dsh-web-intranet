// dsh-web-workspace: 固定单一工作空间（/home/dsh/工作空间，无 YYYY-MM 日期层，按数字员工与双兜底夹按需懒创建与定时归整）
// 扁平会话视图初始化与会话删除登记。
// 严守 docs/agents/customization.md（零侵入上游 node_modules）：
//   1. 宿主侧经 ctx.connection.fetch.register 暴露会话删除持久化登记与审计接口 POST /api/dsh-web-workspace/delete-session；
//   2. 客户端经 webserver/index-inject 在挂载前预设扁平会话列表（宿主侧清理样式统一归口 dsh-web-nav/src/hostCleanupCss.js）。
import fs from 'node:fs'
import path from 'node:path'
import { readHostHubToken } from './host-token.mjs'

export const name = 'dsh-web-workspace'
export const inject = {
  connection: { required: false },
  webServer: { required: false },
}

const AUDIT_URL = `${(process.env.DSH_PLATFORM_URL || '').replace(/\/$/, '')}/api/audit`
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

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

const WORKSPACE_CLIENT_JS = `(function(){
  // 在 React 挂载前把原生会话列表视图固定为扁平单列表（groupBy: 'flat'），
  // 消除底层「工作空间」目录套娃；巡检态严格隔离不写 localStorage。
  try {
    if (/(^|[#&?])(inspect_session=|inspect_mode=1)/.test((location.hash || '') + (location.search || ''))) return;
    try { if (sessionStorage.getItem('dsh.inspect.active') === '1') return; } catch (e) {}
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
  const registerDeleteSession = (scope) =>
    scope.effect(
      () =>
        scope.connection.fetch.register({
          path: '/api/dsh-web-workspace/delete-session',
          methods: ['POST'],
          requestBody: 'buffered',
          fetch: async (req) => {
            let body = {}
            try {
              body = await req.json()
            } catch {}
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

  if (ctx.connection?.fetch?.register) {
    registerDeleteSession(ctx)
  } else if (typeof ctx.inject === 'function') {
    ctx.inject(['connection'], (scope) => {
      if (scope.connection?.fetch?.register) {
        registerDeleteSession(scope)
      }
    })
  }

  if (typeof ctx.on === 'function') {
    ctx.on('webserver/index-inject', (table) => {
      table.push({ kind: 'script', placement: 'head', text: WORKSPACE_CLIENT_JS })
    })
  }
}
