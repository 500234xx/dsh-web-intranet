import { renderOverview } from './panels/overview.js';
import { renderOperations } from './panels/operations.js';
import { renderMonitoring } from './panels/monitoring.js';
import { renderFoundation } from './panels/foundation.js';

export const BASE = location.pathname.startsWith('/services/platform') ? '/services/platform' : '';
export const currentUser = { username: '', display_name: '' };

export function parseCustomHeadersText(rawText) {
  const out = {};
  const lines = String(rawText || '').split(/\r?\n/);
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const idx = line.indexOf(':');
    if (idx <= 0) continue;
    const key = line.slice(0, idx).trim();
    const val = line.slice(idx + 1).trim();
    if (key) out[key] = val;
  }
  return out;
}

export function formatCustomHeadersText(headersObj) {
  if (!headersObj || typeof headersObj !== 'object') return '';
  return Object.entries(headersObj)
    .filter(([k]) => String(k || '').trim())
    .map(([k, v]) => `${String(k).trim()}: ${String(v ?? '').trim()}`)
    .join('\n');
}

export function esc(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function parseShanghaiDate(val) {
  if (!val) return null;
  const raw = String(val).trim();
  if (!raw || raw.startsWith('0001-')) return null;
  let norm = raw;
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2}(?:\.\d+)?)?$/.test(raw)) {
    norm = raw.replace(' ', 'T') + 'Z';
  } else if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(raw) && /(?:Z|[+-]\d{2}(?::?\d{2})?)$/.test(raw)) {
    norm = raw.replace(' ', 'T').replace(/([+-]\d{2})$/, '$1:00');
  } else if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(raw) && !/(?:Z|[+-]\d{2}(?::?\d{2})?)$/.test(raw)) {
    norm = raw + 'Z';
  } else if (/([+-]\d{2})$/.test(raw)) {
    norm = raw.replace(/([+-]\d{2})$/, '$1:00');
  }
  const d = new Date(norm);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function fmtTime(val) {
  if (!val) return '—';
  const raw = String(val).trim();
  const d = parseShanghaiDate(raw);
  if (!d) return raw.slice(0, 16);
  const parts = {};
  for (const p of new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(d)) {
    parts[p.type] = p.value;
  }
  const curYear = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric' }).format(new Date());
  const hh = parts.hour === '24' ? '00' : parts.hour;
  return parts.year === curYear ? `${parts.month}-${parts.day} ${hh}:${parts.minute}` : `${parts.year}-${parts.month}-${parts.day}`;
}

export function fmtDateTime(val) {
  if (!val) return '—';
  const raw = String(val).trim();
  const d = parseShanghaiDate(raw);
  if (!d) return raw.slice(0, 19);
  const parts = {};
  for (const p of new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).formatToParts(d)) {
    parts[p.type] = p.value;
  }
  const hh = parts.hour === '24' ? '00' : parts.hour;
  return `${parts.year}-${parts.month}-${parts.day} ${hh}:${parts.minute}:${parts.second}`;
}

export function flattenOrgTree(orgs, keyword = '') {
  const byId = new Map();
  for (const o of orgs || []) {
    if (o && o.bizorg_id) byId.set(o.bizorg_id, o);
  }
  const sortOrgs = (a, b) => {
    const sa = Number.parseInt(String(a.sort_no ?? ''), 10);
    const sb = Number.parseInt(String(b.sort_no ?? ''), 10);
    const na = Number.isFinite(sa);
    const nb = Number.isFinite(sb);
    if (na && nb && sa !== sb) return sa - sb;
    if (na !== nb) return na ? -1 : 1;
    return String(a.bizorg_name || '').localeCompare(String(b.bizorg_name || ''), 'zh-CN');
  };
  const childrenMap = new Map();
  for (const o of byId.values()) {
    const pid = o.parent_bizorg_id && byId.has(o.parent_bizorg_id) ? o.parent_bizorg_id : '';
    if (!childrenMap.has(pid)) childrenMap.set(pid, []);
    childrenMap.get(pid).push(o);
  }
  for (const arr of childrenMap.values()) arr.sort(sortOrgs);

  const subtreeMap = new Map();
  const collectSubtree = (oid, visiting = new Set()) => {
    if (subtreeMap.has(oid)) return subtreeMap.get(oid);
    const set = new Set([oid]);
    if (visiting.has(oid)) return set;
    visiting.add(oid);
    for (const ch of childrenMap.get(oid) || []) {
      for (const subId of collectSubtree(ch.bizorg_id, visiting)) set.add(subId);
    }
    subtreeMap.set(oid, set);
    return set;
  };
  for (const oid of byId.keys()) collectSubtree(oid);

  const kw = String(keyword || '').trim().toLowerCase();
  const keepSet = new Set();
  if (kw) {
    for (const o of byId.values()) {
      const hay = `${o.bizorg_name || ''} ${o.short_name || ''} ${o.path || ''} ${o.bizorg_id}`.toLowerCase();
      if (hay.includes(kw)) {
        let cur = o.bizorg_id;
        const seen = new Set();
        while (cur && !seen.has(cur) && byId.has(cur)) {
          seen.add(cur);
          keepSet.add(cur);
          const p = byId.get(cur).parent_bizorg_id || '';
          cur = byId.has(p) ? p : '';
        }
      }
    }
  }

  const rows = [];
  const visited = new Set();
  const walk = (parentId, depth, ancestorIds) => {
    for (const node of childrenMap.get(parentId) || []) {
      const oid = node.bizorg_id;
      if (visited.has(oid)) continue;
      if (kw && !keepSet.has(oid)) continue;
      visited.add(oid);
      rows.push({
        org: node,
        depth,
        ancestorIds,
      });
      walk(oid, depth + 1, [...ancestorIds, oid]);
    }
  };
  walk('', 0, []);

  for (const node of [...byId.values()].sort(sortOrgs)) {
    const oid = node.bizorg_id;
    if (!visited.has(oid) && (!kw || keepSet.has(oid))) {
      visited.add(oid);
      rows.push({ org: node, depth: 0, ancestorIds: [] });
    }
  }

  return { byId, childrenMap, subtreeMap, rows };
}

export function fmtBytes(bytes) {
  const n = Number(bytes || 0);
  if (!n || n <= 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

const ACTION_MAP = {
  oauth_login: '统一认证登录',
  oauth_callback: '完成登录认证',
  login: '账号登录',
  logout: '退出登录',
  account_update: '变更成员账号状态',
  access_policy_update: '更新平台准入范围',
  permission_change: '变更成员管理员角色',
  role_grant: '授予管理员权限',
  role_revoke: '撤除管理员权限',
  role_add: '授予角色权限',
  role_remove: '撤除角色权限',
  service_register: '登记业务后端服务',
  service_revoke: '吊销业务后端服务',
  service_add: '登记业务后端服务',
  service_delete: '移除业务后端服务',
  instance_start: '启动个人工作台',
  instance_stop: '停止个人工作台',
  instance_spawn: '唤醒个人工作台',
  instance_restart: '重启个人工作台',
  instance_keep_alive_update: '变更实例常驻保活',
  automation_trigger: '触发外部自动唤醒',
  automation_key_create: '签发分权接入密钥',
  automation_key_update: '更新密钥服务权限',
  automation_key_revoke: '吊销分权接入密钥',
  open_api_call: '调用开放公共服务',
  open_service_upsert: '配置公共能力节点池',
  open_service_delete: '移除自定义公共服务',
  backup_export: '导出平台逻辑备份',
  ops_recycle: '回收闲置实例',
  runtime_quota: '调整实例资源配额',
  preset_select: '切换数字员工',
  user_input: '发起对话提问',
  assistant_step: '执行智能体步骤',
  subagent: '协同子任务处理',
  approval: '人工确认授权',
  turn_start: '开始对话任务',
  turn_end: '完成对话回复',
  assistant_reply: '输出对话回复',
  ai_call: '调用大模型推理',
  tool_call: '调用工作台工具',
  mcp_call: '调用平台扩展工具',
  ptc_call: '执行批量编排调用',
  tool_result: '返回工具结果',
  command: '执行工作区命令',
  file_write: '生成或写入文件',
  file_read: '读取工作区文件',
  workspace_mkdir: '创建工作区目录',
  workspace_upload: '上传工作区文件',
  workspace_download: '下载工作区文件',
  fetch_url: '请求外部网络资源',
  browser_url: '访问目标网页',
  browser_navigate: '打开目标网页',
  browser_click: '点击网页元素',
  browser_type: '输入网页文本',
  browser_fill: '填写网页表单',
  browser_snapshot: '采集页面结构',
  browser_frame: '留存网页操作画面',
  egress_mode_change: '切换联网管控模式',
  egress_mode: '切换联网管控模式',
  egress_whitelist_add: '新增联网访问规则',
  egress_whitelist_update: '更新联网访问规则',
  egress_whitelist_delete: '移除联网访问规则',
  egress_whitelist_remove: '移除联网访问规则',
  egress_whitelist_toggle: '启停联网访问规则',
  egress_rule_add: '新增联网访问规则',
  egress_rule_update: '更新联网访问规则',
  egress_rule_delete: '移除联网访问规则',
  egress_test: '执行网址连通测试',
  mcp_probe: '测试连接器连通与工具发现',
  egress_blocked: '拦截受限网络访问',
  plugin_publish: '发布或编辑官方能力',
  plugin_unpublish: '下架目录能力',
  pypi_upload: '上传 Python 离线依赖包',
  pypi_delete: '移除 Python 离线依赖包',
  npm_upload: '上传 Node 前端依赖包',
  npm_delete: '移除 Node 前端依赖包',
  artifact_upload: '上传驱动或离线工具包',
  artifact_delete: '移除驱动或离线工具包',
  mirror_meta_update: '维护软件包分类与推荐属性',
  mirror_request_submit: '提交内网缺包补录申请',
  mirror_request_handle: '处理内网缺包补录申请',
  catalog_visual_save: '保存官方数字员工或技能',
  catalog_acl_update: '更新能力组织授权',
  catalog_grant: '调整能力授权范围',
  toolbox_install: '启用工具箱能力',
  toolbox_uninstall: '停用工具箱能力',
  workshop_save: '保存个人工坊能力',
  workshop_delete: '删除个人工坊能力',
  workshop_ai_draft: '智能生成数字员工配置',
  mcp_add: '接入外部扩展工具',
  publish_request_submit: '提交能力上架申请',
  publish_request_approve: '批准能力上架申请',
  publish_request_reject: '退回能力上架申请',
  workshop_ban: '巡检封禁自建能力',
  workshop_unban: '解除自建能力封禁',
  library_sync: '同步个人资料库索引',
  library_search: '检索个人资料库',
  library_read: '读取个人资料库文档',
  workspace_sync: '自动归集对话成果',
  model_tier: '切换主用推理模型',
  model_backup: '配置或热切热备模型',
  model_pool_add: '新增候选推理模型',
  model_pool_update: '更新候选模型配置',
  model_pool_remove: '移除候选推理模型',
  model_pool_discover: '探测上游可用模型列表',
  roster_import: '批量导入组织与人员花名册',
  preflight_check: '执行扩展包离线兼容性预检',
  instance_reset_plugins: '重置工作台插件运行环境',
  diagnostics_export: '导出平台脱敏运维诊断包',
};

export function actionLabel(code) {
  const key = String(code || '').trim();
  if (!key) return '系统记录';
  if (ACTION_MAP[key]) return ACTION_MAP[key];
  if (key.startsWith('library_')) return '个人资料库操作';
  if (key.startsWith('egress_')) return '联网访问策略变更';
  if (key.startsWith('browser_')) return '网页操作';
  if (key.startsWith('pypi_') || key.startsWith('npm_') || key.startsWith('artifact_') || key.startsWith('mirror_')) return '内网软件源治理';
  if (key.startsWith('catalog_') || key.startsWith('plugin_') || key.startsWith('publish_')) return '能力目录与上架治理';
  if (key.startsWith('workshop_') || key.startsWith('toolbox_') || key.startsWith('mcp_')) return '工具箱与工坊操作';
  if (key.startsWith('model_')) return '大模型网关治理';
  if (key.startsWith('instance_') || key.startsWith('ops_') || key === 'automation_trigger') return '工作台实例调度';
  if (key.startsWith('role_')) return '角色与权限变更';
  if (key.startsWith('isc_')) return '组织名录同步';
  if (/[\u4e00-\u9fa5]/.test(key)) return key;
  return '平台治理动作';
}

const TOOL_NAME_MAP = {
  'dsh-default': '渝电光明模型',
  controlled_playwright: '网页操作',
  browser_navigate: '网页访问',
  browser_navigate_back: '返回上一页',
  browser_navigate_forward: '前进下一页',
  browser_reload: '刷新页面',
  browser_snapshot: '读取页面',
  browser_click: '点击元素',
  browser_dblclick: '双击元素',
  browser_hover: '悬停元素',
  browser_type: '输入内容',
  browser_fill: '填写表单',
  browser_fill_form: '填写表单',
  browser_select_option: '选择选项',
  browser_press_key: '按键操作',
  browser_evaluate: '提取页面数据',
  browser_run_code: '提取页面数据',
  browser_wait_for: '等待页面响应',
  browser_take_screenshot: '截取画面',
  browser_tabs: '切换标签页',
  browser_handle_dialog: '处理弹窗',
  browser_file_upload: '上传页面文件',
  browser_drag: '拖拽元素',
  browser_close: '关闭网页',
  bash: '命令执行',
  shell: '命令执行',
  exec: '命令执行',
  command: '命令执行',
  pwsh: '命令执行',
  terminal_open: '终端会话',
  terminal_send: '命令执行',
  write: '文件写入',
  create_file: '文件新建',
  edit: '文件编辑',
  str_replace: '文件编辑',
  apply_patch: '文件修改',
  replace_file: '文件替换',
  delete_file: '文件删除',
  office_convert: '文档格式转换',
  office_render: '版式渲染校验',
  office_recalculate: '表格公式重算',
  read: '文件读取',
  view_file: '文件读取',
  ls: '目录浏览',
  list_dir: '目录浏览',
  glob: '文件检索',
  grep: '内容检索',
  find: '文件查找',
  fetch: '网页请求',
  web_fetch: '网页请求',
  fetch_url: '网页请求',
  web_search: '网页检索',
  run_code: '编排脚本执行',
  whoami: '身份核验',
  library_search_chunks: '个人资料库检索',
  library_read_document: '个人资料库读取',
};

export function toolNameLabel(rawTool) {
  const raw = String(rawTool || '').trim();
  if (!raw) return '';
  if (TOOL_NAME_MAP[raw]) return TOOL_NAME_MAP[raw];
  const stripped = raw.replace(/^mcp__[^_]+__/, '');
  if (TOOL_NAME_MAP[stripped]) return TOOL_NAME_MAP[stripped];
  if (/^mcp__browser__|browser_/i.test(raw)) return '网页操作';
  if (/^mcp__platform__library_|^library_/i.test(raw)) return '个人资料库工具';
  if (/^mcp__/i.test(raw)) return '扩展连接器工具';
  if (/^(?:bash|sh|zsh|cmd|shell)/i.test(stripped)) return '命令执行';
  if (/write|edit|patch/i.test(stripped)) return '文件写入';
  if (/read|grep|glob|list/i.test(stripped)) return '文件读取';
  if (/fetch|http/i.test(stripped)) return '网络请求';
  if (/[\u4e00-\u9fa5]/.test(raw)) return raw;
  return '工作台工具';
}

export function formatUserDept(u, fallback = '未分配部门') {
  const comp = String((u && u.company_name) || '').trim();
  const rawDept = String((u && u.dept) || '').trim();
  const segs = rawDept
    .split('/')
    .map((s) => s.trim())
    .filter(Boolean)
    .filter((s, idx, arr) => idx === 0 || s !== arr[idx - 1]);
  const deptClean = segs.join(' / ');
  if (comp && deptClean) {
    if (
      deptClean === comp ||
      deptClean.startsWith(`${comp} / `) ||
      deptClean.startsWith(comp) ||
      segs.includes(comp)
    ) {
      return deptClean;
    }
    return `${comp} · ${deptClean}`;
  }
  return deptClean || comp || fallback;
}

export function formatUserPost(u) {
  const pos = String((u && u.position) || '').trim();
  const dt = String((u && u.duty) || '').trim();
  if (pos && dt) {
    if (pos === dt || pos.endsWith(dt) || pos.includes(dt)) return pos;
    if (dt.includes(pos)) return dt;
    return `${pos} / ${dt}`;
  }
  return pos || dt || '';
}

export function auditActorLabel(actor, userNameMap) {
  const key = String(actor || '').trim();
  if (!key || key === 'system') return '系统';
  if (key === 'automation') return '外部自动化调度';
  if (userNameMap && typeof userNameMap.get === 'function' && userNameMap.has(key)) {
    return userNameMap.get(key);
  }
  return key;
}

export function buildCatalogTitleMap(items) {
  const map = new Map([['standard', '通用助手']]);
  for (const row of Array.isArray(items) ? items : []) {
    if (!row || !row.item) continue;
    const itemKey = String(row.item);
    const titleVal = String(row.title || itemKey);
    map.set(itemKey, titleVal);
    const shortKey = itemKey.split('/').pop() || itemKey;
    if (!map.has(shortKey)) map.set(shortKey, titleVal);
    if (row.category === 'preset') {
      const pid = row.spec && row.spec.presetId ? String(row.spec.presetId).trim() : '';
      if (pid) map.set(pid, titleVal);
      if (shortKey.startsWith('preset-')) map.set(shortKey.slice(7), titleVal);
    }
  }
  return map;
}

export function auditTargetLabel(ev, catalogTitleMap) {
  const t = String((ev && ev.target) || '').trim();
  const act = String((ev && ev.action) || '').trim();
  const det = (ev && ev.detail) || {};
  if (!t) return det.summary || det.url || '';
  if (t === 'standard') return '通用助手';
  if (catalogTitleMap && typeof catalogTitleMap.get === 'function' && catalogTitleMap.has(t)) {
    return catalogTitleMap.get(t);
  }
  if (t.startsWith('personal:')) return `个人资料库 (${t.slice(9)})`;
  if (t === 'self-restart') return '员工自助重启工作台';
  if (t === 'instances') return '工作台实例池';
  if (t === 'instance') return '个人工作台实例';
  if (t === 'account') return '登录账号';
  if (act === 'access_policy_update') {
    if (t === 'scoped') return '按授权范围准入';
    if (t === 'all') return '全员开放准入';
  }
  if (act === 'egress_mode_change') {
    if (t === 'open') return '默认放行模式';
    if (t === 'whitelist') return '严格白名单模式';
  }
  if (/^mcp__|^browser_|^controlled_playwright$/i.test(t)) {
    return det.summary || det.url || toolNameLabel(t);
  }
  const slashMcp = t.match(/^platform\/([a-z0-9_]+)$/i);
  if (slashMcp) {
    return toolNameLabel(slashMcp[1]);
  }
  return t;
}

export const ACTION_FILTER_OPTIONS = [
  { value: '', label: '全部事件类型' },
  { value: 'access_policy_update', label: '更新平台准入范围' },
  { value: 'instance_keep_alive_update', label: '变更实例常驻保活' },
  { value: 'automation_trigger', label: '触发外部自动唤醒' },
  { value: 'open_api_call', label: '调用开放公共服务' },
  { value: 'egress_blocked', label: '拦截受限网络访问' },
  { value: 'account_update', label: '变更成员账号状态' },
  { value: 'user_input', label: '发起对话提问' },
  { value: 'command', label: '执行工作区命令' },
  { value: 'browser_url', label: '访问目标网页' },
  { value: 'library_sync', label: '同步个人资料库索引' },
  { value: 'library_search', label: '检索个人资料库' },
  { value: 'plugin_publish', label: '发布或编辑官方能力' },
  { value: 'pypi_upload', label: '上传 Python 离线依赖包' },
  { value: 'npm_upload', label: '上传 Node 前端依赖包' },
  { value: 'artifact_upload', label: '上传驱动或离线工具包' },
  { value: 'catalog_acl_update', label: '更新能力组织授权' },
  { value: 'publish_request_approve', label: '批准能力上架申请' },
  { value: 'workshop_ban', label: '巡检封禁自建能力' },
  { value: 'egress_whitelist_add', label: '新增联网访问规则' },
  { value: 'model_tier', label: '切换主用推理模型' },
  { value: 'roster_import', label: '批量导入组织与人员花名册' },
  { value: 'preflight_check', label: '执行扩展包离线兼容性预检' },
  { value: 'instance_reset_plugins', label: '重置工作台插件运行环境' },
  { value: 'diagnostics_export', label: '导出平台脱敏运维诊断包' },
  { value: 'instance_start', label: '启动个人工作台' },
  { value: 'instance_stop', label: '停止个人工作台' },
];

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  let body = options.body;
  if (body && typeof body === 'object' && !(body instanceof FormData) && !(body instanceof Blob) && !(body instanceof ArrayBuffer)) {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    body = JSON.stringify(body);
  } else if (typeof body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  let res;
  try {
    res = await fetch(`${BASE}/api${path}`, {
      credentials: 'same-origin',
      ...options,
      headers,
      body,
    });
  } catch (err) {
    return {
      ok: false,
      status: 0,
      networkError: true,
      data: {},
      error: (err && err.message) || '网络连接中断，请稍后重试',
    };
  }
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json().catch(() => ({})) : {};
  const errMsg =
    (typeof data.error === 'object' ? data.error?.message : data.error) ||
    data.detail ||
    data.message ||
    (res.ok ? '' : `请求失败（HTTP ${res.status}）`);
  return { ok: res.ok, status: res.status, networkError: false, data, error: errMsg };
}

export function toast(message, tone = 'default') {
  const stack = document.getElementById('ops-toast-stack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = 'q-toast';
  el.dataset.tone = tone;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

let activeModalDismissible = true;

export function closeModal() {
  const root = document.getElementById('ops-modal-root');
  if (root) root.replaceChildren();
  activeModalDismissible = true;
}

export function openModal({ title, size = 's', dismissible = true, html = '', onMount }) {
  const root = document.getElementById('ops-modal-root');
  if (!root) return;
  activeModalDismissible = dismissible !== false;
  const sizeCls = size === 'm' ? 'q-modal--m' : size === 'l' ? 'q-modal--l' : '';
  root.innerHTML = `
    <div class="q-scrim q-scrim--modal" id="ops-modal-scrim"></div>
    <div class="q-modal-wrap" id="ops-modal-wrap">
      <div class="q-modal ${sizeCls}" role="dialog" aria-modal="true">
        <div class="q-modal__head">
          <h3 class="q-modal__title">${esc(title)}</h3>
          ${
            activeModalDismissible
              ? '<button type="button" class="q-icon-btn q-icon-btn--sm" id="ops-modal-x" aria-label="关闭">×</button>'
              : ''
          }
        </div>
        <div class="q-modal__body" id="ops-modal-body">${html}</div>
      </div>
    </div>
  `;
  if (activeModalDismissible) {
    document.getElementById('ops-modal-scrim').onclick = closeModal;
    document.getElementById('ops-modal-wrap').onclick = (e) => {
      if (e.target.id === 'ops-modal-wrap') closeModal();
    };
    const xBtn = document.getElementById('ops-modal-x');
    if (xBtn) xBtn.onclick = closeModal;
  }
  if (onMount) onMount(document.getElementById('ops-modal-body'));
}

export function confirmModal({
  title,
  body = '',
  confirmText = '确认',
  cancelText = '取消',
  tone = 'primary',
  inputLabel = '',
  inputPlaceholder = '',
}) {
  return new Promise((resolve) => {
    const btnCls = tone === 'danger' ? 'q-btn--danger-solid' : 'q-btn--primary';
    openModal({
      title,
      size: 's',
      dismissible: true,
      html: `
        <form id="ops-confirm-form" style="display:flex;flex-direction:column;gap:14px;">
          ${body ? `<div style="line-height:1.6;">${esc(body)}</div>` : ''}
          ${
            inputLabel
              ? `<div class="q-field">
                  <label class="q-field__label">${esc(inputLabel)}</label>
                  <input class="q-input" name="val" placeholder="${esc(inputPlaceholder)}" required autofocus />
                </div>`
              : ''
          }
          <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
            <button type="button" class="q-btn q-btn--ghost q-btn--md" id="ops-confirm-cancel">${esc(cancelText)}</button>
            <button type="submit" class="q-btn ${btnCls} q-btn--md">${esc(confirmText)}</button>
          </div>
        </form>
      `,
      onMount: (el) => {
        el.querySelector('#ops-confirm-cancel').onclick = () => {
          closeModal();
          resolve(null);
        };
        el.querySelector('#ops-confirm-form').onsubmit = (e) => {
          e.preventDefault();
          const val = inputLabel ? String(new FormData(e.target).get('val') || '').trim() : true;
          closeModal();
          resolve(val);
        };
      },
    });
  });
}

export function openOneTimeTokenModal(svc) {
  openModal({
    title: '业务服务接入令牌已签发',
    size: 'm',
    dismissible: false,
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-muted" style="line-height:1.6;">
          服务 <b>${esc(svc.name)}</b>（<code>${esc(svc.url)}</code>）已完成登记。以下鉴权令牌<b>仅在本次签发时明文显示一次</b>，请立即复制保存：
        </div>
        <div class="ops-token-box" id="issued-svc-token">${esc(svc.token)}</div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="q-btn q-btn--secondary q-btn--md" id="btn-copy-svc-token">复制令牌</button>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="btn-ack-svc-token">我已复制保存，关闭窗口</button>
        </div>
      </div>
    `,
    onMount: (el) => {
      el.querySelector('#btn-copy-svc-token').onclick = async (ev) => {
        const val = String(svc.token || '');
        let copied = false;
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          try {
            await navigator.clipboard.writeText(val);
            copied = true;
          } catch {
            // fallback below for plain HTTP intranet origins
          }
        }
        if (!copied) {
          const ta = document.createElement('textarea');
          ta.value = val;
          ta.setAttribute('readonly', 'readonly');
          ta.style.position = 'fixed';
          ta.style.top = '-9999px';
          ta.style.opacity = '0';
          document.body.appendChild(ta);
          ta.select();
          try {
            copied = Boolean(document.execCommand('copy'));
          } catch {
            copied = false;
          } finally {
            ta.remove();
          }
        }
        if (copied) {
          ev.currentTarget.textContent = '已复制';
          toast('服务令牌已复制至剪贴板');
        } else {
          toast('请手动选中复制上方令牌文本', 'warn');
        }
      };
      el.querySelector('#btn-ack-svc-token').onclick = closeModal;
    },
  });
}

export function closeDrawer() {
  const root = document.getElementById('ops-drawer-root');
  if (root) root.replaceChildren();
}

export function openDrawer({ eyebrow = '', title, size = 'm', html = '', footerHtml = '', onMount }) {
  const root = document.getElementById('ops-drawer-root');
  if (!root) return;
  root.innerHTML = `
    <div class="q-scrim" id="ops-drawer-scrim"></div>
    <aside class="q-drawer q-drawer--${esc(size)}" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <header class="q-drawer__head">
        ${eyebrow ? `<div class="q-drawer__eyebrow">${esc(eyebrow)}</div>` : ''}
        <h2 class="q-drawer__title">${esc(title)}</h2>
        <div class="q-drawer__tools">
          <button type="button" class="q-icon-btn q-icon-btn--sm" id="ops-drawer-x" aria-label="关闭">×</button>
        </div>
      </header>
      <div class="q-drawer__body" id="ops-drawer-body">${html}</div>
      ${footerHtml ? `<footer class="q-drawer__foot" id="ops-drawer-foot">${footerHtml}</footer>` : ''}
    </aside>
  `;
  document.getElementById('ops-drawer-scrim').onclick = closeDrawer;
  document.getElementById('ops-drawer-x').onclick = closeDrawer;
  if (onMount) onMount(root);
}

export function updatePendingBadge(count) {
  const badge = document.getElementById('ops-pending-badge');
  if (!badge) return;
  const n = Number(count || 0);
  if (n > 0) {
    badge.textContent = String(n);
    badge.hidden = false;
  } else {
    badge.hidden = true;
  }
}

let cachedHealthServices = [];

export function updateGlobalHealth(services) {
  if (!Array.isArray(services)) return;
  cachedHealthServices = services;
  const pill = document.getElementById('ops-global-health-pill');
  const txt = document.getElementById('ops-global-health-text');
  if (!pill || !txt) return;
  const unhealthy = services.filter((s) => !s.ok && !s.optional);
  pill.dataset.tone = unhealthy.length > 0 ? 'warn' : 'ok';
  txt.textContent = unhealthy.length > 0 ? `${unhealthy.length} 项服务待关注` : '系统服务正常';
}

export async function refreshGlobalHealth() {
  const r = await api('/admin/health');
  if (r.ok && r.data && Array.isArray(r.data.services)) {
    updateGlobalHealth(r.data.services);
  }
  return cachedHealthServices;
}

export function openGlobalHealthDrawer() {
  const renderRows = (list) =>
    (list || [])
      .map((h) => {
        const label = h.title || h.name || '服务节点';
        const tone = h.ok ? 'ok' : h.optional ? 'idle' : 'danger';
        const stText = h.ok ? '运行正常' : h.optional ? '未启用（可选）' : '连接异常';
        const msText = h.ok && h.ms != null ? `${h.ms} ms` : '—';
        return `
          <tr class="q-row">
            <td style="font-weight:500;">${esc(label)}</td>
            <td>
              <span class="q-status" data-tone="${tone}">
                <i class="q-status__dot"></i>
                <span>${stText}</span>
              </span>
            </td>
            <td class="q-subtle">${esc(msText)}</td>
          </tr>
        `;
      })
      .join('');

  const unhealthy = cachedHealthServices.filter((s) => !s.ok && !s.optional);
  openDrawer({
    eyebrow: '底层服务健康巡检',
    title: unhealthy.length > 0 ? `${unhealthy.length} 项基础设施待关注` : '平台服务运行正常',
    size: 'm',
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="q-subtle">以下为平台核心组件与可选扩展服务的实时连通探测状态：</div>
        <div class="q-table-wrap">
          <table class="q-table q-table--compact">
            <thead>
              <tr>
                <th>服务名称</th>
                <th style="width:132px;">状态</th>
                <th style="width:110px;">响应延迟</th>
              </tr>
            </thead>
            <tbody id="global-health-tbody">
              ${
                cachedHealthServices.length
                  ? renderRows(cachedHealthServices)
                  : `<tr><td colspan="3" class="q-subtle" style="padding:18px;text-align:center;">正在探测各组件连接状态…</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>
    `,
    footerHtml: `
      <button type="button" class="q-btn q-btn--secondary q-btn--md" id="health-drawer-probe">重新探测</button>
      <button type="button" class="q-btn q-btn--primary q-btn--md" id="health-drawer-close">关闭</button>
    `,
    onMount: (root) => {
      root.querySelector('#health-drawer-close').onclick = closeDrawer;
      const runProbe = async () => {
        const probeBtn = root.querySelector('#health-drawer-probe');
        if (probeBtn) probeBtn.disabled = true;
        const latest = await refreshGlobalHealth();
        if (probeBtn) probeBtn.disabled = false;
        const tbody = root.querySelector('#global-health-tbody');
        if (tbody) tbody.innerHTML = renderRows(latest);
      };
      root.querySelector('#health-drawer-probe').onclick = () => void runProbe();
      if (!cachedHealthServices.length) void runProbe();
    },
  });
}

const PANELS = {
  overview: { title: '数据看板', render: renderOverview },
  operations: { title: '运营管控', render: renderOperations },
  monitoring: { title: '运维监控', render: renderMonitoring },
  foundation: { title: '基础管控', render: renderFoundation },
};

const LEGACY_PANEL_MAP = {
  users: { panel: 'foundation', opts: { section: 'users' } },
  mirrors: { panel: 'foundation', opts: { section: 'mirrors' } },
  catalog: { panel: 'operations', opts: { section: 'catalog' } },
  models: { panel: 'operations', opts: { section: 'models' } },
  external: { panel: 'operations', opts: { section: 'services' } },
  governance: { panel: 'monitoring', opts: { section: 'logs' } },
  security: { panel: 'monitoring', opts: { section: 'security' } },
  audit: { panel: 'monitoring', opts: { section: 'audit' } },
};

function resolvePanelTarget(panelKey, opts = {}) {
  const cleanKey = String(panelKey || '').trim().replace(/^[^a-zA-Z]+/, '');
  if (LEGACY_PANEL_MAP[cleanKey]) {
    return {
      key: LEGACY_PANEL_MAP[cleanKey].panel,
      mergedOpts: { ...LEGACY_PANEL_MAP[cleanKey].opts, ...opts },
    };
  }
  return {
    key: PANELS[cleanKey] ? cleanKey : 'overview',
    mergedOpts: opts,
  };
}

let currentPanel = 'overview';
let switchSeq = 0;

export async function switchPanel(panelKey, opts = {}) {
  const { key, mergedOpts } = resolvePanelTarget(panelKey, opts);
  currentPanel = key;
  ++switchSeq;

  if (location.hash !== `#${key}`) {
    history.replaceState(null, '', `#${key}`);
  }

  document.querySelectorAll('.ops-nav__item').forEach((btn) => {
    if (btn.dataset.panel === key) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });

  const titleEl = document.getElementById('ops-page-title');
  if (titleEl) titleEl.textContent = PANELS[key].title;
  const toolsEl = document.getElementById('ops-topbar-tools');
  const view = document.getElementById('ops-view');
  if (!view) return;

  const panelView = document.createElement('div');
  panelView.style.display = 'contents';
  const panelTools = document.createElement('div');
  panelTools.style.display = 'contents';
  view.replaceChildren(panelView);
  if (toolsEl) toolsEl.replaceChildren(panelTools);

  await PANELS[key].render(panelView, panelTools, mergedOpts);
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const modalRoot = document.getElementById('ops-modal-root');
    if (modalRoot && modalRoot.children.length > 0) {
      if (activeModalDismissible) closeModal();
      return;
    }
    const replay = document.getElementById('ops-replay-root');
    if (replay && replay.children.length > 0) {
      const closeBtn =
        replay.querySelector('#ops-replay-close') ||
        replay.querySelector('#oo-ed-close') ||
        replay.querySelector('#tpl-ed-close');
      if (closeBtn) closeBtn.click();
      else replay.replaceChildren();
      return;
    }
    const drawerRoot = document.getElementById('ops-drawer-root');
    if (drawerRoot && drawerRoot.children.length > 0) {
      closeDrawer();
    }
  }
});

async function boot() {
  document.getElementById('ops-global-health-pill')?.addEventListener('click', () => {
    openGlobalHealthDrawer();
  });

  document.getElementById('ops-nav')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.ops-nav__item');
    if (!btn) return;
    const panel = btn.dataset.panel;
    if (panel) {
      void switchPanel(panel);
    }
  });

  window.addEventListener('hashchange', () => {
    const raw = (location.hash || '').slice(1);
    if (!raw) return;
    const { key, mergedOpts } = resolvePanelTarget(raw);
    if (key !== currentPanel || Object.keys(mergedOpts).length > 0) {
      void switchPanel(raw);
    }
  });

  const whoRes = await api('/whoami');
  if (whoRes.ok && whoRes.data) {
    const u = whoRes.data;
    currentUser.username = u.username || '';
    currentUser.display_name = u.display_name || u.username || '';
    const whoEl = document.getElementById('ops-who');
    if (whoEl) whoEl.textContent = `${currentUser.display_name} · 管理员`;
    const backEl = document.getElementById('ops-back-workbench');
    if (backEl && u.username) backEl.href = `/user/${encodeURIComponent(u.username)}/`;
  }

  void refreshGlobalHealth();
  const initialHash = (location.hash || '').slice(1);
  await switchPanel(initialHash || currentPanel);
}

void boot();
