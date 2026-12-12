// 平台活动与定时任务状态上报插件（dsh-web-activity.mjs）：
// 1. 当实例内有智能体运行中（agents status==='running'）或有原生定时任务正在执行时，向 Hub 上报活跃度防止误回收；
// 2. 定期并在 `schedule/changed` 变更时向平台控制面（POST /api/instance/schedule-state）上报下次定时任务触发时间、
//    运行中数量、最近执行完成时间及最近人工交互时间，支撑实例休眠期按时自动唤醒、执行完成自动关闭的完整闭环。
import fs from 'node:fs'
import { readHostHubToken } from './host-token.mjs'

export const name = 'dsh-web-activity'
export const inject = {
  agents: { required: true },
  schedule: { required: false },
}

const REPORT_INTERVAL_MS = Math.max(
  5_000,
  Number(process.env.DSH_ACTIVITY_REPORT_MS || 30_000) || 30_000,
)
const SCHEDULE_CHANGE_DEBOUNCE_MS = 1_500
const DEFAULT_HUMAN_ACTIVITY_FILE = '/tmp/dsh-last-human-activity'

function parseIsoMs(raw) {
  if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) return raw
  if (typeof raw === 'string' && raw.trim()) {
    const parsed = Date.parse(raw.trim())
    if (Number.isFinite(parsed) && parsed > 0) return parsed
  }
  return null
}

function readHumanActivityIso(filePath) {
  const target = filePath || process.env.DSH_HUMAN_ACTIVITY_FILE || DEFAULT_HUMAN_ACTIVITY_FILE
  try {
    if (!fs.existsSync(target)) return null
    const raw = fs.readFileSync(target, 'utf8').trim()
    const ms = parseIsoMs(raw)
    return ms !== null ? new Date(ms).toISOString() : null
  } catch {
    return null
  }
}

export async function collectScheduleSnapshot(scheduleSvc, agentsSvc, opts = {}) {
  let runningAgentsCount = 0
  try {
    const list = agentsSvc && typeof agentsSvc.list === 'function' ? agentsSvc.list() : []
    if (Array.isArray(list)) {
      runningAgentsCount = list.filter((a) => a && a.status === 'running').length
    }
  } catch {
    runningAgentsCount = 0
  }

  let pendingCount = 0
  let activeRunCount = 0
  let earliestNextMs = null
  let latestCompletedMs = null

  if (scheduleSvc && typeof scheduleSvc.catalog === 'function') {
    try {
      const entries = await scheduleSvc.catalog()
      if (Array.isArray(entries)) {
        for (const entry of entries) {
          if (!entry || typeof entry !== 'object') continue
          if (entry.status === 'active') {
            pendingCount += 1
            const nextMs = parseIsoMs(entry.scheduledAt ?? entry.nextRunAt)
            if (nextMs !== null && (earliestNextMs === null || nextMs < earliestNextMs)) {
              earliestNextMs = nextMs
            }
          }
          if (entry.executionActive === true) {
            activeRunCount += 1
          }
          const deliveredMs = parseIsoMs(
            entry.lastDelivery?.deliveredAt ?? entry.lastDelivery?.at ?? entry.lastDelivery?.time,
          )
          if (deliveredMs !== null && (latestCompletedMs === null || deliveredMs > latestCompletedMs)) {
            latestCompletedMs = deliveredMs
          }
        }
      }
    } catch {
      // ignore schedule service transient read failure
    }
  }

  try {
    const rtExecSize = scheduleSvc?.runtime?.executing?.size
    if (typeof rtExecSize === 'number' && rtExecSize > activeRunCount) {
      activeRunCount = rtExecSize
    }
  } catch {
    // ignore
  }

  return {
    next_run_at: earliestNextMs !== null ? new Date(earliestNextMs).toISOString() : null,
    pending_count: pendingCount,
    active_run_count: activeRunCount,
    running_agents_count: runningAgentsCount,
    last_human_activity_at: readHumanActivityIso(opts.humanActivityFile),
    last_run_completed_at: latestCompletedMs !== null ? new Date(latestCompletedMs).toISOString() : null,
  }
}

export function apply(ctx) {
  const hubActivityUrl = process.env.JUPYTERHUB_ACTIVITY_URL || ''
  const platformUrl = String(process.env.DSH_PLATFORM_URL || '').trim().replace(/\/+$/, '')
  const token = readHostHubToken()
  if (!token || (!hubActivityUrl && !platformUrl)) {
    console.warn(
      '[dsh-web-activity] JUPYTERHUB_ACTIVITY_URL / DSH_PLATFORM_URL / JUPYTERHUB_API_TOKEN 未注入，'
      + '活动与定时状态上报停用（hub 拉起的环境才有这些变量）',
    )
    return
  }

  let inflight = false
  let debounceTimer = null

  async function reportAll() {
    if (inflight) return
    inflight = true
    try {
      const scheduleSvc = ctx.schedule || (ctx.get && ctx.get('schedule')) || null
      const snap = await collectScheduleSnapshot(scheduleSvc, ctx.agents)
      const busy = snap.running_agents_count > 0 || snap.active_run_count > 0

      if (hubActivityUrl && busy) {
        try {
          const now = new Date().toISOString()
          const resp = await fetch(hubActivityUrl, {
            method: 'POST',
            headers: {
              Authorization: `token ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({
              last_activity: now,
              servers: { '': { last_activity: now } },
            }),
            signal: AbortSignal.timeout(5_000),
          })
          if (!resp.ok) {
            console.warn(`[dsh-web-activity] Hub 活跃上报被拒: HTTP ${resp.status}`)
          }
        } catch (e) {
          console.warn(`[dsh-web-activity] Hub 活跃上报失败: ${e.message}`)
        }
      }

      if (platformUrl) {
        try {
          const resp = await fetch(`${platformUrl}/api/instance/schedule-state`, {
            method: 'POST',
            headers: {
              Authorization: `token ${token}`,
              'Content-Type': 'application/json',
            },
            body: JSON.stringify(snap),
            signal: AbortSignal.timeout(5_000),
          })
          if (!resp.ok) {
            console.warn(`[dsh-web-activity] 定时任务状态同步被拒: HTTP ${resp.status}`)
          }
        } catch (e) {
          console.warn(`[dsh-web-activity] 定时任务状态同步失败: ${e.message}`)
        }
      }
    } finally {
      inflight = false
    }
  }

  const triggerDebounced = () => {
    if (debounceTimer !== null) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => {
      debounceTimer = null
      void reportAll()
    }, SCHEDULE_CHANGE_DEBOUNCE_MS)
  }

  ctx.effect(() => {
    const timer = setInterval(() => void reportAll(), REPORT_INTERVAL_MS)
    let offSchedule = null
    if (typeof ctx.on === 'function') {
      try {
        offSchedule = ctx.on('schedule/changed', triggerDebounced)
      } catch {
        offSchedule = null
      }
    }
    void reportAll()
    return () => {
      clearInterval(timer)
      if (debounceTimer !== null) {
        clearTimeout(debounceTimer)
        debounceTimer = null
      }
      if (typeof offSchedule === 'function') offSchedule()
    }
  })
}
