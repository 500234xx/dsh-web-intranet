import { resolveProductName, stripPtcSuffix } from '@dsh-web/ui';

export { resolveProductName };

export const PBASE = '/services/platform';
export const PANEL_ID = 'dsh-web-market';
export const MEETINGS_PANEL_ID = 'dsh-web-market.meetings';
export const NS = 'dsh-web-market';

export const DEFAULT_PRESETS = [
  {
    presetId: 'standard',
    title: '通用助手',
    avatar: '通',
    avatarChar: '通',
    roleTitle: '综合问答、资料检索、公文排版、PPT 与数据分析',
    description:
      '面向日常综合办公的全能默认主助手：一站承接知识库检索、公文写作与国标排版、PPT 制作美化、Excel 对账与 SQL 统计、PDF 抽表与多模态识图生图。',
    starterPrompts: [
      '帮我起草一份工作推进情况汇报材料，并生成 GB/T 9704 标准排版 Word',
      '根据资料库里的总结材料，生成一套结构清晰、可编辑的 16:9 汇报 PPT',
      '帮我对比核验新旧两份 Excel 台账，输出高亮差异与异常明细工作簿',
      '帮我检索资料库和公司公共知识库里关于迎峰度夏的相关要求',
    ],
    skills: [
      'skill-platform-help',
      'skill-multimodal-studio',
      'skill-sgcc-writing',
      'skill-sgcc-word',
      'skill-excel-reconcile',
      'skill-pdf-toolkit',
      'skill-chart-report',
    ],
    mcps: ['platform', 'mcp-pdf', 'mcp-sqlite', 'mcp-fetch', 'mcp-time'],
    playwright: false,
    systemAgent: true,
    source: 'system',
    order: 0,
  },
];

export function resolveMcpFormTag(item) {
  const spec = (item && item.spec) || {};
  const id = String((item && item.item) || '').trim();
  const rawUrl = String((spec.mcp && spec.mcp.url) || spec.url || '').trim();
  if (
    id.startsWith('open-svc-') ||
    spec.mode === 'http_compile' ||
    (spec.mcp && spec.mcp.mode === 'http_compile') ||
    spec.service_id ||
    rawUrl.includes('/api/workshop/mcp-bridge/')
  ) {
    return 'HTTP 转 MCP';
  }
  const transport = String((spec.mcp && spec.mcp.transport) || spec.transport || '').toLowerCase();
  if (transport === 'stdio' || (spec.mcp && spec.mcp.command) || spec.command) {
    return 'stdio';
  }
  if (transport === 'sse') {
    return 'SSE';
  }
  return 'Streamable HTTP';
}

export function resolveCapabilityChar(rawTitle, fallback = '能') {
  const s = String(rawTitle || '').trim();
  if (!s) return fallback;
  const cjk = s.match(/[\u4e00-\u9fa5]/);
  if (cjk) return cjk[0];
  const alpha = s.match(/[A-Za-z]/);
  if (alpha) return alpha[0].toUpperCase();
  return s.slice(0, 1) || fallback;
}

export function resolveEmployeeChar(meta) {
  if (!meta) return '通';
  const pid = meta.presetId ? stripPtcSuffix(meta.presetId) : '';
  if (pid === 'cordis') return '研';
  const title = String(meta.title || '').trim();
  const explicit = String(
    meta.avatarChar || (meta.preset && meta.preset.avatarChar) || meta.avatar || '',
  ).trim();
  const explicitChar = explicit.slice(0, 1);
  if (explicitChar && explicitChar !== '稽' && !/^[0-9_@.-]$/.test(explicitChar)) {
    return explicitChar;
  }
  if (pid === 'standard' || meta.item === 'preset-standard') return '通';
  return resolveCapabilityChar(title, '专');
}

export function systemAssistantCatalogItem(presets = DEFAULT_PRESETS) {
  const preset = (presets || []).find((p) => p && p.presetId === 'standard');
  if (!preset) return null;
  return {
    item: preset.item || 'preset-standard',
    category: 'preset',
    title: preset.title,
    description: preset.description,
    enabled: true,
    systemAgent: true,
    spec: preset,
  };
}

export function withSystemAssistant(items, presets = DEFAULT_PRESETS) {
  const list = Array.isArray(items) ? items : [];
  const assistant = systemAssistantCatalogItem(presets);
  if (!assistant) return list;
  const fallbackSpec = assistant.spec || {};
  let matchedRow = null;
  const rest = [];
  for (const it of list) {
    if (!it) continue;
    let rawSpec = it.spec || {};
    if (typeof rawSpec === 'string') {
      try {
        rawSpec = JSON.parse(rawSpec || '{}');
      } catch {
        rawSpec = {};
      }
    }
    const inner =
      rawSpec && rawSpec.preset && typeof rawSpec.preset === 'object'
        ? { ...rawSpec, ...rawSpec.preset }
        : rawSpec || {};
    const pid = inner.presetId || '';
    const isStandard =
      it.item === 'preset-standard' || it.item === 'standard' || pid === 'standard';
    if (isStandard && !matchedRow) {
      const mergedSpec = {
        ...fallbackSpec,
        ...inner,
        presetId: 'standard',
        title: String(it.title || inner.title || fallbackSpec.title || '通用助手').trim(),
        description: String(
          it.description || inner.description || fallbackSpec.description || '',
        ).trim(),
        roleTitle: String(inner.roleTitle || fallbackSpec.roleTitle || '').trim(),
        avatarChar:
          String(inner.avatarChar || inner.avatar || fallbackSpec.avatarChar || '通')
            .trim()
            .slice(0, 1) || '通',
        starterPrompts:
          Array.isArray(inner.starterPrompts) && inner.starterPrompts.length > 0
            ? inner.starterPrompts
            : fallbackSpec.starterPrompts,
        systemPrompt: inner.systemPrompt || inner.prompt || fallbackSpec.systemPrompt || '',
        skills:
          Array.isArray(inner.skills) && inner.skills.length > 0
            ? inner.skills
            : fallbackSpec.skills,
        mcps:
          Array.isArray(inner.mcps) && inner.mcps.length > 0 ? inner.mcps : fallbackSpec.mcps,
        playwright:
          typeof inner.playwright === 'boolean' ? inner.playwright : Boolean(fallbackSpec.playwright),
        ptcEnabled: Boolean(inner.ptcEnabled ?? inner.ptc_enabled ?? it.ptc_enabled),
      };
      matchedRow = {
        ...assistant,
        ...it,
        item: it.item || 'preset-standard',
        category: 'preset',
        title: mergedSpec.title,
        description: mergedSpec.description,
        ptc_enabled: mergedSpec.ptcEnabled,
        enabled: true,
        systemAgent: true,
        spec: mergedSpec,
      };
    } else {
      rest.push(it);
    }
  }
  return matchedRow ? [matchedRow, ...rest] : [assistant, ...rest];
}

const HIDDEN_BASELINE_TOOL_IDS = new Set([
  'skill-platform-help',
  'mcp-time',
  'office',
  'office-docx',
  'office-xlsx',
  'office-pptx',
  'office-pdf',
]);

const BUILTIN_TOOL_SHORT_LABELS = {
  'skill-multimodal-studio': '识图与生图',
  'skill-sgcc-writing': '公文写作',
  'skill-sgcc-word': '国标 Word',
  'skill-chart-report': '统计图表',
  'skill-excel-reconcile': 'Excel 对账',
  'skill-pdf-toolkit': 'PDF 拆页抽表',
  'sgcc-intranet-mail': '内网邮箱',
  'skill-dsh-intranet-spec': '内网扩展规范',
  platform: '资料库检索',
  'mcp-fetch': '网页读取',
  'mcp-pdf': 'PDF 读表',
  'mcp-sqlite': 'SQL 统计',
  browser: '网页操作',
};

const PRESET_WORKBENCH_PLUGINS = {
  standard: [
    ['dsh-univer-office', '在线文档表格'],
    ['dsh-ppt', 'PPT 演示工作台'],
  ],
};

export function resolvePresetToolBadges(
  presetMeta,
  { skills = [], mcps = [], workbenchPluginIds = [] } = {},
) {
  if (!presetMeta || typeof presetMeta !== 'object') return [];
  const pid = stripPtcSuffix(presetMeta.presetId || 'standard');
  const fallback = DEFAULT_PRESETS.find((d) => d.presetId === pid) || null;
  const skillTitleMap = new Map();
  for (const s of skills || []) {
    if (s && s.id) skillTitleMap.set(s.id, String(s.title || s.id).trim());
  }
  const mcpTitleMap = new Map();
  for (const m of mcps || []) {
    if (m && m.id) mcpTitleMap.set(m.id, String(m.title || m.id).trim());
  }

  const out = [];
  const seen = new Set();
  const pushLabel = (raw) => {
    const label = String(raw || '').trim();
    if (!label || seen.has(label)) return;
    seen.add(label);
    out.push(label);
  };

  const presetSkills = Array.isArray(presetMeta.skills) && presetMeta.skills.length > 0
    ? presetMeta.skills
    : (fallback && fallback.skills) || [];
  const presetMcps = Array.isArray(presetMeta.mcps) && presetMeta.mcps.length > 0
    ? presetMeta.mcps
    : (fallback && fallback.mcps) || [];

  // 1. 优先呈现该角色主打的已启用工作台插件工具（如 PPT 演示工作台、思维导图、国标纠错留痕、待办清单等）
  const activePluginSet =
    Array.isArray(workbenchPluginIds) && workbenchPluginIds.length > 0
      ? new Set(workbenchPluginIds)
      : null;
  for (const [pluginId, label] of PRESET_WORKBENCH_PLUGINS[pid] || []) {
    if (!activePluginSet || activePluginSet.has(pluginId)) {
      pushLabel(label);
    }
  }

  // 2. 呈现该数字员工绑定的专属技能（自动过滤全员基础帮助技能，优先用平实中文短名）
  for (const sid of presetSkills) {
    if (!sid || HIDDEN_BASELINE_TOOL_IDS.has(sid)) continue;
    pushLabel(BUILTIN_TOOL_SHORT_LABELS[sid] || skillTitleMap.get(sid) || sid);
  }

  // 3. 呈现该数字员工绑定的 MCP 连接器
  for (const mid of presetMcps) {
    if (!mid || HIDDEN_BASELINE_TOOL_IDS.has(mid)) continue;
    if (mid === 'platform' && pid !== 'standard' && out.length >= 2) continue;
    pushLabel(BUILTIN_TOOL_SHORT_LABELS[mid] || mcpTitleMap.get(mid) || mid);
  }

  // 4. 若该数字员工默认开启受控浏览器，显式标注「网页操作」
  if (presetMeta.playwright) {
    pushLabel('网页操作');
  }

  return out;
}
