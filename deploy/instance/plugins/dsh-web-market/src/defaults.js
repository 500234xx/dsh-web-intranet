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
    roleTitle: '日常办公问答、材料成稿、表格核验与综合协作',
    description:
      '平台默认全能底座助手：内置材料写作与 Word/PPT/图表确定性生成、Excel 双表对账、PDF 抽表精读、语音纪要整理、内网邮件处理与受控网页查询。',
    starterPrompts: [
      '写一封催进度也不显生硬的工作邮件',
      '帮我写一份不记流水账的周报范例',
      '帮我整理一份结构清晰的项目会议纪要',
      '把零散资料提炼成一看就懂的要点汇报',
    ],
    skills: [
      'skill-platform-help',
      'skill-sgcc-writing',
      'skill-sgcc-word',
      'skill-sgcc-pptx',
      'skill-excel-reconcile',
      'skill-pdf-toolkit',
      'sgcc-intranet-mail',
      'skill-sgcc-isc-jump',
      'skill-audio-minutes',
      'skill-chart-report',
      'skill-multimodal-studio',
    ],
    mcps: ['platform', 'mcp-pdf', 'mcp-sqlite', 'mcp-fetch', 'mcp-time'],
    playwright: false,
    systemAgent: true,
    source: 'system',
    order: 1,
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
