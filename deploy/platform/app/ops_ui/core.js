import { renderAudit } from './panels/audit.js';
import { renderCatalog } from './panels/catalog.js';
import { renderExternal } from './panels/external.js';
import { renderModels } from './panels/models.js';
import { renderMonitoring } from './panels/monitoring.js';
import { renderOverview } from './panels/overview.js';
import { renderUsers } from './panels/users.js';

export const BASE = location.pathname.startsWith('/services/platform') ? '/services/platform' : '';
export const currentUser = { username: '', display_name: '' };

let currentProductName = '渝电小信';
const OPS_THEME_KEY = 'dsh.ops.theme';
const SHARED_THEME_KEY = 'dsh-theme';

const MOON_ICON_SVG =
  '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/></svg>';
const SUN_ICON_SVG =
  '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>';

function syncOpsProductBrand(rawName) {
  const clean = String(rawName || '').trim() || '渝电小信';
  currentProductName = clean;
  const brandEl = document.getElementById('ops-brand-name');
  if (brandEl) brandEl.textContent = clean;
  const logoEl = document.querySelector('img.ops-brand__logo');
  if (logoEl) logoEl.alt = clean;
  document.title = `${clean} · 运营管理台`;
}

function readOpsTheme() {
  try {
    const saved = localStorage.getItem(OPS_THEME_KEY) || localStorage.getItem(SHARED_THEME_KEY) || '';
    if (saved === 'dark' || saved === 'light') return saved;
  } catch {
    // ignore storage errors
  }
  if (typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    return 'dark';
  }
  return 'light';
}

function applyOpsTheme(nextTheme, { persist = false } = {}) {
  const theme = nextTheme === 'dark' ? 'dark' : 'light';
  if (persist) {
    try {
      localStorage.setItem(OPS_THEME_KEY, theme);
      localStorage.setItem(SHARED_THEME_KEY, theme);
    } catch {
      // ignore storage errors
    }
  }
  document.documentElement.setAttribute('data-theme', theme);
  document.documentElement.setAttribute('data-q-theme', theme);
  if (document.body) {
    document.body.setAttribute('data-theme', theme);
    document.body.setAttribute('data-q-theme', theme);
  }
  const portal = document.getElementById('ops-portal');
  if (portal) portal.setAttribute('data-theme', theme);

  const btn = document.getElementById('ops-btn-theme-toggle');
  if (btn) {
    const toDark = theme !== 'dark';
    btn.innerHTML = `${toDark ? MOON_ICON_SVG : SUN_ICON_SVG}<span>${toDark ? '深色' : '浅色'}</span>`;
    btn.title = toDark ? '切换至深色外观' : '切换至浅色外观';
    btn.setAttribute('aria-label', btn.title);
  }
  const scLink = document.getElementById('ops-open-service-center');
  if (scLink) {
    scLink.href = `api-docs?theme=${theme}`;
  }
  return theme;
}

export function renderChineseFilePickerHtml({
  id,
  name = 'file',
  accept = '',
  multiple = false,
  required = false,
  buttonLabel = '选择文件…',
  emptyText = '未选择任何文件',
}) {
  return `
    <div class="ops-file-picker" data-file-picker-wrap="${esc(id)}">
      <input
        class="ops-file-picker__input"
        type="file"
        id="${esc(id)}"
        name="${esc(name)}"
        ${accept ? `accept="${esc(accept)}"` : ''}
        ${multiple ? 'multiple' : ''}
        ${required ? 'required' : ''}
      />
      <label class="q-btn q-btn--secondary q-btn--sm" for="${esc(id)}" style="cursor:pointer;">${esc(buttonLabel)}</label>
      <span class="ops-file-picker__name" data-file-picker-name="${esc(id)}" data-empty-text="${esc(emptyText)}" data-has-file="0">${esc(emptyText)}</span>
    </div>
  `;
}

export function bindChineseFilePicker(container, inputId) {
  if (!container) return null;
  const inp = container.querySelector(`#${inputId}`);
  const nameEl = container.querySelector(`[data-file-picker-name="${inputId}"]`);
  if (!inp || !nameEl) return inp;
  const syncLabel = () => {
    const files = inp.files ? Array.from(inp.files) : [];
    const emptyText = nameEl.getAttribute('data-empty-text') || '未选择任何文件';
    if (!files.length) {
      nameEl.textContent = emptyText;
      nameEl.setAttribute('data-has-file', '0');
    } else if (files.length === 1) {
      nameEl.textContent = files[0].name;
      nameEl.setAttribute('data-has-file', '1');
    } else {
      nameEl.textContent = `已选择 ${files.length} 个文件（${files.map((f) => f.name).join('、')}）`;
      nameEl.setAttribute('data-has-file', '1');
    }
  };
  inp.addEventListener('change', syncLabel);
  return inp;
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
  instance_pause: '自动冻结闲置工作台',
  instance_unpause: '秒级唤醒冻结工作台',
  instance_spawn: '唤醒个人工作台',
  instance_restart: '重启个人工作台',
  instance_keep_alive_update: '变更实例常驻保活',
  instance_prewarm_trigger: '触发热实例池预热',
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
  model_tier_defs_save: '更新模型档位编排',
  model_tier_def_delete: '删除模型档位',
  model_router_update: '更新前置意图路由',
  open_capability_bindings_update: '更新基础引擎供给配置',
  app_runtime_config_update: '热更新应用运行参数',
  admin_api_client_debug: '在线接口调试发包',
  api_client_proxy: '在线接口调试发包',
  model_backup: '配置或热切热备模型',
  model_pool_add: '新增候选推理模型',
  model_pool_update: '更新候选模型配置',
  model_pool_remove: '移除候选推理模型',
  model_pool_discover: '探测上游可用模型列表',
  roster_import: '批量导入组织与人员花名册',
  user_permissions_batch: '批量变更用户与能力授权',
  user_permissions_import: 'Excel批量导入用户与权限',
  user_excel_import: 'Excel批量导入用户与权限',
  manual_org_upsert: '手工维护组织节点',
  manual_user_upsert: '手工维护人员档案',
  isc_portal_sync: '同步统一门户组织名录',
  isc_jit_upsert: '单点登录自动建档',
  admin_inspect_instance: '管理员原生轨迹只读巡检',
  feedback_submit: '提交问题反馈工单',
  feedback_reply: '处理用户反馈工单',
  catalog_media_upload: '上传能力展陈媒体',
  open_category_upsert: '维护开放服务分类',
  open_category_delete: '删除开放服务分类',
  open_service_probe: '拨测开放服务节点',
  admin_gateway_resilience: '更新网关超时与熔断策略',
  admin_user_delete: '删除非同步人员账号',
  admin_users_cleanup_non_isc: '批量清理非门户测试账号',
  system_settings_update: '更新平台公告与全局参数',
  announcement_update: '更新平台品牌与公告设置',
  preflight_check: '执行扩展包离线兼容性预检',
  instance_reset_plugins: '重置工作台插件运行环境',
  session_delete: '删除对话会话',
  diagnostics_export: '导出平台脱敏运维诊断包',
  deployment_snapshot_export: '导出平台脱敏部署实况快照',
  collab_doc_create: '创建平台协同文档房间',
  collab_acl_update: '调整协同文档成员权限或锁定态',
  collab_snapshot_create: '创建协同文档版本快照',
  collab_rollback: '回滚协同文档历史版本',
  collab_save_to_library: '另存协同文档至个人资料库',
  library_share_create: '发起资料库原地共享协同',
  library_share_update: '更新资料库共享协作成员',
  library_share_revoke: '收回资料库共享协同权限',
  library_share_file_upload: '上传或新建共享文件夹文档',
  library_share_file_delete: '删除共享文件夹内文档',
  collab_kb_settings_update: '更新协同文档与知识检索策略',
  library_index_trigger: '手动触发资料库分层索引',
  library_index_scan: '管理员执行全库增量索引扫描',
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
  decision_evaluate: '快速分类决策',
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
  library_browse_index: '浏览资料库分层索引地图',
  library_hybrid_search: '双路混合检索与精排',
  library_read_section: '按章节精准读取资料库正文',
  library_search_chunks: '个人资料库检索',
  library_read_document: '个人资料库读取',
};

export function toolNameLabel(rawTool) {
  const raw = String(rawTool || '').trim();
  if (!raw) return '';
  if (raw === 'dsh-default') return `${currentProductName}思考模型`;
  if (raw === 'dsh-fast') return `${currentProductName}极速模型`;
  if (raw === 'dsh-memory') return `${currentProductName}记忆模型`;
  if (TOOL_NAME_MAP[raw]) return TOOL_NAME_MAP[raw];
  const stripped = raw.replace(/^mcp__[^_]+__/, '');
  if (TOOL_NAME_MAP[stripped]) return TOOL_NAME_MAP[stripped];
  if (/^mcp__browser__|browser_/i.test(raw)) return '网页操作';
  if (/^mcp__platform__library_|^library_/i.test(raw)) return '个人资料库工具';
  if (/^mcp__/i.test(raw)) return 'MCP 连接器工具';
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
  const map = new Map([['standard', '办公助手']]);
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
  if (t === 'standard') return '办公助手';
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
  { value: 'deployment_snapshot_export', label: '导出平台脱敏部署实况快照' },
  { value: 'instance_start', label: '启动个人工作台' },
  { value: 'instance_stop', label: '停止个人工作台' },
  { value: 'instance_pause', label: '自动冻结闲置工作台' },
  { value: 'instance_unpause', label: '秒级唤醒冻结工作台' },
];

const _SWR_MEM_CACHE = new Map();
const _SWR_PREFIX = 'dsh_ops_swr_v1:';
const _SWR_MAX_AGE_MS = 20000;

export function clearOpsSwrCache() {
  _SWR_MEM_CACHE.clear();
  try {
    const keys = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const k = sessionStorage.key(i);
      if (k && k.startsWith(_SWR_PREFIX)) keys.push(k);
    }
    for (const k of keys) sessionStorage.removeItem(k);
  } catch {
    // ignore storage quota/privacy restrictions
  }
}

function _readSwrCache(path) {
  const now = Date.now();
  const mem = _SWR_MEM_CACHE.get(path);
  if (mem && now - mem.ts <= _SWR_MAX_AGE_MS) return mem;
  try {
    const raw = sessionStorage.getItem(_SWR_PREFIX + path);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && now - Number(parsed.ts || 0) <= _SWR_MAX_AGE_MS) {
      _SWR_MEM_CACHE.set(path, parsed);
      return parsed;
    }
  } catch {
    // ignore
  }
  return null;
}

function _writeSwrCache(path, respObj) {
  const entry = { ts: Date.now(), resp: respObj };
  _SWR_MEM_CACHE.set(path, entry);
  try {
    const serialized = JSON.stringify(entry);
    if (serialized.length <= 180000) {
      sessionStorage.setItem(_SWR_PREFIX + path, serialized);
    }
  } catch {
    // ignore quota exceeded
  }
}

export async function api(path, options = {}) {
  const method = String(options.method || 'GET').toUpperCase();
  const isGet = method === 'GET' && !options.noCache;
  if (method !== 'GET') {
    clearOpsSwrCache();
  } else if (isGet && options.swr !== false) {
    const hit = _readSwrCache(path);
    if (hit && hit.resp && Date.now() - hit.ts <= 3500) {
      // 3.5s 内热切换分栏秒级直出，并在后台静默重验刷新缓存
      void api(path, { ...options, noCache: true });
      return hit.resp;
    }
  }
  const headers = new Headers(options.headers || {});
  let body = options.body;
  if (body && typeof body === 'object' && !(body instanceof FormData) && !(body instanceof Blob) && !(body instanceof ArrayBuffer)) {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    body = JSON.stringify(body);
  } else if (typeof body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const fetchOpts = { ...options };
  delete fetchOpts.noCache;
  delete fetchOpts.swr;
  let res;
  try {
    res = await fetch(`${BASE}/api${path}`, {
      credentials: 'same-origin',
      ...fetchOpts,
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
  const out = { ok: res.ok, status: res.status, networkError: false, data, error: errMsg };
  if (isGet && res.ok) {
    _writeSwrCache(path, out);
  }
  return out;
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
let activeModalOnClose = null;

export function closeModal() {
  const root = document.getElementById('ops-modal-root');
  if (root) root.replaceChildren();
  activeModalDismissible = true;
  const onClose = activeModalOnClose;
  activeModalOnClose = null;
  if (typeof onClose === 'function') {
    onClose();
  }
}

export function openModal({ title, size = 's', dismissible = true, html = '', onMount, onClose }) {
  const root = document.getElementById('ops-modal-root');
  if (!root) return;
  if (typeof activeModalOnClose === 'function') {
    const prevClose = activeModalOnClose;
    activeModalOnClose = null;
    prevClose();
  }
  activeModalDismissible = dismissible !== false;
  activeModalOnClose = typeof onClose === 'function' ? onClose : null;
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
    let settled = false;
    const settleOnce = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };
    const btnCls = tone === 'danger' ? 'q-btn--danger-solid' : 'q-btn--primary';
    openModal({
      title,
      size: 's',
      dismissible: true,
      onClose: () => settleOnce(null),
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
          settleOnce(null);
          closeModal();
        };
        el.querySelector('#ops-confirm-form').onsubmit = (e) => {
          e.preventDefault();
          const val = inputLabel ? String(new FormData(e.target).get('val') || '').trim() : true;
          settleOnce(val);
          closeModal();
        };
      },
    });
  });
}

export async function copyText(text, successMsg = '已复制到剪贴板') {
  const val = String(text || '');
  if (!val) return false;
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
    if (successMsg) toast(successMsg);
  } else {
    toast('浏览器不支持自动复制，请手动选中文本复制', 'warn');
  }
  return copied;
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
        const btn = ev.currentTarget;
        const copied = await copyText(String(svc.token || ''), '服务令牌已复制至剪贴板');
        if (copied && btn) {
          btn.textContent = '已复制';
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

export function helpTip(text) {
  const clean = String(text || '').trim();
  if (!clean) return '';
  return `<button type="button" class="ops-help-tip" data-ops-tip="${esc(clean)}" aria-label="查看说明" aria-expanded="false">?</button>`;
}

let _helpPopoverEl = null;
let _helpAnchorEl = null;
let _helpPinned = false;
let _helpHoverHideTimer = null;

function _hideHelpPopover() {
  if (_helpHoverHideTimer) {
    clearTimeout(_helpHoverHideTimer);
    _helpHoverHideTimer = null;
  }
  if (_helpAnchorEl) {
    _helpAnchorEl.setAttribute('aria-expanded', 'false');
    _helpAnchorEl = null;
  }
  _helpPinned = false;
  if (_helpPopoverEl) {
    _helpPopoverEl.remove();
    _helpPopoverEl = null;
  }
}

function _showHelpPopover(anchorEl, { pin = false } = {}) {
  const msg = anchorEl && anchorEl.getAttribute('data-ops-tip');
  if (!msg) return;
  if (_helpHoverHideTimer) {
    clearTimeout(_helpHoverHideTimer);
    _helpHoverHideTimer = null;
  }
  if (_helpAnchorEl && _helpAnchorEl !== anchorEl) {
    _helpAnchorEl.setAttribute('aria-expanded', 'false');
  }
  _helpAnchorEl = anchorEl;
  _helpPinned = Boolean(pin);
  anchorEl.setAttribute('aria-expanded', 'true');

  const portal = document.getElementById('ops-portal') || document.body;
  if (!_helpPopoverEl) {
    _helpPopoverEl = document.createElement('div');
    _helpPopoverEl.className = 'ops-help-popover';
    _helpPopoverEl.setAttribute('role', 'tooltip');
    _helpPopoverEl.addEventListener('mouseenter', () => {
      if (_helpHoverHideTimer) {
        clearTimeout(_helpHoverHideTimer);
        _helpHoverHideTimer = null;
      }
    });
    _helpPopoverEl.addEventListener('mouseleave', () => {
      if (!_helpPinned) {
        _helpHoverHideTimer = setTimeout(_hideHelpPopover, 120);
      }
    });
    portal.appendChild(_helpPopoverEl);
  }
  _helpPopoverEl.textContent = msg;

  const rect = anchorEl.getBoundingClientRect();
  const popRect = _helpPopoverEl.getBoundingClientRect();
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 800;
  let left = rect.left + rect.width / 2 - popRect.width / 2;
  left = Math.max(12, Math.min(vw - popRect.width - 12, left));
  let top = rect.bottom + 8;
  if (top + popRect.height > vh - 12 && rect.top - popRect.height - 8 > 12) {
    top = rect.top - popRect.height - 8;
  }
  _helpPopoverEl.style.left = `${Math.round(left)}px`;
  _helpPopoverEl.style.top = `${Math.round(top)}px`;
}

function installGlobalHelpTipController() {
  if (typeof document === 'undefined' || window.__dshOpsHelpTipInstalled) return;
  window.__dshOpsHelpTipInstalled = true;

  document.addEventListener('mouseover', (ev) => {
    const tipBtn = ev.target && ev.target.closest ? ev.target.closest('.ops-help-tip') : null;
    if (!tipBtn) return;
    if (!_helpPinned || _helpAnchorEl === tipBtn) {
      _showHelpPopover(tipBtn, { pin: _helpPinned && _helpAnchorEl === tipBtn });
    }
  });
  document.addEventListener('mouseout', (ev) => {
    const tipBtn = ev.target && ev.target.closest ? ev.target.closest('.ops-help-tip') : null;
    if (!tipBtn || _helpPinned) return;
    const rel = ev.relatedTarget;
    if (rel && ((_helpPopoverEl && _helpPopoverEl.contains(rel)) || tipBtn.contains(rel))) return;
    _helpHoverHideTimer = setTimeout(_hideHelpPopover, 120);
  });
  document.addEventListener('focusin', (ev) => {
    const tipBtn = ev.target && ev.target.closest ? ev.target.closest('.ops-help-tip') : null;
    if (tipBtn) _showHelpPopover(tipBtn, { pin: _helpPinned });
  });
  document.addEventListener('click', (ev) => {
    const tipBtn = ev.target && ev.target.closest ? ev.target.closest('.ops-help-tip') : null;
    if (tipBtn) {
      ev.preventDefault();
      ev.stopPropagation();
      if (_helpPinned && _helpAnchorEl === tipBtn) {
        _hideHelpPopover();
      } else {
        _showHelpPopover(tipBtn, { pin: true });
      }
      return;
    }
    if (_helpPopoverEl && !_helpPopoverEl.contains(ev.target)) {
      _hideHelpPopover();
    }
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && _helpPopoverEl) {
      _hideHelpPopover();
    }
  });
  window.addEventListener('scroll', _hideHelpPopover, true);
}

/**
 * 为搜索框绑定中文输入法（IME）安全的实时检索回调：
 * compositionstart/compositionend 期间绝不触发上层列表刷新，避免吞字与光标丢失。
 */
export function bindLiveSearchInput(inputEl, onCommit, { debounceMs = 100 } = {}) {
  if (!inputEl || typeof onCommit !== 'function') return () => {};
  let composing = false;
  let timer = null;
  let lastVal = String(inputEl.value ?? '');

  const flush = (val, immediate = false) => {
    const next = String(val ?? '');
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (immediate || debounceMs <= 0) {
      if (next !== lastVal || immediate) {
        lastVal = next;
        onCommit(next);
      }
      return;
    }
    timer = setTimeout(() => {
      timer = null;
      const cur = String(inputEl.value ?? '');
      if (cur !== lastVal) {
        lastVal = cur;
        onCommit(cur);
      }
    }, debounceMs);
  };

  const onCompStart = () => {
    composing = true;
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
  };
  const onCompEnd = () => {
    composing = false;
    flush(inputEl.value, true);
  };
  const onInput = (ev) => {
    if (composing || (ev && ev.isComposing)) return;
    flush(inputEl.value, false);
  };
  const onKeyDown = (ev) => {
    if (ev.key === 'Enter' && !composing && !ev.isComposing) {
      ev.preventDefault();
      flush(inputEl.value, true);
    }
  };

  inputEl.addEventListener('compositionstart', onCompStart);
  inputEl.addEventListener('compositionend', onCompEnd);
  inputEl.addEventListener('input', onInput);
  inputEl.addEventListener('keydown', onKeyDown);

  return () => {
    if (timer) clearTimeout(timer);
    inputEl.removeEventListener('compositionstart', onCompStart);
    inputEl.removeEventListener('compositionend', onCompEnd);
    inputEl.removeEventListener('input', onInput);
    inputEl.removeEventListener('keydown', onKeyDown);
  };
}

/**
 * 挂载结构化单列顺序表格编辑器（替代所有“每行一条”裸文本框）。
 */
export function mountListEditor(
  hostEl,
  initialItems = [],
  {
    colLabel = '条目内容',
    addLabel = '添加一行',
    placeholder = '请输入内容',
    emptyText = '暂无条目，点击下方按钮新增',
    maxRows = 50,
    onChange = null,
  } = {}
) {
  if (!hostEl) {
    return { getValues: () => [], setValues: () => {} };
  }
  let items = (Array.isArray(initialItems) ? initialItems : [])
    .map((x) => String(x ?? '').trim())
    .filter(Boolean)
    .slice(0, maxRows);

  const notify = () => {
    if (typeof onChange === 'function') onChange(getValues());
  };

  const getValues = () =>
    Array.from(hostEl.querySelectorAll('input[data-list-row-inp]'))
      .map((inp) => String(inp.value || '').trim())
      .filter(Boolean)
      .slice(0, maxRows);

  const syncDomToItems = () => {
    items = Array.from(hostEl.querySelectorAll('input[data-list-row-inp]'))
      .map((inp) => String(inp.value ?? ''))
      .slice(0, maxRows);
  };

  const paint = () => {
    const rowsHtml = items.length
      ? items
          .map(
            (val, idx) => `
              <tr class="q-row" data-list-row="${idx}">
                <td class="q-col-num q-subtle" style="width:48px;">${idx + 1}</td>
                <td>
                  <input class="q-input" data-list-row-inp="${idx}" value="${esc(val)}" placeholder="${esc(placeholder)}" />
                </td>
                <td class="q-col-actions q-nowrap" style="width:128px;">
                  <div class="q-table-actions">
                    <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-list-up="${idx}" ${idx === 0 ? 'disabled' : ''} title="上移">↑</button>
                    <button type="button" class="q-btn q-btn--ghost q-btn--xs" data-list-dn="${idx}" ${idx === items.length - 1 ? 'disabled' : ''} title="下移">↓</button>
                    <button type="button" class="q-btn q-btn--danger q-btn--xs" data-list-del="${idx}">移除</button>
                  </div>
                </td>
              </tr>
            `
          )
          .join('')
      : `<tr><td colspan="3" class="q-subtle" style="padding:12px;text-align:center;">${esc(emptyText)}</td></tr>`;

    hostEl.innerHTML = `
      <div class="ops-struct-editor">
        <div class="ops-struct-table-wrap">
          <table class="q-table q-table--compact ops-struct-table">
            <thead>
              <tr>
                <th class="q-col-num" style="width:48px;">序号</th>
                <th>${esc(colLabel)}</th>
                <th class="q-col-actions" style="width:128px;">操作</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <button type="button" class="q-btn q-btn--secondary q-btn--xs" data-list-add ${items.length >= maxRows ? 'disabled' : ''}>+ ${esc(addLabel)}</button>
          <span class="q-subtle" style="font-size:12px;">共 ${items.length} 条${maxRows ? `（上限 ${maxRows} 条）` : ''}</span>
        </div>
      </div>
    `;

    hostEl.querySelectorAll('input[data-list-row-inp]').forEach((inp) => {
      inp.addEventListener('input', notify);
      inp.addEventListener('paste', (ev) => {
        const clip = ev.clipboardData && ev.clipboardData.getData('text/plain');
        if (!clip || !clip.includes('\n')) return;
        const lines = clip
          .split(/\r?\n/)
          .map((s) => s.trim())
          .filter(Boolean);
        if (lines.length <= 1) return;
        ev.preventDefault();
        syncDomToItems();
        const idx = Number(inp.getAttribute('data-list-row-inp') || 0);
        items.splice(idx, 1, ...lines);
        items = items.slice(0, maxRows);
        paint();
        notify();
      });
    });

    const addBtn = hostEl.querySelector('[data-list-add]');
    if (addBtn) {
      addBtn.onclick = () => {
        syncDomToItems();
        if (items.length >= maxRows) return;
        items.push('');
        paint();
        const lastInp = hostEl.querySelector(`input[data-list-row-inp="${items.length - 1}"]`);
        if (lastInp) lastInp.focus();
        notify();
      };
    }
    hostEl.querySelectorAll('[data-list-up]').forEach((b) => {
      b.onclick = () => {
        syncDomToItems();
        const idx = Number(b.dataset.listUp);
        if (idx > 0) {
          [items[idx - 1], items[idx]] = [items[idx], items[idx - 1]];
          paint();
          notify();
        }
      };
    });
    hostEl.querySelectorAll('[data-list-dn]').forEach((b) => {
      b.onclick = () => {
        syncDomToItems();
        const idx = Number(b.dataset.listDn);
        if (idx >= 0 && idx < items.length - 1) {
          [items[idx], items[idx + 1]] = [items[idx + 1], items[idx]];
          paint();
          notify();
        }
      };
    });
    hostEl.querySelectorAll('[data-list-del]').forEach((b) => {
      b.onclick = () => {
        syncDomToItems();
        const idx = Number(b.dataset.listDel);
        items.splice(idx, 1);
        paint();
        notify();
      };
    });
  };

  paint();
  return {
    getValues,
    setValues(nextItems) {
      items = (Array.isArray(nextItems) ? nextItems : [])
        .map((x) => String(x ?? '').trim())
        .filter(Boolean)
        .slice(0, maxRows);
      paint();
      notify();
    },
  };
}

/**
 * 挂载结构化 Key/Value 参数表格编辑器（支持已存 ****** 掩码密钥无损保留）。
 */
export function mountKvEditor(
  hostEl,
  initialObj = {},
  {
    keyLabel = '参数名 (Key)',
    valLabel = '参数值 (Value)',
    addLabel = '添加参数行',
    keyPlaceholder = '例如：Authorization',
    valPlaceholder = '参数值',
    emptyText = '暂无配置项',
    preserveMasked = true,
    onChange = null,
  } = {}
) {
  if (!hostEl) {
    return { getObject: () => ({}), setObject: () => {} };
  }

  const normalizeEntries = (obj) => {
    if (!obj || typeof obj !== 'object') return [];
    return Object.entries(obj)
      .filter(([k]) => String(k || '').trim())
      .map(([k, v]) => {
        const isStr = typeof v === 'string';
        const strVal = isStr ? v : JSON.stringify(v);
        const masked = preserveMasked && strVal === '******';
        return {
          key: String(k).trim(),
          val: masked ? '' : strVal,
          masked,
        };
      });
  };

  let rows = normalizeEntries(initialObj);

  const syncDom = () => {
    rows = Array.from(hostEl.querySelectorAll('tr[data-kv-row]')).map((tr) => {
      const kInp = tr.querySelector('input[data-kv-key]');
      const vInp = tr.querySelector('input[data-kv-val]');
      return {
        key: String((kInp && kInp.value) || '').trim(),
        val: String((vInp && vInp.value) ?? ''),
        masked: Boolean(vInp && vInp.dataset.masked === '1' && !String(vInp.value || '').trim()),
      };
    });
  };

  const getObject = () => {
    syncDom();
    const out = {};
    for (const r of rows) {
      if (!r.key) continue;
      if (r.masked && !r.val.trim()) {
        out[r.key] = '******';
      } else {
        out[r.key] = r.val;
      }
    }
    return out;
  };

  const notify = () => {
    if (typeof onChange === 'function') onChange(getObject());
  };

  const paint = () => {
    const bodyHtml = rows.length
      ? rows
          .map(
            (r, idx) => `
              <tr class="q-row" data-kv-row="${idx}">
                <td style="width:38%;">
                  <input class="q-input" data-kv-key="${idx}" value="${esc(r.key)}" placeholder="${esc(keyPlaceholder)}" />
                </td>
                <td>
                  <input
                    class="q-input"
                    data-kv-val="${idx}"
                    data-masked="${r.masked ? '1' : '0'}"
                    value="${esc(r.val)}"
                    placeholder="${esc(r.masked ? '已存密钥（留空保持不变）' : valPlaceholder)}"
                  />
                </td>
                <td class="q-col-actions q-nowrap" style="width:74px;">
                  <button type="button" class="q-btn q-btn--danger q-btn--xs" data-kv-del="${idx}">移除</button>
                </td>
              </tr>
            `
          )
          .join('')
      : `<tr><td colspan="3" class="q-subtle" style="padding:12px;text-align:center;">${esc(emptyText)}</td></tr>`;

    hostEl.innerHTML = `
      <div class="ops-struct-editor">
        <div class="ops-struct-table-wrap">
          <table class="q-table q-table--compact ops-struct-table">
            <thead>
              <tr>
                <th style="width:38%;">${esc(keyLabel)}</th>
                <th>${esc(valLabel)}</th>
                <th class="q-col-actions" style="width:74px;">操作</th>
              </tr>
            </thead>
            <tbody>${bodyHtml}</tbody>
          </table>
        </div>
        <div>
          <button type="button" class="q-btn q-btn--secondary q-btn--xs" data-kv-add>+ ${esc(addLabel)}</button>
        </div>
      </div>
    `;

    hostEl.querySelectorAll('input[data-kv-key], input[data-kv-val]').forEach((inp) => {
      inp.addEventListener('input', () => {
        if (inp.hasAttribute('data-kv-val') && inp.value.trim()) {
          inp.dataset.masked = '0';
        }
        notify();
      });
    });
    const addBtn = hostEl.querySelector('[data-kv-add]');
    if (addBtn) {
      addBtn.onclick = () => {
        syncDom();
        rows.push({ key: '', val: '', masked: false });
        paint();
        const kInp = hostEl.querySelector(`input[data-kv-key="${rows.length - 1}"]`);
        if (kInp) kInp.focus();
        notify();
      };
    }
    hostEl.querySelectorAll('[data-kv-del]').forEach((b) => {
      b.onclick = () => {
        syncDom();
        rows.splice(Number(b.dataset.kvDel), 1);
        paint();
        notify();
      };
    });
  };

  paint();
  return {
    getObject,
    setObject(nextObj) {
      rows = normalizeEntries(nextObj);
      paint();
      notify();
    },
  };
}

/**
 * 晴衡原生单层大模型接口调试抽屉（直打管理端探测接口，展示耗时、命中实例、思考正文与回复文本）。
 */
export function openModelDebugDrawer({ title = '', modelNodeId = '', tierId = '', node = null } = {}) {
  const targetId = String(node?.id || modelNodeId || tierId || '').trim();
  const displayName = String(title || (node?.name ? `模型接口调试 · ${node.name}` : `模型接口调试 · ${targetId}`)).trim();
  openDrawer({
    eyebrow: '模型调试台',
    title: displayName,
    size: 'l',
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;" data-testid="ops-model-debug-drawer">
        <div class="q-field">
          <span class="q-field__label">系统指令（可选）</span>
          <textarea class="q-textarea" id="dbg-llm-sys" rows="2" placeholder="可选系统设定，留空直接发送用户测试消息"></textarea>
        </div>
        <div style="display:grid;grid-template-columns:1fr 140px;gap:12px;align-items:end;">
          <div class="q-field">
            <span class="q-field__label">测试消息 (User Message)</span>
            <textarea class="q-textarea" id="dbg-llm-user" rows="3" placeholder="输入测试指令">请用一句话确认服务在线状态。</textarea>
          </div>
          <div class="q-field">
            <span class="q-field__label">Max Tokens</span>
            <input class="q-input" id="dbg-llm-maxtok" type="number" min="1" max="4096" value="256" />
          </div>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <span class="q-subtle" style="font-size:12px;font-family:var(--q-font-mono);">${esc(node?.upstream || targetId)}</span>
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="dbg-llm-send-btn">发送测试请求</button>
        </div>
        <div id="dbg-llm-result">
          <div class="q-subtle" style="padding:18px;text-align:center;border:1px solid var(--q-line);border-radius:var(--q-r-md);">
            点击「发送测试请求」后在此展示真实响应耗时、命中实例 URL 与原始响应。
          </div>
        </div>
      </div>
    `,
    footerHtml: `<button type="button" class="q-btn q-btn--secondary q-btn--md" id="api-debug-close">关闭</button>`,
    onMount: (root) => {
      const closeBtn = root.querySelector('#api-debug-close');
      if (closeBtn) closeBtn.onclick = closeDrawer;
      const sendBtn = root.querySelector('#dbg-llm-send-btn');
      const resBox = root.querySelector('#dbg-llm-result');
      if (!sendBtn || !resBox) return;
      sendBtn.onclick = async () => {
        const sysTxt = String(root.querySelector('#dbg-llm-sys')?.value || '').trim();
        const userTxt = String(root.querySelector('#dbg-llm-user')?.value || '').trim();
        const maxTok = Math.max(1, Math.min(4096, Number(root.querySelector('#dbg-llm-maxtok')?.value || 256) || 256));
        if (!userTxt) {
          toast('请输入测试消息', 'warn');
          return;
        }
        const messages = [];
        if (sysTxt) messages.push({ role: 'system', content: sysTxt });
        messages.push({ role: 'user', content: userTxt });
        sendBtn.disabled = true;
        sendBtn.textContent = '请求中…';
        const r = await api(`/admin/model-pool/${encodeURIComponent(targetId)}/probe`, {
          method: 'POST',
          body: { messages, max_tokens: maxTok },
        });
        sendBtn.disabled = false;
        sendBtn.textContent = '发送测试请求';
        const d = r.data || {};
        if (!r.ok || !d.ok) {
          resBox.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(d.error || r.error || '请求上游失败')}</div></div>`;
          return;
        }
        const rawJson = JSON.stringify(d, null, 2);
        resBox.innerHTML = `
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <span class="q-tag" data-tone="ok">耗时 ${esc(d.ms ?? 0)} ms</span>
              ${d.hit_url ? `<span class="q-tag">${esc(d.hit_url)}</span>` : ''}
              ${d.usage?.total_tokens ? `<span class="q-tag">Tokens ${esc(d.usage.total_tokens)}</span>` : ''}
            </div>
            ${
              d.reasoning_content
                ? `<div class="ops-card ops-card--subtle" style="padding:10px 12px;"><div class="q-subtle" style="font-size:11.5px;margin-bottom:4px;">思考过程 (reasoning_content)</div><pre style="margin:0;white-space:pre-wrap;font-size:12.5px;color:var(--q-text-2);">${esc(d.reasoning_content)}</pre></div>`
                : ''
            }
            <div class="ops-card" style="padding:12px 14px;">
              <div class="q-subtle" style="font-size:11.5px;margin-bottom:6px;">模型响应</div>
              <pre style="margin:0;white-space:pre-wrap;font-size:13px;line-height:1.55;color:var(--q-text-1);">${esc(d.reply || '')}</pre>
            </div>
            <details class="ops-zero-details">
              <summary><span>查看完整响应 JSON</span></summary>
              <pre style="margin:8px 0 0;max-height:220px;overflow:auto;font-size:12px;font-family:var(--q-font-mono);">${esc(rawJson)}</pre>
            </details>
          </div>
        `;
      };
    },
  });
}

/**
 * 晴衡原生 TypeSafe Jev (/v1/systemone) 双栏结构化概率评估调试抽屉。
 */
export function openJevDebugDrawer({ title = 'System-One (Jev) 在线评估调试', service = null, draftUrl = '' } = {}) {
  const JEV_TEMPLATES = {
    noul: {
      label: '复杂度判别 (noul)',
      state: { user_prompt: '请对比近三年电网设备故障台账，按电压等级汇总重复缺陷并给出整治方案。' },
      questions: {
        needs_deep_reasoning: {
          type: 'noul',
          instructions: '判断该问题是否需要深度多步推理或跨表对比分析（true 表示开启深度思考）',
        },
      },
    },
    choice: {
      label: '意图分诊 (choice)',
      state: { user_prompt: '查一下南岸区变电站上周日巡检未闭环的隐患记录' },
      questions: {
        route_domain: {
          type: 'choice',
          instructions: '判断用户请求所属业务域',
          criteria: {
            technical: '技术故障与运维排查',
            document: '文档整理与规范校核',
            general: '常规办公问答',
          },
        },
      },
    },
    score: {
      label: '风险评分 (score)',
      state: { summary: '配变重过载预警持续 6 小时，尚未落实负荷转供措施。' },
      questions: {
        urgency: {
          type: 'score',
          instructions: '评估处置紧急程度（0.0 到 1.0）',
        },
      },
    },
  };

  const svcUrls = Array.isArray(service?.urls) ? service.urls.filter(Boolean) : [];
  const defaultTargetUrl = String(draftUrl || svcUrls[0] || '').trim();
  const initialJson = JSON.stringify({ state: JEV_TEMPLATES.noul.state, questions: JEV_TEMPLATES.noul.questions }, null, 2);

  openDrawer({
    eyebrow: 'TypeSafe Jev · /v1/systemone',
    title,
    size: 'xl',
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;" data-testid="ops-jev-debug-drawer">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span class="q-subtle" style="font-size:12.5px;">标准输入模版：</span>
            ${Object.entries(JEV_TEMPLATES)
              .map(([k, tpl]) => `<button type="button" class="q-btn q-btn--secondary q-btn--xs" data-jev-tpl="${esc(k)}">${esc(tpl.label)}</button>`)
              .join('')}
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <select class="q-input q-input--sm" id="dbg-jev-mode" style="width:210px;">
              ${svcUrls.length ? '<option value="gateway">经网关调用 (/api/open/v1/decision/evaluate)</option>' : ''}
              <option value="proxy" ${svcUrls.length ? '' : 'selected'}>直连实例端点 (经管理代理)</option>
            </select>
            <button type="button" class="q-btn q-btn--primary q-btn--sm" id="dbg-jev-run-btn">执行概率评估</button>
          </div>
        </div>

        <div id="dbg-jev-url-wrap" style="display:${svcUrls.length ? 'none' : 'flex'};flex-direction:column;gap:4px;">
          <span class="q-field__label">目标 /v1/systemone 完整地址</span>
          <input class="q-input q-input--sm" id="dbg-jev-url-inp" value="${esc(defaultTargetUrl)}" placeholder="http://10.x.x.x:8080/v1/systemone" style="font-family:var(--q-font-mono);" />
        </div>

        <div style="display:grid;grid-template-columns:1.05fr 1fr;gap:14px;align-items:stretch;">
          <div class="ops-card" style="padding:14px;display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;align-items:center;justify-content:space-between;">
              <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">请求体（state + questions）</span>
              <span class="q-subtle" style="font-size:11.5px;font-family:var(--q-font-mono);">POST application/json</span>
            </div>
            <textarea class="q-textarea" id="dbg-jev-payload" rows="16" style="font-family:var(--q-font-mono);font-size:12.5px;line-height:1.5;">${esc(initialJson)}</textarea>
          </div>

          <div class="ops-card" style="padding:14px;display:flex;flex-direction:column;gap:10px;" id="dbg-jev-output">
            <div style="font-size:13px;font-weight:600;color:var(--q-text-1);">结构化评估结果（answers）</div>
            <div class="q-subtle" style="padding:28px 12px;text-align:center;border:1px solid var(--q-line);border-radius:var(--q-r-md);">
              点击右上角「执行概率评估」，右侧将直观呈现每个问题的概率分布与纯 JSON 输出。
            </div>
          </div>
        </div>
      </div>
    `,
    footerHtml: `<button type="button" class="q-btn q-btn--secondary q-btn--md" id="api-debug-close">关闭</button>`,
    onMount: (root) => {
      const closeBtn = root.querySelector('#api-debug-close');
      if (closeBtn) closeBtn.onclick = closeDrawer;
      const modeSel = root.querySelector('#dbg-jev-mode');
      const urlWrap = root.querySelector('#dbg-jev-url-wrap');
      const urlInp = root.querySelector('#dbg-jev-url-inp');
      const payloadTa = root.querySelector('#dbg-jev-payload');
      const outBox = root.querySelector('#dbg-jev-output');
      const runBtn = root.querySelector('#dbg-jev-run-btn');

      modeSel?.addEventListener('change', () => {
        if (urlWrap) urlWrap.style.display = modeSel.value === 'proxy' ? 'flex' : 'none';
      });
      root.querySelectorAll('[data-jev-tpl]').forEach((btn) => {
        btn.onclick = () => {
          const tpl = JEV_TEMPLATES[btn.getAttribute('data-jev-tpl') || 'noul'];
          if (tpl && payloadTa) {
            payloadTa.value = JSON.stringify({ state: tpl.state, questions: tpl.questions }, null, 2);
          }
        };
      });
      if (!runBtn || !outBox || !payloadTa) return;

      runBtn.onclick = async () => {
        let parsed;
        try {
          parsed = JSON.parse(payloadTa.value || '{}');
        } catch (err) {
          toast(`请求体 JSON 格式错误：${err.message}`, 'danger');
          return;
        }
        const mode = modeSel?.value || 'gateway';
        runBtn.disabled = true;
        runBtn.textContent = '评估中…';
        let ok = false;
        let ms = 0;
        let resObj = {};
        let errTxt = '';

        if (mode === 'gateway') {
          const t0 = performance.now();
          try {
            const resp = await fetch(`${BASE}/api/open/v1/decision/evaluate`, {
              method: 'POST',
              credentials: 'same-origin',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(parsed),
            });
            ms = Math.round(performance.now() - t0);
            resObj = await resp.json().catch(() => ({}));
            ok = resp.ok && !resObj.error;
            if (!ok) errTxt = resObj.error || `HTTP ${resp.status}`;
          } catch (err) {
            errTxt = String(err?.message || err);
          }
        } else {
          const targetUrl = String(urlInp?.value || '').trim();
          if (!targetUrl) {
            runBtn.disabled = false;
            runBtn.textContent = '执行概率评估';
            toast('请填写目标 /v1/systemone 地址', 'warn');
            return;
          }
          const r = await api('/admin/api-client/proxy', {
            method: 'POST',
            body: { service_id: service?.id || 'decision', method: 'POST', url: targetUrl, body: parsed },
          });
          ms = Number(r.data?.ms || 0);
          ok = Boolean(r.ok && r.data?.status_code >= 200 && r.data?.status_code < 400);
          if (r.data?.body_json && typeof r.data.body_json === 'object') resObj = r.data.body_json;
          else {
            try {
              resObj = JSON.parse(r.data?.body_text || '{}');
            } catch {
              resObj = { raw: r.data?.body_text || r.error || '' };
            }
          }
          if (!ok) errTxt = resObj.error || r.error || `HTTP ${r.data?.status_code || r.status}`;
        }

        runBtn.disabled = false;
        runBtn.textContent = '执行概率评估';
        if (!ok) {
          outBox.innerHTML = `
            <div style="font-size:13px;font-weight:600;color:var(--q-text-1);">结构化评估结果</div>
            <div class="q-notice" data-tone="danger"><div>${esc(errTxt)}</div></div>
          `;
          return;
        }
        const answers = resObj.answers && typeof resObj.answers === 'object' ? resObj.answers : resObj;
        const cardsHtml = Object.entries(answers)
          .map(([k, v]) => {
            let pctText = '';
            let probNum = null;
            if (typeof v === 'number') {
              probNum = Math.max(0, Math.min(1, v));
              pctText = `${(probNum * 100).toFixed(1)}%`;
            } else if (v && typeof v === 'object') {
              if (typeof v.noul === 'number') {
                probNum = Math.max(0, Math.min(1, v.noul));
                pctText = `noul=${(probNum * 100).toFixed(1)}%`;
              } else if (typeof v.score === 'number') {
                probNum = Math.max(0, Math.min(1, v.score));
                pctText = `score=${probNum.toFixed(3)}`;
              } else if (v.choice) {
                pctText = String(v.choice);
                if (typeof v.confidence === 'number') probNum = Math.max(0, Math.min(1, v.confidence));
              }
            }
            const barW = probNum !== null ? Math.round(probNum * 100) : 0;
            return `
              <div class="ops-card ops-card--subtle" style="padding:10px 12px;display:flex;flex-direction:column;gap:6px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                  <code style="font-size:12.5px;font-weight:600;">${esc(k)}</code>
                  <span class="q-tag" data-tone="brand">${esc(pctText || JSON.stringify(v))}</span>
                </div>
                ${
                  probNum !== null
                    ? `<div style="height:6px;background:var(--q-surface-2);border-radius:999px;overflow:hidden;"><div style="height:100%;width:${barW}%;background:var(--q-brand);"></div></div>`
                    : ''
                }
              </div>
            `;
          })
          .join('');
        outBox.innerHTML = `
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-size:13px;font-weight:600;color:var(--q-text-1);">结构化评估结果 (answers)</span>
            <span class="q-tag" data-tone="ok">${esc(resObj.ms ?? ms)} ms</span>
          </div>
          ${cardsHtml || '<div class="q-subtle">已返回空结果</div>'}
          <pre style="margin:0;flex:1;max-height:220px;overflow:auto;padding:10px;border-radius:var(--q-r-sm);background:var(--q-surface-0);border:1px solid var(--q-line);font-size:12px;font-family:var(--q-font-mono);">${esc(JSON.stringify(resObj, null, 2))}</pre>
        `;
      };
    },
  });
}

/**
 * 晴衡原生单层 HTTP 服务发包调试抽屉（经受控代理 /admin/api-client/proxy 发送并自动代注存储密钥）。
 */
export function openHttpDebugDrawer({ title = '', service = null, serviceId = '', draftUrl = '' } = {}) {
  const sid = String(service?.id || serviceId || '').trim();
  const baseUrl = String(draftUrl || (Array.isArray(service?.urls) ? service.urls[0] : '') || '').trim();
  const healthPath = String(service?.health_path || '/').trim() || '/';
  const displayTitle = String(title || (service?.title ? `HTTP 服务调试 · ${service.title}` : `HTTP 服务调试 · ${sid}`)).trim();

  openDrawer({
    eyebrow: 'HTTP 在线调试台',
    title: displayTitle,
    size: 'l',
    html: `
      <div style="display:flex;flex-direction:column;gap:14px;" data-testid="ops-http-debug-drawer">
        <div style="display:grid;grid-template-columns:120px 1fr auto;gap:8px;align-items:center;">
          <select class="q-input" id="dbg-http-method">
            ${['GET', 'POST', 'PUT', 'PATCH', 'DELETE']
              .map((m) => `<option value="${m}">${m}</option>`)
              .join('')}
          </select>
          <input class="q-input" id="dbg-http-url" value="${esc(baseUrl ? `${baseUrl.replace(/\/+$/, '')}${healthPath.startsWith('/') ? healthPath : '/' + healthPath}` : '')}" placeholder="输入完整测试 URL（自动注入该服务已存鉴权密钥与请求头）" style="font-family:var(--q-font-mono);" />
          <button type="button" class="q-btn q-btn--primary q-btn--md" id="dbg-http-send-btn">发送请求</button>
        </div>

        <details class="ops-adv-fold" style="border:1px solid var(--q-line);border-radius:var(--q-r-md);padding:10px 12px;">
          <summary style="cursor:pointer;font-size:13px;font-weight:600;color:var(--q-text-1);">追加调试请求头 / JSON 请求体</summary>
          <div style="display:flex;flex-direction:column;gap:12px;padding-top:10px;">
            <div class="q-field">
              <span class="q-field__label">临时请求头（可选，与已保存密钥自动合并）</span>
              <div id="dbg-http-hdrs"></div>
            </div>
            <div class="q-field">
              <span class="q-field__label">JSON / 文本请求体（POST/PUT/PATCH 时发送）</span>
              <textarea class="q-textarea" id="dbg-http-body" rows="5" placeholder='{"key": "value"}' style="font-family:var(--q-font-mono);font-size:12.5px;"></textarea>
            </div>
          </div>
        </details>

        <div id="dbg-http-result">
          <div class="q-subtle" style="padding:18px;text-align:center;border:1px solid var(--q-line);border-radius:var(--q-r-md);">
            点击「发送请求」后经平台代理安全发出，并在此展示状态码、耗时、响应头与响应体。
          </div>
        </div>
      </div>
    `,
    footerHtml: `<button type="button" class="q-btn q-btn--secondary q-btn--md" id="api-debug-close">关闭</button>`,
    onMount: (root) => {
      const closeBtn = root.querySelector('#api-debug-close');
      if (closeBtn) closeBtn.onclick = closeDrawer;
      const hdrEditor = mountKvEditor(root.querySelector('#dbg-http-hdrs'), {}, {
        keyLabel: 'Header',
        valLabel: 'Value',
        addLabel: '添加请求头',
        emptyText: '暂无额外请求头',
      });
      const sendBtn = root.querySelector('#dbg-http-send-btn');
      const resBox = root.querySelector('#dbg-http-result');
      if (!sendBtn || !resBox) return;

      sendBtn.onclick = async () => {
        const method = String(root.querySelector('#dbg-http-method')?.value || 'GET').toUpperCase();
        const url = String(root.querySelector('#dbg-http-url')?.value || '').trim();
        const rawBody = String(root.querySelector('#dbg-http-body')?.value || '').trim();
        if (!url) {
          toast('请填写目标请求 URL', 'warn');
          return;
        }
        let bodyPayload = undefined;
        if (rawBody && !['GET', 'HEAD'].includes(method)) {
          try {
            bodyPayload = JSON.parse(rawBody);
          } catch {
            bodyPayload = rawBody;
          }
        }
        sendBtn.disabled = true;
        sendBtn.textContent = '发送中…';
        const r = await api('/admin/api-client/proxy', {
          method: 'POST',
          body: {
            ...(sid ? { service_id: sid } : {}),
            method,
            url,
            headers: hdrEditor.getObject(),
            ...(bodyPayload !== undefined ? { body: bodyPayload } : {}),
          },
        });
        sendBtn.disabled = false;
        sendBtn.textContent = '发送请求';
        const d = r.data || {};
        if (!r.ok) {
          resBox.innerHTML = `<div class="q-notice" data-tone="danger"><div>${esc(d.error || r.error || '代理请求失败')}</div></div>`;
          return;
        }
        const okStatus = Number(d.status_code || 0) >= 200 && Number(d.status_code || 0) < 400;
        const bodyOut = d.body_json !== undefined ? JSON.stringify(d.body_json, null, 2) : String(d.body_text || '');
        resBox.innerHTML = `
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <span class="q-tag" data-tone="${okStatus ? 'ok' : 'danger'}">HTTP ${esc(d.status_code)}</span>
              <span class="q-tag">耗时 ${esc(d.ms ?? 0)} ms</span>
            </div>
            <pre style="margin:0;max-height:320px;overflow:auto;padding:12px;border-radius:var(--q-r-md);background:var(--q-surface-0);border:1px solid var(--q-line);font-size:12.5px;font-family:var(--q-font-mono);white-space:pre-wrap;">${esc(bodyOut || '(空响应体)')}</pre>
          </div>
        `;
      };
    },
  });
}

/**
 * 统一调试入口分发：按资源形态拉起对应的晴衡原生单层调试抽屉（零套娃 iframe）。
 */
export function openApiDebuggerDrawer({ title = '', serviceId = '', modelNodeId = '', service = null, node = null, kind = '', draftUrl = '' } = {}) {
  const sid = String(service?.id || serviceId || '').trim();
  const nid = String(node?.id || modelNodeId || '').trim();
  if (kind === 'model' || nid) {
    return openModelDebugDrawer({ title, modelNodeId: nid, node });
  }
  if (kind === 'jev' || sid === 'decision') {
    return openJevDebugDrawer({ title: title || 'System-One (Jev) 在线评估调试', service, draftUrl });
  }
  return openHttpDebugDrawer({ title, service, serviceId: sid, draftUrl });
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
let cachedOpsAlerts = [];

export function updateOpsAlerts(alerts) {
  if (!Array.isArray(alerts)) return;
  cachedOpsAlerts = alerts;
  const view = document.getElementById('ops-view');
  const contentEl = document.querySelector('.ops-content') || (view ? view.parentElement : null);
  if (!contentEl) return;
  let slot = document.getElementById('ops-proactive-alerts');
  if (!slot) {
    slot = document.createElement('div');
    slot.id = 'ops-proactive-alerts';
    slot.className = 'ops-alerts-stack';
    contentEl.insertBefore(slot, contentEl.firstChild);
  }
  if (!alerts.length) {
    slot.hidden = true;
    slot.replaceChildren();
    return;
  }
  slot.hidden = false;
  slot.innerHTML = alerts
    .map((a) => {
      const tone = a.level === 'danger' ? 'danger' : 'warn';
      const prefix = a.level === 'danger' ? '紧急运维告警' : '容量与证书预警';
      return `<div class="q-notice" data-tone="${tone}" data-alert-code="${esc(a.code || '')}"><div><b>${prefix}：</b>${esc(a.message || '')}</div></div>`;
    })
    .join('');
}

export function updateGlobalHealth(services, alerts) {
  if (Array.isArray(alerts)) {
    updateOpsAlerts(alerts);
  }
  if (!Array.isArray(services)) return;
  cachedHealthServices = services;
  const pill = document.getElementById('ops-global-health-pill');
  const txt = document.getElementById('ops-global-health-text');
  if (!pill || !txt) return;
  const unhealthy = services.filter((s) => !s.ok && !s.optional);
  const totalIssues = unhealthy.length + cachedOpsAlerts.length;
  pill.dataset.tone = totalIssues > 0 ? 'warn' : 'ok';
  txt.textContent = totalIssues > 0 ? `${totalIssues} 项服务或容量待关注` : '系统服务正常';
}

export async function refreshGlobalHealth() {
  const r = await api('/admin/health');
  if (r.ok && r.data) {
    if (Array.isArray(r.data.ops_alerts)) {
      updateOpsAlerts(r.data.ops_alerts);
    }
    if (Array.isArray(r.data.services)) {
      updateGlobalHealth(r.data.services);
    }
  }
  return cachedHealthServices;
}

export async function refreshOpsAlerts() {
  const r = await api('/admin/stats/usage?days=30');
  if (r.ok && r.data && Array.isArray(r.data.ops_alerts)) {
    updateOpsAlerts(r.data.ops_alerts);
    updateGlobalHealth(cachedHealthServices);
  }
  return cachedOpsAlerts;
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
            <td class="q-nowrap">
              <span class="q-status" data-tone="${tone}">
                <i class="q-status__dot"></i>
                <span>${stText}</span>
              </span>
            </td>
            <td class="q-col-num q-subtle">${esc(msText)}</td>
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
                <th class="q-col-num" style="width:110px;">响应延迟</th>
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
  overview: { title: '运行总览', render: renderOverview },
  resources: { title: '服务与模型', render: renderExternal },
  orchestration: { title: '路由与编排', render: renderModels },
  catalog: {
    title: '能力目录',
    render: (view, tools, opts = {}) => renderCatalog(view, tools, { excludeMirrors: true, ...opts }),
  },
  users: { title: '人员与权限', render: renderUsers },
  audit: { title: '操作审计', render: renderAudit },
  infra: { title: '运维与安全', render: renderMonitoring },
};

const LEGACY_PANEL_MAP = {
  users: { panel: 'users', opts: { tab: 'list' } },
  quotas: { panel: 'users', opts: { tab: 'quotas' } },
  mirrors: { panel: 'infra', opts: { section: 'mirrors' } },
  catalog: { panel: 'catalog', opts: {} },
  models: { panel: 'orchestration', opts: {} },
  external: { panel: 'resources', opts: {} },
  services: { panel: 'resources', opts: {} },
  feedback: { panel: 'infra', opts: { section: 'feedback' } },
  logs: { panel: 'infra', opts: { section: 'logs' } },
  diagnostics: { panel: 'infra', opts: { section: 'logs' } },
  governance: { panel: 'infra', opts: { section: 'logs' } },
  security: { panel: 'infra', opts: { section: 'security' } },
  audit: { panel: 'audit', opts: {} },
};

const SUB_ROUTE_MAP = {
  'operations/catalog': { panel: 'catalog', opts: {} },
  'operations/external': { panel: 'resources', opts: {} },
  'operations/services': { panel: 'resources', opts: {} },
  'operations/models': { panel: 'orchestration', opts: {} },
  'monitoring/feedback': { panel: 'infra', opts: { section: 'feedback' } },
  'monitoring/logs': { panel: 'infra', opts: { section: 'logs' } },
  'monitoring/security': { panel: 'infra', opts: { section: 'security' } },
  'monitoring/mirrors': { panel: 'infra', opts: { section: 'mirrors' } },
  'monitoring/audit': { panel: 'audit', opts: {} },
  'foundation/users': { panel: 'users', opts: { tab: 'list' } },
  'foundation/quotas': { panel: 'users', opts: { tab: 'quotas' } },
  'foundation/mirrors': { panel: 'infra', opts: { section: 'mirrors' } },
  'infra/feedback': { panel: 'infra', opts: { section: 'feedback' } },
  'infra/logs': { panel: 'infra', opts: { section: 'logs' } },
  'infra/diagnostics': { panel: 'infra', opts: { section: 'logs' } },
  'infra/security': { panel: 'infra', opts: { section: 'security' } },
  'infra/mirrors': { panel: 'infra', opts: { section: 'mirrors' } },
  'users/list': { panel: 'users', opts: { tab: 'list' } },
  'users/by_capability': { panel: 'users', opts: { tab: 'by_capability' } },
  'users/quotas': { panel: 'users', opts: { tab: 'quotas' } },
};

function buildCanonicalHashPath(key, opts = {}) {
  if (key === 'resources' || key === 'orchestration' || key === 'catalog') {
    const tab = String(opts.tab || '').trim();
    return tab && tab !== 'all' ? `${key}/${tab}` : key;
  }
  if (key === 'users') {
    const tab = String(opts.tab || '').trim();
    if (tab === 'quotas' || tab === 'by_capability') return `users/${tab}`;
    return 'users';
  }
  if (key === 'infra') {
    const sec = String(opts.section || opts.tab || 'feedback').trim();
    if (sec === 'logs' || sec === 'security' || sec === 'mirrors') return `infra/${sec}`;
    return 'infra';
  }
  if (key === 'audit') return 'audit';
  return 'overview';
}

function resolvePanelTarget(panelKey, opts = {}) {
  const cleanKey = String(panelKey || '').trim().replace(/^#+/, '').replace(/^\/+|\/+$/g, '');
  if (cleanKey === 'operations') {
    const sec = String(opts.section || 'catalog').trim();
    if (sec === 'models' || sec === 'orchestration') return { key: 'orchestration', mergedOpts: { ...opts } };
    if (sec === 'services' || sec === 'external' || sec === 'resources') return { key: 'resources', mergedOpts: { ...opts } };
    return { key: 'catalog', mergedOpts: { ...opts } };
  }
  if (cleanKey === 'foundation') {
    const sec = String(opts.section || opts.tab || 'users').trim();
    if (sec === 'mirrors') return { key: 'infra', mergedOpts: { ...opts, section: 'mirrors' } };
    if (sec === 'quotas') return { key: 'users', mergedOpts: { ...opts, tab: 'quotas' } };
    return { key: 'users', mergedOpts: { tab: 'list', ...opts } };
  }
  if (cleanKey === 'monitoring') {
    const sec = String(opts.section || opts.tab || 'feedback').trim();
    if (sec === 'audit') return { key: 'audit', mergedOpts: { ...opts } };
    return { key: 'infra', mergedOpts: { ...opts, section: sec } };
  }
  if (SUB_ROUTE_MAP[cleanKey]) {
    return {
      key: SUB_ROUTE_MAP[cleanKey].panel,
      mergedOpts: { ...SUB_ROUTE_MAP[cleanKey].opts, ...opts },
    };
  }
  const slashIdx = cleanKey.indexOf('/');
  if (slashIdx > 0) {
    const head = cleanKey.slice(0, slashIdx);
    const tail = cleanKey.slice(slashIdx + 1);
    if (PANELS[head]) {
      const merged = head === 'infra' ? { section: tail, ...opts } : { tab: tail, ...opts };
      return { key: head, mergedOpts: merged };
    }
  }
  if (PANELS[cleanKey]) {
    return { key: cleanKey, mergedOpts: opts };
  }
  if (LEGACY_PANEL_MAP[cleanKey]) {
    return {
      key: LEGACY_PANEL_MAP[cleanKey].panel,
      mergedOpts: { ...LEGACY_PANEL_MAP[cleanKey].opts, ...opts },
    };
  }
  return {
    key: 'overview',
    mergedOpts: opts,
  };
}

let currentPanel = 'overview';
let currentRouteHash = '';
let switchSeq = 0;

export function syncSubTabHash(hashPath, { push = true } = {}) {
  const clean = String(hashPath || '').replace(/^#+/, '');
  if (!clean) return;
  const nextHash = `#${clean}`;
  currentRouteHash = nextHash;
  if (location.hash !== nextHash) {
    if (push) history.pushState(null, '', nextHash);
    else history.replaceState(null, '', nextHash);
  }
}

export function buildPanelSkeletonHtml() {
  return `
    <div class="ops-skeleton-wrap" aria-busy="true" aria-label="正在加载模块内容">
      <div class="ops-skeleton-metrics">
        <div class="ops-skeleton-card">
          <span class="q-skeleton" style="height:13px;width:48%;"></span>
          <span class="q-skeleton" style="height:26px;width:62%;"></span>
          <span class="q-skeleton" style="height:12px;width:76%;"></span>
        </div>
        <div class="ops-skeleton-card">
          <span class="q-skeleton" style="height:13px;width:42%;"></span>
          <span class="q-skeleton" style="height:26px;width:54%;"></span>
          <span class="q-skeleton" style="height:12px;width:70%;"></span>
        </div>
        <div class="ops-skeleton-card">
          <span class="q-skeleton" style="height:13px;width:50%;"></span>
          <span class="q-skeleton" style="height:26px;width:48%;"></span>
          <span class="q-skeleton" style="height:12px;width:72%;"></span>
        </div>
        <div class="ops-skeleton-card">
          <span class="q-skeleton" style="height:13px;width:44%;"></span>
          <span class="q-skeleton" style="height:26px;width:58%;"></span>
          <span class="q-skeleton" style="height:12px;width:66%;"></span>
        </div>
      </div>
      <div class="ops-skeleton-card">
        <span class="q-skeleton" style="height:16px;width:30%;"></span>
        <span class="q-skeleton" style="height:34px;width:100%;"></span>
        <span class="q-skeleton" style="height:34px;width:100%;"></span>
        <span class="q-skeleton" style="height:34px;width:92%;"></span>
      </div>
    </div>
  `;
}

export async function switchPanel(panelKey, opts = {}) {
  const { fromHistory = false, pushHistory = false, ...restOpts } = opts || {};
  const { key, mergedOpts } = resolvePanelTarget(panelKey, restOpts);
  currentPanel = key;
  const mySeq = ++switchSeq;

  const hasSubHint =
    Boolean(mergedOpts.section) ||
    Boolean(mergedOpts.tab) ||
    String(panelKey || '').includes('/') ||
    Boolean(LEGACY_PANEL_MAP[String(panelKey || '').replace(/^#+/, '')]);
  const targetHashPath =
    key === 'overview'
      ? 'overview'
      : hasSubHint
        ? buildCanonicalHashPath(key, mergedOpts)
        : key;
  syncSubTabHash(targetHashPath, { push: Boolean(pushHistory && !fromHistory && currentRouteHash) });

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
  panelView.innerHTML = buildPanelSkeletonHtml();
  const panelTools = document.createElement('div');
  panelTools.style.display = 'contents';
  view.replaceChildren(panelView);
  if (toolsEl) toolsEl.replaceChildren(panelTools);

  await PANELS[key].render(panelView, panelTools, mergedOpts);
  if (mySeq !== switchSeq) return;
}

if (!window.__dshOpsKeydownInstalled) {
  window.__dshOpsKeydownInstalled = true;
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
}

export async function openSystemSettingsModal() {
  const r = await api('/admin/system-settings', { noCache: true });
  const d = (r.ok && (r.data?.settings || r.data)) || {};
  const ann = d.announcement && typeof d.announcement === 'object' ? d.announcement : {};
  const caAvail = Boolean(d.tls_ca_available);

  openModal({
    title: '平台全局品牌、顶栏公告与策略设置',
    size: 'm',
    html: `
      <form id="ops-sys-settings-form" style="display:flex;flex-direction:column;gap:14px;">
        <div style="display:grid;grid-template-columns:1fr 180px;gap:12px;">
          <div class="q-field">
            <label class="q-field__label">平台产品品牌名称</label>
            <input class="q-input" name="product_name" value="${esc(d.product_name || '渝电小信')}" required />
          </div>
          <div class="q-field">
            <label class="q-field__label">个人资料库配额 (MB)</label>
            <input class="q-input" type="number" min="50" max="102400" name="library_quota_mb" value="${esc(d.library_quota_mb ?? 2048)}" required />
          </div>
        </div>
        <div class="q-field">
          <label class="q-field__label">登录页提示语（可选）</label>
          <input class="q-input" name="login_notice" value="${esc(d.login_notice || '')}" placeholder="例如：请使用国网统一身份域账号登录" />
        </div>
        <div class="ops-card ops-card--subtle" style="padding:14px 16px;display:flex;flex-direction:column;gap:10px;">
          <label style="display:flex;align-items:center;justify-content:space-between;gap:10px;cursor:pointer;">
            <span style="font-size:13.5px;font-weight:600;color:var(--q-text-1);">开启全站可关闭顶栏通知公告</span>
            <input type="checkbox" name="ann_enabled" ${ann.enabled ? 'checked' : ''} />
          </label>
          <div style="display:grid;grid-template-columns:140px 1fr;gap:10px;">
            <div class="q-field">
              <label class="q-field__label">公告提示级别</label>
              <select class="q-input" name="ann_level">
                <option value="info" ${(ann.level || 'info') === 'info' ? 'selected' : ''}>常规通知</option>
                <option value="warn" ${ann.level === 'warn' ? 'selected' : ''}>重要提醒</option>
              </select>
            </div>
            <div class="q-field">
              <label class="q-field__label">公告正文（更新内容后员工端将自动重新展示一次）</label>
              <input class="q-input" name="ann_message" value="${esc(ann.message || '')}" placeholder="例如：本周五 22:00-23:00 进行模型节点扩容，在线会话不受影响" />
            </div>
          </div>
        </div>
        ${
          caAvail
            ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;border-radius:var(--q-r-md);background:var(--q-surface-1);border:1px solid var(--q-line);">
                <span class="q-subtle">已检测到内网自签根证书就绪，终端浏览器导入后可消除 HTTPS 证书警告：</span>
                <a class="q-btn q-btn--secondary q-btn--sm" href="${BASE}/api/public/root-ca.crt" download>下载内网根证书 (.crt)</a>
              </div>`
            : ''
        }
        <div style="display:flex;justify-content:flex-end;gap:8px;padding-top:4px;">
          <button type="button" class="q-btn q-btn--ghost q-btn--md" id="sys-set-cancel">取消</button>
          <button type="submit" class="q-btn q-btn--primary q-btn--md" id="sys-set-save">保存全局设置</button>
        </div>
      </form>
    `,
    onMount: (el) => {
      el.querySelector('#sys-set-cancel').onclick = closeModal;
      el.querySelector('#ops-sys-settings-form').onsubmit = async (ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.target);
        const pName = String(fd.get('product_name') || '渝电小信').trim() || '渝电小信';
        const annMsg = String(fd.get('ann_message') || '').trim();
        const annOn = Boolean(fd.get('ann_enabled')) && Boolean(annMsg);
        const saveBtn = el.querySelector('#sys-set-save');
        if (saveBtn) saveBtn.disabled = true;
        const resp = await api('/admin/system-settings', {
          method: 'PUT',
          body: {
            product_name: pName,
            library_quota_mb: Number(fd.get('library_quota_mb') || 2048),
            login_notice: String(fd.get('login_notice') || '').trim(),
            announcement: {
              enabled: annOn,
              level: String(fd.get('ann_level') || 'info'),
              message: annMsg,
              dismissible: true,
            },
          },
        });
        if (saveBtn) saveBtn.disabled = false;
        if (!resp.ok) {
          toast(resp.error || '保存系统设置失败', 'danger');
          return;
        }
        syncOpsProductBrand(pName);
        closeModal();
        toast('全局品牌与公告设置已即时生效');
      };
    },
  });
}

async function boot() {
  applyOpsTheme(readOpsTheme());
  installGlobalHelpTipController();

  document.getElementById('ops-btn-theme-toggle')?.addEventListener('click', () => {
    const next = readOpsTheme() === 'dark' ? 'light' : 'dark';
    applyOpsTheme(next, { persist: true });
  });
  window.addEventListener('storage', (ev) => {
    if (ev.key === OPS_THEME_KEY || ev.key === SHARED_THEME_KEY) {
      applyOpsTheme(readOpsTheme());
    }
  });

  document.getElementById('ops-global-health-pill')?.addEventListener('click', () => {
    openGlobalHealthDrawer();
  });
  document.getElementById('ops-btn-sys-settings')?.addEventListener('click', () => {
    void openSystemSettingsModal();
  });

  document.getElementById('ops-nav')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.ops-nav__item');
    if (!btn) return;
    const panel = btn.dataset.panel;
    if (panel) {
      void switchPanel(panel, { pushHistory: true });
    }
  });

  window.addEventListener('hashchange', () => {
    const curHash = location.hash || '';
    if (!curHash || curHash === currentRouteHash) return;
    void switchPanel(curHash.slice(1), { fromHistory: true });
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
    if (u.product_name) {
      syncOpsProductBrand(u.product_name);
    }
  }

  void refreshGlobalHealth();
  void refreshOpsAlerts();
  const initialHash = (location.hash || '').slice(1);
  await switchPanel(initialHash || currentPanel, { fromHistory: true });
}

if (typeof window !== 'undefined' && !window.__dshOpsBooted) {
  window.__dshOpsBooted = true;
  void boot();
}
