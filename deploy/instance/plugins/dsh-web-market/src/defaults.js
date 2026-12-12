import { resolveProductName, stripPtcSuffix } from '@dsh-web/ui';

export { resolveProductName };

export const PBASE = '/services/platform';
export const PANEL_ID = 'dsh-web-market';
export const NS = 'dsh-web-market';

export const DEFAULT_PRESETS = [
  {
    presetId: 'standard',
    title: '通用助手',
    avatar: '通',
    avatarChar: '通',
    roleTitle: '日常综合问答、资料知识检索、多模态与跨界协作',
    description:
      '面向日常综合问答、资料与公司知识库检索、多模态识图生图及受控网页查询的兜底全能主助手。',
    starterPrompts: [
      '帮我检索资料库和公司公共知识库里关于迎峰度夏的相关要求',
      '把下面零散信息快速提炼成一看就懂的核心结论与行动要点',
      '帮我识别这张票据/截图里的关键信息并整理成结构化清单',
      '渝电小信的共享资料库、多人协同和工具箱怎么用？',
    ],
    skills: ['skill-platform-help', 'skill-multimodal-studio'],
    mcps: ['platform', 'mcp-fetch', 'mcp-time'],
    playwright: false,
    systemAgent: true,
    source: 'system',
    order: 0,
  },
  {
    presetId: 'writing',
    item: 'preset-writing',
    title: '公文与材料助手',
    avatar: '文',
    avatarChar: '文',
    roleTitle: '公文起草、汇报材料、国标排版、去 AI 味、合稿与翻译',
    description:
      '专注公文通知与汇报材料起草、GB/T 9704 国标排版审校与红字修订留痕、去 AI 味逻辑体检、多部门分稿一键合册及专业术语翻译。',
    starterPrompts: [
      '帮我起草一份工作推进情况汇报材料，并生成标准排版 Word',
      '把下面几段零散素材整合润色成去 AI 味、条理清晰的正式通知',
      '按 GB/T 9704 国标检查这份 Word 公文版式并输出红字修订留痕稿',
      '把多份部门分稿合并成一份带自动目录的汇编 Word 文档',
    ],
    skills: ['skill-platform-help', 'skill-sgcc-writing', 'skill-sgcc-word'],
    mcps: ['platform', 'mcp-pdf', 'mcp-time'],
    playwright: false,
    source: 'builtin',
    order: 10,
  },
  {
    presetId: 'slides',
    item: 'preset-slides',
    title: 'PPT 与导图助手',
    avatar: '演',
    avatarChar: '演',
    roleTitle: 'PPT 汇报策划美化、离线放映、思维导图与图转台账',
    description:
      '专注工作汇报 PPT 策划生成、既有演示文稿导入改稿与美化、离线 HTML 放映、高清统计插图配图，以及思维导图编辑与一键转 Excel 推进台账。',
    starterPrompts: [
      '根据我提供的提纲，生成一套结构清晰、可编辑的 16:9 工作汇报 PPT',
      '帮我美化并重构这份已有 PPT，提炼每页核心结论并配统计图表',
      '把这份方案梳理成可编辑思维导图，再一键转成 Excel 推进台账',
      '基于资料库里的总结材料，先给出一套 10 页汇报 PPT 分镜大纲',
    ],
    skills: ['skill-platform-help', 'skill-sgcc-pptx', 'skill-chart-report'],
    mcps: ['platform', 'mcp-time'],
    playwright: false,
    source: 'builtin',
    order: 20,
  },
  {
    presetId: 'data',
    item: 'preset-data',
    title: '表格与数据助手',
    avatar: '数',
    avatarChar: '数',
    roleTitle: 'Excel 双表对账、SQL 统计分析、PDF 抽表与高清制图',
    description:
      '专注 Excel/CSV 双表主键对账稽核、异常公式与重复项核查、SQL 多维聚合统计、长篇 PDF 无损抽表与 300 DPI 高清中文统计图表及交互数据看板。',
    starterPrompts: [
      '帮我对比核验新旧两份 Excel 台账，输出高亮差异与异常明细工作簿',
      '从这份 PDF 报告中无损提取所有表格数据并整理成规范 Excel',
      '对这份统计表做多维度分组聚合，并生成 300 DPI 高清中文统计图',
      '检查这张汇总表里的公式错误、重复主键和异常波动项',
    ],
    skills: ['skill-platform-help', 'skill-excel-reconcile', 'skill-pdf-toolkit', 'skill-chart-report'],
    mcps: ['platform', 'mcp-sqlite', 'mcp-pdf', 'mcp-time'],
    playwright: false,
    source: 'builtin',
    order: 30,
  },
  {
    presetId: 'office-ops',
    item: 'preset-office-ops',
    title: '办公事务助手',
    avatar: '办',
    avatarChar: '办',
    roleTitle: '会议纪要成稿、内网邮件收发归档、待办清单与跨系统查办',
    description:
      '专注会议录音转写清洗与国标 Word 纪要成稿、内网邮箱纯 API 收发查档、个人待办清单跟踪导出及国网统一认证免密跨系统查办。',
    starterPrompts: [
      '查一下我最近收到的未读内网邮件，按紧急程度汇总要点和待办',
      '把这段会议录音转写稿清洗整理成标准 GB/T 9704 格式 Word 会议纪要',
      '帮我把今天讨论确认的行动项记入个人待办清单并导出 Excel 跟踪表',
      '起草一封催促各部门按期报送材料的得体工作邮件，确认后再发送',
    ],
    skills: [
      'skill-platform-help',
      'skill-audio-minutes',
      'sgcc-intranet-mail',
      'skill-sgcc-isc-jump',
      'skill-sgcc-word',
    ],
    mcps: ['platform', 'mcp-time'],
    playwright: false,
    source: 'builtin',
    order: 40,
  },
];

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
  'skill-sgcc-pptx': '国网 PPT',
  'skill-chart-report': '统计图表',
  'skill-excel-reconcile': 'Excel 对账',
  'skill-pdf-toolkit': 'PDF/OFD 解析',
  'skill-audio-minutes': '会议纪要',
  'sgcc-intranet-mail': '内网邮箱',
  'skill-sgcc-isc-jump': '跨系统查办',
  'skill-dsh-intranet-spec': '内网扩展规范',
  platform: '资料库检索',
  'mcp-fetch': '网页读取',
  'mcp-pdf': 'PDF 读表',
  'mcp-sqlite': 'SQL 统计',
  browser: '网页操作',
};

const PRESET_WORKBENCH_PLUGINS = {
  standard: [['dsh-univer-office', '在线文档表格']],
  writing: [
    ['gongwen-skill', '国标纠错留痕'],
    ['@deepwhale-cn/dsh-doc-merge', '多稿合册'],
    ['dsh-kill-ai-slop', '去 AI 味质检'],
    ['dsh-plugin-translation', '专业翻译'],
  ],
  slides: [
    ['dsh-ppt', 'PPT 演示工作台'],
    ['@jeffreylong/dsh-mindmap', '思维导图'],
    ['dsh-xmind-excel', '导图转台账'],
  ],
  data: [['dsh-genui', '交互看板']],
  'office-ops': [['dsh-todo-checklist', '待办清单']],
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

  // 3. 呈现该数字员工绑定的服务连接器（MCP）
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
